"""The practice world is honest: it agrees with the exact optimum, repeats itself, and keeps the last two years away (plan SBR2)."""

from datetime import date

import numpy as np
import pytest
from backtest import environment as e
from quant_engine import learning

SIMPLE = {"spot": 100.0, "strike": 100.0, "vol": 0.2, "cost": 0.001, "risk_aversion": 0.1, "steps": 21}


def test_the_rules_score_what_the_exact_solution_says():
    """Plan: full hedge -.204, band -.129, optimum -.117, each ± .01. 160,000 paths: three errors of a hedged score are under .0075, so chance cannot
    use up the .01 (with 20,000 paths one error was .0065, and it did). Without a hedge the error is .01, so three are allowed there. The world
    charges the penalty on the change after cost, which moves the figures by under .001."""
    env, got = e.Env(), {}
    for name, rule in (("none", e.no_hedge), ("full", e.full_delta), ("band", e.band)):
        r = e.score(env, rule, seed=5, paths=160_000)
        got[name] = r["mean"]
        assert (name == "none" or 3 * r["error"] < 0.0075) and r["mean"] == pytest.approx(r["exact"][name], abs=max(0.01, 3 * r["error"])), name
    assert got["full"] == pytest.approx(-0.204, abs=0.01) and got["band"] == pytest.approx(-0.129, abs=0.01)
    exact = learning.hedge_yardstick(SIMPLE)
    assert exact["optimum"] == pytest.approx(-0.117, abs=0.01) and got["band"] < exact["optimum"] + 0.01


def test_the_same_seed_is_the_same_path_whatever_is_done():
    a, b = e.Env(vary=True), e.Env(vary=True)
    for seed in (1, 2):
        a.reset(seed, 50), b.reset(seed, 50)
        assert a.world == b.world
        done = False
        while not done:
            x, _, done, i = a.step(0.0)
            y, _, _, j = b.step(1.0)
            assert np.array_equal(x["spot"], y["spot"])
        assert not np.array_equal(i["change"], j["change"])
    assert a.reset(1, 50)["spot"].shape == (50,) and not np.array_equal(a.moves, (a.reset(2, 50), a.moves)[1])


def test_the_worlds_vary_within_their_bounds():
    seen = [e.draw(np.random.default_rng(i)) for i in range(500)]
    for get, lo, hi in ((lambda w: w.vol, 0.1, 0.6), (lambda w: w.freedom, 3, 10), (lambda w: w.cost, 0.0005, 0.003), (lambda w: w.partial, 0.5, 1.0), (lambda w: w.late, 0, 0.2)):
        x = [get(w) for w in seen]
        assert lo <= min(x) < lo + 0.1 * (hi - lo) and hi - 0.1 * (hi - lo) < max(x) <= hi
    env = e.Env(e.World(vol=0.3, freedom=5.0))
    env.reset(3, 40_000)                # the drawn moves have the volatility of their world
    assert env.moves.std() * 252 ** 0.5 == pytest.approx(0.3, rel=0.02)


def test_late_and_partial_fills_are_what_they_say():
    env = e.Env(e.World(late=1.0))
    env.reset(1, 3)
    s, _, _, i = env.step(0.5)
    assert (s["held"] == 0).all() and (i["cost"] == 0).all()
    s, _, _, i = env.step(0.5)          # yesterday's order is filled today
    assert (s["held"] == 0.5).all() and (i["cost"] > 0).all()
    env = e.Env(e.World(partial=0.5))
    env.reset(1, 1000)
    s, *_ = env.step(1.0)
    assert 0.5 <= s["held"].min() < 0.52 and 0.98 < s["held"].max() <= 1.0


def test_it_ends_and_refuses_nonsense():
    env = e.Env(e.World(steps=2))
    with pytest.raises(RuntimeError, match="reset"):
        env.step(0.0)
    env.reset(0)
    with pytest.raises(ValueError):
        env.step(float("nan"))
    env.step(0.0)
    assert env.step(0.0)[2]
    with pytest.raises(RuntimeError, match="reset"):
        env.step(0.0)


def test_the_last_two_years_are_never_trained_on(monkeypatch):
    import pandas as pd
    from agent.trading import prices

    asked = {}

    def load(names, start, end=None, **kw):
        asked["end"] = end
        d = pd.bdate_range("2020-01-01", end).date
        return {names[0]: pd.DataFrame({"Close": np.linspace(100, 150, len(d))}, index=d)}
    monkeypatch.setattr(prices, "load", load)
    today = date(2027, 1, 4)
    r = e.history("SPY", today)
    assert asked["end"] == e.last_training_day(today) <= date(2025, 1, 4) and len(r) > 1000
    env = e.Env(returns=r)
    env.reset(4, 10)
    assert env.moves.shape == (21, 10) and env.moves.max() < 0.01


def test_training_stops_when_real_fills_cost_something_else(db):
    from agent.trading.db import connect, jsonb
    from db_roles import as_admin

    def day(session, cost, paid, chance):
        with as_admin(db), db.cursor() as cur:
            cur.execute("INSERT INTO replay_days (session, parts, orders, expected) VALUES (%s, '{}', '[]', %s)", (session, jsonb({"cost": cost, "paid": paid, "chance": chance})))
        db.commit()
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE replay_days")
    db.commit()
    assert "no fills" in e.open_for_training()
    day("2026-12-28", 10.0, 12.0, 3.0)
    assert "fills cost" in e.open_for_training()
    day("2026-12-29", 10.0, 60.0, 3.0)
    with pytest.raises(e.Closed, match="cost model"):
        e.open_for_training()
