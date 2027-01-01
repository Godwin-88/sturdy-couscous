"""The one way to Postgres (plan PAR3): a small pool for each process, with time limits.

    with connect() as conn:      # one transaction: commit on success, roll back on any error
    with connect(30) as conn:    # a report: 30 s for each statement in place of 10

Never call a broker, a data source or a long calculation inside the block: the server ends a
transaction that waits 15 s for its program, and frees its locks.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable, Dict, Iterator, List, Optional, Tuple

import psycopg2
import psycopg2.extensions

MIN_KEPT, MAX_OPEN = 2, 10
WAIT_SECONDS = 5.0      # for a free connection
KEEP_IDLE = 300.0       # seconds, above MIN_KEPT
LIMITS = {"statement_timeout": 10_000, "lock_timeout": 2_000, "idle_in_transaction_session_timeout": 15_000}  # ms
REPORT_SECONDS = 30


class Busy(RuntimeError):
    """A lock or a connection was not granted in time. Nothing was changed."""


def dsn() -> str:
    return os.getenv("DATABASE_URL") or (
        f"host={os.getenv('POSTGRES_HOST', 'postgres')} port={os.getenv('POSTGRES_PORT', '5432')} "
        f"dbname={os.getenv('POSTGRES_DB', 'graphalpha')} user={os.getenv('POSTGRES_USER', 'graphalpha')} "
        f"password={os.getenv('POSTGRES_PASSWORD', '')}")


def _program() -> str:
    return (os.getenv("DB_PROGRAM") or os.path.basename(sys.argv[0] or "python"))[:60].replace(" ", "_").replace("\\", "_")


class Pool:
    def __init__(self, dsn: str):
        self.dsn = dsn
        self._free: List[Tuple[float, "psycopg2.extensions.connection"]] = []
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(MAX_OPEN)

    def _open(self):
        return psycopg2.connect(
            self.dsn, connect_timeout=int(os.getenv("POSTGRES_CONNECT_TIMEOUT", "5")), application_name=_program(),
            options=" ".join(f"-c {k}={v}" for k, v in LIMITS.items()))

    def get(self):
        if not self._slots.acquire(timeout=WAIT_SECONDS):
            raise Busy(f"no database connection was free for {WAIT_SECONDS:g} s")
        try:
            while True:
                with self._lock:
                    conn = self._free.pop()[1] if self._free else None
                if conn is None:
                    return self._open()
                try:  # the server may have restarted since it was last used
                    with conn.cursor() as cur:
                        cur.execute("SELECT 1")
                    conn.rollback()
                    return conn
                except psycopg2.Error:
                    _close(conn)
        except BaseException:
            self._slots.release()
            raise

    def put(self, conn) -> None:
        try:
            try:
                conn.reset()  # rolls back and forgets every setting of the last user
            except psycopg2.Error:
                _close(conn)
                return
            now = time.monotonic()
            with self._lock:
                self._free.append((now, conn))
                spare = len(self._free) - MIN_KEPT
                old = [c for c in self._free[:max(spare, 0)] if now - c[0] > KEEP_IDLE]
                self._free = [c for c in self._free if c not in old]
            for _, c in old:
                _close(c)
        finally:
            self._slots.release()


def _close(conn) -> None:
    try:
        conn.close()
    except psycopg2.Error:
        pass


_pools: Dict[Tuple[int, str], Pool] = {}
_pools_lock = threading.Lock()


def _pool() -> Pool:
    key = (os.getpid(), dsn())  # a forked process never shares its parent's connections
    with _pools_lock:
        if key not in _pools:
            _pools[key] = Pool(key[1])
        return _pools[key]


# A test over the past works on its own copy of the ledger (`agent/trading/sandbox.py`): every connection of its process
# is prepared with this first, and what belongs to the platform is written inside `outside()`.
_prepare: Optional[Callable[["psycopg2.extensions.connection"], None]] = None
_outside: ContextVar[bool] = ContextVar("outside_sandbox", default=False)


def sandbox(prepare: Optional[Callable[["psycopg2.extensions.connection"], None]]) -> None:
    global _prepare
    _prepare = prepare


@contextmanager
def outside() -> Iterator[None]:
    token = _outside.set(True)
    try:
        yield
    finally:
        _outside.reset(token)


@contextmanager
def connect(statement_seconds: Optional[float] = None) -> Iterator["psycopg2.extensions.connection"]:
    """One transaction: commit on success, roll back on any error."""
    pool = _pool()
    conn = pool.get()
    try:
        if _prepare is not None and not _outside.get():
            _prepare(conn)
            conn.commit()       # a later rollback must not take the preparation with it
        if statement_seconds is not None:
            limit_statements(conn, statement_seconds)
        yield conn
        conn.commit()
    except BaseException:
        try:
            conn.rollback()
        except psycopg2.Error:  # the connection is gone; the first error says why
            pass
        raise
    finally:
        pool.put(conn)


@contextmanager
def only_one(key: int) -> Iterator[bool]:
    """True if this process is the only worker of its kind, and it stays so until the block ends; False if another is at work.

    The lock belongs to a connection of its own, outside the pool: it is held for hours between transactions, never inside
    one, and a process that dies loses it at once."""
    conn = _pool()._open()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s)", (key,))
            mine = bool(cur.fetchone()[0])
        conn.commit()
        yield mine
    finally:
        _close(conn)


def limit_statements(conn, seconds: float) -> None:
    """For the rest of this transaction."""
    with conn.cursor() as cur:
        cur.execute("SELECT set_config('statement_timeout', %s, TRUE)", (f"{int(seconds * 1000)}ms",))


def reports():
    """For the pages that read much: 30 s for each statement."""
    return connect(REPORT_SECONDS)
