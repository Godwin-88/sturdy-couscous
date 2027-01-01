"""The market's state and direction, how strategies take part, and position sizes."""
import os
import sys

# The agent modules import `from alpaca_data import provider` — resolve the
# bare module name by adding /app/agent (mirrors how the agent process runs)。
_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)
_AGENT = os.path.join(_REPO, "agent")
if _AGENT not in sys.path:
    sys.path.insert(0, _AGENT)
del os, sys, _REPO, _AGENT

import asyncio

import numpy as np
import pandas as pd
import pytest

from agent.regime_agent import RegimeAgent, direction
from agent.signal_agent import NoSignal, SignalAgent
from agent.risk_agent import RiskAgent


def _closes(r):
    return pd.Series(100 * np.exp(np.cumsum(r)), index=pd.bdate_range("2024-01-01", periods=len(r)))


def test_direction_is_a_label_apart_from_the_state():
    assert direction(_closes(np.full(150, 0.001)))[0] == "Neutral"                     # too short to say
    noise = np.random.default_rng(3).normal(0, 0.01, 300)
    trend = _closes(np.r_[noise[:200], np.full(100, 0.004)])
    assert direction(trend)[0] == "Trending"
    swing = _closes(np.diff(0.02 * np.sin(np.arange(301) * 1.9)))                      # goes nowhere: each move is undone
    assert direction(swing)[0] == "MeanReverting"


def test_random_walks_are_not_called_mean_reverting():
    """The limit of .9 for the variance ratio did so for 4 of 10 random walks. Against walks with the same wild days it is at most
    1 in 20 (plan HMR4); above 12 of 120 by chance once in 200."""
    g = np.random.default_rng(5)
    said = [direction(_closes(g.normal(0, 0.008, 290) * np.where(np.arange(290) % 97 < 20, 2.5, 1.0)))[0] for _ in range(120)]
    assert said.count("MeanReverting") <= 12


def test_value_says_nothing_without_proof_of_turning_back():
    a = SignalAgent.__new__(SignalAgent)
    walk = _closes(np.random.default_rng(3).normal(0, 0.01, 400))
    assert a._value_mr_signal(pd.DataFrame({"XLF": walk}), "XLF", 0.35)["score"] == 0.0
    swing = _closes(np.diff(0.04 * np.sin(np.arange(401) * 1.9)))
    assert a._value_mr_signal(pd.DataFrame({"XLF": swing}), "XLF", 0.35)["score"] != 0.0
    with pytest.raises(NoSignal):
        a._value_mr_signal(pd.DataFrame({"XLF": walk[:240]}), "XLF", 0.35)


class _Graph:
    def __init__(self, rows): self.rows = rows
    def execute_and_fetch(self, query, p): return [r for r in self.rows if r["regime"] in p["names"]]


def test_strategies_take_part_with_the_probability_of_their_states():
    a = RegimeAgent()
    a.db = _Graph([{"name": "Calm one", "regime": "LowVolatility"}, {"name": "Both", "regime": "LowVolatility"}, {"name": "Both", "regime": "HighVolatility"},
                   {"name": "Storm", "regime": "Crisis"}, {"name": "Trend", "regime": "Trending"}, {"name": "Trend and crisis", "regime": "Trending"},
                   {"name": "Trend and crisis", "regime": "Crisis"}])
    got = {s["name"]: round(s["state_weight"], 9) for s in a._strategies({"LowVolatility": 0.7, "HighVolatility": 0.28, "Crisis": 0.02}, "Trending")}
    # Made for the direction only: whole. Made for a state too: that state's probability, here under the least.
    assert got == {"Calm one": 0.7, "Both": 0.98, "Trend": 1.0}


def test_a_failed_regime_is_unknown_and_activates_nothing(monkeypatch):
    a = RegimeAgent()
    def fail(now): raise RuntimeError("no database")
    monkeypatch.setattr(a, "_judge", fail)
    out = asyncio.run(a.run())
    assert out["regime"] == "Unknown" and out["confidence"] is None and out["active_strategies"] == [] and out["why"]


def test_a_volatility_is_not_a_direction():
    agent = SignalAgent()
    prices = pd.DataFrame({"SPY": np.linspace(100, 200, 300)})
    assert agent._compute_quant_signal({"name": "x", "signal_method": "garch_vol"}, prices, None)["score"] == 0


def test_without_the_vix_the_macro_signal_says_nothing(monkeypatch):
    agent = SignalAgent()
    monkeypatch.setattr(SignalAgent, "_vix", staticmethod(lambda: None))
    with pytest.raises(NoSignal, match="VIX"):       # silence, and not a score of 0 that would count as a forecast
        agent._compute_quant_signal({"name": "x", "signal_method": "bn_macro"}, pd.DataFrame({"SPY": np.linspace(100, 200, 300)}), None)


def test_dispatch_routes_by_signal_method():
    agent = SignalAgent()
    prices = pd.DataFrame({"SPY": np.linspace(100, 200, 300)})
    calls = []

    def stub(name):
        def f(*args, **kwargs):
            calls.append(name)
            return {"ticker": args[1], "score": 0.0, "reasoning": name}
        return f

    agent._momentum_signal = stub("momentum")
    agent._value_mr_signal = stub("value_mr")
    agent._vol_zscore_signal = stub("vol_zscore")
    agent._crisis_hedge_signal = stub("crisis_hedge")

    r = agent._compute_quant_signal(
        {"name": "Smart Beta Tilt", "signal_method": "value_mr", "ticker": "XLF"},
        prices, None,
    )
    assert calls == ["value_mr"] and r["ticker"] == "XLF"

    r = agent._compute_quant_signal(
        {"name": "Momentum Breakout", "signal_method": "momentum", "ticker": "QQQ"},
        prices, None,
    )
    assert calls == ["value_mr", "momentum"] and r["ticker"] == "QQQ"


def test_size_respects_risk_weight(monkeypatch):
    agent = RiskAgent()
    agent.last_returns_history = {"SPY": [0.01, -0.01] * 30}
    monkeypatch.setattr(agent, "_adv", lambda t: 5e7)
    monkeypatch.setattr(agent, "_daily_vol", lambda t, h: 0.01)

    def fraction(**kw):
        return agent._edge({"ticker": "SPY", "direction": "buy", "evidence": {"n": 1000.0, "z_bar": 0.2}, **kw},
                           1e5, 100.0, 0.2)[0]["fraction"]

    assert fraction() > 0
    assert fraction(risk_weight=0.5) == pytest.approx(0.5 * fraction(), rel=1e-12)
    assert fraction(risk_weight=2.5) == 0  # not a weight: refused, never enlarged


def test_corr_breakdown_spikes_on_perfect_corr():
    agent = RiskAgent()
    idx = pd.date_range("2024-01-01", periods=100, freq="B")
    r = np.random.default_rng(7).normal(0.001,  0.01,  100)

    s = pd.Series(100 * (1 + r).cumprod(), index=idx)
    prices = {t: s * (1 + i * 1e-9) for i, t in enumerate(["SPY", "QQQ", "XLF", "XLE", "GLD"])}
    assert agent._corr_breakdown(prices) >= 0.95


def test_neutral_has_active_strategies():
    from common.graph import get_db
    try:
        db = get_db()
        rows = list(db.execute_and_fetch(
            "MATCH (s:Strategy)-[:ACTIVATED_BY]->(r:Regime {name:'Neutral'}) "
            "WHERE s.status = 'active' RETURN count(*) AS n"
        ))
    except Exception:
        pytest.skip("Neo4j unreachable in test environment")
    assert rows and rows[0]["n"] >= 1