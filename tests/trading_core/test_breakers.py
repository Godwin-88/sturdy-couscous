"""Kill switches on Postgres: the portfolio breaker latches the kill switch, the
strategy breaker demotes a strategy that loses money after costs."""

from datetime import datetime, time, timezone

import pandas as pd
import pytest
from db_roles import as_admin

from agency import promotion, sessions, store
from trading import controls, monitor

T0 = datetime(2026, 6, 1, tzinfo=timezone.utc)


@pytest.fixture
def agency_db(db):
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE signal_outcomes, strategy_status, strategy_promotions RESTART IDENTITY")
    db.commit()
    return db


def nav(db, *values):
    with db.cursor() as cur:
        for v in values:
            cur.execute("INSERT INTO portfolio_state (cash_balance, nav) VALUES (%s, %s)", (v, v))


def test_drawdown_breaker_latches_the_kill_switch(db):
    nav(db, 1_100_000, 980_000)  # −10.9% from the peak
    out = monitor.portfolio(db)
    assert out["trip"] and out["latched"]
    ks = controls.get_kill_switch(db)
    assert ks.on and "portfolio breaker" in ks.reason
    # Recovery does not unlatch: a person must.
    nav(db, 1_050_000)
    again = monitor.portfolio(db)
    assert controls.get_kill_switch(db).on and not again["latched"]


def test_book_exactly_at_the_limit_trips(db):
    """Regression (float boundary): 1 − 90/100 = 0.0999…98 read as under 10%."""
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE portfolio_state")
    nav(db, 100.0, 90.0)
    assert monitor.portfolio(db)["trip"]


def test_healthy_book_does_not_trip(db):
    nav(db, 1_010_000)
    out = monitor.portfolio(db)
    assert not out["trip"] and not controls.get_kill_switch(db).on


def _record(db, source, k, ret, cost=0.001):
    """One bet a session, held to the next session's close."""
    d0, d1 = sessions.add(T0.date(), k), sessions.add(T0.date(), k + 1)
    past, before = [sessions.add(d0, i - 30) for i in range(30)], [100.0 + 0.5 * (i % 2) for i in range(30)]       # .5% a day, known beforehand
    store.record_predictions(db, f"c{source}{k}", "Trending", datetime.combine(d0, time(16, tzinfo=timezone.utc)),
                             [(source, "SPY", 0.5)], [], lambda t: 100.0, horizon_days=1,
                             cost=lambda tk, px, z: cost)
    store.resolve_due(db, sessions.settled_at(d1),
                      lambda t: pd.Series([*before, 100.0, 100.0 * (1 + ret)], index=pd.DatetimeIndex([*past, d0, d1])))


def test_losing_strategy_is_demoted_and_the_demotion_replays(agency_db):
    import random

    rng = random.Random(11)
    for k in range(60):
        _record(agency_db, "loser", k, rng.gauss(-0.004, 0.005))   # loses after costs
        _record(agency_db, "winner", k, rng.gauss(0.006, 0.005))   # earns after costs
    out = monitor.strategies(agency_db)
    assert out["monitored"] == 2
    assert [t["strategy"] for t in out["tripped"]] == ["loser"]
    assert store.statuses(agency_db)["loser"] == "shadow"
    assert store.statuses(agency_db).get("winner", "paper") == "paper"
    r = promotion.replay(agency_db, out["tripped"][0]["decision_id"])
    assert r["identical"]
    # Demoted strategies are no longer monitored (they no longer trade).
    assert monitor.strategies(agency_db)["monitored"] == 1


def test_few_observations_never_trip(agency_db):
    """Ten losses of the usual size in a row are no proof: with S = -10, n = 10 the odds are .85·e^1.43 = 3.5 to 1, not 100."""
    for k in range(10):
        _record(agency_db, "new", k, -0.004)
    assert store.standard_record(agency_db, "new") == pytest.approx([-1.0] * 10, rel=0.03)
    assert monitor.strategies(agency_db)["tripped"] == []
