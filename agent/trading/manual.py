"""Gate for orders placed through AlpacaClient.place_* (UI routes, hedge agent).

Single-leg orders go through the full executor (order row, Rust risk gate,
autonomy, broker with client_order_id, fill booking). Multi-leg option
orders are checked leg by leg: every leg must pass the gate before the
combined order is sent.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict, List, Optional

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


def _new_coid(agent_name: str) -> str:
    return f"{agent_name}-{int(time.time())}-{uuid.uuid4().hex[:12]}"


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
):
    """Check and place one order; returns an AlpacaOrderResult like the old place_* methods."""
    if not client.is_configured():  # simulation, nothing reaches a broker (unchanged behaviour)
        if asset_class == "crypto":
            return await client._submit_crypto(symbol, side, qty, order_type, limit_price)
        if asset_class == "option":
            return await client._submit_option(symbol, int(qty), side, position_intent or "buy_to_open",
                                               order_type, limit_price, order_class, legs)
        return await client._submit_equity(symbol, side, qty, order_type, limit_price)

    side = str(side).lower()
    coid = _new_coid(agent_name)
    if asset_class == "option" and order_class in ("mleg", "vertical") and legs and len(legs) > 1:
        return await _place_multileg(client, agent_name, coid, symbol, side, qty, order_type, limit_price,
                                     position_intent, order_class, legs)

    ex = Executor(broker=AlpacaBroker(client))
    intent = OrderIntent(agent_name, symbol, side, float(qty), asset_class, order_type, limit_price,
                         client_order_id=coid, meta={"position_intent": position_intent} if position_intent else {})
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
                          position_intent, order_class, legs):
    ex = Executor(broker=AlpacaBroker(client))
    failures = []
    with connect() as conn:
        for i, leg in enumerate(legs):
            leg_side = str(leg.get("side", "buy")).lower()
            intent = OrderIntent(agent_name, str(leg["symbol"]), leg_side, float(leg.get("qty", 1) or 1) * float(qty),
                                 "option", client_order_id=f"{coid}:leg{i}")
            quotes = await ex._quotes(conn, intent, ex.broker_for("alpaca"))
            d = gate.check(conn, intent.proposal(), quotes, client_order_id=f"{coid}:leg{i}")
            if not d.approved:
                failures.append(f"leg {i} {leg['symbol']}: {d.reason}")
    if failures:
        return _result(client, order_id="error", symbol=symbol, side=side, qty=float(qty), filled_qty=0,
                       filled_avg_price=0.0, status="error",
                       raw={"error": "risk_rejected: " + " | ".join(failures), "client_order_id": coid},
                       http_status=422)
    try:
        res = await client._submit_option(symbol, int(qty), side, position_intent or "buy_to_open", order_type,
                                          limit_price, order_class, legs, client_order_id=coid)
    except LiveTradingNotAllowed as exc:
        return _result(client, order_id="error", symbol=symbol, side=side, qty=float(qty), filled_qty=0,
                       filled_avg_price=0.0, status="error", raw={"error": str(exc)}, http_status=403)
    logger.info(f"multi-leg {coid} passed the gate leg by leg; broker status {res.status}")
    return res
