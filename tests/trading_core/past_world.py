"""A small invented market with splits, dividends, rates and regimes, for the tests of the loop over the past."""

from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
from agent.agency import sessions
from agent.trading.past import Past
from db_roles import as_admin

FIRST, LAST = date(2016, 1, 4), date(2019, 12, 31)
DAYS = [d.date() for d in pd.bdate_range(FIRST, LAST) if sessions.is_session(d.date())]
SPLIT, EX = date(2019, 4, 16), (date(2019, 1, 9), date(2019, 4, 12),            # while the book holds SPY
                                      date(2019, 8, 16), date(2019, 11, 15))
NAMES = ("SPY", "QQQ", "XLF", "XLE", "GLD")
FUNDS = ("XLB", "XLC", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY", "JPM", "BAC", "GS", "MS", "C")


def frame(seed: int, drift=0.0004, vol=0.01, start=100.0, volume=5e6):
    rng = np.random.default_rng(seed)
    close = start * np.exp(np.cumsum(rng.normal(drift, vol, len(DAYS))))
    opened = np.concatenate([[start], close[:-1]]) * np.exp(rng.normal(0, vol / 4, len(DAYS)))
    high, low = np.maximum(opened, close) * 1.002, np.minimum(opened, close) * 0.998
    f = pd.DataFrame({"Open": opened, "High": high, "Low": low, "Close": close, "Volume": np.full(len(DAYS), volume)}, index=DAYS)
    f.attrs = {"source": "invented", "held": {}}
    return f


def market(volume=5e6) -> Past:
    frames = {s: frame(i, volume=volume) for i, s in enumerate((*NAMES, *FUNDS))}
    frames["^VIX"] = frame(99, 0, 0.0, 16.0)
    for s in ("BTC/USD", "ETH/USD"):
        frames[s] = frame(50 + len(s), vol=0.03, start=5000.0)
    q = frames["SPY"]                       # two for one: prices halve, shares double
    after = [d >= SPLIT for d in q.index]
    q.loc[after, ["Open", "High", "Low", "Close"]] /= 2
    q.loc[after, "Volume"] *= 2
    return Past.of(frames, {"SPY": [(SPLIT, "split", 2.0), *((d, "dividend", 0.9) for d in EX)]})


class Graph:
    """Three strategies of the live graph and one formula; `asked` counts the questions."""

    def __init__(self):
        self.asked = 0

    def execute_and_fetch(self, query, params=None):
        self.asked += 1
        if "RETURN s.name AS name" in query:
            one = {"skill_ic": -0.5, "skill_n_eff": 1e6, "type": "x", "sell_threshold": None, "exposure_cut": None, "derived_from": None, "risk_weight": None}
            rows = [{"name": n, "regime": g, "signal_method": m, "ticker": t, **one} for n, m, t, gs in (
                ("Trend", "momentum", "SPY", ("LowVolatility", "HighVolatility")), ("Value", "value_mr", "XLF", ("LowVolatility",)), ("Hedge", "crisis_hedge", "GLD", ("Crisis",))) for g in gs]
            # A graph that obeys its own filter: nothing with a bad live record comes back unless the filter is lifted.
            return [r for r in rows if r["regime"] in params["names"] and params["min_n"] > r["skill_n_eff"]]
        if "HAS_FORMULA" in query and "ACTIVATED_BY" in query:
            return [{"formula_id": "dist", "name": "Distance", "rule": "(price - mean_200) / mean_200 * 10", "full_score": 3.0, "speaks": True,
                     "test_inputs": '{"price": 110, "mean_200": 100}', "test_value": 1.0, "test_within": 1e-9}]
        if "DISTINCT s.target_ticker" in query:
            return [{"t": s} for s in ("SPY", "XLF", "GLD")]
        return []


def fill_tables(conn):
    """Rates, regimes and the register as a real platform would hold them."""
    at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with as_admin(conn), conn.cursor() as cur:
        cur.execute("TRUNCATE yield_curve, assets CASCADE")
        cur.executemany("INSERT INTO yield_curve (day, term, years, percent, known_at) VALUES (%s, %s, %s, 4.0, %s)",
                        [(d, t, y, at) for d in DAYS for t, y in (("1M", 1 / 12), ("3M", 0.25), ("10Y", 10))])
        for y in range(2016, 2020):
            cur.execute("""INSERT INTO regime_models (year, fitted_at, first_day, last_day, features, model) VALUES (%s, %s, '2006-01-03', %s, '{x}', '{"start": [1, 0, 0]}')""",
                        (y, at, date(y - 1, 12, 31)))
        cur.executemany("INSERT INTO regime_states (session, year, p, x, known_at) VALUES (%s, %s, %s, '{0}', %s)",
                        [(d, d.year, [0.9, 0.1, 0.0], at) for d in DAYS])
        cur.executemany("INSERT INTO assets (symbol, name, class, currency, tradable, shortable, calendar, source, updated_at) VALUES (%s, %s, %s, 'USD', TRUE, %s, %s, 'test', %s)",
                        [(s, s, "crypto" if "/" in s else "fund", s not in ("XLE",), "every_day" if "/" in s else "nyse", at) for s in (*NAMES, *FUNDS, "BTC/USD", "ETH/USD")])
    conn.commit()
