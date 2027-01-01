"""Where the Workspace charts get their data. For looking at only: the gate loads its own prices.

A line is written `[source:]CODE[@field]`, for example `SPY`, `kraken:BTC-USD`, `SPY@volume`,
`treasury:10Y`, `fred:CPIAUCSL`, `ledger:RESULT`. Without a source, the page's default is used.
A source that cannot answer raises NoData with the reason; nothing is filled in or quietly swapped.
"""
from __future__ import annotations

import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

import httpx
from loguru import logger

import option_history
from agent.trading.db import connect
from common import chart_shapes as cs
from common.chart_shapes import NotEnough
from common import treasury as treasury_site
from common.connectors import env
from common.treasury import TERMS


class NoData(NotEnough):
    """A source did not answer, or has nothing for this request."""


# ── Shared cache: six charts of one symbol ask the source once ───────────────

_cache: Dict[str, tuple] = {}
_locks: Dict[str, threading.Lock] = {}
_guard = threading.Lock()


def cached(key: str, ttl: float, load: Callable[[], Any]) -> Any:
    with _guard:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1]
        value = load()
        with _guard:
            if len(_cache) >= 400:
                for k in sorted(_cache, key=lambda k: _cache[k][0])[:200]:
                    _cache.pop(k, None)
            _cache[key] = (time.monotonic(), value)
        return value


def many(items: List[Any], load: Callable[[Any], Any]) -> List[Any]:
    with ThreadPoolExecutor(max_workers=max(1, min(8, len(items)))) as ex:
        return list(ex.map(load, items))


def iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


# ── Periods ──────────────────────────────────────────────────────────────────

RANGES = ["1D", "5D", "1M", "3M", "6M", "1Y", "5Y", "MAX"]
DAYS = {"1D": 1, "5D": 7, "1M": 31, "3M": 92, "6M": 183, "1Y": 366, "5Y": 1827, "MAX": None}
PERIOD = {"1D": "1d", "5D": "5d", "1M": "1mo", "3M": "3mo", "6M": "6mo", "1Y": "1y", "5Y": "5y", "MAX": "max"}
EVERY = {"1D": "5m", "5D": "15m", "1M": "1h", "3M": "1d", "6M": "1d", "1Y": "1d", "5Y": "1wk", "MAX": "1mo"}
# Shapes that need the path inside a day. Yahoo keeps 5-minute bars for 60 days, hourly for two years.
FINE = {"1D": "5m", "5D": "5m", "1M": "5m", "3M": "1h", "6M": "1h", "1Y": "1h"}
SPOKEN = {"5m": "5-minute", "15m": "15-minute", "1h": "hourly", "4h": "4-hour", "1d": "daily", "1wk": "weekly", "1mo": "monthly"}


def when(t: str) -> datetime:
    d = datetime.fromisoformat(t)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def time_key(every: str) -> Callable[[str], str]:
    """How times are matched between lines: the instant, the date, the ISO week or the month."""
    if every == "1mo":
        return lambda t: t[:7]
    if every == "1wk":
        return lambda t: "%d-%02d" % datetime.fromisoformat(t[:10]).isocalendar()[:2]
    if every == "1d":
        return lambda t: t[:10]
    return lambda t: when(t).astimezone(timezone.utc).isoformat()


# ── Price sources ────────────────────────────────────────────────────────────

def bar(t, o, h, l, c, v) -> Optional[Dict]:
    o, h, l, c = float(o), float(h), float(l), float(c)
    if not all(map(math.isfinite, (o, h, l, c))):
        return None
    v = float(v) if v is not None and math.isfinite(float(v)) else 0.0
    return {"t": t, "o": o, "h": max(h, o, c), "l": min(l, o, c), "c": c, "v": v}


def frame_bars(df, daily: bool) -> List[cs.Bar]:
    rows = (bar(t.strftime("%Y-%m-%d") if daily else t.isoformat(), o, h, l, c, v)
            for t, o, h, l, c, v in zip(df.index, df["Open"], df["High"], df["Low"], df["Close"], df["Volume"]))
    return [b for b in rows if b]


class Yahoo:
    id, name = "yahoo", "Yahoo Finance"

    @staticmethod
    def why_not() -> Optional[str]:
        return None

    @staticmethod
    def bars(symbol: str, rng: str, every: str) -> tuple:
        def load():
            import yfinance as yf
            try:
                t = yf.Ticker(symbol)
                df = t.history(period=PERIOD.get(rng, rng), interval=every, auto_adjust=True, prepost=False, timeout=15)
                rows = [] if df is None or df.empty else frame_bars(df, every in ("1d", "1wk", "1mo"))
                return rows, (t.history_metadata or {}).get("currency") if rows else None
            except Exception as e:
                logger.warning(f"chart prices for {symbol}: {type(e).__name__}")
                raise NoData(f"Yahoo Finance did not answer for {symbol}. Try again in a minute.")
        rows, cur = cached(f"y:{symbol}:{rng}:{every}", 60 if every in ("5m", "15m", "1h") else 300, load)
        if len(rows) < 2:
            raise NoData(f"Yahoo Finance has no prices for {symbol} in this period. Check the symbol.")
        return rows, cur, every


KRAKEN = "https://api.kraken.com/0/public/"
KRAKEN_BASE = {"BTC": "XBT", "DOGE": "XDG"}
PAIR = re.compile(r"([A-Z0-9]{2,8})-(USD|EUR|GBP)")


def kraken(method: str, symbol: str, ttl: float = 5, **params) -> Any:
    m = PAIR.fullmatch(symbol)
    if not m:
        raise NoData(f"Kraken trades crypto only, for example BTC-USD; {symbol} is not a crypto pair.")
    pair = KRAKEN_BASE.get(m[1], m[1]) + m[2]

    def load():
        try:
            r = httpx.get(KRAKEN + method, params={"pair": pair, **params}, timeout=10)
            r.raise_for_status()
            body = r.json()
        except Exception as e:
            logger.warning(f"chart {method} for {symbol}: {type(e).__name__}")
            raise NoData("Kraken did not answer. Try again in a minute.")
        if body.get("error"):
            raise NoData(f"Kraken does not trade {symbol}." if "Unknown asset" in str(body["error"]) else "Kraken refused the request. Try again in a minute.")
        return next(v for k, v in body["result"].items() if k != "last")
    return cached(f"k:{method}:{pair}:{sorted(params.items())}", ttl, load)


class Kraken:
    id, name = "kraken", "Kraken"
    # Kraken gives the last 720 bars of any length; the length is chosen so the period fits.
    MINUTES = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440, "1wk": 10080}
    FITS = {"1D": "5m", "5D": "15m", "1M": "4h", "3M": "4h", "6M": "1d", "1Y": "1d", "5Y": "1wk", "MAX": "1wk"}

    @staticmethod
    def why_not() -> Optional[str]:
        return None

    @classmethod
    def bars(cls, symbol: str, rng: str, every: str) -> tuple:
        days = DAYS.get(rng, 731)
        if every not in cls.MINUTES or (days and days * 1440 / cls.MINUTES[every] > 719):
            every = cls.FITS.get(rng, "1d")
        rows = kraken("OHLC", symbol, ttl=30, interval=cls.MINUTES[every])
        start = time.time() - days * 86400 if days else 0
        whole = every in ("1d", "1wk")
        out = [bar(iso(x[0])[:10] if whole else iso(x[0]), x[1], x[2], x[3], x[4], x[6]) for x in rows if x[0] >= start]
        out = [b for b in out if b]
        if len(out) < 2:
            raise NoData(f"Kraken has no prices for {symbol} in this period.")
        return out, symbol.rsplit("-", 1)[1], every


class Alpaca:
    id, name = "alpaca", "Alpaca (IEX)"

    @staticmethod
    def _client():
        from agent.alpaca_data import provider
        return provider

    @classmethod
    def why_not(cls) -> Optional[str]:
        try:
            ok = cls._client().is_configured()
        except Exception:
            ok = False
        return None if ok else "Connect Alpaca under Settings, Connections."

    @classmethod
    def bars(cls, symbol: str, rng: str, every: str) -> tuple:
        why = cls.why_not()
        if why:
            raise NoData(why)
        p = cls._client()
        kind, sym = p.resolve_symbol(symbol)
        if kind == "stock" and not re.fullmatch(r"[A-Z]{1,5}(\.[A-Z])?", sym):
            raise NoData(f"Alpaca has US shares and crypto only; {symbol} is neither.")
        days = DAYS.get(rng, 731) or 3650

        def load():
            from alpaca.data.enums import Adjustment, DataFeed
            from alpaca.data.requests import CryptoBarsRequest, StockBarsRequest
            from alpaca.data.timeframe import TimeFrame, TimeFrameUnit
            tf = {"5m": TimeFrame(5, TimeFrameUnit.Minute), "15m": TimeFrame(15, TimeFrameUnit.Minute), "1h": TimeFrame.Hour,
                  "1d": TimeFrame.Day, "1wk": TimeFrame.Week, "1mo": TimeFrame.Month}[every]
            start = datetime.now(timezone.utc) - timedelta(days=max(days, 5))
            try:
                if kind == "crypto":
                    df = p.crypto_client.get_crypto_bars(CryptoBarsRequest(symbol_or_symbols=sym, timeframe=tf, start=start)).df
                else:
                    df = p.stock_client.get_stock_bars(StockBarsRequest(symbol_or_symbols=sym, timeframe=tf, start=start,
                                                                       adjustment=Adjustment.ALL, feed=DataFeed.IEX)).df
            except Exception as e:
                logger.warning(f"chart prices for {symbol} (Alpaca): {type(e).__name__}")
                raise NoData(f"Alpaca did not answer for {symbol}. Check its connection under Settings.")
            if df is None or df.empty:
                return []
            df = df.xs(sym, level=0).tz_convert("America/New_York" if kind == "stock" else "UTC")
            df = df.rename(columns=str.capitalize)
            daily = every in ("1d", "1wk", "1mo")
            if kind == "stock" and not daily:
                df = df.between_time("09:30", "15:59")
            rows = frame_bars(df, daily)
            if rng == "1D":
                rows = [b for b in rows if b["t"][:10] == rows[-1]["t"][:10]]
            return rows
        rows = cached(f"a:{symbol}:{rng}:{every}", 60, load)
        if len(rows) < 2:
            raise NoData(f"Alpaca has no prices for {symbol} in this period.")
        return rows, "USD", every


PRICE_SOURCES = {c.id: c for c in (Yahoo, Kraken, Alpaca)}


# ── Rates, economy, your account ─────────────────────────────────────────────

TREASURY_YEARS = 10


def _treasury_year(y: int) -> List[Dict]:
    this = datetime.now(timezone.utc).year

    def load():
        try:
            return [{"t": d.isoformat(), "y": v} for d, v in sorted(treasury_site.year(y).items())]
        except Exception as e:
            logger.warning(f"treasury yields {y}: {type(e).__name__}")
            raise NoData("The US Treasury site did not answer. Try again later.")
    return cached(f"t:{y}", 3600 if y >= this else 86400, load)


def treasury(rng: str = "1Y") -> List[Dict]:
    """Daily par yields published by the US Treasury, oldest first."""
    this = datetime.now(timezone.utc).year
    days = DAYS[rng] or TREASURY_YEARS * 366
    first = min(this - 1, (datetime.now(timezone.utc) - timedelta(days=days)).year)
    rows = sorted((r for y in many(list(range(first, this + 1)), _treasury_year) for r in y), key=lambda r: r["t"])
    if not rows:
        raise NoData("The US Treasury has published no yields for this period.")
    return rows


# id: (name, class); a rate is already a percentage, a level only makes sense against its own past
FRED = {"FEDFUNDS": ("Federal funds rate", "yield"), "UNRATE": ("Unemployment rate", "yield"), "BAMLH0A0HYM2": ("High-yield bond spread", "yield"),
        "CPIAUCSL": ("Consumer prices", "level"), "GDP": ("Gross domestic product", "level"), "INDPRO": ("Industrial production", "level"),
        "DTWEXBGS": ("US dollar index", "level"), "VIXCLS": ("VIX at the close", "volatility")}


def fred(code: str, rng: str) -> List[Dict]:
    key = env("FRED_API_KEY")
    if not key:
        raise NoData("Connect FRED under Settings, Connections. The key is free.")

    def load():
        try:
            r = httpx.get("https://api.stlouisfed.org/fred/series/observations",
                          params={"series_id": code, "api_key": key, "file_type": "json", "observation_start": "1990-01-01"}, timeout=15)
            r.raise_for_status()
            return [{"t": o["date"], "c": float(o["value"])} for o in r.json().get("observations", []) if o.get("value") not in (None, "", ".")]
        except Exception as e:                       # the address holds the key: log the kind of error only
            logger.warning(f"fred {code}: {type(e).__name__}")
            raise NoData("FRED did not answer. Check its key under Settings, Connections.")
    return since(cached(f"f:{code}", 3600, load), rng)


def since(rows: List[Dict], rng: str) -> List[Dict]:
    if not DAYS[rng] or not rows:
        return rows
    start = (datetime.now(timezone.utc) - timedelta(days=DAYS[rng])).strftime("%Y-%m-%d")
    return [r for r in rows if r["t"][:10] >= start]


def book_rows(rng: str) -> List[Dict]:
    """The recorded value of the account; `nav` is None where a price was missing."""
    days = DAYS[rng]
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT updated_at, nav, cash_balance, reason, flow FROM portfolio_state
                       WHERE %s::int IS NULL OR updated_at >= NOW() - make_interval(days => %s::int) ORDER BY id""", (days, days))
        return [{"t": t.isoformat(), "nav": None if why == "unknown" else float(n), "cash": float(c), "flow": float(f)}
                for t, n, c, why, f in cur.fetchall()]


LEDGER = {"NAV": ("Net worth", "money"), "CASH": ("Cash", "money"), "RESULT": ("Account result", "price")}


def ledger(code: str, rng: str) -> List[Dict]:
    rows = book_rows(rng)
    if code == "CASH":
        out = [{"t": r["t"], "c": r["cash"]} for r in rows]
    elif code == "NAV":
        out = [{"t": r["t"], "c": r["nav"]} for r in rows]
    else:
        # Money moved while the value was unknown is carried to the next known value.
        known, carry = [], 0.0
        for r in rows:
            carry += r["flow"]
            if r["nav"] is not None:
                known.append((r["t"], r["nav"], carry))
                carry = 0.0
        out = [{"t": t, "c": v} for (t, _, _), v in zip(known, cs.account_growth([n for _, n, _ in known], [f for _, _, f in known]))] if known else []
    if sum(r["c"] is not None for r in out) < 2:
        raise NoData("There are fewer than two known values of your account in this period, so there is nothing to draw yet.")
    return out


# ── One line ─────────────────────────────────────────────────────────────────

FIELDS = {"open": "Open", "high": "High", "low": "Low", "volume": "Volume", "change": "Change, %", "volatility": "Volatility, 20 periods"}
TOKEN = re.compile(r"^(?:(yahoo|kraken|alpaca|treasury|fred|ledger):)?([A-Z0-9^][A-Z0-9.\-=^]{0,14})(?:@(%s))?$" % "|".join(FIELDS))
YIELD_SYMBOLS = {"^IRX", "^FVX", "^TNX", "^TYX"}


@dataclass
class Token:
    source: str                 # "" means the default of the page
    code: str
    field: str = ""

    @property
    def text(self) -> str:
        return (self.source + ":" if self.source else "") + self.code + ("@" + self.field if self.field else "")


def parse(raw: str) -> Token:
    """Strict: codes are upper case, sources and fields lower case, whatever was typed."""
    raw = raw.strip()
    head, _, rest = raw.rpartition(":")
    code, _, fld = rest.partition("@")
    if head.lower() in ("", "option") and option_history.is_contract(code.upper()):
        if fld.lower() not in ("", *option_history.FIELDS):
            raise ValueError(f"“{fld[:24]}” is not a figure of an option.")
        return Token("option", code.upper(), "" if fld.lower() == "price" else fld.lower())
    if head.lower() == "option":
        raise ValueError(f"“{rest[:24]}” is not an option contract. Open one from Invest, Options.")
    m = TOKEN.match((head.lower() + ":" if head else "") + code.upper() + ("@" + fld.lower() if fld else ""))
    if not m:
        raise ValueError(f"“{raw[:24]}” is not a symbol.")
    t = Token(m[1] or "", m[2], m[3] or "")
    known = {"treasury": TERMS, "fred": FRED, "ledger": LEDGER}.get(t.source)
    if known is not None and (t.code not in known or t.field):
        raise ValueError(f"“{raw[:24]}” is not a series of that source.")
    return t


@dataclass
class Line:
    name: str
    rows: List[Dict]                     # t, c
    cls: str                             # price, level, yield, money, volume, change, volatility
    source: str
    every: str
    cur: Optional[str] = None
    crypto: bool = False
    notes: List[str] = field(default_factory=list)


def pick(source: str, code: str):
    """The feed for a price symbol; `auto` is the one free source that covers every asset type."""
    if source in ("", "auto"):
        return Yahoo
    if source not in PRICE_SOURCES:
        raise NoData(f"This chart needs prices, and {source} has none.")
    return PRICE_SOURCES[source]


def line(t: Token, default: str, rng: str, every: Optional[str] = None) -> Line:
    every = every or EVERY[rng]
    if t.source == "treasury":
        rows = [{"t": r["t"], "c": r["y"][t.code]} for r in since(treasury(rng), rng) if t.code in r["y"]]
        out = Line(f"US {t.code} yield", rows, "yield", "US Treasury", "1d")
    elif t.source == "fred":
        name, cls = FRED[t.code]
        out = Line(name, fred(t.code, rng), cls, "FRED", "1d", notes=["Economic figures stand at the period they describe; they were published later, and may have been revised."])
    elif t.source == "ledger":
        name, cls = LEDGER[t.code]
        out = Line(name, ledger(t.code, rng), cls, "Your ledger", "", cur="USD")
    elif t.source == "option":
        if why := option_history.why_not():
            raise NoData(why)
        which = t.field or "price"
        got_ = cached(f"og:{t.code}", 600, lambda: option_history.days(t.code, treasury("1Y")))
        rows = [{"t": r["t"], "c": r[which]} for r in since(got_, rng) if r[which] is not None]
        if len(rows) < 2:
            raise NoData(f"{option_history.name(t.code)} has fewer than two days with a trade{'' if which == 'price' else ' that fits a volatility'} in this period. Few contracts trade every day; choose a longer period or a strike nearer to the price.")
        out = Line(f"{option_history.name(t.code)} {option_history.FIELDS[which].lower()}", rows, {"price": "price", "iv": "volatility"}.get(which, which), "Alpaca, worked out by our engine", "1d", cur="USD" if which == "price" else None,
                   notes=["From the last trade of each day, which can be hours older than the close of its stock."])
    else:
        feed = pick(t.source or default, t.code)
        bars, cur, got = feed.bars(t.code, rng, every)
        crypto = bool(PAIR.fullmatch(t.code))
        cls = "yield" if t.code in YIELD_SYMBOLS else "price"
        name, rows = t.code, [{"t": b["t"], "c": b["c"]} for b in bars]
        if t.field in ("open", "high", "low", "volume"):
            rows = [{"t": b["t"], "c": b[t.field[0]]} for b in bars]
            if t.field == "volume":
                cls = "volume"
                if not any(r["c"] for r in rows):
                    raise NoData(f"{feed.name} has no volume for {t.code}.")
        elif t.field == "change":
            rows, cls = [{"t": b["t"], "c": 100 * (b["c"] / a["c"] - 1)} for a, b in zip(bars, bars[1:]) if a["c"] > 0], "change"
        elif t.field == "volatility":
            v = cs.moving_volatility([b["c"] for b in bars], per_year(bars))
            rows, cls = [{"t": b["t"], "c": x} for b, x in zip(bars, v) if x is not None], "volatility"
        if t.field:
            name += " " + FIELDS[t.field].lower()
        out = Line(name, rows, cls, feed.name, got, cur, crypto)
    if len(out.rows) < 2:
        raise NoData(f"{out.source} has fewer than two values for {out.name} in this period. Choose a longer period.")
    return out


def per_year(rows: List[Dict]) -> float:
    """Observations per calendar year, from the data itself: right for shares (about 252) and crypto (365)."""
    span = (when(rows[-1]["t"]) - when(rows[0]["t"])).total_seconds()
    if span <= 0:
        raise NotEnough("The period is too short to express per year.")
    return (len(rows) - 1) / (span / (365.25 * 86400))


def to_dollars(ln: Line, rng: str, every: str) -> Line:
    """A price in another currency, at the exchange rate of the same time."""
    cur, unit = ln.cur, 1.0
    if cur == "GBp":                             # London quotes in pence
        cur, unit = "GBP", 0.01
    if cur != "USD":
        fx, _, _ = Yahoo.bars(f"{cur}USD=X", rng, every)
        a = cs.align({"p": ln.rows, "x": fx}, key=time_key(every))
        ln.rows = [{"t": t, "c": p * x * unit} for t, p, x in zip(a["t"], a["c"]["p"], a["c"]["x"])]
    else:
        ln.rows = [{"t": r["t"], "c": r["c"] * unit} for r in ln.rows]
    ln.cur = "USD"
    return ln


def step(tokens: List[Token], rng: str) -> Optional[str]:
    """Bar length for comparing one month: hourly bars start at :30 for shares and at :00 for crypto, so they never meet."""
    if rng != "1M" or len(tokens) < 2:
        return None
    return "1d" if any(t.source in ("treasury", "fred", "ledger") for t in tokens) else "15m"


def together(lines: List[Line], rng: str) -> tuple:
    """Lines on their shared times only. Returns times, one list per line, and what the reader must know."""
    notes: List[str] = []
    got = {ln.every for ln in lines if ln.every}
    once_a_day = "1d" in got or any(not ln.every for ln in lines)
    fine = got & {"5m", "15m", "1h", "4h"}
    if fine and once_a_day and len(lines) > 1:
        raise NotEnough("One of these has a single value a day. Choose one month or longer.")
    if len(fine) > 1:
        raise NotEnough("These sources do not have bars of the same length for this period. Choose another period, or one source for all.")
    # The coarsest length wins: a daily figure becomes the last one of its week or month.
    every = next((e for e in ("1mo", "1wk", "1d", *fine) if e in got), "1d" if len(lines) > 1 else "")
    if not got and every:                        # only the account's own records: they share their times
        every = ""
    if any(ln.source == "Kraken" for ln in lines) and len({ln.source for ln in lines}) > 1 and every in ("1wk", "1mo"):
        raise NotEnough("Kraken's weeks start on another day. Choose one year or less, or Yahoo for all.")
    curs = {ln.cur for ln in lines if ln.cls == "price" and ln.cur}
    if len(curs) > 1:
        lines = [to_dollars(ln, rng, every) if ln.cls == "price" and ln.cur else ln for ln in lines]
        notes.append("All prices in US dollars.")
    elif curs == {"GBp"}:
        notes.append("Prices in pence.")
    rows = {str(i): [r for r in ln.rows if r["c"] is not None] for i, ln in enumerate(lines)}
    a = cs.align(rows, key=time_key(every))
    if len({ln.crypto for ln in lines if ln.cls in ("price", "volume", "change")}) > 1:
        notes.append("Shared trading times only, so crypto weekends are left out.")
    for ln in lines:
        notes += [n for n in ln.notes if n not in notes]
    return a["t"], [a["c"][str(i)] for i in range(len(lines))], lines, notes
