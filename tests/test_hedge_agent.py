"""HedgeAgent unit tests - dynamic delta hedging, Taleb posture, dry-run safety.

Verifies portfolio-greek aggregation math (equity delta + option contracts x100),
hedge-share computation, regime-scaled bands (tighter in stress), the tail-sleeve
recommendation, the human-in-the-loop gate (confirm=False never executes), and the
new option_pnl (premium income vs hedge cost) report.

The agent is now async (it awaits the Alpaca coroutines) so the tests wrap each
call in asyncio.run and stub the network via monkeypatched async fakes.
"""
import asyncio

import pytest

import agent.hedge_agent as hmod
from agent.hedge_agent import HedgeAgent, _BAND_MULT


def _run(coro):
    return asyncio.run(coro)


def _agent_with_greeks(delta: float, gamma: float = 0.0, theta: float = 0.0,
                       vega: float = 0.0, positions: list | None = None,
                       regime: str = "Neutral"):
    class _SnapProvider:
        def get_snapshot(self, symbol):
            return {"greeks": {"delta": delta, "gamma": gamma, "theta": theta,
                               "vega": vega, "implied_volatility": 0.2}}

    hmod.options_provider = _SnapProvider()

    async def _fake_positions():
        return positions if positions is not None else [
            {"symbol": "SPY", "qty": 100, "avg_entry_price": 760.0,
             "current_price": 762.0, "market_value": 76200.0},
            {"symbol": "SPY260904C00770000", "qty": 1, "avg_entry_price": 3.0,
             "current_price": 2.5, "market_value": 250.0},
        ]

    async def _fake_regime():
        return {"regime": regime, "confidence": 0.8}

    async def _fake_spot(underlying):
        return 762.0

    ha = HedgeAgent()
    ha._fetch_positions = _fake_positions
    ha.regime          = _fake_regime
    ha.spot            = _fake_spot
    return ha


def test_portfolio_greeks_equity_plus_option():
    ha = _agent_with_greeks(delta=0.5, gamma=0.01, theta=-2.0, vega=0.8)
    g = _run(ha.portfolio_greeks())
    assert g["greeks"]["delta"] == pytest.approx(150.0)
    assert g["greeks"]["gamma"] == pytest.approx(1.0)
    assert g["greeks"]["theta"] == pytest.approx(-200.0)
    assert g["greeks"]["vega"] == pytest.approx(80.0)
    assert len(g["positions"]) == 2


def test_short_option_negates_greeks():
    ha = _agent_with_greeks(delta=0.5, gamma=0.01, theta=-2.0, vega=0.8,
                            positions=[{"symbol": "SPY260904C00770000", "qty": -1,
                                        "avg_entry_price": 3.0, "current_price": 2.5,
                                        "market_value": -250.0}])
    g = _run(ha.portfolio_greeks())
    assert g["greeks"]["delta"] == pytest.approx(-50.0)
    assert g["greeks"]["gamma"] == pytest.approx(-1.0)


def test_hedge_is_in_shares_not_divided_by_the_price():
    """Regression: the hedge was -delta / price, so 150 shares of delta became 0.2 shares.
    Hull 8e p. 381: the hedge of an option position is -delta units of the underlying."""
    st = _run(_agent_with_greeks(delta=0.5, gamma=0.01).hedge_state("SPY"))
    assert st["hedge_shares"] == pytest.approx(-150.0)
    assert st["proposal"] == {"symbol": "SPY", "side": "sell", "qty": 150}
    short = [{"symbol": "SPY260904C00770000", "qty": -10, "avg_entry_price": 3.0, "current_price": 2.5,
              "market_value": -2500.0}]
    st = _run(_agent_with_greeks(delta=0.5, positions=short).hedge_state("SPY"))
    assert st["proposal"] == {"symbol": "SPY", "side": "buy", "qty": 500}
    small = [dict(short[0], qty=-1)]
    st = _run(_agent_with_greeks(delta=0.1, positions=small).hedge_state("SPY"))
    assert st["needs_rebalance"] is False and st["proposal"] is None  # 10 shares: inside the band


def test_a_name_is_never_hedged_with_another():
    xlf = [{"symbol": "XLF", "qty": 100, "avg_entry_price": 50.0, "current_price": 50.0, "market_value": 5000.0}]
    st = _run(_agent_with_greeks(delta=0.5, positions=xlf).hedge_state("SPY"))
    assert st["proposals"] == [] and st["needs_rebalance"] is False
    both = xlf + [{"symbol": "QQQ260904C00600000", "qty": 5, "avg_entry_price": 3.0, "current_price": 2.5,
                   "market_value": 1250.0}]
    st = _run(_agent_with_greeks(delta=0.5, positions=both).hedge_state("SPY"))
    assert st["proposal"] is None and st["proposals"] == [{"symbol": "QQQ", "side": "sell", "qty": 250}]


def test_unknown_delta_gives_no_hedge():
    ha = _agent_with_greeks(delta=0.5, positions=[{"symbol": "SPY260904C00770000", "qty": 5, "avg_entry_price": 3.0,
                                                   "current_price": 2.5, "market_value": 1250.0}])

    class Broken:
        def get_snapshot(self, symbol):
            raise RuntimeError("feed down")

    hmod.options_provider = Broken()
    st = _run(ha.hedge_state("SPY"))
    assert st["proposal"] is None and st["hedges"][0]["net_delta"] is None


def test_hedges_are_limit_orders(monkeypatch):
    from agent.trading import quotes
    from agent.trading.quant import gateway

    monkeypatch.setattr(quotes, "alpaca_quotes", lambda need: {"SPY": gateway.Quote(100.0, 100.2, ts=0)})
    ha = HedgeAgent()
    assert ha._limit_price("SPY", "buy", 5.0) == 100.1          # long gamma waits at the midpoint
    assert ha._limit_price("SPY", "buy", -5.0) == 100.3         # short gamma crosses, at most 10 bp through
    assert ha._limit_price("SPY", "sell", None) == 99.9
    monkeypatch.setattr(quotes, "alpaca_quotes", lambda need: {})
    assert ha._limit_price("SPY", "buy", 5.0) is None


def test_hedge_triggers_on_big_delta():
    ha = _agent_with_greeks(delta=0.6,
                            positions=[{"symbol": "SPY260904C00770000", "qty": 20,
                                        "avg_entry_price": 3.0, "current_price": 2.5,
                                        "market_value": 5000.0}])
    st = _run(ha.hedge_state("SPY"))
    assert st["needs_rebalance"] is True
    assert st["proposal"]["side"] == "sell"
    assert st["proposal"]["qty"] >= 1


def test_stress_regime_tightens_band_and_triggers_sooner():
    assert _BAND_MULT["Neutral"] == 1.5
    assert _BAND_MULT["HighVolatility"] == 0.5
    assert _BAND_MULT["Crisis"] == 0.25
    assert _BAND_MULT["Crisis"] < _BAND_MULT["Neutral"]
    ha_stress = _agent_with_greeks(delta=0.6, regime="Crisis",
                            positions=[{"symbol": "SPY260904C00770000", "qty": 20,
                                        "avg_entry_price": 3.0, "current_price": 2.5,
                                        "market_value": 5000.0}])
    st = _run(ha_stress.hedge_state("SPY"))
    assert st["needs_rebalance"] is True
    assert st["band_shares"] < 20.0


def test_execute_requires_confirm():
    ha = _agent_with_greeks(delta=0.6,
                            positions=[{"symbol": "SPY260904C00770000", "qty": 20,
                                        "avg_entry_price": 3.0, "current_price": 2.5,
                                        "market_value": 5000.0}])
    res = _run(ha.execute("SPY", confirm=False))
    assert res["status"] == "dry_run"
    assert "confirm=true" in res["message"]


def test_tail_sleeve_stress_only():
    ha = _agent_with_greeks(delta=0.0)
    calm = ha.tail_sleeve({"gamma": 0.0, "theta": -10.0}, "Neutral", 762.0)
    assert calm["recommended"] is False
    stress = ha.tail_sleeve({"gamma": -200.0, "theta": -10.0}, "HighVolatility", 762.0)
    assert stress["recommended"] is True
    assert "puts" in stress["suggest"].lower()


def test_option_pnl_income_vs_cost():
    positions = [
        {"symbol": "SPY", "qty": 100, "avg_entry_price": 760.0,
         "current_price": 762.0, "market_value": 76200.0},
        {"symbol": "SPY260904P00750000", "qty": 1, "avg_entry_price": 4.0,
         "current_price": 3.0, "market_value": 300.0},
        {"symbol": "SPY260904C00770000", "qty": -1, "avg_entry_price": 2.0,
         "current_price": 2.5, "market_value": -250.0},
    ]
    ha = _agent_with_greeks(delta=0.5, positions=positions)
    pnl = _run(ha.option_pnl())
    assert pnl["contracts"] == 2
    assert pnl["premium_income_usd"] == pytest.approx(200.0)
    assert pnl["premium_cost_usd"] == pytest.approx(400.0)
    assert pnl["net_premium_usd"] == pytest.approx(-200.0)
    assert pnl["unrealized_pnl_usd"] == pytest.approx(-150.0)
    assert pnl["hedge_sleeve_mv_usd"] == pytest.approx(76200.0)


def test_singleton_exists():
    assert hmod.hedge_agent is not None
    assert hmod.hedge_agent.min_shares > 0


def test_an_unread_account_is_not_a_flat_book(monkeypatch):
    from common.connectors import BrokerUnavailable

    class Refused:
        def is_configured(self):
            return True

        async def get_positions(self):
            raise BrokerUnavailable("Alpaca did not give the positions: refused")

    monkeypatch.setattr(hmod, "alpaca", Refused())
    for call in (HedgeAgent().hedge_state, HedgeAgent().option_pnl):
        with pytest.raises(BrokerUnavailable):
            asyncio.run(call())


def test_a_missing_option_price_is_not_a_total_loss(monkeypatch):
    class Unpriced:
        def is_configured(self):
            return True

        async def get_positions(self):
            return [{"symbol": "SPY270115C00500000", "qty": 1, "avg_entry_price": 5.0, "current_price": None, "market_value": None}]

    monkeypatch.setattr(hmod, "alpaca", Unpriced())
    pnl = asyncio.run(HedgeAgent().option_pnl())
    assert pnl["unrealized_pnl_usd"] is None and pnl["net_option_pnl_usd"] is None
    assert pnl["unpriced"] == ["SPY270115C00500000"] and pnl["premium_cost_usd"] == 500
