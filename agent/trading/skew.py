"""Does the delta of a name's options need the slope of its smile? (plan HR9; Hull 19.7, Gatheral ch. 5)

Volatility falls when the price rises, so an option moves less with its share than Black and Scholes say. The slope is measured
on our own stored surfaces: the change of volatility at a fixed strike against the return, moved towards none while days are few.

It is used only for a name on which it has worked: on each stored day an at-the-money option of 30 days is hedged until the
next one with the slope known by then, and the errors must be smaller than with the plain delta by more than chance allows.
Until then, and with fewer than 60 such days, the plain delta stays."""

from __future__ import annotations

import math
from datetime import date
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np

from .quant import options

LEAST, PRIOR = 60, 60        # days to judge; days of "no slope" that the estimate starts from
TENOR = 30 / 365
ONE_SIDED_95 = 1.645


def pairs(days: Sequence[Tuple[date, float, Dict[str, Any]]]) -> List[Dict[str, float]]:
    """From one stored day to the next, at the first day's price as strike: price, return, volatility before and after."""
    from .vol import engine

    out = []
    for (d0, s0, f0), (d1, s1, f1) in zip(days, days[1:]):
        gap = (d1 - d0).days
        if gap > 5:
            continue
        v0, v1 = engine.at(f0, [(0.0, TENOR)])[0], engine.at(f1, [(math.log(s0 / s1), TENOR - gap / 365)])[0]
        if v0 and v1:
            out.append({"spot": s0, "move": s1 - s0, "before": v0, "after": v1, "days": gap})
    return out


def slope(seen: Sequence[Dict[str, float]]) -> float:
    """∂σ/∂ln S: least squares through the origin, shrunk as if PRIOR days had shown none."""
    x = np.array([p["move"] / p["spot"] for p in seen])
    y = np.array([p["after"] - p["before"] for p in seen])
    ss = float(x @ x)
    return float(x @ y) / ss * len(seen) / (len(seen) + PRIOR) if ss > 0 else 0.0


def judge(seen: Sequence[Dict[str, float]]) -> Dict[str, Any]:
    """{on, slope, days, ratio, why}: hedge variance with the slope over that without it, each day with what was known before it."""
    from quant_engine import hedging

    gain, plain = [], []
    for i in range(LEAST, len(seen)):
        p = seen[i]
        c = options.Contract(p["spot"], p["spot"], TENOR, 0.0, "call", p["before"], american=False)
        later = options.Contract(p["spot"] + p["move"], p["spot"], TENOR - p["days"] / 365, 0.0, "call", p["after"], american=False)
        g, end = options.greeks([c, later])
        made = end["price"] - g["price"] - g["theta"] * p["days"]
        with_slope = hedging.skew_delta(g["delta"], g["vega"], slope(seen[:i]) / p["spot"])
        a, b = (made - g["delta"] * p["move"]) / p["spot"], (made - with_slope * p["move"]) / p["spot"]
        plain.append(a * a)
        gain.append(a * a - b * b)
    now = slope(seen)
    if len(gain) < LEAST:
        return {"on": False, "slope": now, "days": len(gain), "ratio": None, "why": f"{len(gain)} days compared; {LEAST} are needed"}
    mean, error = float(np.mean(gain)), float(np.std(gain, ddof=1)) / math.sqrt(len(gain))
    on = mean > ONE_SIDED_95 * error
    return {"on": on, "slope": now, "days": len(gain), "ratio": 1 - mean / float(np.mean(plain)),
            "why": "its hedges were better with the slope" if on else "its hedges were not better with the slope by more than chance"}


def of(conn, underlying: str) -> Dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute("SELECT day, spot::float8, surface FROM iv_surface WHERE underlying = %s ORDER BY day", (underlying,))
        return judge(pairs(cur.fetchall()))


__all__ = ["judge", "of", "pairs", "slope"]
