"""Our stored prices as they stood on any day, for a test over the past (plan HMR1, CR1).

`Past` answers `prices.load` while `common.clock` is set to that day. It holds the days as traded, and each answer is
adjusted only with the splits and dividends up to that day, so a later split never shows in an earlier price. Corrections
that a source made later are in it: our store began in 2026, and what was printed on the day itself is not known before.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date, datetime, timezone
from typing import Dict, Iterable, List, Mapping, NamedTuple, Optional, Tuple

import numpy as np
import pandas as pd

from . import prices


class _Name(NamedTuple):
    days: List[date]
    raw: np.ndarray                             # open, high, low, close, volume as traded; held days included
    price: np.ndarray                           # product of the price factors of all actions after each day
    shares: np.ndarray
    held: Dict[date, str]
    missing: List[date]
    actions: List[Tuple[date, str, float]]
    source: str


class Past:
    def __init__(self, names: Mapping[str, _Name]):
        self.names = dict(names)

    @classmethod
    def of(cls, frames: Mapping[str, pd.DataFrame], actions: Mapping[str, Iterable[Tuple[date, str, float]]] = {}) -> "Past":
        """From bars as traded (index: dates; `attrs`: source, held) and their splits and dividends."""
        out = {}
        for s, f in frames.items():
            days = list(f.index)
            close, n = f["Close"].to_numpy(float), len(days)
            price, shares, acts = np.ones(n), np.ones(n), sorted(actions.get(s, ()))
            for d, k, v in acts:
                i = bisect_left(days, d)
                if not 0 < i < n:
                    continue
                if k == "split":
                    price[:i] /= v
                    shares[:i] *= v
                else:                           # Baxter & Rennie 4.2: the dividend is reinvested at the first close after it
                    price[:i] *= close[i] / (close[i] + v)
            held = dict(f.attrs.get("held") or {})
            have = set(days)
            missing = [d for d in prices.expected(s, days[0], days[-1]) if d not in have] if days else []
            out[prices.canonical(s)] = _Name(days, f[prices.FIELDS].to_numpy(float), price, shares, held, missing, acts, str(f.attrs.get("source") or "given"))
        return cls(out)

    @classmethod
    def stored(cls, symbols: Iterable[str], start: date, now: float, as_of: Optional[float] = None) -> "Past":
        """Everything our store has of these names from `start` on, or had at `as_of`. Call it before the clock is set back."""
        got = prices.load(symbols, start, now=now, as_of=as_of, adjusted=False, held=True)
        known = "replaced_at IS NULL" if as_of is None else "known_at <= to_timestamp(%(t)s) AND (replaced_at IS NULL OR replaced_at > to_timestamp(%(t)s))"
        acts: Dict[str, List[Tuple[date, str, float]]] = {}
        with prices.connect() as conn, conn.cursor() as cur:
            for s, f in got.items():
                cur.execute(f"SELECT ex_date, kind, value FROM corporate_actions WHERE symbol = %(s)s AND source = %(f)s AND {known} ORDER BY ex_date",
                            {"s": prices.canonical(s), "f": f.attrs["source"], "t": as_of})
                acts[s] = [(d, k, float(v)) for d, k, v in cur.fetchall()]
        return cls.of(got, acts)

    # ── what `prices` asks ───────────────────────────────────────────────────
    def load(self, asked: Iterable[str], start: date, end: Optional[date], now: float, adjusted: bool = True, today: bool = False) -> Dict[str, pd.DataFrame]:
        out = {}
        for name in asked:
            n = self.names.get(prices.canonical(name))
            if n is None:
                continue
            last = prices.last_final(name, now)
            a, b = bisect_left(n.days, start), bisect_right(n.days, min(end or last, last))
            if b <= a:
                continue
            v = n.raw[a:b].copy()
            if adjusted:
                v[:, :4] *= (n.price[a:b] / n.price[b - 1])[:, None]
                v[:, 4] *= n.shares[a:b] / n.shares[b - 1]
                if today:
                    p, q = self.opening(name, n.days[b - 1], now)
                    v[:, :4] *= p
                    v[:, 4] *= q
            days = n.days[a:b]
            held = {d: w for d, w in n.held.items() if days[0] <= d <= days[-1]}
            keep = [d not in held for d in days] if held else None
            f = pd.DataFrame(v if keep is None else v[keep], columns=prices.FIELDS, index=days if keep is None else [d for d in days if d not in held])
            f.attrs = {"source": n.source, "held": held, "missing": [d for d in n.missing if days[0] <= d <= days[-1]]}
            if len(f):
                out[name] = f
        return out

    def dividends(self, asked: Iterable[str], start: date, now: float) -> Dict[str, List[Tuple[date, float]]]:
        """Per share of that day; what was announced for later is not known here, so it is not given."""
        day, out = datetime.fromtimestamp(now, tz=timezone.utc).date(), {}
        for name in asked:
            n = self.names.get(prices.canonical(name))
            if n is not None:
                seen = [x for x in n.actions if x[0] <= day]
                out[name] = [(d, v / float(np.prod([x for e, k, x in seen if k == "split" and e > d]))) for d, k, v in seen if k == "dividend" and d >= start]
        return out

    # ── what the loop asks ───────────────────────────────────────────────────
    def actions(self, name: str, day: date, after: Optional[date] = None) -> List[Tuple[date, str, float]]:
        """Splits and dividends with an ex-date on `day`, or after `after` up to `day`."""
        n = self.names.get(prices.canonical(name))
        return [x for x in n.actions if (x[0] == day if after is None else after < x[0] <= day)] if n else []

    def opening(self, name: str, last: date, now: float) -> Tuple[float, float]:
        """(price, shares) factors that bring the close of `last` to this morning: a split is known before it happens,
        and a share goes ex its dividend at the open."""
        from . import market
        n, price, shares = self.names[prices.canonical(name)], 1.0, 1.0
        close = n.raw[bisect_left(n.days, last), 3]
        for _, k, v in self.actions(name, market.today(now), last):
            if k == "split":
                price, shares, close = price / v, shares * v, close / v
            else:
                price, close = price * (close - v) / close, close - v
        return float(price), float(shares)

    def traded(self, name: str, day: date) -> Optional[Dict[str, float]]:
        """The day as it traded; None when there is no price, or one that is held back."""
        n = self.names.get(prices.canonical(name))
        i = bisect_left(n.days, day) if n else 0
        if n is None or i >= len(n.days) or n.days[i] != day or day in n.held:
            return None
        return dict(zip(prices.FIELDS, map(float, n.raw[i])))

    def cut(self, last: date) -> "Past":
        """The same without anything after `last`: what a test sees on a day must not change."""
        return self.change(last, None)

    def change(self, last: date, factor: Optional[float]) -> "Past":
        """Everything after `last` multiplied by `factor`, or taken out."""
        frames, acts = {}, {}
        for s, n in self.names.items():
            i = bisect_right(n.days, last)
            raw = n.raw[:i] if factor is None else np.vstack([n.raw[:i], n.raw[i:] * factor])
            if not len(raw):
                continue
            f = pd.DataFrame(raw, columns=prices.FIELDS, index=n.days[:len(raw)])
            f.attrs = {"source": n.source, "held": {d: w for d, w in n.held.items() if d <= last}}
            frames[s], acts[s] = f, [x for x in n.actions if x[0] <= last]
        return Past.of(frames, acts)

