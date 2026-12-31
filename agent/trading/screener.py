"""Every name on the asset list, measured once a day (the Assets page, plan AR2).

These figures are for choosing and comparing. Nothing here reaches an order: sizing, the risk check
and backtests load their own checked history (`prices`, `market.context`).

    returns      simple, from closes adjusted for splits and dividends; 21, 63 and 252 sessions back
    volatility   sample deviation of the last 60 log returns × √252, or √365 for crypto (Hull 15.4)
    beta         cov(r, r_SPY) / var(r_SPY) over the days both have in the last year
    drawdown     min over the year of close / highest close so far − 1
"""

from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import httpx
import numpy as np
from loguru import logger
from psycopg2.extras import execute_values

from common.connectors import values
from common.db import connect

from . import assets, prices, register

DATA = "https://data.alpaca.markets"
LIQUID = 1_000_000.0       # dollars a day: only these get a full year of prices
BATCH = 400                # symbols in one request
YEAR, HALF = 252, 126
SECTORS = ("Basic Materials", "Communication Services", "Consumer Cyclical", "Consumer Defensive", "Energy", "Financial Services", "Healthcare",
           "Industrials", "Real Estate", "Technology", "Utilities")   # Yahoo's words; `register.sector_of` gives ours

Bar = Tuple[date, float, float]   # day, close, dollars traded


# ── one name ─────────────────────────────────────────────────────────────────
def measure(bars: Sequence[Bar], per_year: int = 252, spy: Optional[Dict[date, float]] = None) -> Optional[Dict[str, Any]]:
    """The figures of one name; None without a usable price. A figure that lacks days is None, never a guess."""
    rows = [b for b in sorted(bars) if b[1] and math.isfinite(b[1]) and b[1] > 0]
    if not rows:
        return None
    year = {252: YEAR, 365: 365}[per_year]
    rows = rows[-(year + 1):]
    c = np.array([r[1] for r in rows])
    n = len(c)

    def back(k: int) -> Optional[float]:
        return float(c[-1] / c[-1 - k] - 1) if n > k else None
    u = np.diff(np.log(c))
    month = 21 if per_year == 252 else 30
    beta = None
    if spy and per_year == 252:
        both = [(c[i] / c[i - 1] - 1, spy[rows[i][0]] / spy[rows[i - 1][0]] - 1) for i in range(1, n) if rows[i][0] in spy and rows[i - 1][0] in spy]
        if len(both) >= 60:
            x = np.array(both)
            if (v := x[:, 1].var()) > 0:
                beta = float(np.cov(x.T, bias=True)[0, 1] / v)
    half = c[-(HALF if per_year == 252 else 182):]
    traded = [r[2] for r in rows[-20:]]
    long = n >= 60
    return {"session": rows[-1][0], "price": float(c[-1]), "day": back(1), "month": back(month), "quarter": back(3 * month), "year": back(year),
            "volatility": float(np.std(u[-60:], ddof=1) * math.sqrt(per_year)) if n >= 61 else None,
            "drawdown": float((c / np.maximum.accumulate(c) - 1).min()) if long else None, "beta": beta, "from_high": float(c[-1] / c.max() - 1) if long else None,
            "dollar_volume": float(np.median(traded)) if len(traded) == 20 else None,
            "trend": [round(float(x), 6) for x in half[np.unique(np.linspace(0, len(half) - 1, 26).astype(int))]] if n >= 20 else [], "days": n}


# ── the sources ──────────────────────────────────────────────────────────────
def connected() -> bool:
    v = values("alpaca")
    return bool(v.get("key_id") and v.get("secret_key"))


def _http() -> Optional[httpx.Client]:
    if not connected():
        return None
    v = values("alpaca")
    return httpx.Client(headers={"APCA-API-KEY-ID": v["key_id"], "APCA-API-SECRET-KEY": v["secret_key"]}, timeout=40)


def _get(http: httpx.Client, url: str, params: Dict[str, Any]) -> Any:
    for attempt in range(6):
        r = http.get(url, params=params)
        if r.status_code != 429 and r.status_code < 500:
            break
        time.sleep(5 * (attempt + 1))     # 200 requests a minute on the free plan
    if r.status_code != 200:
        raise RuntimeError(f"Alpaca answered {r.status_code}")   # never the address or the keys
    return r.json()


def bars(http: httpx.Client, symbols: Sequence[str], start: date, end: date, crypto: bool = False) -> Dict[str, List[Bar]]:
    """Daily bars of all US exchanges together, adjusted. The free plan gives them 15 minutes late, which finished days are."""
    url = f"{DATA}/v1beta3/crypto/us/bars" if crypto else f"{DATA}/v2/stocks/bars"
    out: Dict[str, List[Bar]] = {}
    for i in range(0, len(symbols), BATCH):
        q: Dict[str, Any] = {"symbols": ",".join(symbols[i:i + BATCH]), "timeframe": "1Day", "start": str(start), "end": str(end), "limit": 10000}
        if not crypto:
            q |= {"feed": "sip", "adjustment": "all"}
        for _ in range(100):              # pages; a budget, not a hope
            j = _get(http, url, q)
            for s, rows in (j.get("bars") or {}).items():
                out.setdefault(s, []).extend((date.fromisoformat(b["t"][:10]), float(b["c"]), float(b["c"]) * float(b["v"])) for b in rows)
            if not j.get("next_page_token"):
                break
            q["page_token"] = j["next_page_token"]
        else:
            raise RuntimeError("the list of bars does not end")
    return out


def nasdaq_funds() -> Dict[str, bool]:
    """Symbol → is it a fund, from the exchanges' own public directory."""
    r = httpx.get("https://www.nasdaqtrader.com/dynamic/symdir/nasdaqtraded.txt", timeout=30)
    r.raise_for_status()
    lines = r.text.splitlines()
    head = lines[0].split("|")
    s, etf, test = head.index("Symbol"), head.index("ETF"), head.index("Test Issue")
    rows = [x.split("|") for x in lines[1:]]
    return {x[s]: x[etf] == "Y" for x in rows if len(x) == len(head) and x[test] == "N" and x[etf] in ("Y", "N")}


def yahoo_sectors() -> Dict[str, str]:
    import yfinance as yf
    from yfinance import EquityQuery
    out: Dict[str, str] = {}
    for theirs in SECTORS:
        ours = register.sector_of("stock", theirs, None)
        for page in range(12):
            r = yf.screen(EquityQuery("and", [EquityQuery("eq", ["region", "us"]), EquityQuery("eq", ["sector", theirs])]), size=250, offset=250 * page)
            rows = r.get("quotes") or []
            out.update({q["symbol"].replace("-", "."): ours for q in rows})
            if len(rows) < 250:
                break
    return out


COINS = {"XBT": "BTC", "XDG": "DOGE"}
MONEY = {"EUR", "GBP", "AUD", "CAD", "CHF", "JPY", "USD", "TRY", "BRL", "ZAR", "MXN", "PLN", "SGD", "AED"}   # currencies are no coins
_LISTS: Dict[str, Tuple[str, Callable[[Any], Iterable[Tuple[str, str, str, bool]]]]] = {
    "kraken": ("https://api.kraken.com/0/public/AssetPairs", lambda j: ((p["wsname"].split("/")[0], p["wsname"].split("/")[1], k, p.get("status") == "online")
                                                                        for k, p in j["result"].items() if "/" in p.get("wsname", ""))),
    "binance": ("https://api.binance.com/api/v3/exchangeInfo?permissions=SPOT&symbolStatus=TRADING", lambda j: ((p["baseAsset"], p["quoteAsset"], p["symbol"], p["status"] == "TRADING") for p in j["symbols"])),
    "bybit": ("https://api.bybit.com/v5/market/instruments-info?category=spot", lambda j: ((p["baseCoin"], p["quoteCoin"], p["symbol"], p["status"] == "Trading") for p in j["result"]["list"])),
    "okx": ("https://www.okx.com/api/v5/public/instruments?instType=SPOT", lambda j: ((p["baseCcy"], p["quoteCcy"], p["instId"], p["state"] == "live") for p in j["data"])),
    "coinbase": ("https://api.exchange.coinbase.com/products", lambda j: ((p["base_currency"], p["quote_currency"], p["id"], p["status"] == "online") for p in j)),
}


def venue_pairs(venue: str) -> List[Tuple[str, str, str]]:
    """(our symbol, the venue's symbol, quoted in) of the pairs in dollars or a dollar coin."""
    url, read = _LISTS[venue]
    r = httpx.get(url, timeout=30)
    r.raise_for_status()
    out = {}
    for base, quote, theirs, on in read(r.json()):
        s = f"{COINS.get(base, base)}/USD"
        if on and quote in ("USD", "USDT", "USDC") and base not in MONEY and assets.classify(s)[0] == "crypto":
            out[(s, quote)] = theirs
    return [(s, theirs, quote) for (s, quote), theirs in out.items()]


def _day(seconds: Any) -> date:
    return datetime.fromtimestamp(float(seconds), timezone.utc).date()


def _ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() * 1000)


# Daily candles of one pair, up to a year and a day, with the volume in dollars.
_DAYS: Dict[str, Callable[[str, date], List[Bar]]] = {
    "binance": lambda s, d: [(_day(r[0] / 1000), float(r[4]), float(r[7])) for r in _ask("https://api.binance.com/api/v3/klines", symbol=s, interval="1d", limit=367)],
    "bybit": lambda s, d: [(_day(int(r[0]) / 1000), float(r[4]), float(r[6])) for r in _ask("https://api.bybit.com/v5/market/kline", category="spot", symbol=s, interval="D", limit=367)["result"]["list"]],
    "okx": lambda s, d: [(_day(int(r[0]) / 1000), float(r[4]), float(r[7])) for back in (-2, 298) for r in      # 300 days an answer
                         _ask("https://www.okx.com/api/v5/market/candles", instId=s, bar="1Dutc", limit=300, after=_ms(d - timedelta(days=back)))["data"]],
    "coinbase": lambda s, d: [(_day(r[0]), float(r[4]), float(r[4]) * float(r[5])) for k in (1, 0) for r in
                              _ask(f"https://api.exchange.coinbase.com/products/{s}/candles", granularity=86400, start=str(d - timedelta(days=183 * (k + 1))), end=str(d - timedelta(days=184 * k)))],
    "kraken": lambda s, d: [(_day(r[0]), float(r[4]), float(r[5]) * float(r[6])) for k, rows in _ask("https://api.kraken.com/0/public/OHLC", pair=s, interval=1440)["result"].items() if k != "last" for r in rows],
}
_PACE = {"binance": (8, 0.0), "bybit": (6, 0.1), "okx": (4, 0.15), "coinbase": (2, 0.3), "kraken": (1, 1.1)}   # at once, and the wait after each


def _ask(url: str, **params: Any) -> Any:
    r = httpx.get(url, params=params, timeout=15)
    r.raise_for_status()
    return r.json()


def coins(now: float) -> str:
    """Every coin that a listed exchange trades in dollars, measured where it trades: the first in the order of `_DAYS` that answers.

    The same letters can be two coins. A price more than 10% from Alpaca's is another coin, or wrong: not used."""
    last = prices.last_final("BTC/USD", now)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT symbol, venue, venue_symbol FROM asset_venues ORDER BY quoted_in = 'USDC', quoted_in")   # USD, USDT, then USDC
        places: Dict[str, Dict[str, str]] = {}
        for s, v, theirs in cur.fetchall():
            places.setdefault(s, {}).setdefault(v, theirs)
        cur.execute("SELECT symbol FROM assets WHERE class = 'crypto' AND source = 'alpaca' AND tradable")
        ours = [r[0] for r in cur.fetchall()]
    http = _http() if ours else None
    broker: Dict[str, List[Bar]] = {}
    if http is not None:
        with http:
            broker = bars(http, ours, last - timedelta(days=380), last, crypto=True)
    rows: Dict[str, Dict[str, Any]] = {}
    for venue, read in _DAYS.items():
        todo = [(s, p[venue]) for s, p in places.items() if s not in rows and venue in p]

        def one(x: Tuple[str, str]) -> Optional[Tuple[str, Dict[str, Any]]]:
            try:
                m = measure([b for b in read(x[1], last) if b[0] <= last], 365)
            except Exception as exc:
                logger.debug(f"screener: {x[0]} at {venue}: {type(exc).__name__}")
                return None
            finally:
                time.sleep(_PACE[venue][1])
            if m is None or (last - m["session"]).days > 3:
                return None
            theirs = sorted(broker.get(x[0], []))
            if theirs and abs(m["price"] / theirs[-1][1] - 1) > 0.10:
                return None
            return x[0], {**m, "source": venue}
        with ThreadPoolExecutor(max_workers=_PACE[venue][0]) as pool:
            rows.update(r for r in pool.map(one, todo) if r)
    # Only at Alpaca: its own trades say nothing about the coin's volume, so that is left out.
    rows |= {s: {**m, "dollar_volume": None} for s, b in broker.items() if s not in rows and (m := measure(b, 365))}
    if not rows:
        raise RuntimeError("no exchange answered")
    with connect(60) as conn, conn.cursor() as cur:
        execute_values(cur, """INSERT INTO assets (symbol, name, class, currency, sector, tradable, calendar, source, updated_at) VALUES %s ON CONFLICT (symbol) DO UPDATE
                               SET updated_at = EXCLUDED.updated_at WHERE assets.source = 'venues'""",
                       [(s, s.split("/")[0], "crypto", "USD", "Crypto", False, "every_day", "venues", prices._ts(now)) for s in rows], page_size=2000)
    _save(rows, now)
    _volumes()
    return f"{len(rows)} coins to {last}"


# ── the daily job ────────────────────────────────────────────────────────────
def _part(name: str, every: float, now: float, work: Callable[[], str]) -> None:
    """Run a part when it is due. A part that fails is tried again after an hour; the others go on."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT EXTRACT(EPOCH FROM done_at)::float8, EXTRACT(EPOCH FROM tried_at)::float8 FROM screener_runs WHERE part = %s", (name,))
        done, tried = cur.fetchone() or (None, None)
        if (done is not None and now - done < every) or (tried is not None and now - tried < 3600 and (done is None or tried > done)):
            return
        cur.execute("INSERT INTO screener_runs (part, tried_at) VALUES (%s, to_timestamp(%s)) ON CONFLICT (part) DO UPDATE SET tried_at = EXCLUDED.tried_at", (name, now))
    try:
        note, ok = work(), True
    except Exception as exc:
        note, ok = f"not done: {str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__}", False
        logger.warning(f"screener {name}: {note}")
    with connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE screener_runs SET note = %s, done_at = CASE WHEN %s THEN to_timestamp(%s) ELSE done_at END WHERE part = %s", (note, ok, now, name))
    if ok:
        logger.info(f"screener {name}: {note}")


def refresh(now: Optional[float] = None) -> None:
    now = time.time() if now is None else now
    _part("list", 86400 * 0.9, now, lambda: _list(now))
    _part("kinds", 86400 * 0.9, now, _kinds)
    _part("sectors", 86400 * 7, now, _sectors)
    for v in _LISTS:
        _part(f"venue:{v}", 86400 * 0.9, now, lambda v=v: _venues(v, now))
    _part("coins", 86400 * 0.9, now, lambda: coins(now))
    _part("figures", 3600 * 6 if _new_day(now) else 86400 * 0.9, now, lambda: figures(now))


def _new_day(now: float) -> bool:
    """True once a session has finished that the figures do not have yet."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session FROM asset_stats WHERE symbol = 'SPY'")
        row = cur.fetchone()
    return row is None or row[0] < prices.last_final("SPY", now)


def _list(now: float) -> str:
    n = register.refresh_all(now)       # the names in use are refreshed without a broker too
    if not n["listed"]:
        raise RuntimeError("the broker's list did not come")
    return f"{n['listed']} names"


def _kinds() -> str:
    got = nasdaq_funds()
    if len(got) < 5000:
        raise RuntimeError("the exchanges' directory is incomplete")
    with connect(60) as conn, conn.cursor() as cur:
        execute_values(cur, "UPDATE assets a SET class = x.k FROM (VALUES %s) x (s, k) WHERE a.symbol = x.s AND a.class IN ('stock', 'fund') AND a.class <> x.k",
                       [(s, "fund" if f else "stock") for s, f in got.items()], page_size=20000)
    return f"{sum(got.values())} funds, {len(got) - sum(got.values())} stocks"


def _sectors() -> str:
    got = yahoo_sectors()
    if len(got) < 2000:
        raise RuntimeError("the list of sectors is incomplete")
    with connect(60) as conn, conn.cursor() as cur:
        execute_values(cur, "UPDATE assets a SET sector = x.k FROM (VALUES %s) x (s, k) WHERE a.symbol = x.s AND a.class = 'stock' AND a.sector IS DISTINCT FROM x.k", list(got.items()), page_size=20000)
        cur.execute("SELECT count(*) FROM assets WHERE class = 'stock' AND sector IS NOT NULL")
        return f"{cur.fetchone()[0]} stocks have a sector"


def _venues(venue: str, now: float) -> str:
    got = venue_pairs(venue)
    if len(got) < 20:
        raise RuntimeError("the list of pairs is incomplete")
    with connect(60) as conn, conn.cursor() as cur:
        execute_values(cur, "INSERT INTO asset_venues (symbol, venue, venue_symbol, quoted_in, updated_at) VALUES %s ON CONFLICT (symbol, venue, quoted_in) "
                            "DO UPDATE SET venue_symbol = EXCLUDED.venue_symbol, updated_at = EXCLUDED.updated_at",
                       [(s, venue, t, q, prices._ts(now)) for s, t, q in got], page_size=5000)
        cur.execute("DELETE FROM asset_venues WHERE venue = %s AND updated_at < to_timestamp(%s) - INTERVAL '1 second'", (venue, now))
    return f"{len(got)} pairs"


def figures(now: float) -> str:
    http = _http()
    if http is None:
        raise RuntimeError("Alpaca is not connected")
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT symbol FROM assets WHERE class <> 'crypto' AND tradable AND exchange IS DISTINCT FROM 'OTC' ORDER BY symbol")
        stocks = [r[0] for r in cur.fetchall()]
    end = prices.last_final("SPY", now)
    with http:
        spy = {d: c for d, c, _ in bars(http, ["SPY"], end - timedelta(days=380), end).get("SPY", [])}
        if len(spy) < 200:
            raise RuntimeError("SPY has no full year of prices")
        done, liquid = 0, []
        for i in range(0, len(stocks), BATCH):      # a month for all: enough for the price and the volume
            part = bars(http, stocks[i:i + BATCH], end - timedelta(days=40), end)
            rows = {s: m for s, b in part.items() if (m := measure(b))}
            more = {s for s, m in rows.items() if (m["dollar_volume"] or 0) >= LIQUID}
            liquid += sorted(more)
            done += _save({s: m for s, m in rows.items() if s not in more}, now)
        for i in range(0, len(liquid), BATCH):
            part = bars(http, liquid[i:i + BATCH], end - timedelta(days=380), end)
            done += _save({s: m for s, b in part.items() if (m := measure(b, spy=spy))}, now)
    with connect(60) as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM asset_stats WHERE updated_at < to_timestamp(%s) - INTERVAL '10 days'", (now,))
    _volumes()
    return f"{done} names to {end}, {len(liquid)} with a full year"


def _volumes() -> None:
    with connect(60) as conn, conn.cursor() as cur:
        cur.execute("UPDATE assets a SET dollar_volume = s.dollar_volume FROM asset_stats s WHERE s.symbol = a.symbol AND s.dollar_volume IS NOT NULL AND a.dollar_volume IS DISTINCT FROM s.dollar_volume")


COLS = ("symbol", "session", "price", "day", "month", "quarter", "year", "volatility", "drawdown", "beta", "from_high", "dollar_volume", "trend", "days", "source", "updated_at")


def _save(rows: Dict[str, Dict[str, Any]], now: float) -> int:
    if not rows:
        return 0
    data = [tuple({"source": "alpaca", **m, "symbol": s, "updated_at": prices._ts(now)}[c] for c in COLS) for s, m in rows.items()]
    with connect(60) as conn, conn.cursor() as cur:
        execute_values(cur, f"INSERT INTO asset_stats ({', '.join(COLS)}) VALUES %s ON CONFLICT (symbol) DO UPDATE SET " + ", ".join(f"{c} = EXCLUDED.{c}" for c in COLS[1:]),
                       data, page_size=1000)
    return len(data)


# ── live prices for the rows on the screen ───────────────────────────────────
_live: Dict[str, Tuple[float, Optional[Dict[str, Any]]]] = {}
KEEP = 5.0


def live(symbols: Sequence[str], now: Optional[float] = None) -> Dict[str, Dict[str, Any]]:
    """Last trade or, for crypto, the middle of the quote; with its time. Names without one are left out."""
    global _live
    now = time.time() if now is None else now
    names = [prices.canonical(s) for s in symbols][:100]
    ask = [s for s in dict.fromkeys(names) if now - _live.get(s, (0.0, None))[0] >= KEEP]
    http = _http() if ask else None
    if http is not None:
        with http:
            for crypto in (False, True):
                part = [s for s in ask if ("/" in s) == crypto]
                if not part:
                    continue
                url = f"{DATA}/v1beta3/crypto/us/snapshots" if crypto else f"{DATA}/v2/stocks/snapshots"
                j = _get(http, url, {"symbols": ",".join(part)} | ({} if crypto else {"feed": "iex"}))
                got = j.get("snapshots", {}) if crypto else j
                for s in part:
                    _live[s] = (now, _snapshot(got.get(s) or {}, crypto))
    if coins := [s for s in ask if "/" in s and not _live.get(s, (0.0, None))[1]]:
        got = _binance(coins)
        _live.update({s: (now, got.get(s)) for s in coins})
    if len(_live) > 5000:
        _live = {k: v for k, v in _live.items() if now - v[0] < KEEP}
    return {s: v for s in names if (v := _live.get(s, (0.0, None))[1])}


def _binance(coins: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    """The quote at Binance, in one request, for coins that Alpaca does not price."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT DISTINCT ON (symbol) venue_symbol, symbol FROM asset_venues WHERE venue = 'binance' AND symbol = ANY(%s) ORDER BY symbol, quoted_in = 'USDC', quoted_in", (list(coins),))
        names = dict(cur.fetchall())
    if not names:
        return {}
    at = datetime.now(timezone.utc).isoformat()
    try:
        rows = _ask("https://api.binance.com/api/v3/ticker/bookTicker", symbols=json.dumps(list(names), separators=(",", ":")))
    except Exception as exc:
        logger.debug(f"screener: live prices at Binance: {type(exc).__name__}")
        return {}
    out = {}
    for r in rows:
        bid, ask = float(r["bidPrice"]), float(r["askPrice"])
        if 0 < bid <= ask:
            out[names[r["symbol"]]] = {"price": (bid + ask) / 2, "at": at, "bid": bid, "ask": ask, "source": "Binance"}
    return out


def _snapshot(x: Dict[str, Any], crypto: bool) -> Optional[Dict[str, Any]]:
    q, t = x.get("latestQuote") or {}, x.get("latestTrade") or {}
    bid, ask = float(q.get("bp") or 0), float(q.get("ap") or 0)
    good = 0 < bid <= ask
    if crypto and good:
        price, at = (bid + ask) / 2, q.get("t")
    elif t.get("p"):
        price, at = float(t["p"]), t.get("t")
    else:
        return None
    return {"price": price, "at": at, "bid": bid if good else None, "ask": ask if good else None, "source": "Alpaca" if crypto else "Alpaca (IEX)"}
