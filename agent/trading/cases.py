"""One case for each problem, open until a person closes it with a reason (plan NR5, US-29.1.1).

An alarm ends by itself when its cause is gone; its case does not, so nothing important scrolls away. A problem
that returns while its case is open is counted there. An open case `risk_model` keeps the gate's charge raised.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Mapping, Optional

from .db import dict_cursor, jsonb

GAP = timedelta(hours=1)    # not seen for this long: the next time counts as a return


def _at(now: float) -> datetime:
    return datetime.fromtimestamp(now, tz=timezone.utc)


def note(conn, kind: str, what: str, link: str, now: float, key: str = "", urgent: bool = False, evidence: Optional[Mapping[str, Any]] = None) -> int:
    """Open the case, or say that its problem is still there. Returns its number."""
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO risk_cases AS c (kind, key, urgent, what, link, evidence, opened_at, seen_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (kind, key) WHERE closed_at IS NULL DO UPDATE SET what = EXCLUDED.what, link = EXCLUDED.link,
                         evidence = EXCLUDED.evidence, urgent = c.urgent OR EXCLUDED.urgent, seen_at = GREATEST(c.seen_at, EXCLUDED.seen_at),
                         times = c.times + (EXCLUDED.seen_at - c.seen_at > %s)::int
                       RETURNING id""", (kind, key, urgent, what, link, jsonb(dict(evidence or {})), _at(now), _at(now), GAP))
        return int(cur.fetchone()[0])


def open_case(conn, kind: str, key: str = "") -> Optional[Dict[str, Any]]:
    with dict_cursor(conn) as cur:
        cur.execute("SELECT * FROM risk_cases WHERE kind = %s AND key = %s AND closed_at IS NULL", (kind, key))
        row = cur.fetchone()
    return dict(row) if row else None


def fresh(conn, kind: str, now: float) -> int:
    """How many open cases of this kind were seen in the last half hour."""
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM risk_cases WHERE kind = %s AND closed_at IS NULL AND seen_at > %s", (kind, _at(now) - timedelta(minutes=30)))
        return int(cur.fetchone()[0])


def last_closed(conn, kind: str, key: str = "") -> Optional[datetime]:
    with conn.cursor() as cur:
        cur.execute("SELECT max(closed_at) FROM risk_cases WHERE kind = %s AND key = %s", (kind, key))
        return cur.fetchone()[0]


def close(conn, case_id: int, who: str, reason: str, now: float) -> Dict[str, Any]:
    """Raises ValueError without a reason, LookupError when there is no such open case."""
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValueError("Say in a few words why it can be closed.")
    with dict_cursor(conn) as cur:
        cur.execute("UPDATE risk_cases SET closed_at = %s, closed_by = %s, reason = %s WHERE id = %s AND closed_at IS NULL RETURNING *",
                    (_at(now), who, reason[:500], case_id))
        row = cur.fetchone()
    if row is None:
        raise LookupError("There is no open case with this number.")
    return dict(row)
