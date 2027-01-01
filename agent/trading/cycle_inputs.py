"""What a live cycle decided on, kept so that the evening can run the same decision again (plan CR3).

The prices are not copied: our store knows what it held at any moment (`prices.py`, known_at). Kept here is what it
does not know: the regime, the signals, the record each source had, the book, the running price and the sizes."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from common import clock
from common.db import connect

from ._compat import agent_module
from .db import jsonb

KEEP_DAYS = 90


def settings() -> Dict[str, Any]:
    """The numbers that make a size out of a forecast. A copy of the program with other ones is named by them."""
    c, r = agent_module("agency.config"), agent_module("risk_agent")
    return {"entry threshold": c.ENTRY_THRESHOLD, "Kelly share": c.KELLY_MULTIPLIER, "edge spread": c.EDGE_SPREAD, "forecast horizon": c.HORIZON_DAYS,
            "chance of skill needed": c.MIN_SKILL_PROB, "bets before skill counts": c.PRIOR_N, "largest position": r.MAX_POSITION_PCT, "largest sector": r.MAX_SECTOR_PCT,
            "largest VaR share": r.MAX_VAR_PCT, "no-trade band": r.REBALANCE_BAND}


def _plain(x: Any) -> Any:
    return {k: _plain(v) for k, v in x.items()} if isinstance(x, Mapping) else sorted(x) if isinstance(x, (set, frozenset)) else x


def keep(cycle_id: str, regime: Mapping[str, Any], names: List[str], signals: List[dict], weighed: Mapping[str, Any], pre_event: Optional[Mapping[str, float]],
         held: List[str], sizer: Optional[Mapping[str, Any]], orders: List[dict]) -> None:
    from . import market

    now = clock.now()
    if sizer is None or not market.is_open(now):
        return                              # nothing could be traded, so there is nothing to compare
    inputs = {"regime": dict(regime), "names": list(names), "signals": signals, "weighed": dict(weighed), "pre_event": dict(pre_event or {}), "held": list(held),
              "sizer": _plain(sizer), "settings": settings(), "sized": [{k: o.get(k) for k in ("ticker", "direction", "quantity", "price_estimate")} for o in orders]}
    with connect() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO cycle_inputs (cycle_id, at, session, inputs) VALUES (%s, to_timestamp(%s), %s, %s) ON CONFLICT DO NOTHING",
                    (cycle_id, now, market.today(now), jsonb(inputs)))
        cur.execute("DELETE FROM cycle_inputs WHERE session < %s::date - %s", (market.today(now), KEEP_DAYS))


__all__ = ["KEEP_DAYS", "keep", "settings"]
