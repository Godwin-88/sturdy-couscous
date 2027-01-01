"""Learned corrections: five gates, theory whenever something is missing, and no way around them (plan SBR3, SBR4, SBR5, GDR6)."""

from datetime import date, datetime, timezone

import numpy as np
import pytest
from agent.agency import promotion
from agent.trading import controls, learned, live, market

RULE = {"use": "hedge_band", "correction": {"width": 0.7, "centre": 0.0},
        "range": {"volatility": [0.10, 0.60], "cost": [0.0005, 0.003], "exposure": [0.1, 2.0], "years": [0.0, 31 / 365], "sold": [1.0, 1.0]}}
GOOD = {"volatility": 0.2, "cost": 0.001, "exposure": 1.0, "years": 20 / 365, "sold": 1.0, "rate": 0.04}
DAY = date(2026, 10, 5)


def learnt(gain=0.002, rule=RULE, months=50_000):
    theory = [-1.0] * 12
    return {"rule": rule, "fingerprint": learned.fingerprint(rule), "card": {"learners": [rule["correction"]] * 12, "scores": [t + gain * (1 + 0.1 * i) for i, t in enumerate(theory)], "theory": theory, "months": months}}


def put(db, rid, stage, gains):
    with db.cursor() as cur:
        for i, g in enumerate(gains):
            cur.execute("INSERT INTO rule_days (rule_id, name, session, stage, gain, parts) VALUES (%s, 'SPY', %s, %s, %s, '{}')", (rid, market._sessions().add(DAY, i + (100 if stage == "paper" else 0)), stage, float(g)))


def passed(db, rid, *gates):
    for g in gates:
        with db.cursor() as cur:
            cur.execute("INSERT INTO rule_gates (rule_id, gate, request, decision, passed, who) VALUES (%s, %s, '{}', '{\"reason\": \"test\", \"bound\": 1}', TRUE, 'test')", (rid, g))


def test_the_first_gate_and_the_fingerprint(db):
    r = learned.register(db, learnt(), "test")
    assert r["stage"] == "replay" and r["gates"][0]["passed"]
    assert learned.register(db, learnt(), "test")["id"] == r["id"]
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM trial_log WHERE family = 'rule:hedge_band'")
        assert cur.fetchone()[0] == 2, "learning the same again is an attempt too"
    bad = {**RULE, "correction": {"width": 0.8, "centre": 0.0}}
    with pytest.raises(learned.Refused):
        learned.register(db, {**learnt(), "rule": bad}, "test")
    with pytest.raises(ValueError):
        learned.register(db, learnt(rule={**RULE, "correction": {"width": 5.0, "centre": 0.0}}), "test")
    worse = learned.register(db, learnt(gain=-0.001, rule=bad), "test")
    assert worse["stage"] == "stopped" and learned.newest(db, "hedge_band")["id"] == worse["id"]
    assert learned.correction(db, "SPY", GOOD, DAY)["by"] == "theory"


def test_it_acts_only_after_shadow_and_falls_back_at_once(db):
    rid = learned.register(db, learnt(), "test")["id"]
    ask = lambda **k: learned.correction(db, "SPY", {**GOOD, **k}, DAY)      # noqa: E731
    assert ask()["by"] == "theory"
    passed(db, rid, "replay")
    assert learned.state(db, rid)["stage"] == "shadow" and ask()["by"] == "theory"
    put(db, rid, "shadow", [5.0 + (i % 7) for i in range(59)])
    assert learned.advance(db, learned.state(db, rid), 1e5)["stage"] == "shadow", "59 sessions are not 60"
    with db.cursor() as cur:
        cur.execute("INSERT INTO rule_days (rule_id, name, session, stage, gain, parts) VALUES (%s, 'SPY', %s, 'shadow', 6.0, '{}')", (rid, market._sessions().add(DAY, 60)))
    assert learned.advance(db, learned.state(db, rid), 1e5)["stage"] == "paper"
    assert ask()["by"] == "learned" and ask()["width"] == 0.7
    # Missing or outside its training: theory in the same cycle.
    for k in ({"cost": None}, {"cost": 0.02}, {"volatility": 0.9}, {"sold": 0.0}, {"exposure": float("nan")}):
        a = ask(**k)
        assert a["by"] == "theory" and a["width"] == 1.0 and "theory" in a["reason"], k


def test_real_money_is_the_owners_and_a_breach_ends_it(db, monkeypatch):
    rid = learned.register(db, learnt(), "test")["id"]
    with pytest.raises(learned.Refused):
        learned.let_live(db, rid, "admin:x")
    passed(db, rid, "replay")
    rng = np.random.default_rng(1)
    put(db, rid, "shadow", list(rng.normal(20, 40, 60)))
    assert learned.advance(db, learned.state(db, rid), 1e5)["stage"] == "paper" and learned.plan(db, rid)["stop_at"] > 0
    put(db, rid, "paper", list(rng.normal(20, 40, 60)))
    r = learned.advance(db, learned.state(db, rid), 1e5)
    assert r["stage"] == "live" and not r["acts"], "passing on paper opens nothing by itself"
    monkeypatch.setattr(live, "live_allowed", lambda: True)
    assert learned.correction(db, "SPY", GOOD, DAY)["by"] == "theory"
    assert learned.let_live(db, rid, "admin:x")["acts"] and learned.correction(db, "SPY", GOOD, DAY)["by"] == "learned"
    learned.stop(db, rid, "the owner's wish", "admin:x")
    assert learned.correction(db, "SPY", GOOD, DAY)["by"] == "theory"
    # Each answer can be given again from what was kept.
    with db.cursor() as cur:
        cur.execute("SELECT id FROM rule_gates WHERE gate <> 'stopped' AND request <> '{}'")
        assert all(learned.replay(db, i)["identical"] for (i,) in cur.fetchall())


def test_a_fall_beyond_its_plan_stops_it_on_paper(db):
    rid = learned.register(db, learnt(), "test")["id"]
    passed(db, rid, "replay")
    put(db, rid, "shadow", list(np.random.default_rng(1).normal(20, 40, 60)))
    learned.advance(db, learned.state(db, rid), 1e5)
    put(db, rid, "paper", [10.0, 10.0, -learned.plan(db, rid)["stop_at"] * 1.1e5])
    r = learned.advance(db, learned.state(db, rid), 1e5)
    assert r["stage"] == "stopped" and "stops it" in r["gates"][-1]["decision"]["reason"]


def test_trials_on_paper_are_drawn_with_a_known_chance_and_judged_once(db, monkeypatch):
    rid = learned.register(db, learnt(), "test")["id"]
    controls.set_setting(db, "explore_share", 0.1, "admin:x", "let it try")
    assert controls.set_setting(db, "explore_share", 0.2, "admin:x", "too much") is not None
    got = [learned.correction(db, "SPY", GOOD, market._sessions().add(DAY, i)) for i in range(2000)]
    tried = [g for g in got if g["by"] == "learned"]
    assert abs(len(tried) / 2000 - 0.1) < 4 * (0.09 / 2000) ** 0.5 and all(g["chance"] == 0.1 for g in tried) and all(g["chance"] == 0.9 for g in got if g["by"] == "theory")
    # 2,100 settled choices, the learned side worth a little more.
    rng = np.random.default_rng(3)
    with db.cursor() as cur:
        for i in range(2300):
            new = i % 10 == 0
            cur.execute("INSERT INTO decision_steps (decision, step, policy, version, state, allowed, action, probability) VALUES ('t', %s, %s, '1', '{}', '[\"theory\", \"learned\"]', %s, %s) RETURNING id",
                        (i + 1, f"rule:{rid}", "learned" if new else "theory", 0.1 if new else 0.9))
            cur.execute("INSERT INTO decision_results (step_id, reward, parts) VALUES (%s, %s, '{}')", (cur.fetchone()[0], float(rng.normal(0.5 if new else 0.0, 1.0))))
    assert learned.advance(db, learned.state(db, rid), 1e5)["stage"] == "shadow"
    g = learned.state(db, rid)["gates"][-1]
    assert g["gate"] == "replay" and g["decision"]["n"] >= 200


def test_both_advices_are_followed_in_thought(db, monkeypatch):
    """Day one: 3,000 shares too many; theory goes to its edge, the rule to its narrower one. Day two: the price moves, and the gain is what the
    difference in shares earned, less its cost and the penalty, by hand."""
    rid = learned.register(db, learnt(), "test")["id"]
    passed(db, rid, "replay")
    when = lambda d: datetime(2026, 10, d, 19, 50, tzinfo=timezone.utc).timestamp()      # noqa: E731
    h = {"symbol": "SPY", "net_delta": 3000.0, "gamma": -40.0, "spot": 500.0, "inputs": GOOD}
    monkeypatch.setattr(learned.steps, "book", lambda conn, names: {"worth": 1000.0, "fees": 0.0})
    assert learned.follow(db, [h], when(5), 1e6, 10.0) == 1 and learned.follow(db, [h], when(5), 1e6, 10.0) == 0
    with db.cursor() as cur:
        cur.execute("SELECT gain, parts FROM rule_days")
        gain, p = cur.fetchone()
    assert gain is None and p["beside"]["learned"] < p["beside"]["theory"] < 0
    learned.follow(db, [{**h, "spot": 505.0}], when(6), 1e6, 10.0)
    with db.cursor() as cur:
        cur.execute("SELECT gain FROM rule_days WHERE session = '2026-10-06'")
        gain = cur.fetchone()[0]
    net = {s: p["beside"][s] * 5.0 - p["costs"][s] for s in ("theory", "learned")}
    want = [v - 0.5 * 10 / 1e6 * v * v for v in net.values()]
    assert gain == pytest.approx(want[1] - want[0])
    assert learned.follow(db, [h], when(7) - 3 * 3600, 1e6, 10.0) == 0, "only near the end of a session"


def test_a_failing_look_up_means_theory(monkeypatch):
    from agent.hedge_agent import HedgeAgent
    monkeypatch.setattr(learned, "correction", lambda *a: (_ for _ in ()).throw(RuntimeError("no database")))
    assert HedgeAgent()._correction("SPY", GOOD) is None


def test_deeper_learning_waits_for_its_condition(db):
    assert not learned.deep(db)["may"]
    rid = learned.register(db, learnt(), "test")["id"]
    with db.cursor() as cur:
        cur.execute("INSERT INTO rule_gates (rule_id, gate, request, decision, passed, who, at) VALUES (%s, 'shadow', '{}', '{}', TRUE, 'test', now() - interval '7 months')", (rid,))
        assert not learned.deep(db)["may"]
        cur.execute("INSERT INTO model_cards (source, at, request, card, admitted, engine) VALUES ('model:graph_net_variance', now(), '{}', '{}', TRUE, 'x')")
    assert learned.deep(db)["may"]


def test_a_network_that_lost_on_the_ladder_is_refused_and_keeps_its_weights(db):
    rng = np.random.default_rng(1)
    n = 600
    x = rng.standard_normal((n, 2))
    y = x[:, 0] + 0.8 * (np.abs(x[:, 1]) - 0.8) + 0.3 * rng.standard_normal(n)
    best = x[:, 0] + 0.8 * (np.abs(x[:, 1]) - 0.8)
    request = {"inputs": x.tolist(), "outcome": y.tolist(), "session": list(range(n)), "horizon": 1,
               "folds": [{"train": [0, a], "test": [a + 5, a + 155], "inside": best[:a].tolist(), "outside": best[a + 5:a + 155].tolist()} for a in (200, 400)]}
    won = {"steps": [{"of": "net", "over": "linear", "gain": 0.1, "error": 0.01, "passed": True}], "passed": True}
    lost = {"steps": [{"of": "net", "over": "linear", "gain": 0.001, "error": 0.01, "passed": False}], "passed": False}
    assert promotion.admit(db, "model:graph_net_variance", request, ladder=won, weights={"fingerprint": "f", "nets": []})["admitted"]
    card = promotion.admit(db, "model:graph_net_variance", request, ladder=lost, weights={"fingerprint": "f", "nets": []})
    assert not card["admitted"] and "net over linear" in card["why"][-1]
    assert promotion.may_record(db, ["model:graph_net_variance"]) == set()
    assert learned.net(db)["last"][0]["fingerprint"] == "f"
