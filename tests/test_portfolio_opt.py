"""Optimiser: dates joined, nothing dropped, failure is an error (plan GOR2, AR1)."""

import numpy as np
import pandas as pd
import pytest

import portfolio_opt as po


def closes(n=700, seed=1, vols=(0.01, 0.02), corr=0.0, drift=(0.0004, 0.0004), start="2023-01-02"):
    z = np.random.default_rng(seed).standard_normal((n, len(vols)))
    z[:, 1] = corr * z[:, 0] + (1 - corr**2) ** 0.5 * z[:, 1]
    r = z * vols + drift
    days = pd.bdate_range(start, periods=n)
    return {f"A{i}": pd.Series(100 * np.exp(np.cumsum(r[:, i])), index=days) for i in range(len(vols))}


def test_series_are_joined_by_date_not_by_position():
    """Regression: arrays were cut to equal length, so 7-day crypto drifted against 5-day stocks."""
    c = closes(corr=0.6, vols=(0.01, 0.01))
    every_day = pd.date_range(c["A1"].index[0], c["A1"].index[-1])
    c["A1"] = c["A1"].reindex(every_day).ffill()
    got = po.join(c).corr().iloc[0, 1]
    assert abs(got - 0.6) < 0.08  # 3 standard errors of a correlation of .6 over 699 days is .073
    assert po.days_per_year(po.join(c)) == pytest.approx(261, abs=1)


def test_short_history_and_missing_names_are_refused_by_name():
    c = closes()
    c["NEW"] = c["A0"].iloc[-100:]
    with pytest.raises(po.CannotSolve, match="NEW, 100 prices"):
        po.optimise(c, cap=1.0)
    with pytest.raises(po.CannotSolve, match="no prices for GONE"):
        po.optimise({**closes(), "GONE": None}, cap=1.0)


def test_two_assets_at_a_quarter_each_need_at_least_half():
    with pytest.raises(po.CannotSolve, match="at least 50%"):
        po.optimise(closes(), cap=0.25)


def test_minimum_variance_and_equal_risk_match_the_closed_form():
    cov = np.array([[0.04, 0.006], [0.006, 0.09]])
    inv = np.linalg.solve(cov, np.ones(2))
    assert po.min_variance(cov, 1.0) == pytest.approx(inv / inv.sum(), abs=1e-6)
    # Two assets: equal risk is inverse volatility, whatever the correlation.
    assert po.equal_risk(cov, 1.0) == pytest.approx([0.6, 0.4], abs=1e-6)
    # Tangency weights are proportional to inverse covariance times excess return.
    mean = np.array([0.10, 0.15])
    t = np.linalg.solve(cov, mean - 0.05)
    assert po.max_sharpe(mean, cov, 0.05, 1.0) == pytest.approx(t / t.sum(), abs=1e-4)


def test_equal_risk_leaves_its_starting_point():
    """Regression: the start was undefined, and the unscaled objective stopped at once."""
    out = po.optimise(closes(vols=(0.005, 0.03)), method="risk_parity", cap=1.0)
    assert max(out["optimal_weights"].values()) > 0.8
    assert list(out["risk_contributions"].values()) == pytest.approx([0.5, 0.5], abs=1e-4)


def test_target_above_the_best_mean_is_an_error():
    c = closes()
    with pytest.raises(po.CannotSolve, match="the most is"):
        po.optimise(c, cap=1.0, target=5.0)


def test_answer_is_labelled_and_tested_on_later_quarters():
    out = po.optimise(closes(), cap=1.0)
    assert out["label"] == "On past data, not a forecast."
    assert sum(out["optimal_weights"].values()) == pytest.approx(1, abs=1e-6)
    assert out["later_data"]["quarters"] == (699 - 250) // 63
    assert len(out["efficient_frontier"]) == 20
    vols = [p["volatility"] for p in out["efficient_frontier"]]
    assert vols == sorted(vols)  # more return within the limits costs more risk
