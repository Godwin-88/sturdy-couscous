"""Plan PAR3 and PAR5: one pool, limits on every connection, and no cycle without the database."""

import asyncio
import re
import threading
import time
from pathlib import Path

import psycopg2
import pytest
from db_roles import as_admin

from common import db as pool
from trading import controls, gate, marks, oms
from trading.brokers import SimulatedBroker
from trading.db import GATE, connect, lock
from trading.executor import Executor, OrderIntent
from trading.quant import gateway

ROOT = Path(__file__).resolve().parents[2]
NOW = 1_795_014_000.0


@pytest.fixture(autouse=True)
def fresh_pools(monkeypatch):
    monkeypatch.setattr(pool, "_pools", {})


def ask(conn, sql):
    with conn.cursor() as cur:
        cur.execute(sql)
        return cur.fetchone()[0]


def order(coid="c:SPY:0"):
    async def quotes(need):
        return {s: gateway.Quote(499.95, 500.05, ts=NOW - 1) for s in need}

    ex = Executor(broker=SimulatedBroker(), quote_fn=quotes, mode="paper", evidence=None, clock=lambda: NOW)
    return asyncio.run(ex.submit(OrderIntent("manual", "SPY", "buy", 1, client_order_id=coid, thesis="bet")))


def test_nobody_else_opens_a_connection():
    """api/test_arima.py is a script started by hand, not part of the platform."""
    found = [str(p.relative_to(ROOT)) for d in ("agent", "api", "common", "backtest") for p in (ROOT / d).rglob("*.py")
             if re.search(r"psycopg2\.connect|create_engine", p.read_text())]
    assert sorted(found) == ["api/test_arima.py", "common/db.py"]


def test_one_worker_at_a_time_and_the_lock_ends_with_it(db):
    with pool.only_one(987_001) as first:
        with pool.only_one(987_001) as second, pool.only_one(987_002) as other:
            assert first and not second and other
    with pytest.raises(ZeroDivisionError), pool.only_one(987_001) as mine:
        assert mine
        1 / 0
    with pool.only_one(987_001) as again:
        assert again


def test_every_connection_has_its_limits_and_a_name(db):
    with connect() as conn:
        assert [ask(conn, f"SHOW {k}") for k in ("statement_timeout", "lock_timeout", "idle_in_transaction_session_timeout")] \
            == ["10s", "2s", "15s"]
        assert ask(conn, "SHOW application_name")
    with pool.reports() as conn:
        assert ask(conn, "SHOW statement_timeout") == "30s"


def test_a_connection_is_used_again_without_the_last_users_settings(db):
    with connect(1) as conn:
        first = ask(conn, "SELECT pg_backend_pid()")
        ask(conn, "SELECT set_config('search_path', 'pg_catalog', FALSE)")
        lock(conn, GATE)
        assert ask(conn, "SHOW lock_timeout") == "2s"
    with connect() as conn:
        assert ask(conn, "SELECT pg_backend_pid()") == first
        assert ask(conn, "SHOW statement_timeout") == "10s" and "public" in ask(conn, "SHOW search_path")
        assert ask(conn, "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()") == 0


def test_an_error_undoes_the_work_and_gives_the_connection_back(db):
    for _ in range(pool.MAX_OPEN + 2):
        with pytest.raises(ZeroDivisionError):
            with connect() as conn:
                ask(conn, "INSERT INTO cash_entries (amount, reason) VALUES (1, 'lost') RETURNING 1")
                1 / 0
    with connect() as conn:
        assert ask(conn, "SELECT count(*) FROM cash_entries WHERE reason = 'lost'") == 0


def test_a_connection_the_server_closed_is_replaced(db):
    with connect() as conn:
        pid = ask(conn, "SELECT pg_backend_pid()")
    with as_admin(db), db.cursor() as cur:
        cur.execute("SELECT pg_terminate_backend(%s)", (pid,))
    db.commit()
    time.sleep(0.1)
    with connect() as conn:
        assert ask(conn, "SELECT pg_backend_pid()") != pid


def test_a_full_pool_says_so(db, monkeypatch):
    monkeypatch.setattr(pool, "MAX_OPEN", 1)
    monkeypatch.setattr(pool, "WAIT_SECONDS", 0.2)
    with connect():
        with pytest.raises(pool.Busy, match="no database connection was free"):
            with connect():
                pass


def test_an_order_is_refused_while_another_session_holds_the_gate(db):
    lock(db, GATE)
    t = time.monotonic()
    r = order()
    assert r.state == "risk_rejected" and "the gate was busy" in r.reason and time.monotonic() - t < 5
    db.rollback()
    assert order("c:SPY:1").state == "filled"


def test_a_session_that_went_to_sleep_loses_its_locks(db, monkeypatch):
    monkeypatch.setattr(pool, "_pools", {})  # connections kept by earlier tests have the usual limit
    monkeypatch.setitem(pool.LIMITS, "idle_in_transaction_session_timeout", 700)  # 15 s in use; the same rule
    with pytest.raises(psycopg2.Error):
        with connect() as conn:
            lock(conn, GATE)
            time.sleep(1.2)
            assert order().state == "filled"  # already free again
            ask(conn, "SELECT 1")


def test_a_slow_statement_refuses_the_order(db, monkeypatch):
    monkeypatch.setattr(gate, "ORDER_SECONDS", 0.2)

    def slow(conn, *a, **k):
        ask(conn, "SELECT 1 FROM pg_sleep(5)")

    monkeypatch.setattr(marks, "value", slow)
    r = order()
    assert r.state == "risk_rejected" and "statement timeout" in r.reason


def test_an_order_row_held_by_someone_else_is_busy_not_an_endless_wait(db):
    with connect() as conn:
        oms.create_order(conn, oms.NewOrder("x", "manual", "SPY", "buy", 1.0))
    oms.get_order(db, "x", for_update=True)
    t = time.monotonic()
    with pytest.raises(pool.Busy, match="being changed by someone else"):
        with connect() as conn:
            oms.get_order(conn, "x", for_update=True)
    assert time.monotonic() - t < 4


def test_many_threads_share_ten_connections(db):
    seen, errors = set(), []

    def work():
        try:
            for _ in range(5):
                with connect() as conn:
                    seen.add(ask(conn, "SELECT pg_backend_pid()"))
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(30)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(seen) <= pool.MAX_OPEN


def test_no_net_worth_is_assumed_when_the_database_is_away(monkeypatch):
    import risk_agent

    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none")
    with pytest.raises(psycopg2.OperationalError):
        asyncio.run(risk_agent.RiskAgent().get_portfolio_state())


def test_no_cycle_runs_until_the_database_answers(db, database_url, monkeypatch):
    pytest.importorskip("lingam")
    from orchestrator import Orchestrator

    orch = Orchestrator.__new__(Orchestrator)
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none")

    async def scene():
        waiting = asyncio.create_task(orch._wait_for_database(every=0.05))
        await asyncio.sleep(0.2)
        assert not waiting.done()
        monkeypatch.setenv("DATABASE_URL", database_url)
        await asyncio.wait_for(waiting, 5)

    asyncio.run(scene())
    assert controls.get_kill_switch(db).on is False
