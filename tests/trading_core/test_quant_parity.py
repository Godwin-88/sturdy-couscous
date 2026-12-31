"""Step 1: the agents' Greeks, sizing and VaR come from the Rust engine and obey the theory.

No database needed. Each assertion is a textbook identity (Hull; Baxter & Rennie;
Taleb, Dynamic Hedging; Chan) rather than a snapshot of current output.
"""

import math

import numpy as np
import pandas as pd
import pytest

import risk_book
from risk_agent import RiskAgent
from trading import quant


def test_bsm_delta_parity_and_put_call_identities():
    # Δc − Δp = e^{−qT}; Γ and vega equal for calls and puts.
    S, K, T, sig, r, q = 100.0, 95.0, 0.5, 0.3, 0.04, 0.02
    c = risk_book.black_scholes_greeks(S, K, T, sig, r, "C", q)
    p = risk_book.black_scholes_greeks(S, K, T, sig, r, "P", q)
    assert c["delta"] - p["delta"] == pytest.approx(math.exp(-q * T), abs=1e-12)
    assert c["gamma"] == pytest.approx(p["gamma"], rel=1e-12)
    assert c["vega"] == pytest.approx(p["vega"], rel=1e-12)


def test_hull_greeks_example_through_risk_book():
    # Hull: S=49, K=50, r=5%, σ=20%, T=0.3846 → Δ 0.522, Γ 0.066, Θ −4.31/yr.
    g = risk_book.black_scholes_greeks(49, 50, 0.3846, 0.20, 0.05, "C", 0.0)
    assert g["delta"] == pytest.approx(0.522, abs=5e-4)
    assert g["gamma"] == pytest.approx(0.066, abs=5e-4)
    assert g["theta"] * 365 == pytest.approx(-4.31, abs=0.01)


@pytest.mark.parametrize("bad", [dict(S=0), dict(T=0), dict(sig=0), dict(S=float("nan")), dict(K=-1)])
def test_risk_book_greeks_are_zero_safe(bad):
    args = dict(S=100.0, K=100.0, T=0.5, sig=0.2) | bad
    g = risk_book.black_scholes_greeks(**args)
    assert all(v == 0 for k, v in g.items() if k in ("delta", "gamma", "vega", "theta"))


def test_american_options():
    # Merton: no early exercise of a call without dividends; an American put is
    # worth at least the European one (and here strictly more, since r > 0).
    am_c = quant.american(100, 95, 1.0, 0.25, 0.05, 0.0, "C", steps=2001)
    eu_c = quant.bsm_greeks(100, 95, 1.0, 0.25, 0.05, 0.0, "C")
    assert am_c["early_exercise_premium"] == pytest.approx(0.0, abs=2e-3)
    am_p = quant.american(50, 50, 5 / 12, 0.40, 0.10, 0.0, "P", steps=2001)
    assert am_p["price"] == pytest.approx(4.283, abs=3e-3)  # Hull's 500-step value
    assert am_p["early_exercise_premium"] > 0
    assert eu_c["delta"] > 0


def test_listed_options_use_american_delta():
    g_eu = risk_book.option_greeks(50, 55, 0.5, 0.4, 0.10, "P", 0.0, style="european")
    g_am = risk_book.option_greeks(50, 55, 0.5, 0.4, 0.10, "P", 0.0, style="american")
    # Early exercise pulls an ITM put's delta towards −1.
    assert g_am["delta"] < g_eu["delta"] < 0
    assert g_am["early_exercise_premium"] > 0


def test_edge_from_the_engine():
    """The plan's worked example: 60 independent bets averaging +0.10σ do not pay a 10 bp cost."""
    tau = 0.5 / 50.4 ** 0.5
    e = quant.alpha.edge(60, 0.10, 0.025, 0.001, tau)
    assert e["mean"] == pytest.approx(0.0229, abs=5e-5) and e["confidence"] == pytest.approx(0.391, abs=5e-4)
    assert e["edge"] == pytest.approx(-0.00043, abs=5e-6) and e["fraction"] == 0
    # Unlimited evidence: half-Kelly for a normal return, edge/σ² (Thorp 2006).
    full = quant.alpha.edge(1e12, 0.10, 0.025, 0.001, tau)
    assert full["fraction"] == pytest.approx(0.5 * 0.0015 / 0.025 ** 2, rel=1e-6)
    good = {"n": 1e6, "z_bar": 1.0, "sigma": 0.02, "cost": 0.0, "tau": tau}
    for bad in ({"sigma": None}, {"cost": None}, {"sigma": float("nan")}, {"z_bar": float("inf")}):
        assert quant.alpha.edge(**{**good, **bad})["fraction"] == 0


def _prices(seed=0, n=120):
    rng = np.random.default_rng(seed)
    common = rng.normal(0, 0.01, n)
    idx = pd.bdate_range("2026-01-01", periods=n)
    mk = lambda r: pd.Series(100 * np.exp(np.cumsum(r)), index=idx)  # noqa: E731
    return {
        "SPY": mk(common),
        "QQQ": mk(common * 1.2 + rng.normal(0, 0.002, n)),
        "GLD": mk(rng.normal(0, 0.008, n)),
    }


def test_incremental_var_diversifies_and_hedges():
    agent = RiskAgent.__new__(RiskAgent)
    prices = _prices()
    book = {"1": {"ticker": "SPY", "direction": "buy", "notional": 100_000}}
    alone = agent._marginal_var("QQQ", 50_000, 1e6, prices, {}, "buy")
    correlated = agent._marginal_var("QQQ", 50_000, 1e6, prices, book, "buy")
    diversifier = agent._marginal_var("GLD", 50_000, 1e6, prices, book, "buy")
    hedge = agent._marginal_var("QQQ", 50_000, 1e6, prices, book, "sell")
    gld_alone = agent._marginal_var("GLD", 50_000, 1e6, prices, {}, "buy")
    # Subadditivity: the incremental charge never exceeds stand-alone VaR. Adding to
    # a correlated book costs nearly all of it; an uncorrelated name much less.
    assert 0.95 * alone < correlated <= alone
    assert diversifier < 0.3 * gld_alone
    assert hedge == 0.0  # a hedge reduces VaR; the agent floors the charge at 0


def test_implied_vol_hull_example_and_round_trip():
    # Hull, section 15.11: c = 1.875, S = 21, K = 20, r = 10%, T = 0.25 -> 23.5% a year.
    F = 21 * math.exp(0.1 * 0.25)
    assert quant.implied_vol(1.875, F, 20, 0.25, 0.1, "C") == pytest.approx(0.235, abs=5e-4)
    from quant_engine import pricing
    S, r, q, T = 100.0, 0.05, 0.02, 0.5
    for K, right, vol in ((80, "P", 0.35), (100, "C", 0.2), (120, "C", 0.18)):
        px = (pricing.price_put if right == "P" else pricing.price_call)(S, K, T, r, vol, q)
        assert quant.implied_vol(px, S * math.exp((r - q) * T), K, T, r, right) == pytest.approx(vol, abs=1e-8)
    assert quant.implied_vol(200.0, 100, 100, 1, 0.05) is None      # above any possible price


def test_implied_forward_needs_no_dividend_guess_and_ignores_one_bad_quote():
    from quant_engine import pricing
    S, r, q, T = 100.0, 0.05, 0.03, 0.5
    ks = [96.0, 98.0, 100.0, 102.0, 104.0]
    c = {k: pricing.price_call(S, k, T, r, 0.2, q) for k in ks}
    p = {k: pricing.price_put(S, k, T, r, 0.2, q) for k in ks}
    F = S * math.exp((r - q) * T)
    assert quant.implied_forward(c, p, S, r, T) == pytest.approx(F, abs=1e-10)
    p[98.0] += 4
    assert quant.implied_forward(c, p, S, r, T) == pytest.approx(F, abs=1e-10)
    assert quant.implied_forward({100.0: c[100.0]}, p, S, r, T) is None
