"""Deterministic market data for the gate in tests: 501 sessions of prices per name."""

import zlib

import numpy as np
import pandas as pd


def frame(name, start, end, vol=0.012, volume=50e6, beta=0.0):
    days = pd.bdate_range(start, end)

    def noise(key):
        return np.random.default_rng(zlib.crc32(key.encode())).standard_normal(len(days))

    r = vol * (beta * noise("market") + (1 - beta**2) ** 0.5 * noise(name))
    return pd.DataFrame({"Close": 100 * np.exp(np.cumsum(r)), "Volume": float(volume)}, index=days)


class Market:
    """Answers for `market.fetch_bars` and `fetch_open_interest`; every name is liquid unless changed."""

    def __init__(self):
        self.volume, self.vol, self.last_rows, self.missing, self.stale = {}, {}, {}, set(), {}
        self.open_interest, self.calls = 1e5, 0

    def bars(self, symbols, start, end):
        self.calls += 1
        out = {}
        for s in symbols:
            if s in self.missing:
                continue
            f = frame(s, start, end, self.vol.get(s, 0.012), self.volume.get(s, 50e6), 0.9)
            if s in self.stale:
                f = f.iloc[:-self.stale[s]]
            out[s] = f.iloc[-self.last_rows.get(s, len(f)):]
        return out

    def interest(self, symbol):
        return self.open_interest
