"""Price, implied volatility and Greeks of one option contract, day by day. For looking at only: no order, size or limit reads it.

Each day stands by itself: the contract's last trade of the day, the close of its underlying as it was traded, that day's Treasury
curve and the dividends up to expiry. The engine finds the volatility that gives this price (an American option on a tree, Hull
ch. 21) and works the Greeks out at it: delta per $1, gamma per $1, theta per calendar day, vega per point of volatility, per share.
A day whose price fits no volatility has a price and nothing else; nothing is carried over from another day.
"""
from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List

from agent.options_market import options_provider
from agent.trading import prices, pricing_context
from agent.trading.quant import options
from common.treasury import TERMS

CODE = re.compile(r"[A-Z]{1,6}\d?\d{6}[CP]\d{8}")
FIELDS = {"price": "Price", "iv": "Implied volatility", "delta": "Delta", "gamma": "Gamma", "theta": "Theta", "vega": "Vega"}
GREEKS = ("delta", "gamma", "theta", "vega")
BACK = 400                     # days


def is_contract(code: str) -> bool:
    return bool(CODE.fullmatch(code)) and pricing_context.parse(code) is not None


def name(code: str) -> str:
    o = pricing_context.parse(code)
    return f"{o.underlying} {o.strike:g}{o.right[0].upper()} {o.expiry.day} {o.expiry:%b %y}"


def why_not() -> str | None:
    return None if options_provider.is_configured() else "Connect Alpaca under Settings, Connections."


def days(code: str, curve: List[Dict[str, Any]], now: float | None = None) -> List[Dict[str, Any]]:
    """[{t, price, iv, delta, gamma, theta, vega}] oldest first; None where a day's price fits no volatility. `curve`: Treasury rows."""
    now = time.time() if now is None else now
    o = pricing_context.parse(code)
    bars = options_provider.get_bars(code, BACK)
    if bars is None or bars.empty:
        return []
    traded = {t.date(): float(c) for t, c in bars["Close"].items() if c > 0}
    first = min(traded)
    spot = prices.load([o.underlying], first, adjusted=False, now=now).get(o.underlying)
    if spot is None or spot.empty:
        return []
    close = {t.date() if hasattr(t, "date") else t: float(c) for t, c in spot["Close"].dropna().items()}
    paid = prices.dividends([o.underlying], first - timedelta(days=pricing_context.YEAR + 35), now).get(o.underlying, [])
    out: List[Dict[str, Any]] = []
    contracts, at = [], []
    for day in sorted(traded):
        if day not in close or day >= o.expiry:          # an unfinished day, or no time left
            continue
        known = [r for r in curve if r["t"] <= day.isoformat()]
        row: Dict[str, Any] = {"t": day.isoformat(), "price": traded[day], "iv": None, **dict.fromkeys(GREEKS)}
        out.append(row)
        if not known or (day - date.fromisoformat(known[-1]["t"])).days > 7:
            continue
        noon = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc).timestamp()
        tau = pricing_context.years(o.expiry, noon)
        rate = options.curve_rate(sorted((TERMS[k][1], v) for k, v in known[-1]["y"].items()), tau)
        divs = [((d.ex_date - day).days / 365.0, d.cash) for d in pricing_context.project(paid, day, o.expiry)]
        base = dict(spot=close[day], strike=o.strike, tau=tau, rate=rate, right=o.right, dividends=divs)
        try:
            iv = options.implied_vol(options.Contract(**base), traded[day])
        except ValueError:                               # below its lowest value: the last trade was at another time than the close
            iv = None
        if iv:
            row["iv"] = 100 * iv
            contracts.append(options.Contract(**base, sigma=iv))
            at.append(row)
    for row, g in zip(at, options.greeks(contracts) if contracts else []):
        if g:
            row.update({k: g[k] for k in GREEKS})
    return out


def by_strike(points: List[tuple], spot: float, base: float, tau: float, rate: float, which: str) -> List[List[float]]:
    """A Greek of the call at each strike. `points`: (strike in % of spot, volatility in %); `base`: the forward brought back to today."""
    got = options.greeks([options.Contract(base, k / 100 * spot, tau, rate, "call", iv / 100) for k, iv in points])
    return [[k, g[which]] for (k, _), g in zip(points, got) if g and g[which] is not None]


__all__ = ["FIELDS", "GREEKS", "by_strike", "days", "is_contract", "name", "why_not"]
