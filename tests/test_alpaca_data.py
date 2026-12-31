"""Tests for the Alpaca Market Data provider / perception layer.

Run with: pytest tests/test_alpaca_data.py -v
"""

import numpy as np
import pandas as pd
import pytest

from agent.alpaca_data import (
    AlpacaDataProvider,
    CRYPTO_MAP,
    EQUITY_SYMBOLS,
    realized_vix_proxy,
)


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.delenv("ALPACA_API_KEY_ID", raising=False)
    monkeypatch.delenv("ALPACA_API_SECRET_KEY", raising=False)
    monkeypatch.delenv("ALPACA_MARKET_DATA", raising=False)
    return AlpacaDataProvider()


def test_unconfigured_uses_yfinance(provider):
    assert provider.source_name() == "yfinance"
    assert provider.is_enabled() is False


def test_placeholder_keys_treated_unconfigured(provider, monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY_ID", "your_alpaca_paper_key_id")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "your_alpaca_paper_secret")
    monkeypatch.setenv("ALPACA_MARKET_DATA", "1")
    provider.key_id = "your_alpaca_paper_key_id"
    provider.secret_key = "your_alpaca_paper_secret"
    assert provider.is_configured() is False
    assert provider.source_name() == "yfinance"


def test_crypto_symbol_map():
    assert CRYPTO_MAP == {
        "BTC": "BTC/USD", "BTC-USD": "BTC/USD",
        "ETH": "ETH/USD", "ETH-USD": "ETH/USD",
    }


def test_equity_symbol_routing(provider):
    kind, sym = provider.resolve_symbol("SPY")
    assert kind == "stock" and sym == "SPY"


def test_crypto_symbol_routing(provider):
    kind, sym = provider.resolve_symbol("BTC-USD")
    assert kind == "crypto" and sym == "BTC/USD"


def test_realized_vix_proxy_warmup():
    # Too few observations -> empty (no IndexError).
    short = pd.Series(np.linspace(100, 110, 10))
    assert realized_vix_proxy(short).empty


def test_realized_vix_proxy_output():
    n = 60
    rng = np.random.default_rng(0)
    close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, n))))
    proxy = realized_vix_proxy(close, mult=1.5)
    assert not proxy.empty
    assert (proxy > 0).all()
    # VIX proxy should be proportional to realized vol * multiplier.
    spy = close.pct_change().rolling(21).std().iloc[-1] * np.sqrt(252) * 100 * 1.5
    assert np.isclose(proxy.iloc[-1], spy, atol=1e-6)


def test_daily_bars_come_from_the_store(provider, stored_prices):
    df = provider.get_ohlcv("SPY", days=30)
    assert {"Open", "High", "Low", "Close", "Volume"} == set(df.columns) and isinstance(df.index, pd.DatetimeIndex)
    assert (df.index.dayofweek < 5).all(), "no weekend rows for a stock"
    pd.testing.assert_series_equal(provider.get_close_series("SPY", days=30), df["Close"], check_names=False)


def test_without_a_store_there_is_no_price(provider, monkeypatch):
    from agent.trading import prices

    def down(*a, **k):
        raise ConnectionError("no database")
    monkeypatch.setattr(prices, "load", down)
    result = provider.get_ohlcv("SPY", days=30)
    assert isinstance(result, pd.DataFrame) and result.empty


@pytest.mark.parametrize("multiindex", [True, False])
def test_yfinance_keeps_ohlcv_names(provider, monkeypatch, multiindex):
    """yfinance >= 0.2.51 returns (field, ticker) columns even for one ticker."""
    import yfinance as yf

    fields = ["Close", "High", "Low", "Open", "Volume"]
    cols = pd.MultiIndex.from_product([fields, ["SPY"]]) if multiindex else fields
    frame = pd.DataFrame([[10.0, 11.0, 9.0, 9.5, 100.0], [12.0, 13.0, 11.0, 11.5, 200.0]],
                         index=pd.date_range("2026-01-05", periods=2), columns=cols)
    monkeypatch.setattr(yf, "download", lambda *a, **k: frame.copy())
    df = provider._fetch_yfinance_range("SPY", "2026-01-05", "2026-01-20", "1wk")
    assert set(df.columns) == set(fields) and df["Close"].tolist() == [10.0, 12.0]
