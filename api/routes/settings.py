"""Settings: one owner account, and every connector of the platform.

The first account made on a new platform owns it; after that no other can be made. Secrets go in
and never come out: answers hold the last four characters at most. A connector is checked with one
real, harmless call before it is saved. Real-money trading cannot be turned on here: it needs
the two switches in .env (agent/trading/live.py).
"""

from __future__ import annotations

import hmac
import os
import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from agent.trading import routes as order_routes
from agent.trading.assets import classify
from agent.trading.db import Busy
from agent.trading.live import live_allowed, trading_mode
from common.connectors import BrokerUnavailable, checks, llm, registry, store, venues
from common.credentials import (
    NoMasterKey, encryption_ready, fingerprint, issue_token, mask_secret, passphrase_hash, relay_key, relay_token,
    verify_passphrase, verify_token,
)

router = APIRouter(prefix="/api/settings", tags=["settings"])

MIN_PASSPHRASE = 10
_failures: Dict[str, Any] = {"n": 0, "until": 0.0}


def _user(conn, where: str = "TRUE", args=()) -> Optional[Dict[str, Any]]:
    rows = store._rows(conn, f"SELECT id, username, passphrase_hash FROM users WHERE {where} ORDER BY id LIMIT 1", args)
    return rows[0] if rows else None


def owner(authorization: Optional[str] = Header(default=None)) -> str:
    """The signed-in owner's name."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Sign in first")
    try:
        uid, fp = verify_token(token.strip())
    except ValueError:
        raise HTTPException(401, "Your sign-in has ended. Sign in again.")
    with store.connect() as conn:
        u = _user(conn, "id = %s", (uid,))
    if not u or not hmac.compare_digest(fingerprint(u["passphrase_hash"]), fp):
        raise HTTPException(401, "Your sign-in has ended. Sign in again.")
    return u["username"]


# ── Account ──────────────────────────────────────────────────────────────────

class Account(BaseModel):
    username: str = Field(max_length=60)
    passphrase: str = Field(max_length=200)


class Reset(BaseModel):
    passphrase: str = Field(max_length=200)


def _wait() -> None:
    if (left := _failures["until"] - time.monotonic()) > 0:
        raise HTTPException(429, f"Too many wrong tries. Wait {int(left) + 1} seconds.")


def _wrong() -> None:
    _failures["n"] += 1
    if _failures["n"] >= 5:
        _failures["until"] = time.monotonic() + min(30 * 2 ** (_failures["n"] - 5), 900)


def _strong(passphrase: str) -> None:
    if len(passphrase) < MIN_PASSPHRASE:
        raise HTTPException(400, f"Use at least {MIN_PASSPHRASE} characters. A few words are easy to remember.")


@router.get("/account")
def account() -> Dict[str, Any]:
    """What the page shows before anyone has signed in."""
    with store.connect() as conn:
        return {"exists": _user(conn) is not None, "min_passphrase": MIN_PASSPHRASE}


@router.post("/register")
def register(req: Account):
    name = req.username.strip()
    if len(name) < 2:
        raise HTTPException(400, "Choose a name of at least 2 characters.")
    _strong(req.passphrase)
    with store.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("LOCK TABLE users IN EXCLUSIVE MODE")
            if _user(conn):
                raise HTTPException(409, "This platform already has an owner. Sign in instead.")
            hashed = passphrase_hash(req.passphrase)
            cur.execute("INSERT INTO users (username, passphrase_hash) VALUES (%s,%s) RETURNING id", (name, hashed))
            uid = cur.fetchone()[0]
        store.log(conn, "account", "created", {}, name)
    return {"token": issue_token(uid, hashed), "user": name}


@router.post("/login")
def login(req: Account):
    _wait()
    with store.connect() as conn:
        u = _user(conn, "LOWER(username) = LOWER(%s)", (req.username.strip(),))
    if not u or not verify_passphrase(req.passphrase, u["passphrase_hash"]):
        _wrong()
        raise HTTPException(401, "The name or passphrase is not right.")
    _failures.update(n=0, until=0.0)
    return {"token": issue_token(u["id"], u["passphrase_hash"]), "user": u["username"]}


@router.post("/reset-passphrase")
def reset(req: Reset, x_admin_key: Optional[str] = Header(default=None)):
    """A forgotten passphrase: the admin key in .env proves who owns the machine."""
    _wait()
    keys = [k.strip() for k in os.getenv("TRADING_ADMIN_KEYS", "").split(",") if k.strip()]
    if not any(hmac.compare_digest((x_admin_key or "").encode(), k.encode()) for k in keys):
        _wrong()
        raise HTTPException(401, "That is not the admin key.")
    _failures.update(n=0, until=0.0)
    _strong(req.passphrase)
    with store.connect() as conn:
        u = _user(conn)
        if not u:
            raise HTTPException(409, "There is no account yet.")
        hashed = passphrase_hash(req.passphrase)
        with conn.cursor() as cur:
            cur.execute("UPDATE users SET passphrase_hash = %s WHERE id = %s", (hashed, u["id"]))
        store.log(conn, "account", "passphrase reset", {}, u["username"])
    return {"token": issue_token(u["id"], hashed), "user": u["username"]}


# ── Connectors ───────────────────────────────────────────────────────────────

def _ready(conn) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('connector_settings') IS NOT NULL")
        if not cur.fetchone()[0]:
            raise HTTPException(503, "The database needs an update: run ./start.sh once.")


def _shown(c: registry.Connector, row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    v = store.values(c.id)
    source = "settings" if row else "env" if store.configured(c.id) else None
    readable = row is None or not row["secrets"] or any(v[f.name] for f in c.fields if f.secret)
    state = "off" if source is None else "unchecked" if row is None else "ok" if row["check_ok"] and readable else "problem"
    note = "" if row is None else (row["check_note"] or "") if readable else \
        "The saved keys cannot be read: the master key in .env has changed. Enter them again."
    return {
        "id": c.id, "name": c.name, "group": c.group, "summary": c.summary, "limits": c.limits, "signup": c.signup,
        "orders": list(c.orders), "practice": c.practice, "service": c.service,
        "state": state, "source": source, "note": note, "checked_at": row["checked_at"] if row else None,
        "fields": [{
            "name": f.name, "label": f.label, "kind": f.kind, "help": f.help, "required": f.required,
            "options": [{"value": a, "label": b} for a, b in f.options],
            "value": "" if f.secret else v[f.name], "default": f.default,
            "saved": bool(v[f.name]) if f.secret else None, "hint": mask_secret(v[f.name]) if f.secret and len(v[f.name]) >= 12 else "",
        } for f in c.fields],
    }


@router.get("/connectors")
def connectors(who: str = Depends(owner)):
    with store.connect() as conn:
        _ready(conn)
        rows = {r["id"]: r for r in store._rows(conn, "SELECT * FROM connector_settings")}
        chosen = order_routes.current(conn)
        busy = {k: order_routes.busy(conn, k) for k in order_routes.OPTIONS}
    store.cache.expire()
    ai = llm.active()
    return {
        "user": who, "can_save": encryption_ready(), "live": trading_mode() == "live", "live_allowed": live_allowed(),
        "connectors": [_shown(c, rows.get(c.id)) for c in registry.CONNECTORS],
        "ai": {"active": ai.provider if ai else None, "model": ai.model if ai else None,
               "off": (store.choice("ai") or {}).get("provider") == "none"},
        "orders": {**order_routes.effective(chosen), "chosen": chosen is not None, "busy": busy,
                   "options": {k: list(v) for k, v in order_routes.OPTIONS.items()}},
    }


class Values(BaseModel):
    values: Dict[str, str] = Field(default_factory=dict)
    anyway: bool = False


def _known(cid: str) -> registry.Connector:
    c = registry.get(cid)
    if c is None:
        raise HTTPException(404, "There is no such connector.")
    return c


def _merged(c: registry.Connector, given: Dict[str, str]) -> Dict[str, str]:
    """What the form holds, with secrets left empty taken from what is saved.

    An address that changed needs its secrets again: otherwise a saved key could be sent anywhere."""
    old = store.values(c.id)
    out, moved = {}, False
    for f in c.fields:
        if f.secret:
            continue
        v = store.clean(given[f.name]) if f.name in given else old[f.name]
        v = v or f.default
        if len(v) > 500:
            raise HTTPException(400, f"{f.label} is too long.")
        if f.options and v not in [a for a, _ in f.options]:
            raise HTTPException(400, f"{f.label}: choose one of the options.")
        if f.kind == "url" and v and not v.startswith(("https://", "http://", "wss://", "ws://")):
            raise HTTPException(400, f"{f.label} must start with https://")
        moved |= f.kind in ("url", "select") and v != old[f.name]
        out[f.name] = v
    for f in c.fields:
        if f.secret:
            v = store.clean(given.get(f.name))
            if len(v) > 4000:
                raise HTTPException(400, f"{f.label} is too long.")
            if not v and old[f.name] and moved:
                raise HTTPException(400, f"The address changed, so enter {f.label} again.")
            out[f.name] = v or old[f.name]
    return out


@router.post("/connectors/{cid}/check")
async def check(cid: str, req: Values, who: str = Depends(owner)):
    c = _known(cid)
    return await checks.check(cid, _merged(c, req.values))


def _routed_to(conn, cid: str) -> list:
    return [k for k, v in order_routes.effective(order_routes.current(conn)).items() if v == cid]


@router.put("/connectors/{cid}")
async def save(cid: str, req: Values, who: str = Depends(owner)):
    c = _known(cid)
    values = _merged(c, req.values)
    result = await checks.check(cid, values)
    missing = [f.label for f in c.fields if f.required and not values.get(f.name)]
    if missing or result.get("need") or result.get("block") or not (result["ok"] or req.anyway):
        return {**result, "saved": False, "can_force": not (missing or result.get("need") or result.get("block"))}
    # What a practice account holds before our first order there is not ours.
    opening = await venues.VENUES[cid](values).balances() if cid in venues.VENUES and result["ok"] else {}
    try:
        with store.connect() as conn:
            _ready(conn)
            before = store._rows(conn, "SELECT account FROM connector_settings WHERE id = %s", (cid,))
            known = before[0]["account"] if before else None
            routed = _routed_to(conn, cid)
            moved = not known or result.get("account") != known
            if routed and not result["ok"]:
                raise HTTPException(409, f"Your {' and '.join(routed)} orders go through {c.name}, so these keys must work: {result['message']}")
            if routed and "paper" not in values.get("base_url", "paper") and cid == "alpaca":
                raise HTTPException(409, "Your practice orders go through Alpaca. Send them somewhere else before connecting a real-money account.")
            for k in routed:
                b = order_routes.busy(conn, k)
                if any(b.values()) and moved:
                    raise HTTPException(409, f"Your {k} orders go through {c.name}, and you have {b['held']} position(s) and "
                                             f"{b['open_orders']} open order(s) there. Close them before changing the account.")
            store.save(conn, cid, values, who, result)
            for k in routed if moved and cid in venues.VENUES else ():
                order_routes.renew(conn, k, opening, who)
    except NoMasterKey as exc:
        raise HTTPException(503, str(exc))
    store.cache.expire()
    return {**result, "saved": True}


@router.delete("/connectors/{cid}")
def remove(cid: str, who: str = Depends(owner)):
    c = _known(cid)
    with store.connect() as conn:
        _ready(conn)
        if used := _routed_to(conn, cid):
            raise HTTPException(409, f"Your {' and '.join(used)} orders go through {c.name}. Send them somewhere else first.")
        gone = store.remove(conn, cid, who)
    store.cache.expire()
    return {"removed": gone, "still_in_env": store.configured(cid)}


class AiChoice(BaseModel):
    provider: str


@router.put("/ai")
def choose_ai(req: AiChoice, who: str = Depends(owner)):
    if req.provider != "none":
        c = _known(req.provider)
        if c.group != "ai" or not llm.ready(c.id):
            raise HTTPException(409, f"Connect {c.name} first.")
    with store.connect() as conn:
        _ready(conn)
        store.set_choice(conn, "ai", {"provider": req.provider}, who)
    store.cache.expire()
    return {"provider": req.provider}


class OrderChoice(BaseModel):
    stocks: str
    crypto: str


@router.put("/orders")
async def choose_orders(req: OrderChoice, who: str = Depends(owner)):
    """Where paper orders go. Real-money routes are not on offer here."""
    if trading_mode() == "live":
        raise HTTPException(409, "Live trading is on in .env, so orders go to the live broker.")
    baselines: Dict[str, Dict[str, float]] = {}
    for kind, cid in (("stocks", req.stocks), ("crypto", req.crypto)):
        if cid not in order_routes.OPTIONS[kind]:
            raise HTTPException(400, f"{cid} cannot take {kind} orders.")
        if cid == "simulated":
            continue
        c = _known(cid)
        v = store.values(cid)
        if cid == "alpaca" and "paper" not in v["base_url"]:
            raise HTTPException(409, "The connected Alpaca account is a real-money one. Connect a practice account.")
        got = await checks.check(cid, v) if store.configured(cid) else {"ok": False, "message": "It is not connected yet."}
        if not got["ok"]:
            raise HTTPException(409, f"{c.name}: {got['message']}")
        if cid in venues.VENUES:
            baselines[kind] = await venues.VENUES[cid](v).balances()
        elif cid == "alpaca":
            from agent.alpaca_client import alpaca

            try:
                found = await alpaca.get_positions()
            except BrokerUnavailable as exc:  # an unread account may hold something
                raise HTTPException(503, str(exc))
            held = [p for p in found if (classify(p["symbol"])[0] == "crypto") == (kind == "crypto")]
            with store.connect() as conn:
                before = order_routes.effective(order_routes.current(conn))[kind]
            if held and before != "alpaca":
                raise HTTPException(409, f"This Alpaca account already holds {len(held)} {kind} position(s) the platform did not "
                                         "buy. Close them at Alpaca, or reset the practice account, then choose it again.")
    try:
        with store.connect() as conn:
            _ready(conn)
            value = order_routes.choose(conn, req.stocks, req.crypto, baselines, who)
    except (order_routes.RouteBusy, Busy) as exc:
        raise HTTPException(409, str(exc))
    store.cache.expire()
    return {k: value[k] for k in order_routes.OPTIONS}


@router.get("/log")
def history(who: str = Depends(owner)):
    with store.connect() as conn:
        _ready(conn)
        return store._rows(conn, "SELECT subject, action, detail, who, at FROM connector_log ORDER BY id DESC LIMIT 100")


# ── For the relay containers ─────────────────────────────────────────────────

@router.get("/service/{service}", include_in_schema=False)
def service(service: str, x_relay_token: str = Header(default="")):
    """The settings of one relay, for that relay only (infra/relay/boot.mjs)."""
    c = registry.get(service)
    try:
        ok = hmac.compare_digest(x_relay_token.encode(), relay_token().encode())
    except NoMasterKey:
        ok = False
    if not ok or c is None or c.group != "chains":
        raise HTTPException(404, "Not found")
    env = {"RELAY_API_KEY": relay_key()} if service == "dreamdex" and relay_key() else {}
    if store.saved(service) is not None:
        v = store.values(service)
        env.update({f.service_env: v[f.name] for f in c.fields if f.service_env})
        if service == "dreamdex":  # test network only: the saved address was checked to be one
            env.update(DREAMDEX_NETWORK="testnet", DREAMDEX_TRADING_MODE="live" if v["private_key"] else "paper",
                       DRY_RUN="0" if v["send"] == "1" and v["private_key"] else "1")
        if service == "web3":
            env.update(WEB3_NETWORK="sepolia", WEB3_CHAIN_ID="11155111")
    return env
