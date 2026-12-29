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


def dict_cursor(conn):
    return conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)


def jsonb(value):
    return psycopg2.extras.Json(value)
