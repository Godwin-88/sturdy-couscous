"""Prices for the event backtest: the platform's own store, and nothing invented."""

from __future__ import annotations

from typing import List, Optional

import pandas as pd


class DataGapError(Exception):
    pass


def _prices():
    try:
        from agent.trading import prices
    except ImportError:
        from trading import prices
    return prices


def load_ohlcv(start: str, end: str, tickers: List[str], interval: str = "1d", as_of: Optional[float] = None) -> pd.DataFrame:
    """Adjusted daily closes by ticker, joined by date."""
    if interval != "1d":
        raise DataGapError(f"only daily prices are kept, not {interval}")
    prices = _prices()
    try:
        return prices.table(tickers, pd.Timestamp(start).date(), pd.Timestamp(end).date(), as_of=as_of)[0]
    except prices.NoPrices as exc:
        raise DataGapError(str(exc)) from exc


def load_for_ticker(ticker: str, start: str, end: str, interval: str = "1d") -> pd.DataFrame:
    return load_ohlcv(start, end, [ticker], interval)
