"""The state of the market: calm, nervous or crisis, as probabilities (plan DR7, MAR1).

A hidden Markov model (Rust `risk::hmm`) of three daily figures: the market's return, the mean correlation of the
sector funds (Fisher's transformation), and how far the credit fund is below its 63-day high. It is fitted once a year
on the ten years before, and each session's probabilities use that session and earlier ones only. Each session is
stored once: what the platform believed on a day is never recomputed with later data.

It says how wild the market is, not where it goes. Sizes follow the volatility forecast, not this: in the plan's test
the model did not beat it."""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from loguru import logger

from common import clock
from common.db import connect

from . import market, prices
from .quant import regime as engine

CREDIT = "HYG"
FEATURES = ["market_return", "sector_correlation", "credit_fall"]
LAWS = ["t5", "normal", "normal"]
FLOOR = [0.01 / math.sqrt(252), 0.02, 0.001]      # smallest scale: 1% a year, and what noise alone gives the others
WINDOW_YEARS, FIRST_YEAR, MOST = 10, 2017, 3
DAYS, HIGH = 21, 63
NAMES = {2: ["calm", "nervous"], 3: ["calm", "nervous", "crisis"]}
GRAPH = {"calm": "LowVolatility", "nervous": "HighVolatility", "crisis": "Crisis"}   # the nodes of the knowledge graph
MAX_OLD = 1                                       # sessions between the last state and the last finished session


class NoRegime(LookupError):
    """The state of the market is not known. The text says why."""


def features(now: float) -> Tuple[List[date], List[List[Optional[float]]]]:
    """One row for each session since 2005, None where a figure is missing."""
    funds = sorted(set(market.SECTOR_FUND.values()))
    got = prices.load([market.MARKET, CREDIT, *funds], date(2005, 1, 1), now=now)
    if market.MARKET not in got:
        raise NoRegime(f"there are no prices of {market.MARKET}")
    spy = got[market.MARKET]["Close"]
    days = list(spy.index)
    frame = {k: f["Close"].reindex(days) for k, f in got.items()}
    ret = {k: np.diff(np.log(frame[k].to_numpy(dtype=float)), prepend=np.nan) for k in [market.MARKET, *[x for x in funds if x in frame]]}
    credit = frame[CREDIT].to_numpy(dtype=float) if CREDIT in frame else np.full(len(days), np.nan)
    rows = []
    for i in range(1, len(days)):
        x = ret[market.MARKET][i]
        rows.append([float(x) if math.isfinite(x) else None, _correlation(ret, funds, i), _fall(credit, i)])
    return days[1:], rows


def _correlation(ret, funds: Sequence[str], i: int) -> Optional[float]:
    z = []
    for k in funds:
        w = ret[k][i - DAYS + 1:i + 1] if k in ret and i >= DAYS else np.array([])
        if len(w) == DAYS and np.isfinite(w).all() and w.std() > 0:
            z.append((w - w.mean()) / math.sqrt(((w - w.mean()) ** 2).sum()))
    n = len(z)
    if n < 5:
        return None
    # The sum of all n² correlations is the length of the sum of the standardised returns.
    rho = (float((np.sum(z, axis=0) ** 2).sum()) - n) / (n * (n - 1))
    return math.atanh(min(0.99, max(-0.99, rho)))


def _fall(credit, i: int) -> Optional[float]:
    w = credit[max(0, i - HIGH + 1):i + 1]
    if not math.isfinite(credit[i]) or np.isfinite(w).sum() < 40:
        return None
    return math.log(credit[i] / np.nanmax(w))


def refresh(now: Optional[float] = None) -> int:
    """Fit what is missing and store the sessions that have no row. Returns how many were added."""
    now = clock.now() if now is None else now
    end = prices.last_final(market.MARKET, now)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(session) FROM regime_states")
        last = cur.fetchone()[0]
        cur.execute("SELECT year, first_day, model FROM regime_models")
        models = {y: (f, m) for y, f, m in cur.fetchall()}
    if last is not None and last >= end:
        return 0
    days, x = features(now)
    at, added = datetime.fromtimestamp(now, timezone.utc), 0
    for year in range(last.year if last else FIRST_YEAR, end.year + 1):
        todo = [i for i, d in enumerate(days) if d.year == year and d <= end and (last is None or d > last)]
        if not todo:
            continue
        if year not in models:
            past = [i for i, d in enumerate(days) if year - WINDOW_YEARS <= d.year < year]
            if len(past) < 1000:
                raise NoRegime(f"{len(past)} sessions before {year}; 1,000 are needed for a model")
            data, newest = [x[i] for i in past], year == end.year
            # Years before the platform ran get the same three states; the current one chooses by unseen years.
            try:
                choice = engine.choose(data, LAWS, MOST, FLOOR) if newest else None
                model = engine.fit(data, LAWS, max(2, choice["states"]) if choice else MOST, FLOOR)
            except ValueError as exc:
                raise NoRegime(f"the model of {year}: {exc}") from exc
            with connect() as conn, conn.cursor() as cur:
                cur.execute("""INSERT INTO regime_models (year, fitted_at, first_day, last_day, features, model, choice)
                               VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                            (year, at, days[past[0]], days[past[-1]], FEATURES, json.dumps(model), json.dumps(choice) if choice else None))
                cur.execute("SELECT first_day, model FROM regime_models WHERE year = %s", (year,))
                models[year] = cur.fetchone()
            logger.info(f"regime model of {year} fitted on {len(past)} sessions")
        first, model = models[year]
        begin = next(i for i, d in enumerate(days) if d >= first)
        p = engine.filtered(model, x[begin:todo[-1] + 1])
        with connect() as conn, conn.cursor() as cur:
            for i in todo:
                cur.execute("INSERT INTO regime_states (session, year, p, x, known_at) VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                            (days[i], year, p[i - begin], x[i], at))
                added += cur.rowcount
    return added


def current(now: Optional[float] = None) -> Dict[str, Any]:
    """{session, p: {calm, nervous, crisis}, state, graph} of the last finished session; NoRegime when it is too old."""
    now = clock.now() if now is None else now
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session, p FROM regime_states WHERE session <= %s ORDER BY session DESC LIMIT 1", (prices.last_final(market.MARKET, now),))
        row = cur.fetchone()
    if row is None:
        raise NoRegime("no session has been judged yet")
    s = market._sessions()
    old = s.number(prices.last_final(market.MARKET, now)) - s.number(row[0])
    if old > MAX_OLD:
        raise NoRegime(f"the last judged session is {row[0]}, {old} sessions ago")
    return describe(*row)


def describe(session: date, p: Sequence[float]) -> Dict[str, Any]:
    names = NAMES.get(len(p)) or [f"state {i + 1}" for i in range(len(p))]
    top = names[max(range(len(p)), key=lambda i: p[i])]
    return {"session": session, "p": {n: float(v) for n, v in zip(names, p)}, "state": top, "graph": GRAPH.get(top, "Neutral")}


def history(start: date) -> Dict[str, Any]:
    """What was known on each day since `start`, and the model behind the newest."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT session, p FROM regime_states WHERE session >= %s ORDER BY session", (start,))
        rows = [describe(*r) for r in cur.fetchall()]
        cur.execute("SELECT year, first_day, last_day, model, choice FROM regime_models ORDER BY year DESC LIMIT 1")
        m = cur.fetchone()
    model = None
    if m:
        k = len(m[3]["start"])
        sd = math.sqrt(5 / 3) * math.sqrt(252)            # a Student-t with 5 degrees has variance 5/3 of its scale²
        model = {"year": m[0], "first_day": m[1], "last_day": m[2], "choice": m[4], "states": [
            {"name": n, "volatility": m[3]["scale"][i][0] * sd, "stays": 1 / max(1e-9, 1 - m[3]["moves"][i][i]),
             "correlation": math.tanh(m[3]["location"][i][1]), "credit_fall": m[3]["location"][i][2]} for i, n in enumerate(NAMES.get(k, []))]}
    return {"days": rows, "model": model}
