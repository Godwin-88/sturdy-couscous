"""A research team that cannot look ahead, cannot hide an attempt and cannot trade (plan AIR6)."""

import ast
import json
from contextlib import nullcontext
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from agent import research_team as team
from agent.agency import promotion

ROOT = Path(__file__).resolve().parents[2]
AHEAD = ["lag(price, -5) / price - 1", "lag(price, -1) - price", "lag(high, -2) / low", "lag(volume, -1) / volume", "lag(mean_20, -5) / price", "price_next / price - 1", "next(price) / price",
         "lead(price, 5) / price - 1", "future_price / price", "outcome", "return_5d_ahead", "tomorrow / price", "price[5] / price", "price.shift(-5) / price", "shift(price, -5)", "lag(price, 0 - 5) / price",
         "lag(price, -21) / mean_50", "forward(price, 21)", "close_plus_1 / price", "lag(volatility_20, -3)"]


def make(n=900, names=12, skill=0.0, seed=0):
    rng, days = np.random.default_rng(seed), []
    d = date(2020, 1, 1)
    while len(days) < n:
        days += [d] if d.weekday() < 5 else []
        d += timedelta(1)
    frames, r = {}, rng.normal(0, 0.02, (n, names))
    for t in range(6, n):                                            # a part of last week's move comes back
        r[t] -= skill * r[t - 5:t].mean(0)
    for j in range(names):
        c = 100 * np.exp(np.cumsum(r[:, j]))
        frames[f"S{j}"] = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": rng.uniform(1e6, 2e6, n)}, index=days)
    at = list(range(260, n - 25, team.EVERY))
    out = {h: np.array([r[t + 1:t + 1 + h].sum(0) / (0.02 * h ** 0.5) for t in at]) for h in team.HORIZONS}
    return team.Study(frames, days, out, {"reversal_5d": team.scores("lag(price, 5) / price - 1", frames, at, days)}, 0.0002, at)


@pytest.fixture(scope="module")
def study():
    s = make(skill=0.5)
    s.separate = lambda h: 1e6            # length of history is tested on its own
    return s


def rule(text, sign=1, horizon=5, reason="because"):
    return {"rule": text, "sign": sign, "horizon": horizon, "reason": reason}


def test_a_planted_look_ahead_is_refused_twenty_times_of_twenty(study):
    assert len(AHEAD) == 20
    for text in AHEAD:
        with pytest.raises(team.Refused, match="looks ahead"):
            team.criticise(rule(text), study)


def test_a_score_does_not_move_when_later_days_do(study):
    text = "price / mean_20 - lag(price, 5) / price"
    cut = study.at[40]
    other = {k: f.copy() for k, f in study.frames.items()}
    for f in other.values():
        f.iloc[cut + 1:] *= 7.0
    a, b = (team.scores(text, x, study.at[:41], study.days) for x in (study.frames, other))
    assert np.isfinite(a).all() and (a == b).all()


def test_the_critic(study):
    with pytest.raises(team.Refused, match="copy of reversal_5d"):
        team.criticise(rule("2 * lag(price, 5) / price"), study)
    with pytest.raises(team.Refused, match="says nothing"):
        team.criticise(rule("price - price"), study)
    with pytest.raises(team.Refused, match="critic: no reason to expect it"):
        team.criticise(rule("deviation_20 / price", horizon=21), study, lambda p: "no reason to expect it")
    short = make(n=500)
    with pytest.raises(team.Refused, match="too short"):
        team.criticise(rule("deviation_20 / price"), short)
    dear = make()
    dear.separate, dear.cost = (lambda h: 1e6), 0.05
    with pytest.raises(team.Refused, match="trades cost"):
        team.criticise(rule("deviation_20 / price"), dear)


def test_the_tester_finds_what_was_planted_and_nothing_else(study):
    assert study.test(rule("lag(price, 5) / price"))["t"] > 3
    assert abs(make(seed=4).test(rule("lag(price, 5) / price"))["t"]) < 3


@pytest.mark.parametrize("text", ["I think you should buy.", "{\"rule\": 5}", json.dumps(rule("price", sign=2)), json.dumps(rule("price", horizon=7)), json.dumps({**rule("price"), "horizon": True}), "{broken"])
def test_only_the_fixed_form_is_read(text):
    with pytest.raises(team.Refused, match="not in the form"):
        team.read(text)


def test_a_hundred_proposals_are_a_hundred_attempts(db, study):
    def attempts():
        with db.cursor() as cur:
            cur.execute("SELECT count(*) FROM trial_log")
            return cur.fetchone()[0]
    before = attempts()
    answers = iter(["nonsense", json.dumps(rule("lag(price, -5)")), *[json.dumps(rule(f"deviation_{i} / price", horizon=21)) for i in range(5, 103)]])
    found = team.work("anything?", study, lambda s, t: next(answers), lambda: nullcontext(db), calls=100, team=False)
    assert attempts() == before + 100 and promotion.n_trials(db) >= 100
    assert found["weight"] == 0.0
    v = team.view(db)
    assert v["count"] == 100 and len(v["proposals"]) == 50 and v["examined"] is None and not team.allowed(db, "any")


def test_the_critics_words_cost_calls_and_can_only_refuse(db, study):
    asked = []
    def ask(system, text):
        asked.append("critic" if "critic" in system else "researcher")
        return "The sign is wrong." if asked[-1] == "critic" else json.dumps(rule("deviation_20 / price", horizon=21))
    assert team.work("q", study, ask, lambda: nullcontext(db), calls=6, team=True) is None and asked == ["researcher", "critic"] * 3
    assert team.view(db)["proposals"][0]["refused"] == "critic: The sign is wrong."


def test_the_team_stays_only_when_it_is_better():
    from evals.research_team import QUESTIONS, verdict
    assert len(set(QUESTIONS)) == 20
    assert verdict([1.0 + 0.1 * (i % 2) for i in range(20)], [0.5] * 20)["better"]
    assert not verdict([1.0] * 20, [1.0] * 20)["better"] and not verdict([9.0] * 5, [1.0] * 5)["better"]


def loads(f):
    """The platform's own files that a file names anywhere in it, also inside a function."""
    out = set()
    for x in ast.walk(ast.parse((ROOT / f).read_text())):
        if isinstance(x, ast.ImportFrom):
            base = Path(f).parents[x.level - 1] / (x.module or "").replace(".", "/") if x.level else Path((x.module or "").replace(".", "/"))
            paths = [base, *(base / a.name for a in x.names)]
        else:
            paths = [Path(a.name.replace(".", "/")) for a in x.names] if isinstance(x, ast.Import) else []
        out |= {str(c) for p in paths for c in (p.with_suffix(".py"), Path("agent") / p.with_suffix(".py")) if (ROOT / c).exists()}
    return out


def test_no_path_leads_from_the_team_to_an_order():
    """What it names, and what its formula language names in turn: nothing that sends, sizes or books an order."""
    allowed = {"agent/trading/formulas.py", "agent/trading/db.py", "agent/trading/quant.py", "common/connectors/llm.py"}
    assert loads("agent/research_team.py") == allowed
    barred = {"executor", "manual", "packages", "option_orders", "oms", "alpaca_client", "practice", "brokers", "builder", "risk_agent", "controls"}
    for f in [*allowed, *loads("agent/trading/formulas.py"), *loads("agent/trading/cases.py")]:
        assert not {Path(x).stem for x in loads(f) | {f}} & barred, f
    assert not any(w in (ROOT / "agent/research_team.py").read_text() for w in ("submit(", "place_order", "OrderIntent"))
