"""What the gate finds out about the market by itself (plan HR1, TDR5, TDR7).

No caller passes history in, so none can forget it. For every underlying in the order
and the book: adjusted daily closes on NYSE sessions, joined by date, up to 500 of them.

- at least `min_history` returns: used as they are;
- a short but usable history: the engine simulates the name on a stand-in's returns
  (its sector fund, else SPY) and charges the worse of two cases;
- missing, unusable or over 3 sessions old: named in `no_history`, which refuses new risk.

The order's own symbols also get their 20-session median volume, open interest and
sessions to expiry; whatever is missing counts as zero or unknown, so it refuses.
Only finished sessions are used, so one download serves the whole day.
"""

from __future__ import annotations

import math
import os
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import pandas as pd
from loguru import logger

from common import events

from . import prices, register
from ._compat import agent_module
from .quant import gateway

RULES = 6  # version of the gate's rules, stored in every request
WINDOW = 500
MAX_STALE = 3
VOLUME_DAYS = 20
MARKET = "SPY"
SECTOR_FUND = {
    "Technology": "XLK", "Financials": "XLF", "Financial Services": "XLF", "Energy": "XLE", "Healthcare": "XLV",
    "Health Care": "XLV", "Industrials": "XLI", "Consumer Discretionary": "XLY", "Consumer Cyclical": "XLY",
    "Consumer Staples": "XLP", "Consumer Defensive": "XLP", "Utilities": "XLU", "Materials": "XLB",
    "Basic Materials": "XLB", "Real Estate": "XLRE", "Communication Services": "XLC",
}

_bars: Dict[Tuple[str, date], pd.DataFrame] = {}
_sectors: Dict[str, Optional[str]] = {}
_funds: set = set()
CALM_FUND = 0.02   # a day's standard deviation; a fund that moves more (borrowed money, one company) is tested like a company
_down: List[str] = []  # not empty: the last download raised, and what is missing is not known
_interest: Dict[Tuple[str, date], float] = {}


def _sessions():
    return agent_module("agency.sessions")


def last_session(now: float) -> date:
    """The latest session whose closing prices are final."""
    s = _sessions()
    t = datetime.fromtimestamp(now, tz=timezone.utc)
    d = t.astimezone(s.NEW_YORK).date()
    return d if s.is_session(d) and t >= s.settled_at(d) else s.add(d, -1)


def today(now: float) -> date:
    return datetime.fromtimestamp(now, tz=timezone.utc).astimezone(_sessions().NEW_YORK).date()


def sessions_until(expiry: date, now: float) -> int:
    s = _sessions()
    return s.number(expiry) - s.number(today(now))


def fetch_bars(symbols: Mapping[str, str], start: date, end: date) -> Dict[str, pd.DataFrame]:
    """Adjusted daily bars (Close, Volume in units) by date from our own store. Missing symbols are left out."""
    got = prices.load(symbols, start, end)
    for s, f in got.items():
        if f.attrs["missing"]:
            logger.warning(f"{s}: no price for {len(f.attrs['missing'])} sessions, last {f.attrs['missing'][-1]}")
    return got


def fetch_open_interest(symbol: str) -> Optional[float]:
    provider = agent_module("options_market").options_provider
    if not provider.is_configured():
        return None
    oi = getattr(provider.trading_client.get_option_contract(symbol), "open_interest", None)
    return float(oi) if oi is not None else None


def bars(symbols: Mapping[str, str], now: float, fetch: bool = True) -> Dict[str, pd.DataFrame]:
    """Bars on finished sessions, by date; a download that failed is tried again next time."""
    s, end = _sessions(), last_session(now)
    want = {k: c for k, c in symbols.items() if (k, end) not in _bars}
    if want and not fetch and _down:
        raise ConnectionError(_down[-1])
    if want and fetch:
        _down.append("the last download failed")
        for k in [k for k in _bars if k[1] != end]:
            del _bars[k]
        with events.span("market_data", symbols=sorted(want), asked=len(want)) as ev:
            got = fetch_bars(want, s.add(end, -(WINDOW + 1)), end)
            ev.set(got=len(got), missing=sorted(set(want) - set(got)))
            if set(want) - set(got):
                ev.unknown("no price history")
        for k, f in got.items():
            f = f.copy()
            f.index = [pd.Timestamp(t).date() for t in f.index]
            f = f[[d <= end and s.is_session(d) for d in f.index]]
            if len(f):
                attrs = dict(f.attrs)
                f = f[~f.index.duplicated(keep="last")].sort_index()
                f.attrs = attrs
                _bars[(k, end)] = f
        _down.clear()
    return {k: _bars[(k, end)] for k in symbols if (k, end) in _bars}


def forget() -> None:
    """Read the store again at the next question."""
    _bars.clear()


def _judge(f: Optional[pd.DataFrame], end: date) -> Optional[str]:
    """Why this history cannot be used, or None."""
    if f is None or f.empty:
        return "no price history"
    bad = [d for d, x in f["Close"].items() if not (math.isfinite(x) and x > 0)]
    if bad:
        return f"unusable price on {bad[-1]}"
    if held := [d for d in f.attrs.get("held", {}) if d <= end]:
        d = max(held)
        return f"price of {d} {f.attrs['held'][d]}"
    s = _sessions()
    old = s.number(end) - s.number(f.index[-1])
    return f"last price is {old} sessions old" if old > MAX_STALE else None


def problem(now: float) -> Optional[str]:
    """Why today's decisions would rest on old prices, or None: the market's own daily series."""
    try:
        end = last_session(now)
        f = bars({MARKET: "equity"}, now).get(MARKET)
        if why := _judge(f, end):
            return f"{MARKET}: {why}"
        old = _sessions().number(end) - _sessions().number(f.index[-1])
        return f"{MARKET}: the last session is missing" if old else None
    except Exception as exc:
        return f"prices not available ({type(exc).__name__})"


def is_open(now: float) -> bool:
    return _sessions().place(datetime.fromtimestamp(now, tz=timezone.utc))[1]


def histories(names: Mapping[str, str], sectors: Mapping[str, Optional[str]], now: float,
              min_history: int, fetch: bool = True) -> Tuple[Dict[str, List[float]], Dict[str, List[float]], Dict[str, str]]:
    """(returns by name on common dates, stand-in returns by name, reasons for the rest)."""
    if not names:
        return {}, {}, {}
    end = last_session(now)
    funds = {u: SECTOR_FUND.get(sectors.get(u) or "", MARKET) for u in names}
    frames = bars({**{f: "equity" for f in [*funds.values(), MARKET]}, **names}, now, fetch)
    why = {k: r for k in {*names, *funds.values(), MARKET} if (r := _judge(frames.get(k), end))}
    full = {k: frames[k]["Close"] for k in frames if k not in why and len(frames[k]) > min_history}
    keep = [u for u in names if u in full]
    short = [u for u in names if u not in full and u not in why]

    def common(ks: Iterable[str]) -> List[date]:
        sets = [set(full[k].index) for k in ks]
        return sorted(set.intersection(*sets)) if sets else []

    while True:
        stand_in = {u: next((f for f in (funds[u], MARKET) if f in full), None) for u in short}
        days = common([*keep, *{f for f in stand_in.values() if f}])
        if len(days) > min_history or not keep:
            break
        # Dates that do not overlap: the shortest record is simulated on a stand-in instead.
        worst = min(keep, key=lambda k: (len(full[k]), k))
        keep.remove(worst)
        short.append(worst)

    def rets(k: str) -> List[float]:
        return [float(x) for x in full[k].loc[days].pct_change().iloc[1:]]

    reasons = {u: why[u] for u in names if u in why}
    proxies = {}
    for u, f in stand_in.items():
        if f is None or len(days) <= min_history:
            reasons[u] = "short history and no stand-in"
        else:
            proxies[u] = rets(f)
    return {u: rets(u) for u in keep}, proxies, reasons


def daily_vol(symbol: str, now: float, asset_class: str = "equity") -> Optional[float]:
    """Standard deviation of the last 60 daily returns."""
    f = bars({symbol: asset_class}, now).get(symbol)
    if _judge(f, last_session(now)) or len(f) < 21:
        return None
    sd = float(f["Close"].pct_change().dropna().iloc[-60:].std())
    return sd if math.isfinite(sd) and sd > 0 else None


def trading(symbol: str) -> Tuple[Optional[float], Optional[float]]:
    """(daily volatility, mean daily volume) from the bars already loaded; None where they are not."""
    from . import costs

    ends = [k[1] for k in _bars if k[0] == symbol]
    if not ends:
        return None, None
    f = _bars[(symbol, max(ends))]
    return costs.inputs(f["Close"], f["Volume"] if "Volume" in f else None)


def _open_interest(symbol: str, now: float, fetch: bool = True) -> Optional[float]:
    key = (symbol, last_session(now))
    if key not in _interest and not fetch:
        return None
    if key not in _interest:
        try:
            oi = fetch_open_interest(symbol)
        except Exception as exc:
            logger.warning(f"open interest of {symbol} unavailable: {exc}")
            oi = None
        if oi is None or not math.isfinite(oi):
            return None
        _interest[key] = oi
    return _interest[key]


def context(orders: Iterable["gateway.OrderProposal"], holdings: Iterable["gateway.Holding"], now: float,
            limits: "gateway.RiskLimits", fetch: bool = True) -> Tuple[Dict[str, List[float]], Dict[str, Any]]:
    """(returns_history, context) for the engine request. With `fetch` False only what an earlier
    call has loaded is used, and the rest is missing: the gate downloads nothing under its lock."""
    ordered = [o.instrument for o in orders]
    names: Dict[str, str] = {}
    sectors: Dict[str, Optional[str]] = {}
    for inst in [*ordered, *(h.instrument for h in holdings)]:
        if inst.asset_class == "event":
            continue
        u = inst.option.underlying if inst.option else inst.symbol
        names[u] = "crypto" if inst.asset_class == "crypto" else "equity"
        sectors[u] = sectors.get(u) or inst.sector
    ctx: Dict[str, Any] = {"rules": RULES, "proxies": {}, "no_history": {}, "volume": {}, "open_interest": {},
                           "sessions_to_expiry": {}}
    known = register.problems(names, now, fetch)
    if fetch and names:
        _sectors.update(register.sectors(names))
        _funds.update(register.funds(names))
    sectors = {u: s or _sectors.get(u) for u, s in sectors.items()}
    try:
        returns, ctx["proxies"], ctx["no_history"] = histories(names, sectors, now, int(limits.min_history), fetch)
        frames = bars({i.symbol: names[i.symbol] for i in ordered if i.symbol in names}, now, fetch)
    except Exception as exc:  # nothing is known: the engine refuses new risk
        logger.error(f"gate: price history unavailable: {exc}")
        returns, frames = {}, {}
        ctx["no_history"] = {u: "price history unavailable" for u in names}
    def sd(f: Optional[pd.DataFrame]) -> float:
        return float(f["Close"].pct_change().std()) if f is not None and len(f) > 20 else math.nan

    end = last_session(now)
    if (v := sd(_bars.get((MARKET, end)))) > 0:
        ctx["market_vol"] = v
    ctx["funds"] = sorted(u for u in names if u in _funds and sd(_bars.get((u, end))) < CALM_FUND)
    for u, why in known.items():   # nobody knows it, not in dollars, or its record is old: no new risk
        returns.pop(u, None)        # with a history the engine would not look at the reason
        ctx["proxies"].pop(u, None)
        ctx["no_history"][u] = why
    if ev := [i.symbol for i in [*ordered, *(h.instrument for h in holdings)] if i.asset_class == "event"]:
        from . import digitals
        ctx["events"] = digitals.windows(ev, now, fetch)
    for i in ordered:
        if i.option:
            ctx["sessions_to_expiry"][i.symbol] = sessions_until(i.option.expiry, now)
            oi = _open_interest(i.symbol, now, fetch)
            if oi is not None:
                ctx["open_interest"][i.symbol] = oi
        elif i.symbol in frames and "Volume" in frames[i.symbol]:
            v = float(frames[i.symbol]["Volume"].iloc[-VOLUME_DAYS:].fillna(0).median())
            if math.isfinite(v):
                ctx["volume"][i.symbol] = v
    return returns, ctx
