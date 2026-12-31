"""Postgres for the trading core: the shared pool (common/db.py), its locks and row helpers."""

from __future__ import annotations

import psycopg2
import psycopg2.extras

from common.db import Busy, connect, dsn, limit_statements  # noqa: F401  (re-exported)

# Order of locks, always: order row, then GATE, then LEDGER. Both end with the transaction.
GATE, LEDGER = 72_000_001, 72_000_002
LOCK_SECONDS = {GATE: 3.0, LEDGER: 2.0}


ORDER_SECONDS = 3.0   # each statement of a gate decision; at the limit the order is refused


def lock(conn, key: int) -> None:
    """One transaction at a time from here to its end. What is read afterwards includes every
    booking before it (each statement sees all commits so far)."""
    with conn.cursor() as cur:
        cur.execute("SAVEPOINT get_lock")
        cur.execute("SELECT set_config('lock_timeout', %s, TRUE)", (f"{int(LOCK_SECONDS[key] * 1000)}ms",))
        try:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (key,))
        except (psycopg2.errors.LockNotAvailable, psycopg2.errors.DeadlockDetected) as exc:
            cur.execute("ROLLBACK TO SAVEPOINT get_lock")
            name = "gate" if key == GATE else "ledger"
            raise Busy(f"the {name} was busy for {LOCK_SECONDS[key]:g} s") from exc
        cur.execute("SET LOCAL lock_timeout TO DEFAULT")
        cur.execute("RELEASE SAVEPOINT get_lock")


def dict_cursor(conn):
    return conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)


def jsonb(value):
    return psycopg2.extras.Json(value)
