"""Practice brokers other than Alpaca, behind the executor like every other broker.

They are never real money: `common/connectors/venues.py` accepts practice addresses only.
What the exchange reports is booked once, by cumulative quantity (oms.record_cumulative_fill).
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Iterable, List, Mapping, Optional

from loguru import logger

from common.connectors import store, venues

from .brokers import BrokerResult
from .db import dict_cursor
from .quant import gateway


class PracticeBroker:
    real = True   # orders reach an account outside, so they are followed and reconciled
    practice = True

    def __init__(self, cid: str, venue: Optional[venues.Venue] = None):
        self.name = cid
        self._venue = venue

    @property
    def venue(self) -> venues.Venue:
        return self._venue or venues.VENUES[self.name](store.values(self.name))

    async def round_qty(self, symbol: str, qty: float) -> float:
        return await self.venue.round_qty(symbol, qty)

    async def submit(self, order: Dict[str, Any], reference_price: Optional[float]) -> BrokerResult:
        coid, symbol = order["client_order_id"], order["symbol"]
        limit = order.get("limit_price")
        try:
            oid = await self.venue.place(coid, symbol, order["side"], float(order["quantity"]),
                                         float(limit) if limit else None)
        except venues.VenueError as exc:  # it answered no; anything else leaves the outcome unknown
            return BrokerResult("broker_rejected", reason=f"{self.name}: {exc}", raw={"code": exc.code})
        info = None
        for wait in (0.3, 1.0, 2.0):  # a market order is usually filled at once
            await asyncio.sleep(wait)
            try:
                info = await self.venue.lookup(coid, symbol)
            except Exception as exc:  # the order exists: the next cycle asks again
                logger.warning(f"{self.name}: {coid} sent, state not read yet: {exc}")
            if info and info["end"]:
                break
        info = info or {"qty": 0.0, "price": None, "fee": 0.0}
        return BrokerResult("submitted", broker_order_id=f"{self.name}:{oid}", filled_qty=info["qty"],
                            avg_price=info["price"], fee=info["fee"])

    async def lookup(self, order: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        return await self.venue.lookup(order["client_order_id"], order["symbol"])

    async def quotes(self, symbols: Iterable[str]) -> Dict[str, "gateway.Quote"]:
        async def one(s):
            try:
                q = await self.venue.quote(s)
                return s, gateway.Quote(q["bid"], q["ask"], ts=q["ts"], source=self.name)
            except Exception as exc:  # a missing quote makes the gate refuse
                logger.error(f"{self.name}: no quote for {s}: {exc}")
                return s, None
        return {s: q for s, q in await asyncio.gather(*(one(s) for s in symbols)) if q}

    async def positions(self, conn, baseline: Mapping[str, float], since: str = "-infinity") -> List[Dict[str, Any]]:
        """Holdings that came from our own orders, for reconciliation.

        A practice crypto account starts with coins of its own: they are the baseline. The exchange
        takes its fee on a purchase out of the coins bought, while the ledger books that fee in
        cash, so it is added back.
        """
        now = await self.venue.balances()
        if self.name == "tradier":
            coins = set(now) | set(baseline)
            return [{"symbol": s, "qty": now.get(s, 0.0) - float(baseline.get(s, 0.0))} for s in coins]
        with dict_cursor(conn) as cur:
            cur.execute("""SELECT o.symbol, COALESCE(SUM(CASE WHEN o.side = 'buy' THEN f.fee / f.price ELSE 0 END), 0) AS fee
                           FROM fills f JOIN orders o USING (client_order_id) WHERE o.venue = %s
                             AND f.filled_at >= %s::timestamptz GROUP BY o.symbol""", (self.name, since))
            traded: Dict[str, float] = {}
            for r in cur.fetchall():
                coin = venues.base_coin(r["symbol"])
                traded[coin] = traded.get(coin, 0.0) + float(r["fee"])
        return [{"symbol": f"{coin}-USD", "qty": now.get(coin, 0.0) - float(baseline.get(coin, 0.0)) + fee}
                for coin, fee in traded.items()]
