"""What a strategy may lose before it is halved and stopped, written down before it happens (plan TUR4; Turtle Trading
ch. 3, 10, 14).

One history shows one fall. The engine draws 1,000 histories from the strategy's tested results (`risk.scenarios.loss_plan`);
the usual worst fall halves it and the fall of a bad case (one in ten) stops it. The results are those of its own bets,
one figure for each holding period, net of costs (`store.track_record`): the same measure in a test and in real trading,
so the two can be compared. The portfolio's own limit stands above all this and is not touched here."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional

from .db import dict_cursor, jsonb

YEARS = (1.0, 3.0, 10.0)
USUAL = 1                   # the plan is read at 3 years
IN_A_LOSS = 0.25            # of the fall that halves it: from here on the plan can only be tightened
MIN_BETS = 60


class Refused(ValueError):
    """The plan may not be written like this. The text says why."""


def _agency(name: str):
    from ._compat import agent_module
    return agent_module(f"agency.{name}")


def _alpha():
    from .quant import alpha
    return alpha


def suggest(returns: List[float], horizon_days: int, seed: int = 0) -> Optional[Dict[str, Any]]:
    """Where a strategy with these tested bets should be halved and stopped; None when there are too few of them."""
    if len(returns) < MIN_BETS:
        return None
    from quant_engine.risk import scenarios

    rows = scenarios.loss_plan(returns, 252 / horizon_days, list(YEARS), paths=1000, seed=seed)
    r = rows[USUAL]
    return {"halve_at": round(r["loss_median"], 4), "stop_at": round(r["loss_p90"], 4), "years": r["years"], "rows": rows, "bets": len(returns), "horizon_days": horizon_days, "seed": seed}


def current(conn, source: str) -> Optional[Dict[str, Any]]:
    with dict_cursor(conn) as cur:
        cur.execute("SELECT id, source, at, halve_at, stop_at, plan, run_id::text, made_by, reason FROM loss_plans WHERE source = %s ORDER BY id DESC LIMIT 1", (source,))
        row = cur.fetchone()
    return dict(row) if row else None


def started(conn, source: str) -> Optional[datetime]:
    """Since when it trades in its present stage; a fall before that belongs to an earlier life."""
    with conn.cursor() as cur:
        cur.execute("SELECT changed_at FROM strategy_status WHERE strategy = %s", (source,))
        row = cur.fetchone()
    return row[0] if row else None


def fall(returns: List[float]) -> float:
    """How far its bets, each with the same stake, stand under their best point now."""
    top = level = 1.0
    for r in returns:
        level *= 1 + max(r, -1.0)
        top = max(top, level)
    return 1 - level / top


def state(conn, source: str) -> Dict[str, Any]:
    """{plan, fall, bets, size: 1, .5 or 0, says}. Without a plan nothing is halved, and it cannot go live."""
    plan, since = current(conn, source), started(conn, source)
    returns = _agency("store").track_record(conn, source, since)
    now = fall(returns)
    size, says = 1.0, "no loss plan: it stays on paper" if plan is None else "within its plan"
    if plan and now >= plan["stop_at"]:
        size, says = 0.0, f"its bets have fallen {now:.1%}; the plan stops it at {plan['stop_at']:.1%}"
    elif plan and now >= plan["halve_at"]:
        size, says = 0.5, f"its bets have fallen {now:.1%}; the plan halves it at {plan['halve_at']:.1%}"
    return {"plan": plan, "fall": now, "bets": len(returns), "since": since, "size": size, "says": says, "returns": returns}


def sizes(conn, sources: Iterable[str]) -> Dict[str, float]:
    """Share of its usual size for each source that its plan holds back; the others are not in it."""
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT source FROM loss_plans")
        planned = {r[0] for r in cur.fetchall()}
    out = {s: state(conn, s)["size"] for s in sorted(planned & set(sources))}
    return {s: v for s, v in out.items() if v < 1.0}


def write(conn, source: str, halve_at: float, stop_at: float, reason: str, who: str, plan: Optional[Mapping[str, Any]] = None, run_id: Optional[str] = None) -> Dict[str, Any]:
    """A new plan. Tighter at any time; looser only while the strategy is not in a loss, and always with a reason."""
    if not 0 < halve_at < stop_at <= 1:
        raise Refused("it must be halved before it is stopped, and both are falls between 0 and 100%")
    if len(reason.strip()) < 5:
        raise Refused("say why, in a few words")
    old = state(conn, source)
    was = old["plan"]
    if was and (halve_at > was["halve_at"] + 1e-9 or stop_at > was["stop_at"] + 1e-9) and old["fall"] > IN_A_LOSS * was["halve_at"]:
        raise Refused(f"its bets stand {old['fall']:.1%} under their best point: in a loss a plan can be tightened, not loosened")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO loss_plans (source, halve_at, stop_at, plan, run_id, made_by, reason) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
                    (source, halve_at, stop_at, jsonb(dict(plan or {})), run_id, who, reason.strip()))
        cur.fetchone()
    return state(conn, source)


def stop_request(s: Mapping[str, Any]) -> Dict[str, Any]:
    """What a stop is decided on, complete, so that it can be replayed."""
    p = s["plan"]
    return {"returns": list(s["returns"]), "halve_at": p["halve_at"], "stop_at": p["stop_at"], "plan_id": p["id"]}


def decide(request: Mapping[str, Any]) -> Dict[str, Any]:
    now = fall(list(request["returns"]))
    trip = now >= request["stop_at"]
    return {"trip": trip, "fall": now, "reason": f"its bets have fallen {now:.1%}; the loss plan stops it at {request['stop_at']:.1%}" if trip else "within its plan"}


__all__ = ["Refused", "current", "decide", "fall", "sizes", "state", "stop_request", "suggest", "write"]
