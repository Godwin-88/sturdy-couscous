"""Event contracts of DreamDEX: what each open market is worth to us, and the few that the record allows (plan BR4, GR4, TDR9).

Each cycle: the relay's open markets, our value of both sides (`trading.digitals`), the first forecast of each market on record,
and how many contracts the rule would take. Until resolved markets prove the rule, that number is 0 and the reason says so.
Advice only: an order is a person's, through the one executor and its risk check. Off while DREAMDEX_ENABLED is not set.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Dict, List, Optional

import redis
from common import clock
from common.connectors import flag
from common.db import connect
from loguru import logger

try:
    from agent import dreamdex_adapter
    from agent.trading import digitals, marks
except ModuleNotFoundError as e:                   # cwd = agent/ (agent-worker)
    if e.name not in ("agent", "agent.trading", "agent.dreamdex_adapter"):
        raise
    import dreamdex_adapter  # type: ignore
    from trading import digitals, marks  # type: ignore

ENABLED: Optional[bool] = None  # None: Settings or DREAMDEX_ENABLED decides, read every cycle
UNKNOWN = "Unknown"


def look(markets: List[Dict[str, Any]], now: float) -> Dict[str, Any]:
    """{offers, skipped}: every open market rated, or why it was not."""
    rated, skipped = [], []
    for m in markets:
        if int(m.get("status", -1)) != 1:
            continue
        try:
            rated.append(digitals.rate(m, now))
        except (ValueError, LookupError) as exc:
            skipped.append({"market_id": m.get("marketId") or m.get("market_id"), "name": m.get("symbol"), "reason": str(exc)})
    with connect() as conn:
        digitals.note(conn, rated, now)
        try:
            equity: Optional[float] = marks.net_worth(conn)
        except LookupError:
            equity = None
        offers = digitals.offers(conn, rated, equity, now)
    return {"at": now, "offers": sorted(offers, key=lambda o: (-o["contracts"], o["closes"], o["market_id"])), "skipped": skipped}


class DreamDEXAgent:
    def __init__(self):
        self._redis: Optional[redis.Redis] = None

    @property
    def redis(self) -> redis.Redis:
        if self._redis is None:
            self._redis = redis.Redis(host=os.getenv("REDIS_HOST", "redis"), port=int(os.getenv("REDIS_PORT", 6379)), decode_responses=True)
        return self._redis

    @property
    def enabled(self) -> bool:
        return flag("DREAMDEX_ENABLED") if ENABLED is None else ENABLED

    async def run(self, regime: str, signals: list[dict] | None = None) -> list[dict]:
        """The offers that the rule would take. Markets and all offers are kept for the page."""
        if not self.enabled:
            return []
        markets = await asyncio.to_thread(dreamdex_adapter.get_markets)
        if not markets and dreamdex_adapter.last_problem:
            raise RuntimeError(dreamdex_adapter.last_problem)
        got = await asyncio.to_thread(look, markets, clock.now())
        if not regime or regime == UNKNOWN:            # an unknown market state makes no bet; the forecasts are kept all the same
            for o in got["offers"]:
                o.update(contracts=0, stake=0.0, reason="the state of the market is not known")
        self._cache("dreamdex_markets", markets)
        self._cache("dreamdex_offers", got)
        taken = [o for o in got["offers"] if o["contracts"] > 0]
        self._cache("dreamdex_candidates", taken)
        logger.info(f"[DreamDEX] {len(markets)} markets, {len(got['offers'])} rated, {len(got['skipped'])} not, {len(taken)} to take")
        return taken

    def _cache(self, key: str, payload: Any) -> None:
        try:
            self.redis.set(key, json.dumps(payload), ex=300)
        except Exception as e:
            logger.warning(f"[DreamDEX] redis cache {key} failed: {e}")


__all__ = ["DreamDEXAgent", "look"]
