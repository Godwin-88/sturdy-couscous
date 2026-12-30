"""Agency layer: skill-weighted ensemble, calibrated sizing, outcome loop, promotion.

Theory checked (see agent/agency and psychic-invention src/alpha):
- With no history a single proven-class source passes through unchanged and the
  calibrated P(win) equals the engine's prior map, so sizing is what it was.
- Equal and opposite forecasts cancel: no bet (Bates & Granger; Kelly at zero edge).
- An unproven source (headline sentiment, prior IC 0) cannot move a bet until its
  outcomes show skill; a source whose status is not tradable has weight 0.
- The outcome loop raises the weight of a source that predicts returns and leaves a
  noise source near zero (IC within ~4/√n of 0).
- Promotion is decided by the Rust gate, stored, and replays identically.
"""

import random
from datetime import datetime, timedelta, timezone

import pytest

from agency import combiner, config, promotion, store
from trading import quant

T0 = datetime(2026, 1, 5, 21, 0, tzinfo=timezone.utc)


def sig(strategy, ticker, score):
    return {"schema_version": 1, "cycle_id": "c", "timestamp": "t", "regime": "Trending",
            "strategy": strategy, "ticker": ticker, "venue": "alpaca", "venue_symbol": ticker,
            "asset_class": "equity", "direction": "buy" if score > 0 else "sell", "score": score}


def ensemble(signals, states=None, buckets=None, statuses=None, mode="paper", news=None):
    return combiner.build_ensemble(signals, "Trending", skill_states=states or {},
                                   calibration_buckets=buckets or [], statuses=statuses or {},
                                   mode=mode, news_sentiment=news)


def kelly(score, win_prob=None):
    return quant.size_position(score, 1.0, 1.0, max_position_pct=1.0, min_quantity=0.0,
                               win_prob=win_prob).kelly_fraction


# ── Pure combiner ─────────────────────────────────────────────────────────────

def test_single_source_without_history_sizes_exactly_as_before():
    [e] = ensemble([sig("momentum", "SPY", 0.6)])
    assert e["score"] == pytest.approx(0.6, abs=1e-15) and e["direction"] == "buy"
    assert kelly(e["score"], e["win_prob"]) == pytest.approx(kelly(0.6), abs=1e-12)
    assert "momentum +0.60" in e["rationale"]


def test_equal_and_opposite_sources_cancel_to_no_bet():
    [e] = ensemble([sig("momentum", "SPY", 0.5), sig("value_mr", "SPY", -0.5)])
    assert e["score"] == 0.0 and e["direction"] == "hold" and e["agreement"] == 0.0
    assert kelly(e["score"], e["win_prob"]) == 0.0


def test_unproven_sentiment_cannot_move_the_bet():
    [base] = ensemble([sig("momentum", "SPY", 0.4)])
    [with_news] = ensemble([sig("momentum", "SPY", 0.4)], news={"SPY": -0.9, "QQQ": 0.9})
    assert with_news["score"] == base["score"]
    news = next(c for c in with_news["components"] if c["source"] == "news_sentiment")
    assert news["weight"] == 0.0 and "no proven skill" in with_news["rationale"]
    assert len(ensemble([sig("momentum", "SPY", 0.4)], news={"QQQ": 0.9})) == 1  # news alone never opens a bet


def test_status_gates_weight_by_mode():
    sigs = [sig("momentum", "SPY", 0.6), sig("carry", "SPY", -0.6)]
    [paper] = ensemble(sigs, statuses={"carry": "shadow"})
    assert paper["score"] == pytest.approx(0.6)  # shadow strategy is recorded, not traded
    [live] = ensemble(sigs, statuses={"momentum": "live", "carry": "paper"}, mode="live")
    assert live["score"] == pytest.approx(0.6)
    [none] = ensemble(sigs, statuses={"momentum": "paper", "carry": "paper"}, mode="live")
    assert none["score"] == 0.0 and none["direction"] == "hold"


def test_macro_overlay_cuts_size_through_risk_weight():
    from orchestrator import Orchestrator

    o = Orchestrator.__new__(Orchestrator)
    [e] = o._apply_macro_overlay(ensemble([sig("momentum", "SPY", 0.8)]), {"FOMC": -0.5})
    assert e["risk_weight"] == 0.5
    full = quant.size_position(0.8, 1.0, 1.0, max_position_pct=1.0, min_quantity=0.0).kelly_fraction
    cut = quant.size_position(0.8, 1.0, 1.0, risk_weight=0.5, max_position_pct=1.0,
                              min_quantity=0.0).kelly_fraction
    assert cut == pytest.approx(0.5 * full)


# ── RiskAgent regression ─────────────────────────────────────────────────────

def test_risk_agent_orders_pass_schema_validation(monkeypatch):
    """Regression: validating the whole order dict (signal fields included) against the
    approved-order schema (additionalProperties=false) rejected every order."""
    import asyncio

    import pandas as pd
    import risk_agent

    agent = risk_agent.RiskAgent.__new__(risk_agent.RiskAgent)
    agent.last_returns_history = {}

    async def portfolio():
        return {"nav": 100_000.0, "positions": {}}

    import numpy as np

    rng = np.random.default_rng(7)
    prices = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.01, 90))))  # σ_d ≈ 1%
    monkeypatch.setattr(agent, "_adv", lambda t: 50_000_000.0)
    monkeypatch.setattr(agent, "get_portfolio_state", portfolio)
    monkeypatch.setattr(agent, "_fetch_recent_prices", lambda: {"SPY": prices})
    monkeypatch.setattr(agent, "_marginal_var", lambda *a, **k: 0.0)
    [e] = ensemble([sig("momentum", "SPY", 0.7)])
    orders = asyncio.run(agent.run(signals=[e], cycle_id="c1"))
    assert len(orders) == 1
    o = orders[0]
    assert o["rationale"] == e["rationale"] and o["win_prob"] == e["win_prob"]
    # Sized net of costs (Rust size_with_costs); below the cost-free Kelly, never above.
    assert 0 < o["kelly_fraction"] <= round(kelly(0.7, e["win_prob"]), 4)
    assert o["round_trip_cost"] > 0


# ── Outcome loop on Postgres ─────────────────────────────────────────────────

@pytest.fixture
def agency_db(db):
    with db.cursor() as cur:
        cur.execute("TRUNCATE signal_outcomes, strategy_status, strategy_promotions RESTART IDENTITY")
    db.commit()
    return db


def _simulate(conn, cycles, rng, tickers=("SPY", "QQQ", "XLF", "GLD")):
    """Each cycle: 'good' predicts the next return (score ∝ return), 'noise' does not."""
    px = {t: 100.0 for t in tickers}
    for k in range(cycles):
        now = T0 + timedelta(days=k)
        nxt = {t: rng.gauss(0, 0.01) for t in tickers}
        raw = []
        for t in tickers:
            raw.append(("good", t, max(-1.0, min(1.0, nxt[t] * 60 + rng.gauss(0, 0.2))) or 0.01))
            raw.append(("noise", t, rng.uniform(-1, 1) or 0.01))
        store.record_predictions(conn, f"cyc{k}", "Trending", now, raw, [], lambda t: px[t], horizon_days=1)
        for t in tickers:
            px[t] *= 1 + nxt[t]
        store.resolve_due(conn, now + timedelta(days=1), lambda t: px[t])
    conn.commit()


def test_outcome_loop_learns_which_source_has_skill(agency_db):
    rng = random.Random(42)
    _simulate(agency_db, 120, rng)
    states = store.skill_states(agency_db, ["good", "noise"], "Trending")
    good = combiner.skill_for("good", "Trending", states)
    noise = combiner.skill_for("noise", "Trending", states)
    assert good["ic_hat"] > 0.5 and good["weight"] > 0.2
    assert abs(noise["ic_hat"]) < 4 / (noise["n_eff"] ** 0.5)  # false-alarm rate ≈ 6e-5
    assert good["weight"] > 5 * noise["weight"]
    [e] = ensemble([sig("good", "SPY", 0.5), sig("noise", "SPY", -0.5)], states=states)
    assert e["score"] > 0.3 and e["direction"] == "buy"


def test_resolution_scores_direction_and_waits_for_price(agency_db):
    raw = [("m", "SPY", 0.5), ("m", "QQQ", -0.5), ("m", "XLF", 0.5)]
    store.record_predictions(agency_db, "c", "Trending", T0, raw, [], lambda t: 100.0, horizon_days=5)
    assert store.resolve_due(agency_db, T0 + timedelta(days=4), lambda t: 101.0) == 0  # not due
    px = {"SPY": 101.0, "QQQ": 99.0, "XLF": None}
    assert store.resolve_due(agency_db, T0 + timedelta(days=5), px.get) == 2  # XLF stays open
    with agency_db.cursor() as cur:
        cur.execute("SELECT ticker, won, fwd_return FROM signal_outcomes "
                    "WHERE resolved_at IS NOT NULL ORDER BY ticker")
        assert cur.fetchall() == [("QQQ", True, pytest.approx(-0.01)), ("SPY", True, pytest.approx(0.01))]
    # Net of costs: no cost was recorded, so the legacy charge applies.
    net = 0.01 - config.LEGACY_ROUND_TRIP_COST
    assert store.track_record(agency_db, "m") == [pytest.approx(net), pytest.approx(net)]


def test_track_record_is_net_of_the_recorded_cost_and_skill_is_gross(agency_db):
    raw = [("m", "SPY", 0.5)]
    store.record_predictions(agency_db, "c", "Trending", T0, raw, [], lambda t: 100.0, horizon_days=5,
                             cost=lambda tk, px, z: 0.004)
    store.resolve_due(agency_db, T0 + timedelta(days=5), lambda t: 101.0)
    assert store.track_record(agency_db, "m") == [pytest.approx(0.01 - 0.004)]
    with agency_db.cursor() as cur:
        cur.execute("SELECT won, fwd_return, cost FROM signal_outcomes")
        assert cur.fetchone() == (True, pytest.approx(0.01), pytest.approx(0.004))  # direction gross


def test_edge_smaller_than_cost_is_a_losing_track_record(agency_db):
    """A source right 60% of the time on ±0.3% moves earns 0.06% gross per call,
    less than a 0.2% round trip: net mean must be negative."""
    rng = __import__("random").Random(3)
    for k in range(200):
        win = rng.random() < 0.6
        store.record_predictions(agency_db, f"c{k}", "Trending", T0, [("tiny", "SPY", 0.5)], [],
                                 lambda t: 100.0, horizon_days=1, cost=lambda tk, px, z: 0.002)
        store.resolve_due(agency_db, T0 + timedelta(days=1), lambda t, w=win: 100.3 if w else 99.7)
    r = store.track_record(agency_db, "tiny")
    assert len(r) == 200 and sum(r) / len(r) < 0


def test_unadjusted_split_is_excluded_from_skill_and_track_record(agency_db):
    """Regression for data quality: a 2-for-1 split read as a −50% return would
    score a correct long as a catastrophic loss."""
    store.record_predictions(agency_db, "c", "Trending", T0, [("m", "SPY", 0.5), ("m", "QQQ", 0.5)], [],
                             lambda t: 100.0, horizon_days=5)
    px = {"SPY": 50.4, "QQQ": 101.0}  # SPY split 2-for-1, unadjusted
    assert store.resolve_due(agency_db, T0 + timedelta(days=5), px.get) == 2
    with agency_db.cursor() as cur:
        cur.execute("SELECT ticker, excluded, won FROM signal_outcomes ORDER BY ticker")
        rows = cur.fetchall()
    assert rows[0][0] == "QQQ" and rows[0][1] is None
    assert rows[1][0] == "SPY" and "split" in rows[1][1] and rows[1][2] is None
    assert len(store.track_record(agency_db, "m")) == 1
    states = store.skill_states(agency_db, ["m"], "Trending")
    assert states[("m", "*")] is not None


def test_calibration_learns_from_ensemble_outcomes(agency_db):
    # Ensemble bets at |score| ≈ 0.9 that win only 20% of the time: P(win) must fall
    # below breakeven and the sizer must stop betting.
    for k in range(400):
        e = {"ticker": "SPY", "score": 0.9, "win_prob": 0.7}
        store.record_predictions(agency_db, f"e{k}", "Trending", T0, [], [e], lambda t: 100.0, horizon_days=1)
    with agency_db.cursor() as cur:
        cur.execute("UPDATE signal_outcomes SET resolved_at = due_at, fwd_return = 0, won = (id % 5 = 0)")
    buckets = store.calibration_buckets(agency_db)
    assert sum(b["n"] for b in buckets) == 400
    [e] = ensemble([sig("momentum", "SPY", 0.9)], buckets=buckets)
    assert e["win_prob"] < 1 / (1 + config.PAYOFF_ODDS)
    assert kelly(e["score"], e["win_prob"]) == 0.0
    rep = store.calibration_report(agency_db)
    assert rep["n"] == 400 and rep["reliability"] > 0.1  # 0.7 forecast vs ~0.2 observed


def test_promotion_is_gated_stored_and_replayable(agency_db):
    rng = random.Random(7)
    _simulate(agency_db, 120, rng)
    d = promotion.decide_and_apply(agency_db, "good", "paper", "test")
    assert d["approved"], d["reason"]
    assert promotion.current_status(agency_db, "good") == "paper"
    assert promotion.n_trials(agency_db) == 2
    bad = promotion.decide_and_apply(agency_db, "noise", "live", "test")
    assert not bad["approved"]  # one step at a time, and no edge
    agency_db.commit()
    r = promotion.replay(agency_db, d["decision_id"])
    assert r["identical"]
    assert promotion.decide_and_apply(agency_db, "good", "shadow", "test")["approved"]
    assert promotion.current_status(agency_db, "good") == "shadow"
    names = {s["strategy"]: s for s in promotion.summary(agency_db)}
    assert names["good"]["skill"]["weight"] > names["noise"]["skill"]["weight"]


def test_strategy_api(agency_db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from routes.trading import router

    monkeypatch.setenv("TRADING_ADMIN_KEYS", "k1")
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    _simulate(agency_db, 60, random.Random(3))
    assert c.post("/trading/strategies/good/promote", json={"requested": "paper"}).status_code == 401
    assert c.post("/trading/strategies/ensemble/promote", json={"requested": "paper"},
                  headers={"X-Admin-Key": "k1"}).status_code == 400
    r = c.post("/trading/strategies/good/promote", json={"requested": "paper"}, headers={"X-Admin-Key": "k1"})
    assert r.status_code == 200 and "approved" in r.json()
    rows = c.get("/trading/strategies").json()
    assert {x["strategy"] for x in rows} >= {"good", "noise"}
    assert c.get(f"/trading/strategies/promotions/{r.json()['decision_id']}/replay").json()["identical"]
    assert "report" in c.get("/trading/calibration").json()
