"""Where a crypto pair can be bought, and what buying there costs now (the Assets page, stage 2).

Cost of an amount A in dollars, against the median middle price of the places that answered:

    average price of walking the asks until A is spent, the taker fee added, over the middle price − 1

This is the quoted cost of one order of that size (half spread, depth and fee). It is no forecast of the
market's reaction. A price in USDT or USDC is turned into dollars with that coin's own price at Kraken
(its ask for buying, since the coin is bought first). Public prices only, no key; for comparing. An order uses the route chosen in Settings and its own quote.
"""

from __future__ import annotations

import math
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import httpx

from common.connectors import values

Level = Tuple[float, float]   # price, size in coins

# Taker fee of the lowest volume tier, from the exchange's own page (read 2026-12-31). None: not confirmed there.
FEES: Dict[str, Optional[float]] = {"alpaca": 0.0025, "binance": 0.0010, "bybit": None, "okx": None, "coinbase": None, "kraken": 0.0080}
PEGGED = ("USDT", "USDC", "DAI", "PYUSD", "USDG", "RLUSD", "TUSD", "EURT")   # Kraken charges less for these; not counted as known
NAMES = {"alpaca": "Alpaca", "kraken": "Kraken", "binance": "Binance", "bybit": "Bybit", "okx": "OKX", "coinbase": "Coinbase"}
ROUTES = {"alpaca": "alpaca", "kraken": "kraken", "binance": "binance_testnet", "bybit": "bybit_testnet", "okx": "okx_demo"}   # the connector that sends orders there


_rates: Dict[str, Any] = {"at": 0.0}


def rates(now: float) -> Dict[str, Tuple[float, float]]:
    """Dollars for one USDT and one USDC: (middle, ask). A coin whose price is not known is left out."""
    if now - _rates["at"] > 60:
        try:
            got = {}
            for pair, t in _json("https://api.kraken.com/0/public/Ticker", {"pair": "USDTUSD,USDCUSD"})["result"].items():
                bid, ask = float(t["b"][0]), float(t["a"][0])
                if 0.5 < bid <= ask < 2:
                    got[pair[:4]] = ((bid + ask) / 2, ask)
            _rates.update(at=now, got=got)
        except Exception:
            if now - _rates["at"] > 3600:
                _rates["got"] = {}
    return {"USD": (1.0, 1.0), **_rates.get("got", {})}


def _levels(rows: Sequence[Sequence[Any]]) -> List[Level]:
    return [(float(r[0]), float(r[1])) for r in rows if float(r[0]) > 0 and float(r[1]) > 0]


def _kraken(sym: str):
    j = _json("https://api.kraken.com/0/public/Depth", {"pair": sym, "count": 100})
    if j.get("error"):
        raise ValueError("the pair is not known there")
    b = next(iter(j["result"].values()))
    return _levels(b["bids"]), _levels(b["asks"]), None


def _alpaca(sym: str):
    b = _json("https://data.alpaca.markets/v1beta3/crypto/us/latest/orderbooks", {"symbols": sym})["orderbooks"][sym]
    return _levels([(x["p"], x["s"]) for x in b["b"]]), _levels([(x["p"], x["s"]) for x in b["a"]]), None


def _plain(url: str, params: Callable[[str], Dict[str, Any]], book: Callable[[Any], Any], bids: str = "bids", asks: str = "asks"):
    def read(sym: str):
        b = book(_json(url.replace("{s}", sym), params(sym)))
        return _levels(b[bids]), _levels(b[asks]), None
    return read


BOOKS: Dict[str, Callable[[str], Any]] = {
    "alpaca": _alpaca, "kraken": _kraken,
    "binance": _plain("https://api.binance.com/api/v3/depth", lambda s: {"symbol": s, "limit": 100}, lambda j: j),
    "bybit": _plain("https://api.bybit.com/v5/market/orderbook", lambda s: {"category": "spot", "symbol": s, "limit": 100}, lambda j: j["result"], "b", "a"),
    "okx": _plain("https://www.okx.com/api/v5/market/books", lambda s: {"instId": s, "sz": 100}, lambda j: j["data"][0]),
    "coinbase": _plain("https://api.exchange.coinbase.com/products/{s}/book", lambda s: {"level": 2}, lambda j: j),
}


def _json(url: str, params: Dict[str, Any]) -> Any:
    r = httpx.get(url, params=params, timeout=6)
    r.raise_for_status()
    return r.json()


def fill(asks: Sequence[Level], dollars: float) -> Optional[float]:
    """Average price of spending `dollars` on the asks, best first; None when the shown book is too thin."""
    left, coins = dollars, 0.0
    for price, size in sorted(asks):
        take = min(left, price * size)
        coins += take / price
        left -= take
        if left <= 1e-9 * dollars:
            return dollars / coins
    return None


def compare(places: Sequence[Dict[str, Any]], dollars: float) -> List[Dict[str, Any]]:
    """`places`: venue, venue_symbol, quoted_in. One row each, the cheapest with a known fee first."""
    if not (math.isfinite(dollars) and 0 < dollars <= 1e7):
        raise ValueError("the amount must be above 0 and at most 10 million dollars")

    worth = rates(time.time())

    def one(p: Dict[str, Any]) -> Dict[str, Any]:
        v = p["venue"]
        row = {**p, "name": NAMES[v], "bid": None, "ask": None, "mid": None, "fee": None if v == "kraken" and p["venue_symbol"].startswith(PEGGED) else FEES[v], "average": None, "cost": None, "problem": None, "at": time.time()}
        try:
            bids, asks, fee = BOOKS[v](p["venue_symbol"])
            if not bids or not asks:
                raise ValueError("the book is empty")
            bid, ask = max(bids)[0], min(asks)[0]
            if bid >= ask:
                raise ValueError("the quote is crossed")
            row |= {"bid": bid, "ask": ask, "fee": fee if fee is not None else row["fee"], "average": None}
            if p["quoted_in"] not in worth:
                raise ValueError(f"the price of {p['quoted_in']} is not known")
            middle, buy = worth[p["quoted_in"]]
            row["mid"] = (bid + ask) / 2 * middle
            if average := fill(asks, dollars / buy):
                row["average"] = average * buy
            else:
                row["problem"] = "the shown book is too thin for this amount"
        except Exception as exc:
            row["problem"] = str(exc) if type(exc) is ValueError else "did not answer"
        return row
    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = list(pool.map(one, places))
    mids = sorted(r["mid"] for r in rows if r["mid"])
    if mids:
        mid = mids[len(mids) // 2] if len(mids) % 2 else (mids[len(mids) // 2 - 1] + mids[len(mids) // 2]) / 2
        for r in rows:
            if len(mids) > 2 and r["mid"] and abs(r["mid"] / mid - 1) > 0.10:   # the same letters can be two coins
                r |= {"average": None, "problem": "the price is far from the others: perhaps another coin"}
            if r["average"] is not None:
                r["cost"] = r["average"] * (1 + (r["fee"] or 0.0)) / mid - 1
    return sorted(rows, key=lambda r: (r["cost"] is None, r["fee"] is None, r["cost"] or 0.0))


def connected() -> List[str]:
    """The places whose connector has its keys."""
    out = []
    for venue, cid in ROUTES.items():
        try:
            if any(k.startswith(("key", "api_key")) and x for k, x in values(cid).items()):
                out.append(venue)
        except Exception:
            continue
    return out
