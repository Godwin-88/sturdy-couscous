"""Point-in-time quotes for the gate.

Live and real-paper trading use Alpaca's latest bid/ask (stocks, crypto,
options), stamped with the exchange time, so stale quotes are refused. The
simulated paper book has no broker: it prices at the last daily close and
says so (`source="close_proxy"`); orders are filled at that same price.
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, Iterable, Mapping, Optional

from loguru import logger

from common import clock
from common.connectors import alpaca_keys

from ._compat import agent_module
from .quant import gateway


def _ts(t) -> float:
    if isinstance(t, datetime):
        return t.timestamp()
    return float(t) if t is not None else 0.0


def alpaca_quotes(symbols: Mapping[str, str]) -> Dict[str, "gateway.Quote"]:
    """Latest quotes from Alpaca. `symbols` maps symbol → asset class. Missing ones are left out."""
    alpaca = agent_module("alpaca_client").alpaca
    out: Dict[str, gateway.Quote] = {}
    if not alpaca.is_configured():
        return out
    by_class: Dict[str, list] = {}
    for s, ac in symbols.items():
        by_class.setdefault(ac, []).append(s)
    try:
        from alpaca.data.historical import CryptoHistoricalDataClient, StockHistoricalDataClient
        from alpaca.data.requests import CryptoLatestQuoteRequest, StockLatestQuoteRequest

        if by_class.get("equity"):
            cli = alpaca_keys.bounded(StockHistoricalDataClient(alpaca.key_id, alpaca.secret_key))
            res = cli.get_stock_latest_quote(StockLatestQuoteRequest(symbol_or_symbols=by_class["equity"]))
            for s, q in res.items():
                out[s] = gateway.Quote(float(q.bid_price or 0), float(q.ask_price or 0), ts=_ts(q.timestamp),
                                       source="alpaca")
        if by_class.get("crypto"):
            cli = alpaca_keys.bounded(CryptoHistoricalDataClient(alpaca.key_id, alpaca.secret_key))
            pairs = {s: s.replace("-", "/") for s in by_class["crypto"]}
            res = cli.get_crypto_latest_quote(CryptoLatestQuoteRequest(symbol_or_symbols=list(pairs.values())))
            for s, pair in pairs.items():
                q = res.get(pair)
                if q is not None:
                    out[s] = gateway.Quote(float(q.bid_price or 0), float(q.ask_price or 0), ts=_ts(q.timestamp),
                                           source="alpaca")
        if by_class.get("option"):
            from alpaca.data.historical.option import OptionHistoricalDataClient
            from alpaca.data.requests import OptionSnapshotRequest

            cli = alpaca_keys.bounded(OptionHistoricalDataClient(alpaca.key_id, alpaca.secret_key))
            res = cli.get_option_snapshot(OptionSnapshotRequest(symbol_or_symbols=by_class["option"]))
            for s, snap in res.items():
                q = snap.latest_quote
                if q is None:
                    continue
                out[s] = gateway.Quote(float(q.bid_price or 0), float(q.ask_price or 0), ts=_ts(q.timestamp),
                                       implied_vol=snap.implied_volatility, source="alpaca")
    except Exception as exc:  # missing quotes make the gate reject: fail closed
        logger.error(f"alpaca quotes failed: {exc}")
    return out


def close_proxy_quotes(symbols: Iterable[str], now: Optional[float] = None,
                       closes: Optional[Mapping[str, float]] = None) -> Dict[str, "gateway.Quote"]:
    """Simulated-book quotes at the last close (bid = ask = close), stamped `now`."""
    now = now or clock.now()
    closes = dict(closes or {})
    missing = [s for s in symbols if s not in closes]
    if missing:
        try:
            provider = agent_module("alpaca_data").provider
            frame = provider.get_close_series_many(missing, days=10, today=True)
            for s in missing:
                if s in getattr(frame, "columns", []):
                    ser = frame[s].dropna()
                    if len(ser):
                        closes[s] = float(ser.iloc[-1])
        except Exception as exc:
            logger.error(f"close proxy quotes failed: {exc}")
    return {
        s: gateway.Quote(px, px, ts=now, last=px, source="close_proxy")
        for s, px in closes.items()
        if s in set(symbols) and px and px > 0
    }
