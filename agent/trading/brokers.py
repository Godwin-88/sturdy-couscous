"""Broker adapters behind the executor. Only the executor calls `submit`."""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Protocol

from ._compat import agent_module
from . import costs, market
from .live import require_live_allowed



@dataclass
class BrokerResult:
    """What the broker said. `state` is an OMS state: submitted, filled, partially_filled,
    broker_rejected, submit_failed or unknown."""

    state: str
    broker_order_id: Optional[str] = None
    filled_qty: float = 0.0
    avg_price: Optional[float] = None
    fee: float = 0.0
    reason: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict)


class Broker(Protocol):
    name: str
    real: bool  # True when orders reach a real broker account (paper or live)

    async def submit(self, order: Dict[str, Any], reference_price: Optional[float]) -> BrokerResult: ...


class SimulatedBroker:
    """Fills at once at the gate's reference price, with the costs every other part charges (`costs`).

    An option's reference is already the far side of its quote, so it pays only the fee. Shares and crypto are
    priced at the last close here, so they pay half a spread and the impact of their size too."""

    name = "simulated"
    real = False

    async def submit(self, order: Dict[str, Any], reference_price: Optional[float]) -> BrokerResult:
        if not reference_price or reference_price <= 0:
            return BrokerResult("submit_failed", reason="no reference price for a simulated fill")
        qty = float(order["quantity"])
        if order["asset_class"] == "option":
            px, fee = reference_price, costs.OPTION_FEE * qty
        elif order["asset_class"] == "event":
            px, fee = reference_price, 0.0
        else:
            vol, adv = market.trading(order["symbol"])
            c = costs.trade(order["symbol"], reference_price, qty, order["side"], asset_class=order["asset_class"], vol=vol, adv=adv)
            px = costs.fill(reference_price, order["side"], c)
            fee = px * qty * c.fees
        return BrokerResult("filled", broker_order_id=f"sim-{order['client_order_id']}", filled_qty=qty, avg_price=px, fee=fee)


_ALPACA_STATES = {
    "filled": "filled",
    "partially_filled": "partially_filled",
    "rejected": "broker_rejected",
    "canceled": "submitted",  # cancellations are picked up when the order is polled
    "expired": "submitted",
}


class AlpacaBroker:
    """Alpaca paper or live. Sends client_order_id, so a retry cannot duplicate."""

    name = "alpaca"
    real = True

    def __init__(self, client=None):
        self.client = client or agent_module("alpaca_client").alpaca

    async def submit(self, order: Dict[str, Any], reference_price: Optional[float]) -> BrokerResult:
        if not self.client.paper:
            require_live_allowed("Alpaca live order")
        if not self.client.is_configured():
            return BrokerResult("submit_failed", reason="Alpaca is not configured")
        coid = order["client_order_id"]
        sym, side, qty = order["symbol"], order["side"], float(order["quantity"])
        ac, otype, lp = order["asset_class"], order["order_type"], order.get("limit_price")
        if ac == "crypto":
            res = await self.client._submit_crypto(sym, side, qty, otype, float(lp) if lp else None, client_order_id=coid)
        elif ac == "option":
            res = await self.client._submit_option(sym, int(qty), side, order.get("payload", {}).get("position_intent")
                                                   or ("buy_to_open" if side == "buy" else "sell_to_close"),
                                                   otype, float(lp) if lp else None, client_order_id=coid)
        else:
            res = await self.client._submit_equity(sym, side, qty, otype, float(lp) if lp else None, client_order_id=coid)
        if res.status == "error":
            err = str(res.raw.get("error", ""))
            # A duplicate client_order_id means the first submit reached Alpaca.
            if "client_order_id" in err and "unique" in err.lower():
                return BrokerResult("unknown", reason="duplicate client_order_id at broker", raw=res.raw)
            if res.raw.get("unclear"):  # the next sync asks Alpaca whether it has the order
                return BrokerResult("unknown", reason=f"no clear answer from Alpaca: {err}", raw=res.raw)
            return BrokerResult("submit_failed", reason=err or "broker error", raw=res.raw)
        state = _ALPACA_STATES.get(res.status, "submitted")
        return BrokerResult(state, broker_order_id=res.order_id or None, filled_qty=float(res.filled_qty or 0),
                            avg_price=float(res.filled_avg_price) if res.filled_avg_price else None, raw=res.raw)


class KrakenBroker:
    """Kraken spot, live only (paper Kraken uses the simulated book)."""

    name = "kraken"
    real = True

    async def submit(self, order: Dict[str, Any], reference_price: Optional[float]) -> BrokerResult:
        require_live_allowed("Kraken live order")
        import base64
        import hashlib
        import hmac
        import time
        import urllib.parse

        import httpx

        from common.connectors import values

        keys = values("kraken")
        nonce = str(int(time.time() * 1000))
        # Kraken's cl_ord_id must be a UUID: derive it deterministically from ours.
        cl = str(uuid.uuid5(uuid.NAMESPACE_URL, "graphalpha:" + order["client_order_id"]))
        pair = order.get("payload", {}).get("kraken_pair") or order["symbol"]
        data = {"nonce": nonce, "ordertype": "market", "type": order["side"],
                "volume": str(order["quantity"]), "pair": pair, "cl_ord_id": cl}
        post = urllib.parse.urlencode(data)
        path = "/0/private/AddOrder"
        msg = path.encode() + hashlib.sha256((nonce + post).encode()).digest()
        sig = base64.b64encode(
            hmac.new(base64.b64decode(keys["api_secret"]), msg, hashlib.sha512).digest()
        ).decode()
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.post(f"{os.getenv('KRAKEN_API_URL', 'https://api.kraken.com')}{path}", data=data,
                                      headers={"API-Key": keys["api_key"], "API-Sign": sig})
            resp = r.json()
        except Exception as exc:  # timeout: the order may or may not exist
            return BrokerResult("unknown", reason=f"kraken: {exc}")
        if resp.get("error"):
            return BrokerResult("broker_rejected", reason=f"kraken: {resp['error']}", raw=resp)
        return BrokerResult("submitted", broker_order_id=resp["result"]["txid"][0], raw=resp)
