"""DreamDEX event contracts as a venue of the one executor.

An event contract pays 1 per contract if its outcome happens. The ledger
symbol is short and deterministic, `EC:<12 hex of sha256(marketId)>:U|D`
(17 characters: `positions.ticker` is VARCHAR(20) and market ids are long);
the full market id travels in the order payload.

Quotes come from the relay's on-chain book (`/markets`), only for markets in
Trading status (1); the relay reads the chain when asked, so the fetch time is
the quote time. A market that is not trading has no quote, and the gate
refuses orders on it (fail closed). Positions in resolved markets leave the
ledger through `settle` (POST /trading/positions/settle), at 0 or 1.
"""

from __future__ import annotations

import hashlib
import time
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

from loguru import logger

from ._compat import agent_module
from .brokers import BrokerResult
from .quant import gateway

TRADING = 1


def symbol_for(market_id: str, outcome: str) -> str:
    """Ledger symbol of one outcome ('up' or 'down') of a market."""
    o = str(outcome).lower()
    if o not in ("up", "down"):
        raise ValueError(f"outcome must be up or down, got {outcome!r}")
    h = hashlib.sha256(str(market_id).encode()).hexdigest()[:12]
    return f"EC:{h}:{'U' if o == 'up' else 'D'}"


def is_event_symbol(symbol: str) -> bool:
    s = str(symbol or "")
    return s.startswith("EC:") and len(s) == 17 and s[-2:] in (":U", ":D")


def _adapter():
    return agent_module("dreamdex_adapter")


def _markets() -> list:
    try:
        return list(_adapter().get_markets() or [])
    except Exception as exc:  # no relay → no quotes → the gate refuses
        logger.warning(f"event quotes: relay unavailable: {exc}")
        return []


def book(markets: Optional[Iterable[Mapping[str, Any]]] = None) -> Dict[str, Tuple[str, str, Mapping[str, Any]]]:
    """symbol → (market_id, outcome, market row) for every outcome of every market."""
    out = {}
    for m in markets if markets is not None else _markets():
        mid = m.get("marketId") or m.get("market_id")
        if not mid:
            continue
        for outcome in ("up", "down"):
            out[symbol_for(mid, outcome)] = (str(mid), outcome, m)
    return out


def event_quotes(symbols: Iterable[str], markets: Optional[Iterable[Mapping[str, Any]]] = None,
                 now: Optional[float] = None) -> Dict[str, "gateway.Quote"]:
    """Quotes for event symbols from the relay book; markets not Trading are left out."""
    wanted = [s for s in symbols if is_event_symbol(s)]
    if not wanted:
        return {}
    ts = time.time() if now is None else now
    if markets is None:
        markets = _markets()
    from .digitals import remember
    remember(markets)                       # what the gate must know about each window
    b = book(markets)
    out: Dict[str, gateway.Quote] = {}
    for s in wanted:
        hit = b.get(s)
        if hit is None:
            continue
        _, outcome, m = hit
        if int(m.get("status", -1)) != TRADING or m.get("synthetic"):      # a made-up market never ends
            continue
        lvl = m.get(outcome) or {}
        bid, ask = float(lvl.get("bid") or 0), float(lvl.get("ask") or 0)
        if bid <= 0 and ask <= 0:
            continue
        out[s] = gateway.Quote(bid, ask, ts, last=float(lvl.get("last") or 0), source="dreamdex_relay")
    return out


class DreamdexBroker:
    """Sends an accepted order to the relay (C-E-I, idempotent on the relay's intent id).

    The relay only buys outcome tokens: a sell is refused here. A relay that
    cannot be reached may still have broadcast, so that is `unknown` (left for
    reconciliation), never a clean rejection.
    """

    name = "dreamdex"
    real = True

    def __init__(self, adapter=None):
        self.adapter = adapter or _adapter()

    async def submit(self, order: Dict[str, Any], reference_price: Optional[float]) -> BrokerResult:
        payload = order.get("payload") or {}
        market_id, outcome = payload.get("market_id"), payload.get("outcome")
        if not market_id or outcome not in ("up", "down") or symbol_for(market_id, outcome) != order["symbol"]:
            return BrokerResult("submit_failed", reason="order payload does not match its event symbol")
        if order["side"] != "buy":
            return BrokerResult("submit_failed", reason="DreamDEX relay only buys outcome tokens")
        qty = float(order["quantity"])
        if qty != int(qty):
            return BrokerResult("submit_failed", reason="event contract quantity must be whole")
        res = self.adapter.place_order(str(market_id), outcome, int(qty)) or {}
        reason = str(res.get("reason") or "")
        if res.get("ok") and res.get("state") == "filled":
            px = float(res.get("estPrice") or 0) or reference_price
            return BrokerResult("filled", broker_order_id=res.get("intentId") or res.get("txHash"),
                                filled_qty=qty, avg_price=px, raw=res)
        if reason.startswith("relay_unreachable") or "execution error" in reason:
            return BrokerResult("unknown", reason=reason or "relay error", raw=res)
        if res.get("ok"):
            return BrokerResult("submitted", broker_order_id=res.get("intentId") or res.get("txHash"), raw=res)
        return BrokerResult("broker_rejected", reason=reason or "relay rejected the order", raw=res)
