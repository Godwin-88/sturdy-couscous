"""Agency layer: evidence counted once, weight from proven skill, sizing on the proven edge.

Theory checked (see agent/agency and psychic-invention src/alpha/{evidence,edge}.rs):
- With no resolved outcomes no source has weight and nothing is bet; a coin flip gets
  no bet (sceptical prior, Think Bayes ch. 5 and 9).
- Equal and opposite forecasts cancel: no bet (Bates & Granger).
- Repeating a forecast all day changes nothing: one scored row per source, ticker and
  session, measured close to close over H sessions whenever the agent happens to run.
- A source that predicts returns earns weight; a noise source does not.
- Promotion is decided by the Rust gate, stored, and replays identically.
"""

import random
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from db_roles import as_admin

from agency import combiner, config, promotion, sessions, store
from trading import quant

T0 = datetime(2026, 1, 5, 16, 0, tzinfo=timezone.utc)  # Monday, 11:00 in New York


def day(k):
    """11:00 New York on the k-th session from T0."""
    return datetime.combine(sessions.add(T0.date(), k), T0.timetz())


def settled(k):
    return sessions.settled_at(sessions.add(T0.date(), k))


def series(closes, first=0):
    """Close series whose i-th value belongs to session `first + i`."""
    return pd.Series(closes, index=pd.DatetimeIndex([sessions.add(T0.date(), first + i) for i in range(len(closes))]))


def record(source, ic=0.3, n=2000.0, z=0.3, n_bets=2000.0):
    """Evidence of a source with a long record (as `store.evidence` returns it)."""
    ev = {"estimate": ic, "n_eff": n}
    return {source: {"regime": ev, "other": ev, "all": ev, "timing": {"estimate": z, "n_eff": n_bets}}}


PROVEN = {**record("momentum"), **record("value_mr"), **record("carry")}


def sig(strategy, ticker, score):
    return {"schema_version": 1, "cycle_id": "c", "timestamp": "t", "regime": "Trending",
            "strategy": strategy, "ticker": ticker, "venue": "alpaca", "venue_symbol": ticker,
            "asset_class": "equity", "direction": "buy" if score > 0 else "sell", "score": score}


def ensemble(signals, evidence=PROVEN, statuses=None, mode="paper", news=None):
    return combiner.build_ensemble(signals, "Trending", evidence=evidence, statuses=statuses or {},
                                   mode=mode, news_sentiment=news)


# ── Pure combiner ─────────────────────────────────────────────────────────────

def test_no_record_means_no_weight_and_no_bet():
    [e] = ensemble([sig("momentum", "SPY", 0.9)], evidence={})
    assert e["score"] == 0.0 and e["direction"] == "hold" and e["win_prob"] == 0.5
    assert e["evidence"] == {"n": 0.0, "z_bar": 0.0}
    assert "no proven skill" in e["rationale"] and "momentum +0.90" in e["rationale"]


def test_proven_source_passes_through_and_the_least_tested_one_sets_the_evidence():
    [e] = ensemble([sig("momentum", "SPY", 0.6)])
    assert e["score"] == pytest.approx(0.6, abs=1e-15) and e["direction"] == "buy"
    assert e["evidence"] == {"n": 2000.0, "z_bar": pytest.approx(0.3)}
    both = {**record("momentum"), **record("carry", n_bets=100.0)}
    [agree] = ensemble([sig("momentum", "SPY", 0.6), sig("carry", "SPY", 0.6)], evidence=both)
    # Never measured together: taken as .9 alike. At weights w the edge is Σw·Σwe/(wᵀRw), a little over one source's .3.
    w = [c["weight"] / sum(c["weight"] for c in agree["components"]) for c in agree["components"]]
    assert agree["evidence"]["n"] == 100.0 and agree["evidence"]["z_bar"] == pytest.approx(0.3 / (1 - 2 * 0.1 * w[0] * w[1]), rel=1e-9)
    alike = {**record("momentum"), **record("carry")}
    [split] = ensemble([sig("momentum", "SPY", 0.9), sig("carry", "SPY", -0.1)], evidence=alike)
    assert split["evidence"]["z_bar"] == pytest.approx(0.0, abs=1e-12)  # equal skill, opposite sides


def test_copies_of_a_source_count_once_and_independent_ones_add():
    """Plan DR6: three sources of one skill give ρ̄ = .9 until measured, √3 times one source when proven independent."""
    names = ["a", "b", "c"]
    known = {k: v for n in names for k, v in record(n, ic=0.05, z=0.05, n=1e6, n_bets=1e6).items()}
    sigs = [sig(n, "SPY", 0.6) for n in names]

    def edge(rho):
        pairs = None if rho is None else {"pairs": [{"a": x, "b": y, "rho": rho, "days": 1e12} for i, x in enumerate(names) for y in names[:i]]}
        [e] = combiner.build_ensemble(sigs, "Trending", evidence=known, statuses={}, alike=pairs)
        assert sum(c["weight"] for c in e["components"]) == pytest.approx(3 * 0.05, rel=1e-3) and e["score"] == pytest.approx(0.6)
        return e["evidence"]["z_bar"]

    assert edge(0.0) == pytest.approx(3 * 0.05, rel=1e-6) and edge(1.0) == edge(0.9)      # a matrix that cannot be inverted: .9
    assert edge(None) == edge(0.9) == pytest.approx(3 * 0.05 / (1 + 2 * 0.9), rel=1e-6)

def test_skill_in_a_regime_uses_the_other_regimes_as_its_prior_only():
    """Regression (D7): the regime's own outcomes were also in the pooled prior."""
    own = {"regime": {"estimate": 0.5, "n_eff": 625.0}, "other": {"estimate": 0.0, "n_eff": 0.0}}
    assert combiner.skill_for(own)["ic_post"] == pytest.approx(0.25)  # n = prior strength: half


def test_equal_and_opposite_sources_cancel_to_no_bet():
    [e] = ensemble([sig("momentum", "SPY", 0.5), sig("value_mr", "SPY", -0.5)])
    assert e["score"] == 0.0 and e["direction"] == "hold" and e["agreement"] == 0.0
    assert e["evidence"] == {"n": 0.0, "z_bar": 0.0}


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
    prices = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.01, 300))), index=pd.bdate_range(end="2026-12-30", periods=300))  # σ_d ≈ 1%
    monkeypatch.setattr(agent, "_adv", lambda t: 50_000_000.0)
    monkeypatch.setattr(agent, "get_portfolio_state", portfolio)
    monkeypatch.setattr(agent, "_names", lambda signals, positions: ({"SPY"}, {"SPY": "Broad market"}))
    monkeypatch.setattr(agent, "_fetch_recent_prices", lambda names: {"SPY": prices})
    monkeypatch.setattr(agent, "_marginal_var", lambda *a, **k: 0.0)
    [e] = ensemble([sig("momentum", "SPY", 0.7)])
    [unproven] = ensemble([sig("momentum", "SPY", 0.7)], evidence={})
    assert asyncio.run(agent.run(signals=[{**unproven, "direction": "buy"}], cycle_id="c1")) == []
    orders = asyncio.run(agent.run(signals=[e], cycle_id="c1"))
    assert len(orders) == 1
    o = orders[0]
    assert o["rationale"] == e["rationale"] and o["win_prob"] == pytest.approx(e["win_prob"])
    assert o["confidence"] > 0.95 and o["expected_edge"] > 0 and o["round_trip_cost"] > 0
    assert 0 < o["kelly_fraction"] <= risk_agent.MAX_POSITION_PCT
    assert o["notional_usd"] == pytest.approx(100_000 * o["kelly_fraction"], rel=1e-3)


@pytest.mark.parametrize("broken", [{"evidence": None}, {"evidence": {"n": float("nan"), "z_bar": 0.5}}])
def test_missing_or_broken_evidence_is_no_bet(broken, monkeypatch):
    import risk_agent

    agent = risk_agent.RiskAgent.__new__(risk_agent.RiskAgent)
    agent.last_returns_history = {"SPY": [0.01, -0.01] * 30}
    monkeypatch.setattr(agent, "_adv", lambda t: 5e7)
    good = {"ticker": "SPY", "direction": "buy", "evidence": {"n": 5000.0, "z_bar": 0.5}}
    assert agent._edge(good, 1e5, 100.0, 0.2)[0]["fraction"] > 0
    assert agent._edge({**good, **broken}, 1e5, 100.0, 0.2)[0]["fraction"] == 0
    agent.last_returns_history = {}
    edge, cost = agent._edge(good, 1e5, 100.0, 0.2)
    assert edge["fraction"] == 0 and edge["reason"] == "no volatility estimate" and cost is None


# ── Outcome loop on Postgres ─────────────────────────────────────────────────

@pytest.fixture
def agency_db(db):
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE signal_outcomes, strategy_status, strategy_promotions RESTART IDENTITY")
    db.commit()
    return db


def _simulate(conn, cycles, rng, tickers=("SPY", "QQQ", "XLF", "GLD")):
    """One forecast a session, one session ahead: 'good' predicts the return, 'noise' does not."""
    px = {t: [100.0] for t in tickers}
    for k in range(cycles):
        nxt = {t: rng.gauss(0, 0.01) for t in tickers}
        raw = []
        for t in tickers:
            raw.append(("good", t, max(-1.0, min(1.0, nxt[t] * 60 + rng.gauss(0, 0.2))) or 0.01))
            raw.append(("noise", t, rng.uniform(-1, 1) or 0.01))
            px[t].append(px[t][-1] * (1 + nxt[t]))
        store.record_predictions(conn, f"cyc{k}", "Trending", day(k), raw, [], lambda t: 100.0, horizon_days=1)
    # The price history starts 25 sessions earlier, so each forecast has a volatility.
    hist = {t: [100.0 * (1.01 if i % 2 else 1.0) for i in range(25)] + v for t, v in px.items()}
    store.resolve_due(conn, settled(cycles), lambda t: series(hist[t], first=-25))
    conn.commit()


def test_outcome_loop_learns_which_source_has_skill(agency_db):
    _simulate(agency_db, 200, random.Random(42))
    ev = store.evidence(agency_db, ["good", "noise"], "Trending", settled(200), horizon_days=1)
    assert ev["good"]["regime"]["estimate"] > 0.5 and ev["good"]["other"]["n_eff"] == 0
    noise = ev["noise"]["regime"]
    assert abs(noise["estimate"]) < 4 / noise["n_eff"] ** 0.5  # false-alarm rate ≈ 6e-5
    good = combiner.skill_for(ev["good"])
    assert good["weight"] > 0.1 and good["prob_positive"] > 0.95
    assert combiner.skill_for(ev["noise"])["weight"] == 0.0
    [e] = ensemble([sig("good", "SPY", 0.5), sig("noise", "SPY", -0.5)], evidence=ev)
    assert e["score"] == pytest.approx(0.5) and e["direction"] == "buy" and e["evidence"]["z_bar"] > 0.3


def test_repeating_a_forecast_all_day_changes_nothing(agency_db):
    """DR1: 78 cycles in a session are one piece of evidence, the first in market hours."""
    for k in range(30):
        early = day(k) - timedelta(hours=2)  # 09:00 New York, before the open
        store.record_predictions(agency_db, f"pre{k}", "Trending", early, [("m", "SPY", -0.9)], [], lambda t: 100.0)
        for c in range(78):
            store.record_predictions(agency_db, f"d{k}c{c}", "Trending", day(k) + timedelta(minutes=c),
                                     [("m", "SPY", (0.5 if k % 3 else -0.5) + c / 1000)], [], lambda t: 100.0)
    closes = [100.0 + (i * 7) % 11 for i in range(40)]
    assert store.resolve_due(agency_db, settled(35), lambda t: series(closes)) == 30
    with agency_db.cursor() as cur:
        cur.execute("SELECT COUNT(*), COUNT(*) FILTER (WHERE scored), MIN(ABS(score)) FILTER (WHERE scored), "
                    "MAX(ABS(score)) FILTER (WHERE scored) FROM signal_outcomes")
        assert cur.fetchone() == (30 * 79, 30, 0.5, 0.5)
    e = store.evidence(agency_db, ["m"], "Trending", settled(35))["m"]["all"]
    assert e["n_obs"] == 30 and e["n_eff"] <= 30


def test_outcome_runs_close_to_close_over_sessions_and_a_late_run_agrees(agency_db):
    raw = [("m", "SPY", 0.5), ("m", "QQQ", -0.5), ("m", "XLF", 0.5)]
    # Recorded Wednesday 14 January; Monday the 19th is a holiday, so 5 sessions end on the 22nd.
    now = datetime(2026, 1, 14, 16, 0, tzinfo=timezone.utc)
    store.record_predictions(agency_db, "c", "Trending", now, raw, [], lambda t: 55.0, horizon_days=5)
    k = sessions.number(now.date()) - sessions.number(T0.date())
    assert sessions.add(T0.date(), k + 5).isoformat() == "2026-01-22"
    closes = {"SPY": series([100.0] * (k + 5) + [101.0, 150.0, 160.0]),  # what follows must not matter
              "QQQ": series([100.0] * (k + 5) + [99.0, 50.0, 40.0]),
              "XLF": series([100.0] * (k + 5))}                          # no close on the due session
    assert store.resolve_due(agency_db, settled(k + 5) - timedelta(minutes=1), closes.get) == 0
    assert store.resolve_due(agency_db, settled(k + 12), closes.get) == 2  # agent was stopped for a week
    with agency_db.cursor() as cur:
        cur.execute("SELECT ticker, won, fwd_return FROM signal_outcomes WHERE resolved_at IS NOT NULL ORDER BY ticker")
        assert cur.fetchall() == [("QQQ", True, pytest.approx(-0.01)), ("SPY", True, pytest.approx(0.01))]
    # Two instruments in one session are one bet; no cost was recorded, so the legacy charge applies.
    assert store.track_record(agency_db, "m") == [pytest.approx(0.01 - config.LEGACY_ROUND_TRIP_COST)]


def test_track_record_holds_independent_bets_only(agency_db):
    """Ten daily forecasts with a 5-session horizon are two separate bets, not ten."""
    for k in range(10):
        store.record_predictions(agency_db, f"c{k}", "Trending", day(k), [("m", "SPY", 0.5)], [],
                                 lambda t: 100.0, horizon_days=5, cost=lambda tk, px, z: 0.004)
    closes = [100.0 * 1.01 ** i for i in range(16)]
    assert store.resolve_due(agency_db, settled(15), lambda t: series(closes)) == 10
    assert store.track_record(agency_db, "m") == [pytest.approx(1.01 ** 5 - 1 - 0.004)] * 2
    with agency_db.cursor() as cur:
        cur.execute("SELECT DISTINCT won, cost FROM signal_outcomes")
        assert cur.fetchall() == [(True, 0.004)]  # direction is gross, money is net


def test_rows_from_before_sessions_are_adopted_once(agency_db):
    """Rows recorded by the old agent: repeats dropped, holidays respected, early outcomes remeasured."""
    with agency_db.cursor() as cur:
        for i, at in enumerate(["2026-12-30 13:00+00", "2026-12-30 15:00+00", "2026-12-30 15:10+00",
                                "2026-12-31 02:00+00"]):
            cur.execute("""INSERT INTO signal_outcomes (cycle_id, source, regime, ticker, score, horizon_days,
                              entry_price, created_at, due_at, resolved_at, fwd_return, exit_price)
                           VALUES (%s, 'm', 'Trending', 'SPY', 0.5, 5, 100, %s, '2027-01-04', '2027-01-04', 0.5, 150)""",
                        (f"old{i}", at))
    assert store.adopt_legacy(agency_db) == 4 and store.adopt_legacy(agency_db) == 0
    with agency_db.cursor() as cur:
        cur.execute("SELECT cycle_id, session::text, due_session::text, fwd_return FROM signal_outcomes WHERE scored")
        assert cur.fetchall() == [("old1", "2026-12-30", "2027-01-07", None)]


def test_session_calendar():
    from datetime import date

    closed = ["2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03",
              "2026-09-07", "2026-11-26", "2026-12-25"]  # NYSE's published 2026 holidays
    days = pd.bdate_range("2026-01-01", "2026-12-31")
    assert [d.date().isoformat() for d in days if not sessions.is_session(d.date())] == closed
    assert sessions.is_session(date(2021, 12, 31))  # 1 January 2022 was a Saturday: not moved
    assert sessions.number(date(2027, 1, 7)) - sessions.number(date(2026, 12, 30)) == 5


def test_edge_smaller_than_cost_is_a_losing_track_record(agency_db):
    """A source right 60% of the time on ±0.3% moves earns 0.06% gross per call,
    less than a 0.2% round trip: net mean must be negative."""
    rng = random.Random(3)
    closes = [100.0]
    for k in range(200):
        closes.append(closes[-1] * (1.003 if rng.random() < 0.6 else 0.997))
        store.record_predictions(agency_db, f"c{k}", "Trending", day(k), [("tiny", "SPY", 0.5)], [],
                                 lambda t: 100.0, horizon_days=1, cost=lambda tk, px, z: 0.002)
    store.resolve_due(agency_db, settled(200), lambda t: series(closes))
    r = store.track_record(agency_db, "tiny")
    assert len(r) == 200 and sum(r) / len(r) < 0


def test_unadjusted_split_is_excluded_from_skill_and_track_record(agency_db):
    """Regression for data quality: a 2-for-1 split read as a −50% return would
    score a correct long as a catastrophic loss."""
    store.record_predictions(agency_db, "c", "Trending", T0, [("m", "SPY", 0.5), ("m", "QQQ", 0.5)], [],
                             lambda t: 100.0, horizon_days=5)
    px = {"SPY": series([100.0] * 5 + [50.4]), "QQQ": series([100.0] * 5 + [101.0])}  # SPY split, unadjusted
    assert store.resolve_due(agency_db, settled(5), px.get) == 2
    with agency_db.cursor() as cur:
        cur.execute("SELECT ticker, excluded, won FROM signal_outcomes ORDER BY ticker")
        rows = cur.fetchall()
    assert rows[0][0] == "QQQ" and rows[0][1] is None
    assert rows[1][0] == "SPY" and "split" in rows[1][1] and rows[1][2] is None
    assert len(store.track_record(agency_db, "m")) == 1
    assert store.evidence(agency_db, ["m"], "Trending", settled(5))["m"]["all"]["n_obs"] == 1


def test_calibration_report_compares_forecast_with_outcome(agency_db):
    for k in range(400):
        e = {"ticker": "SPY", "score": 0.9, "win_prob": 0.7}
        store.record_predictions(agency_db, f"e{k}", "Trending", day(k), [], [e], lambda t: 100.0, horizon_days=1)
    with agency_db.cursor() as cur:
        cur.execute("UPDATE signal_outcomes SET resolved_at = due_at, fwd_return = 0, won = (id % 5 = 0)")
    rep = store.calibration_report(agency_db)
    assert rep["n"] == 400 and rep["reliability"] > 0.1  # 0.7 forecast vs ~0.2 observed


def test_promotion_is_gated_stored_and_replayable(agency_db):
    rng = random.Random(7)
    _simulate(agency_db, 200, rng)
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


# ── Rare large losses (plan TFR4) and the owner's half-life ─────────────────


def test_rare_large_losses_take_the_weight_away():
    """Steady gains with a rare large loss look like skill until the loss comes."""
    ev = record("momentum")["momentum"]
    assert combiner.skill_for(ev)["weight"] > 0
    for tail, traded in (({"applies": True, "mean": None}, False), ({"applies": True, "mean": -0.01}, False),
                         ({"applies": True, "mean": 0.01}, True), ({"applies": False, "mean": None}, True)):
        w = combiner.skill_for({**ev, "tail": tail})["weight"]
        assert (w > 0) is traded, tail


def test_the_owners_half_life_is_used(agency_db):
    from trading import controls

    assert store._half_life(agency_db) == config.HALF_LIFE
    controls.set_setting(agency_db, "evidence_half_life", 60, "admin:me", "faster markets")
    assert store._half_life(agency_db) == 60


def test_promotion_requests_carry_the_tail_rules_and_the_first_pass(agency_db, monkeypatch):
    import json

    monkeypatch.setattr(config, "OPTION_SELLERS", frozenset({"momentum"}))
    req = promotion.build_request(agency_db, "momentum", "paper")
    assert (req["rules"], req["sells_options"], req["first_pass_at"]) == (2, True, None)
    with agency_db.cursor() as cur:
        for n, first in ((260, True), (300, True)):
            cur.execute("INSERT INTO strategy_promotions (strategy, current_status, requested, approved, request, decision, "
                        "reason, engine_version, requested_by) "
                        "VALUES ('momentum','shadow','paper',false,%s,%s,'t','t','t')",
                        (json.dumps({"returns": [0.01] * n}), json.dumps({"rare_loss": {"first_pass": first}})))
    assert promotion.build_request(agency_db, "momentum", "paper")["first_pass_at"] == 260
