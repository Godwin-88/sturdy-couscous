"""Regression: NUMERIC columns reached the sizer as Decimal, and `Decimal * float`
aborted every agent cycle that sized a signal. Both portfolio loaders return floats."""

import asyncio

import numpy as np
import pandas as pd
import psycopg2
import pytest


def _open_position(db):
    with db.cursor() as cur:
        cur.execute("INSERT INTO positions (ticker, direction, quantity, avg_entry_price, current_price) "
                    "VALUES ('QQQ', 'buy', 10, 400, 410)")
    db.commit()


def _assert_floats(state):
    assert all(type(state[k]) is float for k in ("nav", "cash", "unrealised_pnl_usd"))
    assert state["nav"] == pytest.approx(1_000_000 + 10 * 410)
    assert state["unrealised_pnl_usd"] == pytest.approx(10 * (410 - 400))
    assert type(state["positions"]["QQQ"]["notional"]) is float


def test_risk_agent_sizes_from_the_postgres_nav(db, database_url, monkeypatch):
    import risk_agent

    _open_position(db)
    agent = risk_agent.RiskAgent()
    agent._db_conn_str = database_url
    _assert_floats(asyncio.run(agent.get_portfolio_state()))

    rng = np.random.default_rng(7)
    prices = {t: pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.01, 90)))) for t in ("SPY", "QQQ")}
    monkeypatch.setattr(agent, "_adv", lambda t: 50_000_000.0)
    monkeypatch.setattr(agent, "_fetch_recent_prices", lambda: prices)
    sig = {"ticker": "SPY", "direction": "buy", "strategy": "momentum", "score": 0.7,
           "win_prob": 0.6, "confidence": 0.7, "regime": "Neutral"}
    asyncio.run(agent.run(signals=[sig], cycle_id="c1"))  # raised TypeError


def test_orchestrator_portfolio_state_is_floats(db, database_url, monkeypatch):
    pytest.importorskip("lingam")
    from orchestrator import Orchestrator

    _open_position(db)
    connect = psycopg2.connect
    monkeypatch.setattr(psycopg2, "connect", lambda *a, **k: connect(database_url))
    orch = Orchestrator.__new__(Orchestrator)
    _assert_floats(asyncio.run(orch._get_portfolio_state()))
