"""The whole book in one decision (plan QMR2 as GOR1, FPR1, GOR5, MAR2): theory, what it may not touch, and its record."""

import asyncio
import importlib
import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from agent.trading import whole_book as wb
from agent.trading.quant import alpha
from common import clock

LIMITS = {"gross": 2.0, "name": 1.0, "sector": 2.0, "var": 0.5}
NOW = pd.Timestamp("2026-12-30 15:30", tz="UTC").timestamp()


def returns(n=3, rho=0.3, seed=1, vol=0.01, days=250):
    """`n` names whose sample correlation is exactly `rho`, so that the theory can be met to the last digit."""
    x = np.random.default_rng(seed).normal(size=(days, n))
    x = np.linalg.qr(x - x.mean(axis=0))[0] * math.sqrt(days)
    c = np.linalg.cholesky(np.full((n, n), rho) + (1 - rho) * np.eye(n))
    return pd.DataFrame(x @ c.T * vol, columns=[chr(65 + i) for i in range(n)])


def ask(bets, own=None, others=None, waiting=(), r=None, limits=LIMITS, b=1.0, kelly=0.5, horizon=5, sectors=None, **more):
    r = returns() if r is None else r
    return wb.request(bets, own or {}, others or {}, waiting, r, {k: 0.01 for k in r}, sectors or {}, limits, kelly=kelly, horizon=horizon, b=b, **more)


def solved(*a, **k):
    req = ask(*a, **k)
    got = wb.solve(req)
    assert max(got["proof"][x] for x in ("gap", "feasibility", "stationarity")) <= 1e-7
    return wb.weights(req, got)


@pytest.mark.parametrize("cost", [0.0, 0.002])
def test_one_name_is_kelly_with_and_without_costs(cost):
    """QMR2: one asset equals DR2's size. The way in and the way out are both paid for."""
    sigma = 0.01 * math.sqrt(5)
    e = alpha.edge(5000.0, 0.15, sigma, cost, 0.07, 0.5)
    vol = 0.01 * math.sqrt(1 + e["variance"])
    bet = {"mean": e["edge"] + cost / 2, "cost": cost / 2}
    req = wb.request({"A": bet}, {}, {}, (), returns(1), {"A": vol}, {}, {**LIMITS, "name": 9, "gross": 9, "sector": 9, "var": 9}, kelly=0.5, horizon=5, b=1.0)
    assert wb.solve(req)["weights"][0] == pytest.approx(e["fraction"], rel=1e-6) and e["fraction"] > 0.5


def test_what_moves_together_shares_one_bet():
    """Two names at ρ: each gets 1/(1 + ρ) of what it would get alone; at ρ near 1 half each."""
    alone = solved({"A": {"mean": 1e-4, "cost": 0.0}})["A"]
    assert alone == pytest.approx(0.5 * 1e-4 / (5 * 1e-4), rel=1e-6)
    for rho in (0.0, 0.5, 0.98):
        two = solved({k: {"mean": 1e-4, "cost": 0.0} for k in "AB"}, r=returns(2, rho))
        assert two["A"] == pytest.approx(alone / (1 + rho), rel=1e-5) and two["A"] == pytest.approx(two["B"], rel=1e-9)


@pytest.mark.parametrize("n, rho, times, apart, joint", [(3, 0.5, 2.0, 0.0, 0.19), (5, 0.5, 3.0, -0.62, 0.21), (5, 0.8, 4.2, -1.38, 0.15), (10, 0.5, 5.5, -4.38, 0.23)])
def test_good_agents_ruin_the_account_unless_somebody_adds_them_up(n, rho, times, apart, joint):
    """The table of plan 30.4: each has a Sharpe ratio of .5 a year and bets full Kelly. Growth g = wᵀm − ½wᵀΣw a year."""
    r = returns(n, rho)
    m = 0.5 * 0.01 / math.sqrt(252)
    w = solved({k: {"mean": m, "cost": 0.0} for k in r}, r=r, kelly=1.0, horizon=1, limits={"gross": 99, "name": 99, "sector": 99, "var": 99})
    one, got = m / 0.01 ** 2, np.array(list(w.values()))
    c = 0.01 ** 2 * (np.full((n, n), rho) + (1 - rho) * np.eye(n))
    grow = lambda x: 252 * (x.sum() * m - 0.5 * x @ c @ x)      # noqa: E731
    assert n * one / got.sum() == pytest.approx(times, rel=1e-4)
    assert grow(np.full(n, one)) == pytest.approx(apart, abs=0.01) and grow(got) == pytest.approx(joint, abs=0.01)


def test_no_forecast_no_position_and_a_change_below_its_cost_is_not_made():
    assert set(solved({k: {"mean": 0.0, "cost": 1e-4} for k in "ABC"}).values()) == {0.0}
    best = solved({"A": {"mean": 1e-4, "cost": 0.0}})["A"]
    near, cost = best * 0.97, 1e-5          # what the last 3% would earn: 2·Σ·(w* − w) = 3e-6 of it, less than 1e-5
    assert solved({"A": {"mean": 1e-4, "cost": cost}}, own={"A": near})["A"] == near
    assert solved({"A": {"mean": 1e-4, "cost": 1e-7}}, own={"A": near})["A"] > near


def test_what_is_not_the_agents_stays_as_it_is():
    bets = {"A": {"mean": 3e-4, "cost": 1e-5}, "B": {"mean": -3e-4, "cost": 1e-5}}
    w = solved(bets, own={"C": 0.1}, others={"A": 0.5, "B": 0.05, "OPT": 0.02})
    assert w["A"] >= 0.5                                            # never sold
    assert w["B"] <= 0.05 and w["OPT"] == pytest.approx(0.02, abs=1e-9) and w["C"] == 0.0      # no bet on C any more
    w = solved(bets, own={"A": 0.1, "C": 0.1}, waiting={"A", "C"})
    assert w["A"] == pytest.approx(0.1, abs=1e-9) and w["C"] == pytest.approx(0.1, abs=1e-9)
    # A person's large holding is no reason to stop, and nothing is added to its sector.
    w = solved({"A": {"mean": 3e-4, "cost": 1e-6}, "B": {"mean": 3e-4, "cost": 1e-6}}, others={"C": 0.6}, sectors={"A": "tech", "C": "tech", "B": "gold"}, limits={**LIMITS, "sector": 0.3})
    assert w["C"] == pytest.approx(0.6, abs=1e-9) and w["A"] == 0.0 and w["B"] > 0.05


def test_a_price_drift_over_a_limit_is_no_reason_to_sell_and_a_real_breach_is():
    bet, tight = {"A": {"mean": 5e-4, "cost": 1e-5}}, {**LIMITS, "name": 0.2}
    assert solved(bet, own={"A": 0.21}, limits=tight, drift=0.25)["A"] == pytest.approx(0.21, abs=1e-9)
    req = ask(bet, own={"A": 0.4}, limits=tight, drift=0.25)
    got = wb.solve(req)
    assert got["status"] == "restored" and got["weights"][0] == pytest.approx(0.2, abs=1e-6)


def test_the_price_of_a_limit_predicts_what_loosening_it_brings():
    """GOR5: price × a 1% change against the solution with the looser limit, within 5%; 0 where the limit does not bind."""
    bets, limits = {"A": {"mean": 4e-4, "cost": 0.0}, "B": {"mean": 1e-4, "cost": 0.0}}, {**LIMITS, "name": 0.2}
    req = ask(bets, limits=limits)
    got = wb.solve(req)
    prices = {p["limit"]: p for p in wb.limit_prices(req, got, 1e6, 5)}
    assert prices["name:A"]["a_year"] > 0 and prices["gross"]["a_year"] == prices["var"]["a_year"] == prices["name:B"]["a_year"] == 0.0 and prices["var"]["bound"] == pytest.approx(0.5)
    looser = wb.solve({**req, "assets": [{**a, "cap": a["cap"] * 1.01} if a["name"] == "A" else a for a in req["assets"]]})
    assert (looser["value"] - got["value"]) * 1e6 * 252 / 5 * 10 == pytest.approx(prices["name:A"]["a_year"], rel=0.05)


def test_days_are_joined_by_date_and_a_young_name_stands_alone():
    fund = pd.bdate_range(end="2026-12-30", periods=300)
    every = pd.date_range(end="2026-12-30", periods=420)
    rng = np.random.default_rng(3)
    line = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.02, 420))), index=every)
    r = wb.joined({"COIN": line, "FUND": line.loc[fund], "NEW": line.tail(40)}, ["COIN", "FUND", "NEW", "NONE"], date(2026, 12, 30))
    assert list(r) == ["COIN", "FUND"] and len(r) == wb.DAYS and r["COIN"].tolist() == pytest.approx(r["FUND"].tolist())
    cov = wb.covariance(["COIN", "NEW"], r, {"COIN": 0.02, "NEW": None}, 1.3)
    assert cov[1] == pytest.approx([0.0, (0.03 * 1.3) ** 2]) and cov[0][0] == pytest.approx((0.02 * 1.3) ** 2)


def test_the_optimisers_own_risk_is_measured_after_sixty_sessions():
    rng = np.random.default_rng(4)
    moves = [(float(x) * 0.015, 0.01) for x in rng.normal(size=1000)]
    assert wb.measured(moves[:59]) == 1.3 and wb.measured(moves) == pytest.approx(1.5, abs=3 * 1.5 / math.sqrt(2000))     # s.e. of a volatility
    assert wb.measured([(0.001, 0.01)] * 80) == 1.0                # a calm spell never makes it bolder


# ── the sizer and the record, on Postgres ────────────────────────────────────
@pytest.fixture
def sizer(db, monkeypatch):
    clock.set_time(NOW)
    with db.cursor() as cur:
        cur.execute("DELETE FROM book_plans")
    db.commit()
    risk = importlib.import_module("risk_agent")
    a = risk.RiskAgent()
    days = pd.bdate_range(end="2026-12-29", periods=300)
    r = returns(3, 0.4, days=299)
    px = {n: pd.Series(100 * np.cumprod([1.0, *(1 + r[c])]), index=days) for n, c in zip(("SPY", "XLF", "GLD"), r)}
    book = {"nav": 100_000.0, "positions": {}, "own": {}, "waiting": set()}

    async def state():
        return book

    monkeypatch.setattr(a, "get_portfolio_state", state)
    monkeypatch.setattr(a, "_names", lambda *x: (set(px), {"SPY": "Broad market", "XLF": "Financials", "GLD": "Gold"}))
    monkeypatch.setattr(a, "_fetch_recent_prices", lambda names: px)
    monkeypatch.setattr(a, "_adv", lambda t: 5e7)
    monkeypatch.setattr(a, "_daily_vol", lambda t, h: 0.01)
    a.book, a.px = book, px
    yield a
    clock.set_time(None)


def bet(ticker, z=0.15, **more):
    return {"schema_version": 1, "cycle_id": "00000000-0000-0000-0000-000000000001", "timestamp": "t", "venue": "alpaca", "venue_symbol": ticker, "asset_class": "equity", "ticker": ticker,
            "direction": "buy", "strategy": "ensemble", "score": 0.8, "regime": "Trending", "evidence": {"n": 5000.0, "z_bar": z}, **more}


def holds(a, ticker, q):
    px = float(a.px[ticker].iloc[-1])
    a.book["own"][ticker] = q
    a.book["positions"][ticker] = {"ticker": ticker, "direction": "buy" if q > 0 else "sell", "notional": abs(q) * px}


def run(a, signals, **k):
    return asyncio.run(a.run(signals, "00000000-0000-0000-0000-000000000001", **k))


def test_the_orders_are_the_difference_and_sales_come_first(sizer):
    holds(sizer, "GLD", 50.0)
    orders = run(sizer, [bet("SPY"), bet("XLF", 0.12)])
    assert [(o["ticker"], o["direction"], o["thesis"]) for o in orders] == [("GLD", "sell", "exit"), ("SPY", "buy", "bet"), ("XLF", "buy", "bet")]
    assert orders[0]["quantity"] == 50.0 and sizer.plan["status"] == "solved" and set(sizer.plan["alone"]) == {"SPY", "XLF"}
    for o in orders[1:]:
        holds(sizer, o["ticker"], o["quantity"])
    sizer.book["own"].pop("GLD"), sizer.book["positions"].pop("GLD")
    assert run(sizer, [bet("SPY"), bet("XLF", 0.12)]) == []         # it is what it should be


def test_without_proof_only_what_has_no_bet_is_sold(sizer, monkeypatch):
    holds(sizer, "GLD", 50.0)
    monkeypatch.setattr(importlib.import_module("agent.trading.whole_book"), "solve", lambda req: (_ for _ in ()).throw(ValueError("no proof")))
    [o] = run(sizer, [bet("SPY")])
    assert (o["ticker"], o["direction"], o["quantity"]) == ("GLD", "sell", 50.0) and sizer.plan["status"] == "no proof" and sizer.plan["answer"] is None
    assert run(sizer, [bet("SPY")], hold=True) == []                # a missing voice: nothing at all


def test_a_plan_is_kept_replays_and_shows_what_each_source_brings(sizer, db):
    """MAR2: two agents who say the same bring nothing each and everything together; one who says nothing brings 0."""
    both = [bet("SPY"), bet("XLF", 0.12)]
    run(sizer, both, without={"twin one": both, "twin two": both, "the only one on XLF": [bet("SPY")]})
    wb.store(db, "c1", sizer.plan, NOW)
    with db.cursor() as cur:
        cur.execute("SELECT id FROM book_plans")
        [(pid,)] = cur.fetchall()
    assert wb.replay(db, pid) == {"id": pid, "identical": True}
    got = wb.contributions(db)
    by = {r["source"]: r for r in got["sources"]}
    assert by["twin one"]["expected"] == pytest.approx(0, abs=1e-12) == by["twin two"]["expected"] and by["the only one on XLF"]["expected"] > 1e-7
    assert got["shared"] == pytest.approx(got["expected"] - by["the only one on XLF"]["expected"], abs=1e-12)
    # The optimum was chosen for these forecasts, so no other book can be worth more by them.
    assert all(r["expected"] >= -1e-12 for r in got["sources"]) and by["twin one"]["n"] == 0
    wb.store(db, "c2", sizer.plan, NOW + 86400 * 120)               # a quarter later: one row of each session stays
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM book_plans")
        assert cur.fetchone()[0] == 2


def plan_of(sizer):
    run(sizer, [bet("SPY", 0.4), bet("XLF", 0.4)])
    return sizer.plan


def test_the_dearest_limit_is_raised_after_twenty_sessions_and_again_only_twenty_after_it_was_closed(sizer, db):
    """GOR5: shown beside the old rule, raised with the owner, and nothing loosens it."""
    from agent.trading import cases

    plan = plan_of(sizer)
    days = pd.bdate_range(end="2026-12-30", periods=45, tz="UTC")
    for i, d in enumerate(days[:20]):
        assert wb.dearest(db) is None
        wb.store(db, f"d{i}", plan, d.timestamp() + 15.5 * 3600)
    dear, v = wb.dearest(db), wb.view(db)
    assert dear["limit"] == v["limits"][0]["limit"] and dear["mean_a_year"] == pytest.approx(v["limits"][0]["a_year"]) and dear["a_year"] > 0
    assert {r["symbol"] for r in v["rows"]} == {"SPY", "XLF"} and all(abs(r["alone"]) >= abs(r["weight"]) - 1e-9 for r in v["rows"])
    n = cases.note(db, "limit_price", "x", "/", days[19].timestamp() + 16 * 3600)
    cases.close(db, n, "me", "it is meant so", days[19].timestamp() + 17 * 3600)
    assert wb.dearest(db) is None
    for i, d in enumerate(days[20:40]):
        wb.store(db, f"e{i}", plan, d.timestamp() + 15.5 * 3600)
    assert wb.dearest(db)["limit"] == dear["limit"]


def test_a_name_without_a_forecast_stands_in_the_view_of_the_plan(sizer, db):
    holds(sizer, "GLD", 50.0)
    run(sizer, [bet("SPY")])
    wb.store(db, "c1", sizer.plan, NOW)
    by = {r["symbol"]: r for r in wb.view(db)["rows"]}
    assert by["GLD"]["expected"] is None and by["GLD"]["before"] > 0 and by["GLD"]["weight"] == pytest.approx(0, abs=1e-9) and by["SPY"]["expected"] > 0


def test_the_owners_largest_loss_cuts_the_size_only_when_switched_on(sizer, db):
    """SR8: a 20% limit allows 7% of Kelly with the edge halved; the whole book then follows that fraction."""
    from agent.trading import controls

    g = controls.goals(db, 0.5)
    assert g["cap"] is None and g["careful_fraction"] == pytest.approx(0.07, abs=0.005) and g["target_in_time"] is None
    assert g["ever_to_floor"] == pytest.approx(0.8 ** 3) and g["half_edge"]["ever_to_floor"] == pytest.approx(0.8)
    assert controls.goals(db, 0.5, 1.0)["target_in_time"] > 0.5
    assert controls.set_setting(db, "enforce_drawdown_size_cap", True, "admin:me", "my limit is meant") is None
    cap = controls.goals(db, 0.5)["cap"]
    assert cap == pytest.approx(g["careful_fraction"])
    a = run(sizer, [bet("SPY")])[0]["quantity"]
    sizer.book["kelly_cap"] = cap
    b = run(sizer, [bet("SPY")])[0]["quantity"]
    assert sizer.plan["request"]["kelly"] == cap and b < a
