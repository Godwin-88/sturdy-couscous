"""Principal components of the analytics page: one routine, joined by date, and chance is not counted (plan PCR2, FPR4)."""
import numpy as np
import pandas as pd
import pytest
from fastapi import HTTPException
from quant_engine import portfolio

from agent.trading import prices
from routes import analytics


def world(factors, n=8, days=500, seed=3):
    g = np.random.default_rng(seed)
    own, f = g.normal(size=(days, n)), g.normal(size=(days, 2))
    load = np.column_stack([np.ones(n), np.where(np.arange(n) % 2, 1.0, -1.0)])[:, :factors]
    r = 0.01 * (own + (1.2 * f[:, :factors] @ load.T if factors else 0))
    return pd.DataFrame(np.exp(np.cumsum(r, axis=0)), index=pd.bdate_range("2024-01-01", periods=days), columns=[f"N{i}" for i in range(n)])


@pytest.mark.parametrize("factors", [0, 1, 2])
def test_only_components_beyond_chance_are_counted(monkeypatch, factors):
    """Kaiser's rule (over 1) would count about half of them in pure noise."""
    close = world(factors)
    monkeypatch.setattr(prices, "closes", lambda names, start, **k: close[names])
    got = analytics.post_pca(analytics.PCARequest(tickers=list(close), n_components=8))
    assert got["significant_components"] == factors and got["n_observations"] == 499
    x = np.log(close).diff().dropna()
    right = np.linalg.eigvalsh(np.corrcoef(x.T))[::-1]
    std = (x - x.mean()) / x.std(ddof=1)
    assert np.abs(np.array(portfolio.components([std[c].tolist() for c in std])["variances"]) - right).max() < 1e-10
    assert np.abs(np.array(got["eigenvalues"]) - right).max() <= 0.51e-8            # the route gives 8 digits
    assert sum(got["explained_variance_ratio"]) == pytest.approx(1, abs=1e-7)


def test_a_name_that_never_moves_or_too_few_days_is_said(monkeypatch):
    close = world(1)
    for bad in (close.assign(N0=5.0), close.iloc[:40]):
        monkeypatch.setattr(prices, "closes", lambda names, start, **k: bad[names])
        with pytest.raises(HTTPException) as e:
            analytics.post_pca(analytics.PCARequest(tickers=list(close), n_components=3))
        assert e.value.status_code == 422
