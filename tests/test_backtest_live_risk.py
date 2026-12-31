"""Backtests size and gate trades exactly as live trading does, without look-ahead."""

import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from backtest import risk_sim

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))  # agent modules import top-level


def _prices(n=300, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2024-01-01", periods=n)
    return {t: pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, n))), index=idx) for t in ("SPY", "GLD")}


def test_backtest_takes_the_score_at_face_value_and_says_so():
    """Live sizing needs a proven edge (RiskAgent._edge); a backtest asks "what if it were believed"."""
    b, top = 1.5, 0.75
    for s in (-1.0, -0.3, 0.2, 0.7, 1.0):
        p = 1 / (1 + b) + abs(s) * (top - 1 / (1 + b))
        assert risk_sim.kelly_fraction(s) == pytest.approx((p * b - (1 - p)) / b / 2, rel=1e-12)
    assert risk_sim.kelly_fraction(0.0) == 0.0 and risk_sim.kelly_fraction(1e-9) < 1e-9
    assert risk_sim.target_notional(1.0, 1e6) == pytest.approx(1e6 * risk_sim.kelly_fraction(1.0) * 0.20)
    assert "proven edge" in risk_sim.BacktestGate().summary()["sizing"]
    assert risk_sim.kelly_fraction(float("nan")) == 0.0


def test_backtest_var_is_the_live_incremental_var():
    import risk_agent

    agent = risk_agent.RiskAgent.__new__(risk_agent.RiskAgent)
    prices = _prices()
    book = {"1": {"ticker": "SPY", "direction": "buy", "notional": 50_000}}
    assert risk_sim._marginal_var("GLD", 20_000, 1e6, prices, book, "buy") == pytest.approx(
        agent._marginal_var("GLD", 20_000, 1e6, prices, book, "buy"), rel=1e-12)


def test_gate_breakers_block_new_risk_but_allow_reducing_it():
    prices = _prices()
    gate = risk_sim.BacktestGate()
    t0, t1 = datetime(2024, 6, 3), datetime(2024, 6, 10)
    closes = {"SPY": 100.0, "GLD": 100.0}
    gate.mark(t0, 100_000)
    ok = gate.check(ticker="SPY", side="buy", quantity=10, ts=t0, equity=100_000,
                    holdings={}, closes=closes, prices=prices)
    assert ok.approved
    gate.mark(t1, 85_000)  # 15% below peak: drawdown breaker (10%)
    add = gate.check(ticker="SPY", side="buy", quantity=10, ts=t1, equity=85_000,
                     holdings={"SPY": 100}, closes=closes, prices=prices)
    assert not add.approved
    assert any("drawdown" in c.name for c in add.failures)
    cut = gate.check(ticker="SPY", side="sell", quantity=50, ts=t1, equity=85_000,
                     holdings={"SPY": 100}, closes=closes, prices=prices)
    assert cut.approved  # risk-reducing orders are exempt from breakers, as live
    assert gate.summary()["orders_checked"] == 3


def test_gate_charges_order_notional_limit():
    gate = risk_sim.BacktestGate(risk_sim.G.RiskLimits(max_order_notional=5_000))
    d = gate.check(ticker="SPY", side="buy", quantity=100, ts=datetime(2024, 6, 3), equity=1e6,
                   holdings={}, closes={"SPY": 100.0}, prices=_prices())
    assert not d.approved and gate.summary()["rejections_by_check"]


def test_event_engine_fills_at_the_simulated_day_not_the_last_day(monkeypatch):
    import backtest.loaders as loaders
    from backtest.event_engine import EventEngine

    idx = pd.bdate_range("2022-01-03", periods=120)
    trend = pd.Series(np.linspace(100, 160, 120), index=idx)  # strong uptrend: momentum buys
    def fake_load(start, end, tickers, interval):
        return pd.DataFrame({t: trend * (1 + 0.01 * i) for i, t in enumerate(tickers)})
    monkeypatch.setattr(loaders, "load_ohlcv", fake_load)

    class AlwaysBuy:
        def generate_signal(self, bar, ctx):
            return {"quant_score": 1.0, "sentiment_score": 1.0}
    import backtest.event_engine as ev
    monkeypatch.setattr(ev, "get_strategy", lambda name: AlwaysBuy())

    entries = []
    orig = ev.EventEngine._open_position
    def spy(self, ticker, direction, quantity, price, ts, regime, asset_class):
        entries.append((ticker, price, ts))
        return orig(self, ticker, direction, quantity, price, ts, regime, asset_class)
    monkeypatch.setattr(ev.EventEngine, "_open_position", spy)

    ee = EventEngine(start="2022-01-03", end="2022-06-30", use_graph=False,
                     disable_news_overlay=True, disable_macro_overlay=True)
    ee.run()
    assert entries, "no positions opened: the test would be vacuous"
    frame = fake_load(None, None, ee.tickers, None)
    for ticker, price, ts in entries:
        # Entry at the close of its own day; the old cache filled at the final close.
        assert price == pytest.approx(float(frame[ticker][frame.index <= pd.Timestamp(ts)].iloc[-1]))
    assert any(pd.Timestamp(ts) < frame.index[-1] for _, _, ts in entries)
    # No cash accounting in this engine: the live gate is what stops pyramiding.
    rej = ee._risk_gate.summary()["rejections_by_check"]
    assert set(rej) <= {"concentration", "gross_exposure"} and rej


# ── Costs (tier 1): the backtest pays what the live cost model says ──────────

def _engine():
    """backtest/engine.py runs from backtest/ (it imports `metrics` and `common` top-level)."""
    root = Path(__file__).resolve().parents[1]
    for p in (root / "backtest", root):
        if str(p) not in sys.path:
            sys.path.append(str(p))
    import backtest.engine as eng

    return eng


def test_backtest_sizes_net_of_costs_like_live():
    prices = _prices()
    p = float(prices["SPY"].iloc[-1])
    gross = risk_sim.kelly_fraction(0.6)
    net, cost = risk_sim.net_kelly({"ticker": "SPY", "score": 0.6, "adv": 80_000_000}, 1e6, p, prices)
    assert 0 < net < gross and cost.round_trip > 0
    # Thin name, same edge: more impact, smaller bet.
    thin, cthin = risk_sim.net_kelly({"ticker": "SPY", "score": 0.6, "adv": 20_000}, 1e6, p, prices)
    assert thin < net and cthin.impact > cost.impact


def test_backtest_fill_pays_spread_plus_square_root_impact():
    eng = _engine()
    hist = _prices()["SPY"]
    px = float(hist.iloc[-1])
    buy, c = eng.fill_cost(px, 1_000, "buy", 1_000_000, hist, 0.001, 0.0005)
    sell, _ = eng.fill_cost(px, 1_000, "sell", 1_000_000, hist, 0.001, 0.0005)
    assert buy > px > sell
    assert buy / px - 1 == pytest.approx(c.half_spread + c.impact, rel=1e-12)
    assert c.half_spread == pytest.approx(0.0005) and c.fees == pytest.approx(0.001)
    _, c4 = eng.fill_cost(px, 4_000, "buy", 1_000_000, hist, 0.001, 0.0005)
    assert c4.impact == pytest.approx(2 * c.impact, rel=1e-9)  # √(4Q) = 2√Q


def test_backtest_adv_uses_only_volume_up_to_the_simulated_day(monkeypatch):
    eng = _engine()
    idx = pd.bdate_range("2024-01-01", periods=40)
    vol = pd.DataFrame({"SPY": [1_000.0] * 20 + [1e9] * 20}, index=idx)
    monkeypatch.setattr(eng, "VOLUMES", vol)
    assert eng.adv_upto("SPY", idx[19]) == pytest.approx(1_000.0)  # the spike is in the future
    assert eng.adv_upto("XYZ", idx[19]) is None
