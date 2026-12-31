"""Step 1: the agents' Greeks, sizing and VaR come from the Rust engine and obey the theory.

No database needed. Each assertion is a textbook identity (Hull; Baxter & Rennie;
Taleb, Dynamic Hedging; Chan) rather than a snapshot of current output.
"""

import math

import numpy as np
import pandas as pd
import pytest

from risk_agent import RiskAgent
from trading import quant


def one(S, K, T, sig, r, right, q=0.0, american=False):
    return quant.options.greeks([quant.options.Contract(S, K, T, r, right, sig, dividend_yield=q, american=american)])[0]


def test_delta_parity_and_put_call_identities():
    # Δc − Δp = e^{−qT}; Γ and vega equal for calls and puts.
    S, K, T, sig, r, q = 100.0, 95.0, 0.5, 0.3, 0.04, 0.02
    c, p = one(S, K, T, sig, r, "call", q), one(S, K, T, sig, r, "put", q)
    assert c["delta"] - p["delta"] == pytest.approx(math.exp(-q * T), abs=1e-12)
    assert c["gamma"] == pytest.approx(p["gamma"], rel=1e-12)
    assert c["vega"] == pytest.approx(p["vega"], rel=1e-9)


def test_hull_greeks_example():
    # Hull: S=49, K=50, r=5%, σ=20%, T=0.3846 → 2.40, Δ 0.522, Γ 0.066, vega .121, ρ .0891, Θ −4.31/yr.
    g = one(49, 50, 0.3846, 0.20, 0.05, "call")
    assert (g["price"], g["delta"], g["gamma"]) == (pytest.approx(2.40, abs=5e-3), pytest.approx(0.522, abs=5e-4), pytest.approx(0.066, abs=5e-4))
    assert g["vega"] == pytest.approx(0.121, abs=5e-4) and g["rho"] == pytest.approx(0.0891, abs=5e-5)
    # Theta is the change over one whole day, so it differs from the rate by O(1/365).
    assert g["theta"] * 365 == pytest.approx(-4.31, abs=0.02)


@pytest.mark.parametrize("bad", [dict(S=0), dict(T=0), dict(sig=0), dict(K=-1)])
def test_a_contract_that_cannot_be_priced_has_no_greeks(bad):
    """Zeros would read as "no risk"."""
    assert one(**(dict(S=100.0, K=100.0, T=0.5, sig=0.2, r=0.04, right="call") | bad)) is None


def test_american_options():
    # Merton: no early exercise of a call without dividends; an American put is worth more than the European one.
    am_c = one(100, 95, 1.0, 0.25, 0.05, "call", american=True)
    assert am_c["price"] == pytest.approx(one(100, 95, 1.0, 0.25, 0.05, "call")["price"], abs=2e-3)
    am_p, eu_p = one(50, 50, 5 / 12, 0.40, 0.10, "put", american=True), one(50, 50, 5 / 12, 0.40, 0.10, "put")
    assert am_p["price"] == pytest.approx(4.283, abs=3e-3)  # Hull's 500-step value
    assert eu_p["price"] == pytest.approx(4.076, abs=1e-3)
    # Early exercise pulls an in-the-money put's delta towards −1.
    assert one(50, 55, 0.5, 0.4, 0.10, "put", american=True)["delta"] < one(50, 55, 0.5, 0.4, 0.10, "put")["delta"] < 0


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
    F, r, T = 101.5, 0.05, 0.5
    for K, right, vol in ((80, "P", 0.35), (100, "C", 0.2), (120, "C", 0.18)):
        px = one(F * math.exp(-r * T), K, T, vol, r, "put" if right == "P" else "call", american=True)["price"]
        assert quant.implied_vol(px, F, K, T, r, right) == pytest.approx(vol, abs=1e-6)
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
