"""Chart shapes built from bars and trades (pure: no clock, no I/O).

These feed the Workspace page only. No order, size or risk number is read from here.

Conventions: a bar is a dict t/o/h/l/c/v in time order; `t` is an ISO string; prices are in the
instrument's own currency. A shape built from bars inherits their resolution, and says so in the API note.
"""
from __future__ import annotations

import math
from typing import Callable, Dict, List, Optional, Sequence

import numpy as np

Bar = Dict[str, float]
MAX_SHAPES = 2000


class NotEnough(ValueError):
    """The data cannot support this chart; the message is shown to the user."""


def nice_step(x: float) -> float:
    """The smallest of 1, 2, 2.5, 5 times a power of ten that is >= x."""
    if not (math.isfinite(x) and x > 0):
        raise NotEnough("The price does not move enough to draw this chart.")
    p = 10.0 ** math.floor(math.log10(x))
    for m in (1, 2, 2.5, 5, 10):
        if m * p >= x * (1 - 1e-12):
            return m * p
    return 10 * p


def true_ranges(bars: Sequence[Bar]) -> List[float]:
    """Wilder (1978): max(H-L, |H-C_prev|, |L-C_prev|); the first bar has no previous close."""
    out = []
    for i, b in enumerate(bars):
        if i == 0:
            out.append(b["h"] - b["l"])
        else:
            pc = bars[i - 1]["c"]
            out.append(max(b["h"] - b["l"], abs(b["h"] - pc), abs(b["l"] - pc)))
    return out


def atr(bars: Sequence[Bar], n: int = 14) -> float:
    """Wilder's average true range: a simple mean of the first n, then (prev*(n-1) + TR)/n."""
    if len(bars) < n:
        raise NotEnough(f"This chart needs at least {n} bars to measure the usual range; there are {len(bars)}.")
    tr = true_ranges(bars)
    a = sum(tr[:n]) / n
    for x in tr[n:]:
        a = (a * (n - 1) + x) / n
    return a


def _budget(n: float) -> None:
    if n > MAX_SHAPES:
        raise NotEnough("The size is too small for this period: it would draw thousands of pieces. Choose a larger size.")


def renko(bars: Sequence[Bar], box: float) -> List[Dict]:
    """Bricks of one size from closes. A reversal needs two boxes from the last close (Nison 1994)."""
    if box <= 0:
        raise NotEnough("The brick size must be above zero.")
    if not bars:
        return []
    _budget(sum(abs(b["c"] - a["c"]) for a, b in zip(bars, bars[1:])) / box)
    # Whole boxes from an anchor, so a long run of bricks cannot drift.
    base = math.floor(bars[0]["c"] / box + 1e-9)
    top = bottom = base            # the last brick covers [bottom, top], in boxes
    out: List[Dict] = []
    for b in bars[1:]:
        x = b["c"] / box
        while x >= top + 1 - 1e-9:
            bottom, top = top, top + 1
            out.append({"t": b["t"], "lo": bottom * box, "hi": top * box, "up": True})
        while x <= bottom - 1 + 1e-9:
            top, bottom = bottom, bottom - 1
            out.append({"t": b["t"], "lo": bottom * box, "hi": top * box, "up": False})
    return out


def point_and_figure(bars: Sequence[Bar], box: float, reversal: int = 3) -> List[Dict]:
    """Columns of X and O from closes; a new column needs `reversal` boxes the other way (du Plessis 2012).

    A column is {up, lo, hi} in whole boxes, both ends included; the next column starts one box inside.
    """
    if box <= 0 or reversal < 1:
        raise NotEnough("The box size and the reversal must be above zero.")
    if not bars:
        return []
    _budget(sum(abs(b["c"] - a["c"]) for a, b in zip(bars, bars[1:])) / box)
    up_box = lambda p: math.floor(p / box + 1e-9)      # highest box reached going up
    dn_box = lambda p: math.ceil(p / box - 1e-9)       # lowest box reached going down
    first = bars[0]["c"]
    cols: List[Dict] = []
    cur: Optional[Dict] = None
    for b in bars[1:]:
        u, d = up_box(b["c"]), dn_box(b["c"])
        if cur is None:
            if u > up_box(first):
                cur = {"up": True, "lo": up_box(first) + 1, "hi": u, "t": b["t"]}
            elif d < dn_box(first):
                cur = {"up": False, "lo": d, "hi": dn_box(first) - 1, "t": b["t"]}
            continue
        if cur["up"]:
            if u > cur["hi"]:
                cur["hi"] = u
            elif d <= cur["hi"] - reversal:
                cols.append(cur)
                cur = {"up": False, "lo": d, "hi": cur["hi"] - 1, "t": b["t"]}
        else:
            if d < cur["lo"]:
                cur["lo"] = d
            elif u >= cur["lo"] + reversal:
                cols.append(cur)
                cur = {"up": True, "lo": cur["lo"] + 1, "hi": u, "t": b["t"]}
    if cur:
        cols.append(cur)
    return cols


def accumulate(bars: Sequence[Bar], full: Callable[[Dict], bool]) -> List[Dict]:
    """Join bars until `full(joined)`; the last piece may be unfinished and is marked `open`."""
    out: List[Dict] = []
    cur: Optional[Dict] = None
    for b in bars:
        if cur is None:
            cur = {"t": b["t"], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"], "v": b["v"]}
        else:
            cur.update(h=max(cur["h"], b["h"]), l=min(cur["l"], b["l"]), c=b["c"], v=cur["v"] + b["v"])
        cur["end"] = b["t"]
        if full(cur):
            out.append(cur)
            cur = None
    if cur:
        out.append({**cur, "open": True})
    return out


def range_bars(bars: Sequence[Bar], size: float) -> List[Dict]:
    """A new bar whenever high minus low reaches `size` (it can overshoot by one source bar)."""
    if size <= 0:
        raise NotEnough("The range must be above zero.")
    return accumulate(bars, lambda c: c["h"] - c["l"] >= size * (1 - 1e-9))


def tick_bars(trades: Sequence[Dict], n: int) -> List[Dict]:
    """A new bar every n trades. A trade is t/p/q/side."""
    if n < 1:
        raise NotEnough("The number of trades per bar must be at least 1.")
    out = []
    for i in range(0, len(trades), n):
        part = trades[i:i + n]
        ps = [x["p"] for x in part]
        bar = {"t": part[0]["t"], "end": part[-1]["t"], "o": ps[0], "h": max(ps), "l": min(ps), "c": ps[-1],
               "v": sum(x["q"] for x in part)}
        if len(part) < n:
            bar["open"] = True
        out.append(bar)
    return out


def value_area(weights: Sequence[float], share: float = 0.70) -> Dict[str, int]:
    """Point of control and value area (Steidlmayer; Dalton 1990), as row indices, both ends included.

    Grows from the fullest row to whichever neighbouring row is fuller until `share` is inside.
    """
    total = float(sum(weights))
    if total <= 0:
        raise NotEnough("There is no volume in this period.")
    poc = lo = hi = int(np.argmax(weights))
    inside = weights[poc]
    while inside < share * total - 1e-9 and (lo > 0 or hi < len(weights) - 1):
        below = weights[lo - 1] if lo > 0 else -1.0
        above = weights[hi + 1] if hi < len(weights) - 1 else -1.0
        if above >= below:
            hi += 1
            inside += above
        else:
            lo -= 1
            inside += below
    return {"poc": poc, "lo": lo, "hi": hi}


def _grid(lo: float, hi: float, rows: int):
    step = nice_step((hi - lo) / rows)
    first = math.floor(lo / step + 1e-9)
    last = max(first, math.ceil(hi / step - 1e-9) - 1)
    return step, first, last


def volume_profile(bars: Sequence[Bar], rows: int = 32) -> Dict:
    """Volume at price. Each bar's volume is spread evenly over its low-high range (an estimate)."""
    if not bars or sum(b["v"] for b in bars) <= 0:
        raise NotEnough("This instrument has no traded volume, so there is no volume profile.")
    step, first, last = _grid(min(b["l"] for b in bars), max(b["h"] for b in bars), rows)
    n = last - first + 1
    vol, up = np.zeros(n), np.zeros(n)
    edges = (first + np.arange(n + 1)) * step
    for b in bars:
        width = b["h"] - b["l"]
        if width <= 0:
            i = min(n - 1, max(0, int(math.floor(b["c"] / step + 1e-9)) - first))
            part = np.zeros(n)
            part[i] = b["v"]
        else:
            part = b["v"] * np.clip(np.minimum(edges[1:], b["h"]) - np.maximum(edges[:-1], b["l"]), 0, None) / width
        vol += part
        if b["c"] >= b["o"]:
            up += part
    return {"step": step, "rows": [{"p": float(edges[i]), "v": float(vol[i]), "up": float(up[i])} for i in range(n)],
            **value_area(vol.tolist())}


LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def market_profile(bars: Sequence[Bar], per_letter: int = 6, rows: int = 32) -> Dict:
    """Time at price for one session (Steidlmayer): one letter per `per_letter` bars per price row it touched."""
    if len(bars) < 2:
        raise NotEnough("The session has just begun; there is no profile yet.")
    if math.ceil(len(bars) / per_letter) > len(LETTERS):
        raise NotEnough("The session is too long for this letter period.")
    step, first, last = _grid(min(b["l"] for b in bars), max(b["h"] for b in bars), rows)
    out = [{"p": (first + i) * step, "s": ""} for i in range(last - first + 1)]
    for k in range(0, len(bars), per_letter):
        part = bars[k:k + per_letter]
        lo, hi = min(b["l"] for b in part), max(b["h"] for b in part)
        a = max(first, math.floor(lo / step + 1e-9))
        z = min(last, max(a, math.ceil(hi / step - 1e-9) - 1))
        for r in range(a, z + 1):
            out[r - first]["s"] += LETTERS[k // per_letter]
    start = bars[:per_letter * 2]
    return {"step": step, "rows": out, "ib_low": min(b["l"] for b in start), "ib_high": max(b["h"] for b in start),
            **value_area([len(r["s"]) for r in out])}


def footprint(trades: Sequence[Dict], columns: int = 8, rows: int = 18) -> Dict:
    """Volume at price inside each slice of trades, split by who crossed the spread."""
    if len(trades) < columns * 5:
        raise NotEnough("There are too few trades to draw a footprint.")
    ps = [x["p"] for x in trades]
    if max(ps) <= min(ps):
        raise NotEnough("The price has not moved in the last trades.")
    step, first, last = _grid(min(ps), max(ps), rows)
    size = math.ceil(len(trades) / columns)
    cols = []
    for i in range(0, len(trades), size):
        part = trades[i:i + size]
        cells: Dict[int, List[float]] = {}
        for x in part:
            r = min(last, max(first, math.floor(x["p"] / step + 1e-9))) - first
            c = cells.setdefault(r, [0.0, 0.0])
            c[0 if x["side"] == "sell" else 1] += x["q"]
        cols.append({"t": part[0]["t"], "end": part[-1]["t"], "o": part[0]["p"], "c": part[-1]["p"],
                     "cells": [{"r": r, "sell": s, "buy": b} for r, (s, b) in sorted(cells.items())],
                     "delta": sum(x["q"] * (1 if x["side"] == "buy" else -1) for x in part)})
    return {"step": step, "first": first * step, "rows": last - first + 1, "cols": cols}


def align(series: Dict[str, Sequence[Bar]], key: Callable[[str], str] = lambda t: t) -> Dict:
    """Closes on the times every series has. Nothing is filled in; within one key the last value counts."""
    maps = {s: {key(b["t"]): b for b in bars} for s, bars in series.items()}
    common = sorted(set.intersection(*(set(m) for m in maps.values()))) if maps else []
    if len(common) < 2:
        raise NotEnough("These have no times in common in this period.")
    first = next(iter(maps.values()))
    return {"t": [first[k]["t"] for k in common], "keys": common, "c": {s: [m[k]["c"] for k in common] for s, m in maps.items()}}


def scaled(xs: Sequence[float], per_year: float, target: float = 0.10) -> List[float]:
    """Growth from 100 with each return multiplied by target/volatility, so calm and wild assets compare.

    The volatility is that of the whole period (known only afterwards): a picture, not a strategy result.
    """
    r = log_returns(xs)
    if len(r) < 20:
        raise NotEnough("Scaling needs at least 20 returns. Choose a longer period.")
    sd = float(r.std(ddof=1)) * math.sqrt(per_year)
    if sd < 1e-12:
        raise NotEnough("One of these does not move, so it cannot be scaled.")
    return [100.0, *(100 * np.exp(np.cumsum(r * target / sd))).tolist()]


def in_line(points: Sequence[Sequence[float]], reach: int = 3, tolerance: float = 0.08) -> List[Sequence[float]]:
    """Points of a smooth curve without those over `tolerance` away from the median of their neighbours (stale quotes)."""
    if len(points) < 2 * reach + 1:
        return list(points)
    out = []
    for i, p in enumerate(points):
        a = max(0, min(i - reach, len(points) - 2 * reach - 1))
        near = float(np.median([q[1] for j, q in enumerate(points[a:a + 2 * reach + 1], a) if j != i]))
        edge = i < reach or i >= len(points) - reach       # a one-sided neighbourhood leans; judge it more mildly
        if abs(p[1] / near - 1) <= tolerance * (3 if edge else 1):
            out.append(p)
    return out


def account_growth(navs: Sequence[float], flows: Sequence[float]) -> List[float]:
    """Time-weighted growth from 100: money put in or taken out (flows[i], inside navs[i]) is not a result."""
    out = [100.0]
    for i in range(1, len(navs)):
        if navs[i - 1] <= 0:
            raise NotEnough("The account was not above zero, so its growth cannot be measured.")
        out.append(out[-1] * (navs[i] - flows[i]) / navs[i - 1])
    return out


def moving_volatility(xs: Sequence[float], per_year: float, n: int = 20) -> List[Optional[float]]:
    """Yearly volatility (percent) of the last n log returns; None until there are n."""
    r = log_returns(xs)
    if len(r) < n:
        raise NotEnough(f"This needs more than {n} periods.")
    w = np.lib.stride_tricks.sliding_window_view(r, n).std(axis=1, ddof=1) * math.sqrt(per_year) * 100
    return [None] * n + w.tolist()


def rebase(xs: Sequence[float]) -> List[float]:
    if xs[0] <= 0:
        raise NotEnough("The first price is not above zero, so the change cannot be shown.")
    return [100.0 * x / xs[0] for x in xs]


def log_returns(xs: Sequence[float]) -> np.ndarray:
    a = np.asarray(xs, dtype=float)
    if (a <= 0).any():
        raise NotEnough("A price is not above zero, so returns cannot be measured.")
    return np.diff(np.log(a))


def correlations(closes: Dict[str, Sequence[float]]) -> List[List[Optional[float]]]:
    """Pearson correlation of log returns; None where a series does not move."""
    rets = [log_returns(v) for v in closes.values()]
    if len(rets[0]) < 20:
        raise NotEnough(f"A correlation from {len(rets[0])} returns says little. Choose a longer period.")
    out: List[List[Optional[float]]] = []
    for i, a in enumerate(rets):
        row: List[Optional[float]] = []
        for j, b in enumerate(rets):
            if a.std() == 0 or b.std() == 0:
                row.append(None)
            else:
                row.append(1.0 if i == j else float(np.clip(np.corrcoef(a, b)[0, 1], -1, 1)))
        out.append(row)
    return out


def risk_return(closes: Sequence[float], per_year: float) -> Dict[str, float]:
    """Yearly volatility (sample sd of log returns, times sqrt(per_year)) and compound yearly return."""
    r = log_returns(closes)
    if len(r) < 20:
        raise NotEnough("A yearly figure needs at least 20 returns. Choose a longer period.")
    return {"vol": float(r.std(ddof=1) * math.sqrt(per_year)), "ret": float(math.exp(r.mean() * per_year) - 1)}


def rotation(rel: Sequence[float], n: int = 14, tail: int = 8) -> List[Dict[str, float]]:
    """Relative rotation: 100 + z-score of relative strength, and of its one-step change.

    An open approximation. The original RS-Ratio and RS-Momentum formulas (de Kempenaer) are not public.
    """
    x = np.asarray(rel, dtype=float)
    if len(x) < 2 * n + tail:
        raise NotEnough("The rotation graph needs about nine months of weekly prices.")

    def z(a: np.ndarray) -> np.ndarray:
        w = np.lib.stride_tricks.sliding_window_view(a, n)
        sd = w.std(axis=1, ddof=1)
        return np.divide(a[n - 1:] - w.mean(axis=1), sd, out=np.zeros(len(w)), where=sd > 1e-12 * np.abs(a).max())

    ratio = 100 + z(x)
    mom = 100 + z(np.diff(ratio))
    m = min(len(mom), tail)
    return [{"x": float(a), "y": float(b)} for a, b in zip(ratio[-m:], mom[-m:])]


def breadth(series: Dict[str, Sequence[Bar]]) -> Dict:
    """Advances minus declines per day, and their running sum."""
    a = align(series, key=lambda t: t[:10])
    m = np.array(list(a["c"].values()))
    ch = np.sign(np.diff(m, axis=1))
    adv, dec = (ch > 0).sum(axis=0), (ch < 0).sum(axis=0)
    return {"t": a["t"][1:], "adv": adv.tolist(), "dec": dec.tolist(), "line": np.cumsum(adv - dec).tolist()}


def monthly_returns(bars: Sequence[Bar]) -> List[Dict]:
    """Close-to-close return per calendar month. The first month has no earlier close and is left out."""
    ends: Dict[str, float] = {}
    for b in bars:
        ends[b["t"][:7]] = b["c"]
    keys = sorted(ends)
    if len(keys) < 2:
        raise NotEnough("This needs at least two months of prices.")
    return [{"y": int(k[:4]), "m": int(k[5:7]), "r": ends[k] / ends[p] - 1} for p, k in zip(keys, keys[1:])]


def drawdown(xs: Sequence[float]) -> List[float]:
    a = np.asarray(xs, dtype=float)
    peak = np.maximum.accumulate(a)
    if (peak <= 0).any():
        raise NotEnough("The value is not above zero, so a fall from the top cannot be measured.")
    return (a / peak - 1).tolist()
