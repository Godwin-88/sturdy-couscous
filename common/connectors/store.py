"""Saved connectors in Postgres, and the lookup every part of the platform uses.

A connector saved on the Settings page is used whole: its fields never mix with .env, so a new key
cannot be paired with an old secret. Without one, .env is used. Changes reach the API and the
agent within `TTL` seconds, without a restart. Secrets are encrypted; without the key nothing is saved.
"""

from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from typing import Any, Dict, Mapping, Optional

from loguru import logger

from common.credentials import decrypt_secret, encrypt_secret

from . import registry

TTL = 5.0
RETRY = 20.0  # after a failed read


def clean(value: Optional[str]) -> str:
    """A placeholder from .env.example is not a value."""
    v = (value or "").strip().strip('"').strip()
    return "" if v.startswith("#") or v.lower().startswith(("your_", "your-", "change-me", "changeme")) else v


def _dsn() -> str:
    return os.getenv("DATABASE_URL") or (
        f"host={os.getenv('POSTGRES_HOST', 'postgres')} port={os.getenv('POSTGRES_PORT', '5432')} "
        f"dbname={os.getenv('POSTGRES_DB', 'graphalpha')} user={os.getenv('POSTGRES_USER', 'graphalpha')} "
        f"password={os.getenv('POSTGRES_PASSWORD', '')}")


@contextmanager
def connect():
    import psycopg2

    conn = psycopg2.connect(_dsn(), connect_timeout=3)
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def _rows(conn, sql: str, args=()):
    from psycopg2.extras import RealDictCursor

    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, args)
        return [dict(r) for r in cur.fetchall()]


class _Cache:
    def __init__(self):
        self.lock = threading.Lock()
        self.until = 0.0
        self.saved: Dict[str, Dict[str, str]] = {}
        self.choices: Dict[str, Any] = {}

    def refresh(self) -> None:
        if os.getenv("CONNECTORS_STORE", "").lower() == "off" or time.monotonic() < self.until:
            return
        with self.lock:
            if time.monotonic() < self.until:
                return
            try:
                with connect() as conn:
                    saved = {r["id"]: _plain(r) for r in _rows(conn, "SELECT id, values, secrets FROM connector_settings")}
                    choices = {r["name"]: r["value"] for r in _rows(conn, "SELECT name, value FROM connector_choices")}
                self.saved, self.choices = saved, choices
                self.until = time.monotonic() + TTL
            except Exception as exc:  # keep what was known: never fall back to other keys mid-run
                logger.warning(f"saved connectors not readable, keeping the last known ones: {type(exc).__name__}")
                self.until = time.monotonic() + RETRY

    def clear(self) -> None:
        with self.lock:
            self.until, self.saved, self.choices = 0.0, {}, {}

    def expire(self) -> None:
        self.until = 0.0


cache = _Cache()


def _plain(row: Mapping[str, Any]) -> Dict[str, str]:
    out = {k: str(v) for k, v in (row["values"] or {}).items()}
    if row["secrets"]:
        text = decrypt_secret(row["secrets"])
        if text:
            out.update(json.loads(text))
        else:
            logger.error(f"connector {row['id']}: secrets cannot be read with this CREDENTIALS_MASTER_KEY")
    return out


def saved(cid: str) -> Optional[Dict[str, str]]:
    """The fields saved on the Settings page, or None."""
    cache.refresh()
    return cache.saved.get(cid)


def values(cid: str) -> Dict[str, str]:
    """All fields of one connector: the saved ones, or those in .env, with defaults filled in."""
    c = registry.BY_ID[cid]
    row = saved(cid)
    return {f.name: ((clean(row.get(f.name)) if row is not None else clean(os.getenv(f.env)) if f.env else "")
                     or f.default) for f in c.fields}


def configured(cid: str) -> bool:
    c = registry.BY_ID[cid]
    if saved(cid) is None and not any(f.env and clean(os.getenv(f.env)) for f in c.fields if f.required and not f.default):
        return False
    v = values(cid)
    return all(v[f.name] for f in c.fields if f.required)


def env(name: str, default: str = "") -> str:
    """Like os.getenv, but the Settings page comes first and placeholders count as empty."""
    hit = registry.BY_ENV.get(name)
    if hit:
        row = saved(hit[0].id)
        if row is not None:
            return clean(row.get(hit[1].name)) or hit[1].default or default
    return clean(os.getenv(name)) or default


def flag(name: str, default: str = "0") -> bool:
    return env(name, default).lower() in ("1", "true", "yes", "on")


def choice(name: str) -> Any:
    cache.refresh()
    return cache.choices.get(name)


# ── Writing (API only) ───────────────────────────────────────────────────────

def log(conn, subject: str, action: str, detail: Mapping[str, Any], who: str) -> None:
    with conn.cursor() as cur:
        cur.execute("INSERT INTO connector_log (subject, action, detail, who) VALUES (%s,%s,%s,%s)",
                    (subject, action, json.dumps(detail), who))


def save(conn, cid: str, fields: Mapping[str, str], who: str, check: Mapping[str, Any]) -> None:
    c = registry.BY_ID[cid]
    plain = {f.name: fields.get(f.name, "") for f in c.fields if not f.secret}
    secret = {f.name: fields[f.name] for f in c.fields if f.secret and fields.get(f.name)}
    token = encrypt_secret(json.dumps(secret)) if secret else None
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO connector_settings (id, values, secrets, account, updated_by, checked_at, check_ok, check_note)
               VALUES (%s,%s,%s,%s,%s,NOW(),%s,%s)
               ON CONFLICT (id) DO UPDATE SET values = EXCLUDED.values, secrets = EXCLUDED.secrets,
                   account = EXCLUDED.account, updated_by = EXCLUDED.updated_by, updated_at = NOW(),
                   checked_at = NOW(), check_ok = EXCLUDED.check_ok, check_note = EXCLUDED.check_note""",
            (cid, json.dumps(plain), token, check.get("account"), who, bool(check["ok"]), check["message"][:500]))
    log(conn, cid, "saved", {"fields": sorted([*plain, *secret]), "check_ok": bool(check["ok"])}, who)


def remove(conn, cid: str, who: str) -> bool:
    with conn.cursor() as cur:
        cur.execute("DELETE FROM connector_settings WHERE id = %s", (cid,))
        n = cur.rowcount
    if n:
        log(conn, cid, "removed", {}, who)
    return bool(n)


def set_choice(conn, name: str, value: Any, who: str) -> None:
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO connector_choices (name, value, updated_by) VALUES (%s,%s,%s)
                       ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by,
                       updated_at = NOW()""", (name, json.dumps(value), who))
    log(conn, name, "chosen", {k: v for k, v in value.items() if k != "baseline"}, who)
