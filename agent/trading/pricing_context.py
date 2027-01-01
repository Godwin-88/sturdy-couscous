"""What an option is priced with: one spot, rate, set of dividends and volatility for everybody (plan BR3, HR4, HR6).

The gate, the chain, the risk book, the hedger and every screen come here, so the same option has the same
delta everywhere. The numbers come from the Rust engine (`quant.options`); this module finds the inputs:

    rate        US Treasury par curve, stored by day (`yield_curve`); refused when over 3 sessions old
    dividends   announced ones, and last year's repeated as an estimate; per today's share
    volatility  solved from the midpoint of the option's own quote; a supplier's figure is only shown beside ours
    time        calendar days / 365, one day at least, as the gate counts

Nothing is assumed: without a curve, a known dividend record or a two-sided quote there is no volatility, and
the reason is on the quote (`Quote.problem`). The gate then refuses new risk in that option; an exit passes.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Callable, Dict, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from loguru import logger
from psycopg2.extras import execute_values

from common import clock
from common import treasury
from common.db import connect

from . import market, prices
from ._compat import agent_module
from .quant import gateway, options

MAX_CURVE_AGE = 3        # sessions
ASK_AGAIN = 1800         # seconds before the Treasury is asked again for a day it did not have
YEAR = 364               # days: last year's ex-date on the same weekday
SPECIAL = 3.0            # a dividend this many times the usual one is not repeated
LOWEST_VOL = 0.01        # an option without time value moves with the stock: priced at the lowest volatility
BESIDE = 0.10            # neighbouring strikes within this distance test the quote of an order
STALE = 60.0             # seconds between the stock's quote and now
# Seconds between the quotes of one chain when it has too few strikes to show it. Alpaca's free feed also changes the
# quotes ("quotes are modified"), so with enough strikes the engine measures how far apart they are.
LAG_S = 2.0

_curve: Dict[str, Any] = {"asked": 0.0, "day": None, "points": []}


class NoRate(LookupError):
    """There is no interest-rate curve of the last sessions."""


class Dividend(NamedTuple):
    ex_date: date
    cash: float
    announced: bool        # False: last year's, repeated


def today(now: float) -> date:
    return datetime.fromtimestamp(now, tz=timezone.utc).date()


def years(expiry: date, now: float) -> float:
    return max((expiry - today(now)).days, 1) / 365.0


# ── rate ─────────────────────────────────────────────────────────────────────
def _stored(now: float) -> Tuple[Optional[date], List[Tuple[float, float]]]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT day, years, percent FROM yield_curve
                       WHERE day = (SELECT MAX(day) FROM yield_curve WHERE day <= %s) ORDER BY years""", (market.today(now),))
        rows = cur.fetchall()
    return (rows[0][0], [(float(y), float(p)) for _, y, p in rows]) if rows else (None, [])


def _download(now: float) -> None:
    year = market.today(now).year
    got = treasury.year(year)
    if len(got) < 2:                       # the first days of a year
        got = {**treasury.year(year - 1), **got}
    at = datetime.fromtimestamp(now, tz=timezone.utc)
    rows = [(d, k, treasury.TERMS[k][1], v, at) for d, ys in sorted(got.items())[-30:] for k, v in ys.items()]
    with connect() as conn, conn.cursor() as cur:
        cur.executemany("INSERT INTO yield_curve (day, term, years, percent, known_at) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING", rows)


def curve(now: Optional[float] = None) -> Tuple[date, List[Tuple[float, float]]]:
    """(day, [(years, percent)]) of the last published curve; NoRate when it is over 3 sessions old."""
    now = clock.now() if now is None else now
    s, last = market._sessions(), market.last_session(now)
    if _curve["day"] is None or _curve["day"] < last:
        _curve["day"], _curve["points"] = _stored(now)
        if (_curve["day"] is None or _curve["day"] < last) and not 0 <= now - _curve["asked"] < ASK_AGAIN:
            _curve["asked"] = now
            try:
                _download(now)
                _curve["day"], _curve["points"] = _stored(now)
            except Exception as exc:
                logger.warning(f"Treasury curve not loaded: {type(exc).__name__}")
    day = _curve["day"]
    if day is None:
        raise NoRate("no interest-rate curve is known")
    if (age := s.number(last) - s.number(day)) > MAX_CURVE_AGE:
        raise NoRate(f"the interest-rate curve is {age} sessions old")
    return day, list(_curve["points"])


def rate(expiry: date, now: Optional[float] = None) -> float:
    """Continuous rate for an option's own maturity."""
    now = clock.now() if now is None else now
    return options.curve_rate(curve(now)[1], years(expiry, now))


def bill_rate(now: Optional[float] = None) -> float:
    """What cash earns: the continuous rate of a three-month bill."""
    return options.curve_rate(curve(now)[1], 0.25)


def past_rates(first: date) -> int:
    """Store the curves from the year of `first` on that we do not have, for a test over the past. Returns the days added;
    raises when the Treasury does not answer, because a test without an interest rate means nothing."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT extract(year FROM day)::int, count(DISTINCT day) FROM yield_curve GROUP BY 1")
        have = dict(cur.fetchall())
    this, added = market.today(clock.now()).year, 0
    for y in range(first.year, this):
        if have.get(y, 0) >= 245:           # a year has about 250 published days
            continue
        rows = [(d, k, treasury.TERMS[k][1], v, clock.utc()) for d, ys in sorted(treasury.year(y).items()) for k, v in ys.items()]
        with connect() as conn, conn.cursor() as cur:
            execute_values(cur, "INSERT INTO yield_curve (day, term, years, percent, known_at) VALUES %s ON CONFLICT DO NOTHING", rows, page_size=1000)
        added += len({r[0] for r in rows})
    return added


# ── dividends ────────────────────────────────────────────────────────────────
def project(paid: Sequence[Tuple[date, float]], day: date, until: date) -> List[Dividend]:
    """Dividends with an ex-date after `day`, up to `until`: the announced ones, then last year's repeated."""
    ahead = [Dividend(d, v, True) for d, v in paid if day < d <= until]
    past = [(d, v) for d, v in paid if day - timedelta(days=YEAR) < d <= day]
    if not past:
        return ahead
    usual = median(v for _, v in past)
    regular = [(d, v) for d, v in past if v <= SPECIAL * usual]
    gaps = [(b - a).days for (a, _), (b, _) in zip(regular, regular[1:])]
    apart = timedelta(days=(median(gaps) if gaps else YEAR) / 2)
    last = max(d for d, _ in paid if d <= until)         # nothing is repeated close to the last one we know
    k = 1
    while regular and regular[0][0] + timedelta(days=YEAR * k) <= until:
        for d, v in regular:
            e = d + timedelta(days=YEAR * k)
            if e > day and e > last + apart and e <= until:
                ahead.append(Dividend(e, v, False))
        k += 1
    return sorted(ahead)


def dividends(symbols: Iterable[str], until: date, now: float) -> Dict[str, List[Dividend]]:
    """By underlying; a name whose record nobody knows is left out."""
    day = today(now)
    got = prices.dividends(symbols, day - timedelta(days=400), now)
    return {s: project(v, day, until) for s, v in got.items()}


def terms(expiry: date, divs: Sequence[Dividend], now: float) -> Dict[str, Any]:
    """The part of a quote or contract that does not depend on its strike."""
    day = today(now)
    return {"rate": rate(expiry, now), "american": True,
            "dividends": [[(d.ex_date - day).days / 365.0, d.cash] for d in divs if day < d.ex_date <= expiry]}


# ── quotes ───────────────────────────────────────────────────────────────────
class _Option(NamedTuple):
    symbol: str
    underlying: str
    expiry: date
    right: str
    strike: float


def parse(symbol: str) -> Optional[_Option]:
    """An OCC symbol, or None for anything else."""
    s = str(symbol or "").upper()
    if len(s) <= 12 or s.startswith("EC:") or not any(c.isdigit() for c in s):
        return None
    try:
        root, expiry, right, strike = agent_module("option_utils").parse_contract_symbol(s)
        expiry = expiry.date() if hasattr(expiry, "date") else date.fromisoformat(str(expiry)[:10])
        return _Option(symbol, root, expiry, "put" if str(right).upper().startswith("P") else "call", float(strike))
    except Exception:
        return None


class Row(NamedTuple):
    symbol: str
    bid: float
    ask: float


def check(underlying: str, bid: float, ask: float, rows: Sequence[Row], now: float,
          divs: Optional[Sequence[Dividend]] = None) -> Dict[str, Dict[str, Any]]:
    """Volatility, Greeks, `problem` and `pricing` by symbol for options on one underlying, tested against each other."""
    opts = [(o, r) for r in rows if (o := parse(r.symbol)) and o.expiry >= today(now)]
    if not opts:
        return {}
    spot = (bid + ask) / 2 if bid > 0 and ask > 0 else 0.0
    if spot <= 0:
        return _nothing(opts, f"there is no price of {underlying}")
    if divs is None:
        known = dividends([underlying], max(o.expiry for o, _ in opts), now)
        if underlying not in known:
            return _nothing(opts, f"the dividends of {underlying} are not known")
        divs = known[underlying]
    by_day: Dict[date, dict] = {}
    try:
        for o, r in opts:
            e = by_day.setdefault(o.expiry, {"tau": years(o.expiry, now), "rows": [], **terms(o.expiry, divs, now)}) \
                if o.expiry not in by_day else by_day[o.expiry]
            e["rows"].append({"symbol": o.symbol, "strike": o.strike, "right": o.right, "bid": float(r.bid or 0), "ask": float(r.ask or 0)})
    except NoRate as exc:
        return _nothing(opts, str(exc))
    expiries = [{k: v for k, v in e.items() if k != "american"} for e in by_day.values()]
    try:
        out = options.check_chain({"spot": spot, "spot_slack": max(ask - bid, 0.0) / 2, "lag_s": LAG_S, "american": True, "expiries": expiries})
    except ValueError as exc:
        return _nothing(opts, str(exc))
    for o, _ in opts:
        e = by_day[o.expiry]
        out[o.symbol]["pricing"] = {k: e[k] for k in ("rate", "dividends", "american")}
        out[o.symbol]["spot"] = spot
    return out


def _nothing(opts, why: str) -> Dict[str, Dict[str, Any]]:
    return {o.symbol: {"iv": None, "iv_bid": None, "iv_ask": None, "greeks": None, "problem": why, "pricing": None, "spot": None} for o, _ in opts}


def contract(symbol: str, spot: float, sigma: float, pricing: Mapping[str, Any], now: float) -> "options.Contract":
    o = parse(symbol)
    return options.Contract(spot, o.strike, years(o.expiry, now), pricing["rate"], o.right, sigma,
                            dividends=[tuple(d) for d in pricing["dividends"]], american=pricing["american"])


def _single(symbol: str, q: "gateway.Quote", spot: float, pricing: Mapping[str, Any], now: float) -> Optional[float]:
    """Volatility of an option already held whose quote is one-sided or at its lowest value: it must still be weighed."""
    if q.mid <= 0:
        return None
    try:
        return options.implied_vol(contract(symbol, spot, 0.2, pricing, now), q.mid)
    except ValueError as exc:
        return LOWEST_VOL if "below" in str(exc) or "no time value" in str(exc) else None


def neighbours(o: _Option) -> List[Row]:
    """Quotes of the strikes around an option, same expiry, from Alpaca."""
    provider = agent_module("options_market").options_provider
    return [Row(r["symbol"], r.get("bid") or 0.0, r.get("ask") or 0.0)
            for r in provider.raw_chain(o.underlying, o.expiry.isoformat(), o.strike * (1 - BESIDE), o.strike * (1 + BESIDE))]


def price(quotes: Mapping[str, "gateway.Quote"], now: float, ordered: Iterable[str] = (),
          beside: Optional[Callable[[_Option], List[Row]]] = None) -> Dict[str, "gateway.Quote"]:
    """The same quotes with what every option in them is priced with. `ordered` are the options of a new order:
    they are also tested against their neighbours when their quote is Alpaca's."""
    out = dict(quotes)
    groups: Dict[str, List[_Option]] = {}
    for s in quotes:
        if o := parse(s):
            groups.setdefault(o.underlying, []).append(o)
    if not groups:
        return out
    try:
        divs = dividends(groups, max(o.expiry for g in groups.values() for o in g), now)
    except Exception as exc:
        logger.error(f"dividends not loaded: {type(exc).__name__}: {exc}")
        divs = {}
    ordered = set(ordered)
    for und, opts in groups.items():
        stock = quotes.get(und)
        if stock is None:                    # the gate has no price of the underlying either
            continue
        rows, unread = {o.symbol: Row(o.symbol, quotes[o.symbol].bid, quotes[o.symbol].ask) for o in opts}, None
        for o in {(o.expiry, o.strike): o for o in opts if o.symbol in ordered and quotes[o.symbol].source == "alpaca"}.values():
            try:
                for r in (beside or neighbours)(o):
                    rows.setdefault(r.symbol, r)
            except Exception as exc:
                logger.warning(f"quotes beside {o.symbol} not read: {type(exc).__name__}")
                unread = "the quotes beside it could not be read, so it could not be tested"
        try:
            found = check(und, stock.bid, stock.ask, list(rows.values()), now, divs[und]) if und in divs else \
                _nothing([(o, None) for o in opts], f"the dividends of {und} are not known")
        except Exception as exc:
            logger.error(f"options on {und} not priced: {type(exc).__name__}: {exc}")
            found = _nothing([(o, None) for o in opts], "the option could not be priced")
        age = now - gateway._epoch(stock.ts)
        for o in opts:
            q, f = quotes[o.symbol], found.get(o.symbol)
            if f is None:                    # past its expiry: settlement, not pricing
                continue
            why = f["problem"] or (unread if o.symbol in ordered else None) or \
                (f"the price of {und} is {age:.0f} seconds old" if age > STALE else None)
            iv = f["iv"]
            if iv is None and f["pricing"]:
                iv = _single(o.symbol, q, f["spot"], f["pricing"], now)
            out[o.symbol] = replace(q, implied_vol=iv, underlying_price=f["spot"] or q.underlying_price, pricing=f["pricing"], problem=why)
    return out


def assignment(symbol: str, spot: float, now: float) -> Optional[Dividend]:
    """The next ex-date on which a short call may be exercised against its seller (Hull 15.12), or None."""
    o = parse(symbol)
    if o is None or o.right != "call" or o.expiry <= today(now):
        return None
    divs = dividends([o.underlying], o.expiry, now).get(o.underlying) or []
    t = options.assignment_dates(contract(symbol, spot, 0.2, terms(o.expiry, divs, now), now)) if divs else []
    return next((d for d in divs if t and abs((d.ex_date - today(now)).days / 365.0 - t[0]) < 1e-9), None)


__all__ = ["Dividend", "NoRate", "Row", "assignment", "check", "contract", "curve", "dividends", "price", "project", "rate"]
