"""DreamDEX Event-Contract endpoints — read-heavy, Redis-backed, additive.

Surfaces the DreamDEXAgent's cached markets/candidates plus relay state
(positions, fills, claim sweep). Read-only except /claim (human-gated).
Two-phase preview/confirm pattern mirrors /crypto (human-in-the-loop, U21).
Orders go through the one executor and the Rust gate, like every other venue.
"""
import json
import os

import redis
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from common.connectors import env, flag
from loguru import logger

from agent.dreamdex_adapter import (
    relay_status,
    get_positions,
    get_fills,
    get_markets,
    get_balances,
    claim as relay_claim,
)

router = APIRouter(prefix="/dreamdex", tags=["DreamDEX"])


def _r() -> redis.Redis:
    return redis.Redis(host=os.getenv("REDIS_HOST", "redis"),
                       port=int(os.getenv("REDIS_PORT", 6379)), decode_responses=True)


def _cached(key: str):
    raw = _r().get(key)
    if not raw:
        return None
    import json
    return json.loads(raw)


@router.get("/markets")
def markets():
    """Open EC markets — agent cache first, live relay fallback (fresh demo data)."""
    data = _cached("dreamdex_markets")
    if data:
        return {"markets": data, "cached": True}
    live = get_markets()
    if live:
        _r().setex("dreamdex_markets", 300, json.dumps(live))
    return {"markets": live, "cached": False, "live": True}


@router.get("/candidates")
def candidates():
    """Current sized candidate intents (edge/Kelly/size). Read-only."""
    data = _cached("dreamdex_candidates")
    return {"candidates": data or [], "cached": data is not None}


@router.get("/offers")
def offers():
    """Every open market with our value of both sides, what the rule would take, and why not more."""
    data = _cached("dreamdex_offers")
    if data:
        return data
    try:
        from agent.dreamdex_agent import look
    except ModuleNotFoundError as exc:
        if exc.name not in ("agent", "agent.dreamdex_agent"):
            raise
        from dreamdex_agent import look
    from common import clock

    return look(get_markets(), clock.now())


@router.get("/record")
def record():
    """What resolved markets say about our prices, and the forecasts behind it."""
    from common import clock
    from common.db import reports

    from agent.trading import digitals

    with reports() as conn:
        return digitals.view(conn, clock.now())


@router.get("/positions")
def positions():
    """Open EC positions + reconciliation drift items from the relay."""
    pos, drift = get_positions()
    return {"positions": pos, "drift_items": drift}


@router.get("/fills")
def fills():
    """Fill history (with confirmations / reorg flags per U14)."""
    return {"fills": get_fills()}


@router.get("/status")
def status():
    """Adapter + agent status (mode, network, wallet, balances, gates)."""
    s = relay_status()
    st = {
        "mode": s.get("mode", "paper"),
        "network": s.get("network", "unknown"),
        "wallet": s.get("wallet"),
        "wallet_short": (s.get("wallet") or "")[:6] + "…" if s.get("wallet") else None,
        "enabled": flag("DREAMDEX_ENABLED"),
        "relay_reachable": bool(s.get("reachable", False)),
        "dry_run": bool(s.get("dry_run", True)),
        "rpc": s.get("rpc") or env("SOMNIA_RPC_URL"),
        "gates": {
            "freeze": os.getenv("DREAMDEX_FROZEN", "0").lower() in ("1", "true", "yes"),
            "audit_chain_ok": bool(s.get("audit_chain_ok", False)),
            "determinism_ok": True,  # agent math is deterministic pure Python
        },
        "claimable": int(s.get("claimable", 0) or 0),
    }
    # Live wallet balances (read-only, from the relay)
    b = get_balances()
    if b.get("somi") is not None or b.get("tusdc") is not None:
        st["balances"] = {"somi": b.get("somi"), "tusdc": b.get("tusdc")}
    return st


@router.post("/order")
async def order(body: dict):
    """Place an event-contract order through the one executor (two-phase confirmed at the UI).

    Like every order: an idempotent order row, the Rust pre-trade gate (kill
    switch, quote fresh and not crossed, price in (0, 1), worst-case loss in the
    VaR budget, loss breakers), the `manual` (person-confirmed) autonomy level, then the relay,
    with the fill booked to the ledger. DREAMDEX_FROZEN=1 still refuses first.
    The relay keeps its own on-chain, depth and rate checks.
    """
    if os.getenv("DREAMDEX_FROZEN", "0").lower() in ("1", "true", "yes"):
        raise HTTPException(status_code=423, detail="frozen — unfreeze first")
    market_id = (body or {}).get("marketId") or (body or {}).get("market_id")
    side = (body or {}).get("side")
    qty = (body or {}).get("qty")
    if not market_id or side not in ("up", "down"):
        raise HTTPException(status_code=400, detail="marketId (str) and side (up|down) required")
    try:
        qty = int(qty)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="qty must be an integer")
    if qty < 1:
        raise HTTPException(status_code=400, detail="qty must be >= 1")
    try:
        from agent.trading import overrides
        from agent.trading.events import symbol_for
        from agent.trading.executor import Executor, OrderIntent
    except ModuleNotFoundError:  # flat layout (agent/ on sys.path)
        from trading import overrides
        from trading.events import symbol_for
        from trading.executor import Executor, OrderIntent

    try:
        overrides.given((body or {}).get("reason"))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    symbol = symbol_for(str(market_id), side)
    intent = OrderIntent("manual", symbol, "buy", float(qty), "event", venue="dreamdex",
                         meta={"market_id": str(market_id), "outcome": side}, thesis="bet")
    r = await Executor().submit(intent)
    code = {"risk_rejected": 422, "invalid": 400, "advisory": 403, "broker_rejected": 400,
            "submit_failed": 502, "unknown": 202, "pending_approval": 202}.get(r.state, 200)
    body = {"ok": r.state in ("filled", "submitted", "partially_filled"), "state": r.state,
            "reason": r.reason, "client_order_id": r.client_order_id, "symbol": symbol,
            "marketId": str(market_id), "side": side, "qty": qty, "filled_qty": r.filled_qty,
            "estPrice": r.avg_fill_price, "intentId": r.broker_order_id}
    return JSONResponse(status_code=code, content=body)  # the panel reads ok/state/reason at top level


@router.post("/claim")
def claim():
    """Trigger the settlement claim sweep on the relay (human-gated at UI)."""
    if os.getenv("DREAMDEX_FROZEN", "0").lower() in ("1", "true", "yes"):
        raise HTTPException(status_code=423, detail="frozen — unfreeze first")
    return relay_claim()


@router.get("/health")
def health():
    return {
        "status": "ok",
        "markets_cached": _cached("dreamdex_markets") is not None,
        "candidates_cached": _cached("dreamdex_candidates") is not None,
    }