"""The variance premium as a source of forecasts (plan GR7), and when volatility may be sold (plan SR6).

Each stored surface is a forecast: where the implied volatility of a month is above ours, selling it should pay. Its result is what
a hedged position brings, in volatility: implied less realised (realised less implied when it was bought), after half the spread of
the quotes. Days overlap, so the engine counts how many separate months there are. The source has no weight until they show skill.

Volatility is sold only with a limited loss, only while the name is dear against its own two years (75% and above), only when the edge
pays for the costs, with at least five sessions left and no event before expiry, and never for more than a part of the account."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Dict, List, Mapping, Optional

from common import clock
from common.db import connect
from loguru import logger

from . import controls, market, marks, pricing_context as pc
from ._compat import agent_module
from .db import dict_cursor
from .quant import alpha, gateway

SESSIONS = 21
LEAST_LEFT = 5
SOURCE = "variance_premium"


def resolve(now: float) -> int:
    """Results of the stored days whose month is over."""
    from . import prices

    s, last = market._sessions(), market.last_session(now)
    with connect() as conn, dict_cursor(conn) as cur:
        cur.execute("""SELECT v.underlying, v.day, (v.levels->'21'->>'implied')::float8 AS implied, (v.levels->'21'->>'forecast')::float8 AS forecast, (v.levels->'21'->>'spread')::float8 AS spread
                       FROM iv_surface v LEFT JOIN premium_results r USING (underlying, day) WHERE r.day IS NULL AND v.day <= %s ORDER BY v.underlying, v.day""", (s.add(last, -SESSIONS),))
        rows = [r for r in cur.fetchall() if r["implied"] and r["forecast"] and r["spread"] is not None]
    done = 0
    for name in sorted({r["underlying"] for r in rows}):
        mine = [r for r in rows if r["underlying"] == name]
        try:
            c = prices.closes([name], mine[0]["day"] - timedelta(days=5), last, now=now)[name]
        except Exception as exc:
            logger.info(f"variance premium of {name} not scored: {type(exc).__name__}")
            continue
        for r in mine:
            until = s.add(r["day"], SESSIONS)
            part = c[(c.index >= r["day"]) & (c.index <= until)]
            if len(part) != SESSIONS + 1:
                continue
            moves = [math.log(b / a) for a, b in zip(part, part[1:])]
            realised = math.sqrt(sum(x * x for x in moves) * 252 / SESSIONS)
            sold = 1 if r["implied"] > r["forecast"] else -1
            with connect() as conn, conn.cursor() as cur:
                cur.execute("INSERT INTO premium_results (underlying, day, until, implied, forecast, realised, cost, result) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                            (name, r["day"], until, r["implied"], r["forecast"], realised, r["spread"], sold * (r["implied"] - realised) - r["spread"]))
                done += cur.rowcount
    return done


def evidence(conn, now: float) -> Dict[str, Any]:
    """{weight, skill, error, chance, months, n, mean}: what the record shows."""
    s = market._sessions()
    with dict_cursor(conn) as cur:
        cur.execute("SELECT * FROM premium_results ORDER BY day, underlying")
        rows = [dict(r) for r in cur.fetchall()]
    if len(rows) < 2:
        return {"source": SOURCE, "weight": 0.0, "n": len(rows), "months": 0.0, "skill": None, "chance": None, "mean": None}
    e = alpha.evidence([{"session": s.number(r["day"]), "ticker": r["underlying"], "x": math.log(r["implied"] / r["forecast"]), "y": r["implied"] - r["realised"]} for r in rows],
                       s.number(market.last_session(now)), float(controls.setting(conn, "evidence_half_life")), SESSIONS)["information"]
    w = alpha.skill_weight(e["estimate"], e["n_eff"])
    return {"source": SOURCE, "weight": w["weight"], "n": len(rows), "months": e["n_eff"], "skill": w["ic_post"], "chance": w["prob_positive"], "mean": sum(r["result"] for r in rows) / len(rows)}


def held_loss(conn, now: float) -> float:
    """The most that the structures held for a credit can lose, in $; infinite when one has no limit."""
    day = market.today(now)
    with conn.cursor() as cur:
        cur.execute(f"SELECT ticker, quantity::float8 * {marks.SIGN_SQL}, avg_entry_price::float8 FROM positions WHERE status = 'open' AND asset_class = 'option' AND quantity <> 0")
        rows = [(pc.parse(s), q, p) for s, q, p in cur.fetchall()]
    groups: Dict[tuple, list] = {}
    for o, q, p in rows:
        if o and o.expiry >= day:
            groups.setdefault((o.underlying, o.expiry), []).append((o, q, p))
    total = 0.0
    for legs in groups.values():
        if sum(q * p for _, q, p in legs) >= 0:
            continue                         # paid for: it does not live from selling volatility
        got = gateway.payoff_bounds([{"strike": o.strike, "is_call": o.right == "call", "quantity": q, "multiplier": 100, "price": p, "expiry": o.expiry.isoformat()} for o, q, p in legs],
                                    max(o.strike for o, _, _ in legs))["max_loss"]
        total += math.inf if got is None else max(got, 0.0)
    return total


def may_sell(verdict: Mapping[str, Any], expiry: date, max_loss: Optional[float], nav: float, held: float, trade_pct: float, total_pct: float, now: float) -> Optional[str]:
    """Why this structure may not be sold now, or None. `max_loss` of one set in $, None without a limit."""
    if max_loss is None:
        return "its loss has no limit: volatility is sold only with a bought option behind it"
    if (left := agent_module("trading.option_edge").sessions_to(expiry, now)) <= LEAST_LEFT:
        return f"{left} sessions to expiry; volatility is sold with more than {LEAST_LEFT} left"
    if verdict.get("says") != "dear":
        place = verdict.get("place")
        return f"volatility is not dear: {verdict.get('why') or (f'higher than on {place:.0%} of its days, and 75% are needed' if place is not None else 'not known')}"
    if not nav > 0 or max_loss > trade_pct * nav:
        return f"one set can lose ${max_loss:,.0f}, more than {trade_pct:.1%} of the account"
    if held + max_loss > total_pct * nav:
        return f"with what is held, ${held + max_loss:,.0f} could be lost on sold volatility, more than {total_pct:.0%} of the account" if math.isfinite(held) else "a sold option without a limit is held"
    return None


def sets(max_loss: float, nav: float, held: float, trade_pct: float, total_pct: float) -> int:
    """Most sets that keep both limits."""
    room = min(trade_pct * nav, total_pct * nav - held)
    return int(room / max_loss + 1e-9) if max_loss > 0 and room > 0 else 0


def run(now: Optional[float] = None) -> int:
    return resolve(clock.now() if now is None else now)


__all__ = ["evidence", "held_loss", "may_sell", "resolve", "run", "sets"]
