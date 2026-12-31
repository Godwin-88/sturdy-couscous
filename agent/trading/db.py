"""Postgres connections for the trading core (psycopg2, explicit transactions)."""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator

import psycopg2
import psycopg2.extras


def dsn() -> str:
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    return (
        f"host={os.getenv('POSTGRES_HOST', 'postgres')} "
        f"port={os.getenv('POSTGRES_PORT', '5432')} "
        f"dbname={os.getenv('POSTGRES_DB', 'graphalpha')} "
        f"user={os.getenv('POSTGRES_USER', 'graphalpha')} "
        f"password={os.getenv('POSTGRES_PASSWORD', '')}"
    )


@contextmanager
def connect() -> Iterator["psycopg2.extensions.connection"]:
    """One transaction: commit on success, roll back on any error."""
    conn = psycopg2.connect(dsn(), connect_timeout=int(os.getenv("POSTGRES_CONNECT_TIMEOUT", "5")))
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


# Order of locks, always: order row, then GATE, then LEDGER. Both end with the transaction.
GATE, LEDGER = 72_000_001, 72_000_002
LOCK_SECONDS = {GATE: 3.0, LEDGER: 2.0}


class Busy(RuntimeError):
    """A lock was not granted in time. Nothing was changed."""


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
        cur.execute("SELECT set_config('lock_timeout', '0', TRUE)")
        cur.execute("RELEASE SAVEPOINT get_lock")


def dict_cursor(conn):
    return conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)


def jsonb(value):
    return psycopg2.extras.Json(value)
