"""Five promises, measured from `system_events`, and when to say that one breaks (plan OER3).

A promise covers 21 sessions in market hours. Its budget is the number of failures it allows: at 99% of
one cycle every five minutes, 16 of 1,638. The alarm is about harm, not causes:

- urgent: 4 failures within an hour that, going on for 4 more hours, would use up the budget
  (Majors, Fong-Jones & Miranda, *Observability Engineering*, ch. 13: look ahead at most four times as far as back);
- ordinary: 4 failures within one session.

Below 100 events a percentage says nothing, so none is shown.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from ._compat import agent_module
from .db import dict_cursor

SESSIONS, SESSION_MINUTES = 21, 390
BURST, LOOK_BACK_H, LOOK_AHEAD_H, ENOUGH = 4, 1.0, 4.0, 100


@dataclass(frozen=True)
class Promise:
    code: str
    what: str          # what is promised
    broken: str        # what an alarm says
    target: float
    events: str        # which events count
    bad: str           # which of them broke it
    link: str
    per_session: Optional[float] = None  # events expected, when the platform makes them by the clock


PROMISES: Tuple[Promise, ...] = (
    Promise("cycles", "A cycle finishes with current prices", "cycles failed", 0.99,
            "name = 'cycle'", "outcome <> 'ok'", "/operate/cycles", SESSION_MINUTES / 5),
    Promise("quotes", "An order gets a usable quote", "orders got no quote", 0.99,
            "name = 'quotes' AND body ->> 'step' = 'order'", "outcome <> 'ok'", "/operate/health"),
    Promise("comparison", "The broker's holdings are known", "comparisons with the broker failed", 0.99,
            "name = 'comparison'", "outcome = 'unknown'", "/protect/switch"),
    Promise("answers", "The broker answers an order within 5 s", "orders got no answer from the broker within 5 s", 0.99,
            "name = 'broker'", "body ->> 'state' IN ('unknown', 'submit_failed') OR duration_ms > 5000", "/invest/orders"),
    Promise("fills", "A fill is in the ledger within 60 s", "fills reached the ledger late", 0.999,
            "name = 'fill' AND (duration_ms IS NOT NULL OR outcome <> 'ok')", "outcome <> 'ok' OR duration_ms > 60000", "/invest/orders"),
)


def budget(target: float, events: float) -> float:
    """How many failures the promise allows."""
    return (1 - target) * events


def time_left(allowed: float, used: float, rate: float) -> float:
    """Until the budget is gone at this rate (in the rate's own unit); infinite when nothing fails."""
    return max(allowed - used, 0.0) / rate if rate > 0 else float("inf")


def urgent(allowed: float, used: float, last_hour: int) -> bool:
    return last_hour >= BURST and time_left(allowed, used, last_hour / LOOK_BACK_H) <= LOOK_AHEAD_H


def _sessions(now: float) -> Tuple[List[date], date]:
    s = agent_module("agency.sessions")
    today = datetime.fromtimestamp(now, tz=timezone.utc).astimezone(s.NEW_YORK).date()
    last = today if s.is_session(today) else s.add(today, -1)
    return [s.add(last, -i) for i in range(SESSIONS)], last


def store(conn, now: float, measured: List[Dict[str, Any]]) -> None:
    with conn.cursor() as cur:
        for p in measured:
            cur.execute("""INSERT INTO promise_state (code, at, what, target, events, failed, allowed, level) VALUES (%s, to_timestamp(%s), %s, %s, %s, %s, %s, %s)
                           ON CONFLICT (code) DO UPDATE SET at = EXCLUDED.at, what = EXCLUDED.what, target = EXCLUDED.target, events = EXCLUDED.events,
                               failed = EXCLUDED.failed, allowed = EXCLUDED.allowed, level = EXCLUDED.level""",
                        (p["code"], now, p["what"], p["target"], p["events"], p["failed"], p["allowed"], p["level"]))


def measure(conn, now: float) -> List[Dict[str, Any]]:
    """Each promise over the last 21 sessions, and whether it is breaking now."""
    days, last = _sessions(now)
    out = []
    for p in PROMISES:
        with dict_cursor(conn) as cur:
            cur.execute(
                f"""WITH e AS (SELECT at, COALESCE({p.bad}, FALSE) AS bad, cause, (at AT TIME ZONE 'America/New_York') AS ny
                               FROM system_events WHERE {p.events} AND at > to_timestamp(%(now)s) - INTERVAL '45 days' AND at <= to_timestamp(%(now)s)),
                    m AS (SELECT * FROM e WHERE ny::date = ANY(%(days)s) AND ny::time >= '09:30' AND ny::time < '16:00')
                    SELECT count(*) AS n, count(*) FILTER (WHERE bad) AS failed,
                           count(*) FILTER (WHERE bad AND at > to_timestamp(%(now)s) - INTERVAL '1 hour') AS last_hour,
                           count(*) FILTER (WHERE bad AND ny::date = %(last)s) AS this_session,
                           (array_agg(bad ORDER BY at DESC))[1] AS last_bad, max(at) FILTER (WHERE bad) AS last_failure,
                           (SELECT cause FROM m WHERE bad GROUP BY cause ORDER BY max(at) > to_timestamp(%(now)s) - INTERVAL '1 day' DESC, count(*) DESC, cause LIMIT 1) AS cause
                    FROM m""", {"now": now, "days": days, "last": last})
            r = dict(cur.fetchone())
        expected = p.per_session * SESSIONS if p.per_session else r["n"]
        allowed = budget(p.target, max(expected, r["n"]))
        level = "urgent" if urgent(allowed, r["failed"], r["last_hour"]) else "ordinary" if r["this_session"] >= BURST else None
        # Over when the newest event is good and nothing failed for an hour.
        over = r["last_bad"] is False and r["last_hour"] == 0
        out.append({"code": p.code, "what": p.what, "broken": p.broken, "target": p.target, "link": p.link, "events": r["n"],
                    "failed": r["failed"], "allowed": allowed, "left": allowed - r["failed"], "last_hour": r["last_hour"],
                    "this_session": r["this_session"], "cause": r["cause"], "last_failure": r["last_failure"],
                    "kept": 1 - r["failed"] / r["n"] if r["n"] >= ENOUGH else None, "level": level, "over": over,
                    # Nothing that changes orders is released while a budget is used up.
                    "release_ok": r["n"] < ENOUGH or r["failed"] <= allowed})
    return out


