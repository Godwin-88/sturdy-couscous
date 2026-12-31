"""Is the ledger known to agree with the broker? (plan OER1: "unknown" is never "zero")

A broker read gives the holdings or raises; an empty list always means an empty account.
Each attempt is one row in `reconciliation_runs`: `ok`, `break` or `unknown` with the reason.
An unknown comparison trips no kill switch and counts as no check. Orders that add risk at a
real broker need a good comparison at most `MAX_AGE` old; an exit never does.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from loguru import logger

from common import events
from common.connectors import BrokerUnavailable
from common.connectors.venues import VenueError

from .db import dict_cursor
from .oms import ON_THE_WAY

MAX_AGE = 15 * 60.0       # seconds a good comparison lasts
RETRY_AFTER = 60.0        # an order asks a broker that just failed no sooner than this
READ_SECONDS = 10.0


def needed(broker: Any) -> bool:
    """Real accounts outside. The event relay reports its own differences (`dreamdex_adapter`)."""
    return bool(getattr(broker, "real", False)) and getattr(broker, "name", "") != "dreamdex"


def last(conn, venue: str, now: float) -> Dict[str, Any]:
    """The facts behind the freshness rule, as stored with a decision."""
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT state, reason, EXTRACT(EPOCH FROM created_at)::float8 AS at FROM reconciliation_runs
                       WHERE venue = %s ORDER BY id DESC LIMIT 1""", (venue,))
        latest = cur.fetchone()
        cur.execute("""SELECT state, EXTRACT(EPOCH FROM created_at)::float8 AS at FROM reconciliation_runs
                       WHERE venue = %s AND state <> 'unknown' ORDER BY id DESC LIMIT 1""", (venue,))
        known = cur.fetchone()
    return {"venue": venue, "now": now, "max_age": MAX_AGE,
            "known": known["state"] if known else None, "known_at": known["at"] if known else None,
            "tried_at": latest["at"] if latest else None,
            "reason": latest["reason"] if latest and latest["state"] == "unknown" else None}


def problem(c: Optional[Mapping[str, Any]]) -> Optional[str]:
    """Why new risk may not rely on the ledger; None when it may. Pure: replay asks again."""
    if not c:
        return None
    why = f": {c['reason']}" if c.get("reason") else ""
    if c["known_at"] is None:
        return f"never compared with {c['venue']}{why}"
    if c["known"] != "ok":
        return f"the last comparison with {c['venue']} found a difference"
    if abs(c["now"] - c["known_at"]) > c["max_age"]:   # a time in the future is no proof either
        at = datetime.fromtimestamp(c["known_at"], tz=timezone.utc)
        return f"not compared with {c['venue']} since {at:%Y-%m-%d %H:%M} UTC{why}"
    return None


def book_unknown(value: Optional[str], c: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The one reason the gate gets: the value of the book, its agreement with the broker, or both."""
    return "; ".join(w for w in (value, problem(c)) if w) or None


async def _read(connect, broker, chosen: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    if getattr(broker, "practice", False):
        kind = next((k for k in ("stocks", "crypto") if (chosen or {}).get(k) == broker.name), None)
        if kind is None:
            raise BrokerUnavailable(f"{broker.name} is not the chosen route any more")
        with connect() as conn:
            return await broker.positions(conn, chosen["baseline"][kind], chosen["since"][kind])
    if broker.name == "alpaca":
        if not broker.client.is_configured():
            raise BrokerUnavailable("Alpaca is not connected")
        return await broker.client.get_positions()
    raise BrokerUnavailable(f"the platform cannot read the holdings at {broker.name}")


async def compare(connect, broker, chosen: Optional[Mapping[str, Any]] = None, *, now: Optional[float] = None,
                  while_ordering: bool = False) -> Dict[str, Any]:
    """Read one broker and compare. A failed read is recorded as unknown, never as an empty account."""
    from . import reconcile

    with events.span("comparison", venue=broker.name) as ev:
        r = await _compare(reconcile, connect, broker, chosen, now, while_ordering)
        ev.set(checked=r["checked"], breaks=len(r["breaks"]), halted=r["halted"])
        if r["state"] == "unknown":
            ev.unknown(r["reason"])
        elif r["state"] == "break":
            ev.failed("the ledger and the broker differ")
        return r


async def _compare(reconcile, connect, broker, chosen, now, while_ordering) -> Dict[str, Any]:
    try:
        held = await asyncio.wait_for(_read(connect, broker, chosen), READ_SECONDS)
    except Exception as exc:
        # Only our own words and the broker's answer: other errors may carry an address with a key in it.
        why = (str(exc) if isinstance(exc, (BrokerUnavailable, VenueError)) else
               f"no answer within {READ_SECONDS:g} s" if isinstance(exc, asyncio.TimeoutError) else type(exc).__name__)
        logger.error(f"comparison with {broker.name} not possible: {why}")
        with connect() as conn:
            return reconcile.unknown(conn, broker.name, why, now)
    with connect() as conn:
        return reconcile.run(conn, held, venue=broker.name, now=now, while_ordering=while_ordering)


async def refresh(connect, broker, chosen, now: float) -> Optional[str]:
    """Before an order: the broker's name for the gate, after one new try if the last good comparison is too old."""
    if not needed(broker):
        return None
    with connect() as conn:
        c = last(conn, broker.name, now)
    if problem(c) and not (c["reason"] and 0 <= now - c["tried_at"] < RETRY_AFTER):
        await compare(connect, broker, chosen, now=now, while_ordering=True)
    return broker.name


def moving(conn, venue: str) -> set:
    """Symbols whose fills may be at the broker and not in the ledger yet, or the other way round."""
    with conn.cursor() as cur:
        cur.execute("""SELECT DISTINCT symbol FROM orders WHERE venue = %s AND (state = ANY(%s)
                          OR (filled_qty > 0 AND updated_at > NOW() - INTERVAL '1 minute'))""", (venue, list(ON_THE_WAY)))
        return {r[0] for r in cur.fetchall()}


def status(conn, venues, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """For the screens: each broker in use, when it was last compared, and what is wrong."""
    now = now if now is not None else time.time()
    iso = lambda t: datetime.fromtimestamp(t, tz=timezone.utc).isoformat() if t is not None else None  # noqa: E731
    out = []
    for v in venues:
        c = last(conn, v, now)
        out.append({"venue": v, "state": "unknown" if c["reason"] else c["known"] or "never", "compared_at": iso(c["known_at"]),
                    "tried_at": iso(c["tried_at"]), "problem": problem(c)})
    return out
