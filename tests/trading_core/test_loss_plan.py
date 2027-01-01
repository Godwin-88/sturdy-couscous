"""The loss plan: written before, tightened at any time, loosened only out of a loss, applied by the breaker (plan TUR4)."""

import random
from datetime import datetime, timedelta, timezone

import pytest
from agent.agency import combiner, config, promotion, store
from agent.trading import loss_plan, monitor
from db_roles import as_admin

T0 = datetime(2026, 1, 5, 21, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def clean(db):
    wipe(db, "signal_outcomes, strategy_status, strategy_promotions, risk_cases, loss_plans")


def wipe(db, tables):
    with as_admin(db), db.cursor() as cur:
        cur.execute(f"TRUNCATE {tables} RESTART IDENTITY")
    db.commit()


def bets(db, source, returns):
    """One resolved forecast every five sessions, without cost."""
    from agent.agency import sessions
    with db.cursor() as cur:
        for i, r in enumerate(returns):
            day = sessions.add(T0.date(), 5 * i)
            at = datetime(day.year, day.month, day.day, 15, tzinfo=timezone.utc)
            cur.execute("""INSERT INTO signal_outcomes (cycle_id, source, regime, ticker, score, horizon_days, created_at, due_at, session, due_session, scored, resolved_at, fwd_return, cost, won, entry_price)
                           VALUES (%s, %s, 'Trending', 'SPY', 1, 5, %s, %s, %s, %s, TRUE, %s, %s, 0, %s, 100)""", (f"c{i}", source, at, at + timedelta(days=7), day, sessions.add(day, 5), at + timedelta(days=7), r, r > 0))
    db.commit()


def test_the_suggestion_is_the_usual_and_the_bad_worst_fall():
    rng = random.Random(3)
    bets_ = [rng.gauss(0.003, 0.02) for _ in range(300)]
    p = loss_plan.suggest(bets_, 5)
    assert 0 < p["halve_at"] < p["stop_at"] < 1 and p["years"] == 3 and p == loss_plan.suggest(bets_, 5)
    falls = [r["loss_median"] for r in p["rows"]]
    assert falls == sorted(falls)                       # more time, deeper worst fall
    assert loss_plan.suggest(bets_[:59], 5) is None


def test_it_is_halved_then_stopped_with_a_case_each_time(db):
    bets(db, "trend", [0.02] * 5 + [-0.03] * 4)         # 11.5% under the top
    loss_plan.write(db, "trend", 0.10, 0.20, "from the test of today", "owner")
    st = loss_plan.state(db, "trend")
    assert st["fall"] == pytest.approx(1 - 0.97 ** 4) and st["size"] == 0.5
    out = monitor.strategies(db)
    assert out["held_back"][0]["size"] == 0.5 and not out["tripped"] and store.statuses(db).get("trend") is None
    wipe(db, "signal_outcomes")
    bets(db, "trend", [0.02] * 5 + [-0.03] * 8)
    out = monitor.strategies(db)
    assert out["tripped"][0]["strategy"] == "trend" and store.statuses(db)["trend"] == "shadow"
    assert promotion.replay(db, out["tripped"][0]["decision_id"])["identical"]
    with db.cursor() as cur:
        cur.execute("SELECT count(*), bool_and(urgent), min(times) FROM risk_cases WHERE kind = 'strategy' AND closed_at IS NULL")
        assert cur.fetchone()[:2] == (1, True)
    # Started again, it begins with a clean record: the old fall belongs to its earlier life.
    with db.cursor() as cur:
        cur.execute("UPDATE strategy_status SET status = 'paper', changed_at = '2026-12-30'")
    assert loss_plan.state(db, "trend")["size"] == 1.0


def test_a_plan_is_not_loosened_in_a_loss(db):
    loss_plan.write(db, "trend", 0.10, 0.20, "first plan", "owner")
    loss_plan.write(db, "trend", 0.12, 0.25, "no loss, so it may be wider", "owner")
    bets(db, "trend", [0.02] * 3 + [-0.02] * 3)
    with pytest.raises(loss_plan.Refused, match="not loosened"):
        loss_plan.write(db, "trend", 0.15, 0.25, "it will come back", "owner")
    with pytest.raises(loss_plan.Refused, match="not loosened"):
        loss_plan.write(db, "trend", 0.10, 0.30, "a little room", "owner")
    assert loss_plan.write(db, "trend", 0.08, 0.20, "tighter is always fine", "owner")["plan"]["halve_at"] == 0.08
    for halve, stop, why, text in ((0.2, 0.1, "upside down", "halved before"), (0.1, 1.2, "too much", "halved before"), (0.05, 0.1, " ", "say why")):
        with pytest.raises(loss_plan.Refused, match=text):
            loss_plan.write(db, "trend", halve, stop, why, "owner")


def test_no_real_money_without_a_plan(db, monkeypatch):
    monkeypatch.setattr(promotion._quant().alpha, "promotion", lambda req: {"approved": True, "reason": "passed", "checks": []})
    monkeypatch.setattr(promotion, "current_status", lambda *_: "paper")
    bets(db, "trend", [0.01] * 5)
    d = promotion.decide_and_apply(db, "trend", "live", "owner")
    assert not d["approved"] and "loss plan" in d["reason"] and promotion.replay(db, d["decision_id"])["identical"]
    loss_plan.write(db, "trend", 0.10, 0.20, "from the test of today", "owner")
    assert promotion.decide_and_apply(db, "trend", "live", "owner")["approved"]


def test_a_halved_source_shrinks_the_bet_by_its_share_in_it():
    ev = {"regime": {"estimate": 0.1, "n_eff": 1e6}, "timing": {"estimate": 0.1, "n_eff": 1e6}}
    signals = [{"ticker": "SPY", "strategy": s, "score": 0.8} for s in ("a", "b")]
    known = {"regime": "Trending", "evidence": {"a": ev, "b": ev}, "statuses": {}}
    usual, = combiner.build_ensemble(signals, **known)
    held, = combiner.build_ensemble(signals, sizes={"a": 0.5}, **known)
    assert "risk_weight" not in usual and held["risk_weight"] == pytest.approx(0.75) and held["score"] == usual["score"] and "loss plan" in held["rationale"]
    from agent.trading.quant import alpha
    size = [alpha.edge(1e6, 0.1, 0.02, 0.0001, config.EDGE_SPREAD, 0.25, w)["fraction"] for w in (None, 0.75)]
    assert size[1] == pytest.approx(0.75 * size[0])
