"""Gate for orders placed through AlpacaClient.place_* (UI routes, hedge agent).

Single-leg orders go through the full executor (order row, Rust risk gate,
autonomy, broker with client_order_id, fill booking). Multi-leg option
orders go through `packages`: the gate charges the spread as one book
change, and each leg gets an order row and booked fills.
"""

from __future__ import annotations

import os
import uuid
from typing import Any, Dict, List, Optional

from common import clock

from loguru import logger

from . import gate
from .brokers import AlpacaBroker
from .db import connect
from .executor import Executor, OrderIntent
from .live import LiveTradingNotAllowed, require_live_allowed  # noqa: F401  (re-exported)

_STATUS = {
    "filled": ("filled", 200),
    "partially_filled": ("partially_filled", 200),
    "submitted": ("accepted", 200),
    "pending_approval": ("pending_approval", 202),
    "unknown": ("unknown", 202),
}


def _result(client, **kw):
    from ._compat import agent_module

    return agent_module("alpaca_client").AlpacaOrderResult(**kw)


def _routed() -> Optional[Executor]:
    """An executor on the routes chosen in Settings, or None when nothing was chosen."""
    if os.getenv("CONNECTORS_STORE", "").lower() == "off":
        return None
    ex = Executor()
    with ex.connect() as conn:
        return ex if ex.chosen(conn) else None


def _new_coid(agent_name: str) -> str:
    return f"{agent_name}-{int(clock.now())}-{uuid.uuid4().hex[:12]}"


async def gated_place(
    client,
    *,
    agent_name: str,
    symbol: str,
    side: str,
    qty: float,
    asset_class: str,
    order_type: str = "market",
    limit_price: Optional[float] = None,
    position_intent: Optional[str] = None,
    order_class: str = "simple",
    legs: Optional[List[Dict[str, Any]]] = None,
    thesis: str = "bet",
):
    """Check and place one order; returns an AlpacaOrderResult like the old place_* methods."""
    ex = _routed()
    if ex is None and not client.is_configured():  # simulation, nothing reaches a broker (unchanged behaviour)
        if asset_class == "crypto":
            return await client._submit_crypto(symbol, side, qty, order_type, limit_price)
        if asset_class == "option":
            return await client._submit_option(symbol, int(qty), side, position_intent or "buy_to_open",
                                               order_type, limit_price, order_class, legs)
        return await client._submit_equity(symbol, side, qty, order_type, limit_price)

    side = str(side).lower()
    coid = _new_coid(agent_name)
    if asset_class == "option" and order_class in ("mleg", "vertical") and legs and len(legs) > 1:
        if ex is not None and ex.broker_for("alpaca", "option").name != "alpaca":
            return _result(client, order_id="error", symbol=symbol, side=side, qty=float(qty), filled_qty=0,
                           filled_avg_price=0.0, status="error", http_status=400,
                           raw={"error": "option spreads need Alpaca: choose it for shares and options in Settings",
                                "client_order_id": coid, "state": "invalid"})
        return await _place_multileg(client, agent_name, coid, symbol, side, qty, order_type, limit_price,
                                     position_intent, order_class, legs, thesis)

    ex = ex or Executor(broker=AlpacaBroker(client))
    intent = OrderIntent(agent_name, symbol, side, float(qty), asset_class, order_type, limit_price,
                         client_order_id=coid, meta={"position_intent": position_intent} if position_intent else {}, thesis=thesis)
    r = await ex.submit(intent)
    if r.state in _STATUS:
        status, code = _STATUS[r.state]
        row = r.order or {}
        return _result(client, order_id=r.broker_order_id or coid, symbol=symbol, side=side, qty=float(qty),
                       filled_qty=r.filled_qty, filled_avg_price=r.avg_fill_price, status=status,
                       raw={"client_order_id": coid, "state": r.state, "reason": r.reason,
                            "broker_order_id": row.get("broker_order_id")},
                       http_status=code)
    code = {"risk_rejected": 422, "invalid": 400, "advisory": 403, "broker_rejected": 400}.get(r.state, 502)
    return _result(client, order_id="error", symbol=symbol, side=side, qty=float(qty), filled_qty=0,
                   filled_avg_price=0.0, status="error",
                   raw={"error": f"{r.state}: {r.reason}", "client_order_id": coid, "state": r.state},
                   http_status=code)


async def _place_multileg(client, agent_name, coid, symbol, side, qty, order_type, limit_price,
                          position_intent, order_class, legs, thesis):
    """A spread as one package: one gate decision, one broker order, a booked row per leg."""
    from . import packages

    ex = Executor(broker=AlpacaBroker(client))  # spreads: Alpaca is the only broker that takes them
    out = await packages.place(ex, client, agent_name=agent_name, pkg=coid, symbol=symbol, side=side, qty=qty,
                               order_type=order_type, limit_price=limit_price, position_intent=position_intent,
                               order_class=order_class, legs=list(legs), thesis=thesis)
    if out["state"] != "submitted":
        code = {"risk_rejected": 422, "invalid": 400, "advisory": 403, "submit_failed": 400}.get(out["state"], 502)
        return _result(client, order_id="error", symbol=symbol, side=side, qty=float(qty), filled_qty=0,
                       filled_avg_price=0.0, status="error",
                       raw={"error": f"{out['state']}: {out['reason']}", "client_order_id": coid,
                            "state": out["state"]},
                       http_status=code)
    res = out["broker"]
    res.raw = {**(res.raw or {}), "client_order_id": coid,
               "legs_booked": [{"client_order_id": r["client_order_id"], "symbol": r["symbol"],
                                "state": r["state"], "filled_qty": float(r["filled_qty"])} for r in out["legs"]]}
    return res
