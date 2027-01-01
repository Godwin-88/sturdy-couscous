"""A portfolio that a person builds: theory, limits, and from weights to positions (plan AR3, GOR6)."""

import asyncio
import math
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.trading import builder, market, prices, register
from agent.trading.brokers import SimulatedBroker
from agent.trading.executor import Executor
from agent.trading.quant import gateway

NOW = datetime(2026, 12, 30, 16, 0, tzinfo=timezone.utc).timestamp()
MIX = ["AAPL", "MSFT", "JPM", "XOM", "JNJ", "SPY", "TLT", "GLD", "BTC/USD"]          # 5 stocks, 3 funds and Bitcoin
SECTORS = {"AAPL": "Technology", "MSFT": "Technology", "JPM": "Financials", "XOM": "Energy", "JNJ": "Health Care", "SPY": "Broad market", "TLT": "Bonds", "GLD": "Gold", "BTC/USD": "Crypto"}


def test_two_names_have_the_closed_form():
    """Least variance: w₁ = (σ₂² − ρσ₁σ₂)/(σ₁² + σ₂² − 2ρσ₁σ₂). Equal risk: w ∝ 1/σ for two names, whatever ρ."""
    a, b, rho = 0.1, 0.2, 0.3
    cov = [[a * a, rho * a * b], [rho * a * b, b * b]]
    assert builder.divide("least", ["A", "B"], cov)["weights"][0] == pytest.approx((b * b - rho * a * b) / (a * a + b * b - 2 * rho * a * b), rel=1e-6)
    assert builder.divide("equal", ["A", "B"], cov)["weights"] == pytest.approx([2 / 3, 1 / 3], rel=1e-6)


COV = (np.diag([0.1, 0.15, 0.2, 0.3]) @ (0.3 * np.ones((4, 4)) + 0.7 * np.eye(4)) @ np.diag([0.1, 0.15, 0.2, 0.3])).tolist()
N = ["A", "B", "C", "D"]


def test_limits_and_fixed_parts_hold_and_what_cannot_be_is_said():
    for method in ("least", "equal"):
        w = builder.divide(method, N, COV, cap=0.35, locked={"D": 0.1})["weights"]
        assert sum(w) == pytest.approx(1, abs=1e-6) and max(w[:3]) <= 0.35 + 1e-7 and w[3] == pytest.approx(0.1, abs=1e-9) and min(w) >= -1e-9
        with pytest.raises(builder.CannotSolve, match="at least 25%"):
            builder.divide(method, N, COV, cap=0.2)
        with pytest.raises(builder.CannotSolve, match="more than everything"):
            builder.divide(method, N, COV, locked={"A": 0.6, "B": 0.6})
    two = {"A": "x", "B": "x", "C": "y", "D": "y"}
    assert sum(builder.divide("least", N, COV, sectors=two, sector_cap=0.5)["weights"][:2]) == pytest.approx(0.5, abs=1e-6)
    with pytest.raises(builder.CannotSolve, match="in x"):
        builder.divide("equal", N, COV, sectors=two, sector_cap=0.5)
    assert np.dot(builder.divide("least", N, COV, betas=[1.2, 1, 0.5, 0.2], most_beta=0.7)["weights"], [1.2, 1, 0.5, 0.2]) <= 0.7 + 1e-6


def test_the_price_of_a_limit_is_the_risk_that_a_looser_one_takes_off():
    got, looser = (builder.divide("least", N, COV, cap=c) for c in (0.4, 0.4004))      # .1%: the price itself falls as the limit nears where it is idle
    sigma = lambda w: math.sqrt(np.array(w) @ np.array(COV) @ np.array(w))      # noqa: E731
    top = [p for p in got["prices"] if p["risk_less"]]
    assert [p["limit"] for p in top] == ["name:A", "name:B"] and sigma(got["weights"]) - sigma(looser["weights"]) == pytest.approx(sum(p["risk_less"] for p in top) / 100, rel=0.05)


def frames(names, start, end=None, now=None, today=False, **kw):
    """A market factor and each name's own moves; Bitcoin also moves on weekends."""
    last, out = date(2026, 12, 30 if today else 29), {}
    days = pd.date_range("2020-01-01", last)           # one history, whatever part of it is asked for
    m = np.random.default_rng(5).normal(0.0003, 0.008, 4000)[:len(days)]
    for x in names:
        i = list(SECTORS).index(x) if x in SECTORS else 20 + sum(map(ord, x)) % 10
        own = np.random.default_rng(100 + i).normal(0, 0.005 + 0.002 * (i % 5), 4000)[:len(days)]
        c = pd.Series(100 * np.exp(np.cumsum((0.0 if x in ("TLT", "GLD") else 1.0) * m + own * (0.1 if x == "SPY" else 1))), index=days)
        c = c[c.index >= pd.Timestamp(start)]
        c = c if "/" in x else c[c.index.dayofweek < 5]
        out[x] = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 2e7})
    return out


@pytest.fixture
def world(db, monkeypatch):
    monkeypatch.setattr(prices, "load", frames)
    monkeypatch.setattr(prices, "last_final", lambda s, now: date(2026, 12, 29))
    monkeypatch.setattr(register, "problems", lambda names, now, fetch=True: {"BAD": "the broker does not trade it"} if "BAD" in names else {})
    monkeypatch.setattr(register, "sectors", lambda names: {n: SECTORS.get(n) for n in names})
    with db.cursor() as cur:
        cur.execute("DELETE FROM portfolio_proposals; DELETE FROM portfolio_versions; DELETE FROM portfolios; DELETE FROM book_plans; UPDATE portfolio_state SET nav = 1000000, cash_balance = 1000000")
    db.commit()
    return db


ASKED = {"names": [*MIX, "BAD"], "method": "least", "amount": 20_000.0, "cap": 0.3, "sector_cap": 0.35}


@pytest.mark.parametrize("method", ["least", "equal"])
def test_a_mix_is_solved_with_its_risk_by_cause_and_what_came_later(world, method):
    a = builder.solve({**ASKED, "method": method, "sector_cap": None}, NOW)
    w = {r["symbol"]: r["weight"] for r in a["rows"]}
    assert set(w) == set(MIX) and sum(w.values()) == pytest.approx(1, abs=1e-6) and max(w.values()) <= 0.3 + 1e-6 and a["left_out"] == {"BAD": "the broker does not trade it"}
    assert sum(c["share"] for c in a["risk"]["causes"]) == pytest.approx(1, abs=1e-6) and sum(r["risk_share"] for r in a["rows"]) == pytest.approx(1, abs=1e-6)
    assert a["risk"]["causes"][0]["cause"] == "The market" and a["risk"]["largest_loss"] == pytest.approx(1, abs=1e-6) and 1 <= a["risk"]["bets"] <= 9
    assert a["risk"]["causes"][-1]["share"] >= 0 and a["risk"]["causes"][0]["share"] > 0.3          # every name of this world moves with the market
    assert a["later"]["quarters"] >= 4 and a["later"]["method"]["error"] > 0
    if method == "least":
        assert a["later"]["method"]["volatility"] < a["later"]["equal"]["volatility"]
    assert (a["proof"] is not None) == (method == "least")


def test_a_mix_that_is_the_market_has_no_risk_of_its_own(world):
    """SPY and a name fixed at nothing: all of the risk is the market's, and the sector's fund in the mix is no second copy of it."""
    a = builder.solve({"names": ["SPY", "XLK", "AAPL"], "method": "least", "amount": 1000.0, "locked": {"AAPL": 0.0, "XLK": 0.0}}, NOW)
    by = {c["cause"]: c["share"] for c in a["risk"]["causes"]}
    assert by["The market"] == pytest.approx(1, abs=1e-6) and by["Each name's own"] == pytest.approx(0, abs=1e-6) and "Technology" in by


def test_growth_without_a_proven_forecast_holds_nothing(world):
    a = builder.solve({**ASKED, "method": "growth"}, NOW)
    assert a["invested"] == 0 and a["risk"] is None and a["later"] is None


def executor(refuse=()):
    async def quotes(need):
        got = frames([s.replace("-", "/") for s in need], date(2026, 11, 1), today=True)
        return {s: gateway.Quote(p * 0.9999, p * 1.0001, ts=NOW - 1) for s in need if s not in refuse for p in [float(got[s.replace("-", "/")]["Close"].iloc[-1])]}
    return Executor(broker=SimulatedBroker(), quote_fn=quotes, mode="paper", evidence=None, clock=lambda: NOW)


def positions(db):
    with db.cursor() as cur:
        cur.execute("SELECT ticker, quantity::float8, current_price::float8 FROM positions WHERE status = 'open'")
        return {prices.canonical(t): q * p for t, q, p in cur.fetchall()}


def forget(db):
    with db.cursor() as cur:
        cur.execute("UPDATE portfolio_proposals SET at = at - interval '1 minute'")
    db.commit()


def test_from_a_mix_to_positions_and_back(world):
    """The acceptance of AR3: selected, solved, proposed, and the positions match the target within the smallest order."""
    a = builder.solve(ASKED, NOW)
    saved = builder.save(world, "Mixed", ASKED, a)
    world.commit()
    with pytest.raises(builder.CannotSolve, match="already"):
        builder.save(world, "mixed", ASKED, a)
    world.rollback()
    got = asyncio.run(builder.propose(saved["id"], 1, "admin:me", executor(), now=NOW))
    assert not got["refused"], got["refused"]
    have = positions(world)
    for r in a["rows"]:
        assert have.get(r["symbol"], 0.0) == pytest.approx(r["dollars"], abs=builder.LEAST_ORDER + 0.001 * r["dollars"]), r["symbol"]         # filled at half a spread and the impact
    with pytest.raises(builder.CannotSolve, match="a moment ago"):
        asyncio.run(builder.propose(saved["id"], 1, "admin:me", executor(), now=NOW))
    world.rollback()
    forget(world)
    assert asyncio.run(builder.propose(saved["id"], 1, "admin:me", executor(), now=NOW))["orders"] == []        # it is what it should be
    # The next version leaves one name out of the weights: it is sold first, as an exit.
    smaller = {**a, "rows": [{**r, "weight": 0.0} if r["symbol"] == "GLD" else r for r in a["rows"]]}
    assert builder.save(world, "Mixed", ASKED, smaller, saved["id"])["version"] == 2
    world.commit()
    forget(world)
    got = asyncio.run(builder.propose(saved["id"], 2, "admin:me", executor(), now=NOW))
    assert [(o["symbol"], o["side"], o["thesis"], o["state"]) for o in got["orders"]] == [("GLD", "sell", "exit", "filled")]
    v = builder.one(world, saved["id"])
    assert [x["version"] for x in v["versions"]] == [2, 1] and v["drift"]["apart"] < 0.005 and len(v["proposals"]) == 3 and builder.listed(world)[0]["names"] == sum(r["weight"] > 0 for r in smaller["rows"])


def test_what_the_gate_refuses_is_shown_with_what_is_left(world):
    a = builder.solve(ASKED, NOW)
    saved = builder.save(world, "One refused", ASKED, a)
    world.commit()
    lost = max((r for r in a["rows"] if r["symbol"] not in ("SPY", "BTC/USD")), key=lambda r: r["weight"])
    got = asyncio.run(builder.propose(saved["id"], 1, "admin:me", executor({lost["symbol"]}), now=NOW))
    assert [o["symbol"] for o in got["refused"]] == [lost["symbol"]]
    after = {r["symbol"]: r["now"] for r in got["after"]["rows"]}
    assert after[lost["symbol"]] == 0 and got["after"]["apart"] == pytest.approx(lost["weight"] / 2, abs=0.002) and got["after"]["held"] == pytest.approx(1 - lost["weight"], abs=0.004)


def test_the_agents_own_shares_are_not_sold(world, monkeypatch):
    with world.cursor() as cur:
        cur.execute("INSERT INTO positions (ticker, direction, quantity, avg_entry_price, current_price, asset_class, status, venue) VALUES ('GLD', 'buy', 10, 100, 100, 'equity', 'open', 'alpaca')")
    from agent.trading import marks
    monkeypatch.setattr(marks, "opened_by", lambda conn, agent: {"own": {"GLD": 7.0}, "waiting": set()})
    have = builder.held(world)
    assert have["GLD"]["quantity"] == pytest.approx(3.0)
    answer = {"amount": 1000.0, "rows": [{"symbol": "GLD", "weight": 0.0, "volatility": 0.1}]}
    assert [(o["side"], o["quantity"]) for o in builder.orders(answer, have, NOW)] == [("sell", 3.0)]


def test_only_the_admin_key_sends_orders(world, monkeypatch):
    from routes.portfolio import router
    monkeypatch.setenv("TRADING_ADMIN_KEYS", "k1")
    monkeypatch.setattr(builder.clock, "now", lambda: NOW)
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    made = c.post("/portfolios", json={"name": "Mine", "request": ASKED})
    assert made.status_code == 200, made.text
    pid = made.json()["id"]
    assert c.post(f"/portfolios/{pid}/propose", json={"version": 1}).status_code == 401
    assert c.get(f"/portfolios/{pid}/orders").json()["sales"] == 0 and c.get(f"/portfolios/{pid}").json()["version"] == 1 and len(c.get("/portfolios").json()) == 1
    assert c.post("/portfolios/solve", json={**ASKED, "cap": 0.05}).status_code == 422 and c.get("/portfolios/999").status_code == 404
    assert c.delete(f"/portfolios/{pid}").json() == {"closed": True} and c.get("/portfolios").json() == []
    assert market.MARKET == "SPY"
