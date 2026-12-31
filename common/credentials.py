"""
Credential helpers for the per-user settings vault.

- Passphrase hashing: stdlib `hashlib.scrypt` (no external dep).
- Short-lived stateless tokens: stdlib `hmac` (signed bearer).
- Secret-at-rest encryption: Fernet (via the `cryptography` package).

Never return raw secrets to the UI — always go through `mask_secret`.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time

try:
    from cryptography.fernet import Fernet, InvalidToken
    _FERNET_OK = True
except Exception:  # pragma: no cover - cryptography installed in api container
    _FERNET_OK = False


# ── Encryption at rest ────────────────────────────────────────────────────────
class NoMasterKey(RuntimeError):
    """Secrets are never stored in plain text: without a key nothing is saved."""


def _fernet() -> "Fernet":
    key = os.getenv("CREDENTIALS_MASTER_KEY", "").strip()
    if not _FERNET_OK or not key:
        raise NoMasterKey("CREDENTIALS_MASTER_KEY is not set: run ./start.sh once, it creates the key")
    try:
        return Fernet(key.encode())
    except ValueError as exc:
        raise NoMasterKey("CREDENTIALS_MASTER_KEY is not a valid key") from exc


def encryption_ready() -> bool:
    try:
        _fernet()
        return True
    except NoMasterKey:
        return False


def encrypt_secret(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_secret(token: str) -> str:
    """Empty when the key is missing or is not the one it was encrypted with."""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (NoMasterKey, InvalidToken):
        return ""


def relay_key() -> str:
    """The password between the platform and its relays: RELAY_API_KEY, or one made from the master key."""
    own, master = os.getenv("RELAY_API_KEY", "").strip(), os.getenv("CREDENTIALS_MASTER_KEY", "").strip()
    if own and not own.startswith("#") or not master:
        return own
    return hmac.new(master.encode(), b"graphalpha-relay-api", hashlib.sha256).hexdigest()


def relay_token() -> str:
    """What a relay container shows to fetch its own settings (infra/relay/boot.mjs)."""
    key = os.getenv("CREDENTIALS_MASTER_KEY", "").strip()
    if not key:
        raise NoMasterKey("CREDENTIALS_MASTER_KEY is not set")
    return hmac.new(key.encode(), b"graphalpha-relay", hashlib.sha256).hexdigest()


def mask_secret(secret: str) -> str:
    """`••••` + last 4 chars. Never exposes the full key."""
    if not secret:
        return ""
    tail = secret[-4:] if len(secret) >= 4 else secret
    return f"\u2022\u2022\u2022\u2022{tail}"


def redact(text: str) -> str:
    """Best-effort removal of likely secret material from logs/errors."""
    if not text:
        return text
    import re
    text = re.sub(r"(?i)(key|secret|token|password|passphrase)[\"':=\s]*([A-Za-z0-9_\-\./]{6,})", r"\1=***", text)
    return text


# ── Passphrase hashing (scrypt, a salt per account) ─────────────────────────
def passphrase_hash(passphrase: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    dk = hashlib.scrypt(passphrase.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"s1${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_passphrase(passphrase: str, expected_hash: str) -> bool:
    try:
        _, salt, _ = expected_hash.split("$")
        return hmac.compare_digest(passphrase_hash(passphrase, base64.b64decode(salt)), expected_hash)
    except Exception:
        return False


# ── HMAC-signed bearer tokens ────────────────────────────────────────────────
_TOKEN_TTL = int(os.getenv("AUTH_TOKEN_TTL_SECONDS", "28800"))  # 8h default
_PROCESS_SECRET = os.urandom(32)


def _token_secret() -> bytes:
    """AUTH_HMAC_SECRET, else derived from the master key, else random (sign-ins end with the process)."""
    own = os.getenv("AUTH_HMAC_SECRET", "").strip()
    if own:
        return own.encode()
    master = os.getenv("CREDENTIALS_MASTER_KEY", "").strip()
    return hmac.new(master.encode(), b"graphalpha-sign-in", hashlib.sha256).digest() if master else _PROCESS_SECRET


def fingerprint(passphrase_hash_: str) -> str:
    """Goes into the token, so a new passphrase ends every earlier sign-in."""
    return hashlib.sha256(passphrase_hash_.encode()).hexdigest()[:16]


def _sign(payload: str) -> str:
    return hmac.new(_token_secret(), payload.encode(), hashlib.sha256).hexdigest()


def issue_token(user_id: int, stored_hash: str) -> str:
    payload = f"{user_id}.{fingerprint(stored_hash)}.{int(time.time()) + _TOKEN_TTL}"
    return f"{payload}.{_sign(payload)}"


def verify_token(token: str) -> tuple[int, str]:
    """(user id, fingerprint of the passphrase it was issued for), or ValueError."""
    try:
        payload, sig = token.rsplit(".", 1)
        uid, fp, exp = payload.split(".")
        ok = hmac.compare_digest(sig, _sign(payload)) and int(exp) >= int(time.time())
    except Exception:
        ok = False
    if not ok:
        raise ValueError("your sign-in has ended")
    return int(uid), fp
