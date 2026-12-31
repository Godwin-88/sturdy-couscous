"""VARLiNGAM edges must carry the tickers whose returns were fitted."""

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("lingam")

from agent import research_agent as ra


def test_varlingam_edges_use_the_fitted_ticker_order(monkeypatch):
    tickers = ra.VARLINGAM_TICKERS
    growth = {t: 1.01 + 0.01 * i for i, t in enumerate(tickers)}
    ordered = sorted(tickers)  # the column order yfinance returns
    assert ordered != tickers
    close = pd.DataFrame({t: 100 * growth[t] ** np.arange(6) for t in ordered})
    monkeypatch.setattr(ra.yf, "download", lambda *a, **k: pd.concat({"Close": close}, axis=1))

    seen = {}

    class FakeModel:
        def __init__(self, lags):
            pass

        def fit(self, rets):
            seen["rets"] = rets
            m = np.zeros((len(tickers), len(tickers)))
            m[1, 0] = 0.5  # column 0 drives row 1
            self.adjacency_matrices_ = [m]
            return self

    monkeypatch.setattr(ra, "VARLiNGAM", FakeModel)
    edges = ra.ResearchAgent.__new__(ra.ResearchAgent)._refit_varlingam()

    assert np.allclose(seen["rets"][0], [growth[t] - 1 for t in tickers])
    assert [(e["source"], e["target"]) for e in edges] == [(tickers[0], tickers[1])]
