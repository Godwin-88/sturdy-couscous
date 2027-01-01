"""Is a team of three better than one researcher (plan AIR6)? Twenty questions of the past, the same number of model calls for both, and our own
checks for both. The score of a question is the skill of its best candidate in years that neither was shown, in standard errors; no
candidate counts 0. The team stays only if its mean is better by one standard error of the differences.

    python -m evals.research_team --keep            needs an AI model (Settings, Connections); about 240 calls
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Sequence, Tuple

import numpy as np

from agent import research_team as team
from agent.trading.db import jsonb

QUESTIONS = (
    "Do stocks that fell most over a week come back?", "Do last year's winners go on winning, leaving out the last month?", "Does a quiet stock do better than a wild one?",
    "Does a rise on high volume last longer than one on low volume?", "Do stocks near their one-year high do better?", "Do stocks far below their 200-day mean recover?",
    "Does a fall in volatility come before better returns?", "Do stocks whose daily range shrinks break upwards?", "Does a close near the day's high say anything about the next week?",
    "Do sudden jumps in price fade or go on?", "Is a strong month followed by a weak one?", "Does a slowly rising price do better than one that rose by jumps?",
    "Does volume that dries up come before a rise?", "Does a crossing of two moving averages help after costs?", "Is the return of two to three years ago reversed?",
    "Do stocks that are wild today stay so, and are they paid for it?", "Does a narrow range over a month matter more than over a week?", "Does distance from the 20-day mean, in deviations, tell what comes?",
    "Does momentum work better when volatility is low?", "Do stocks with falling volume and a rising price disappoint?",
)
CALLS = 6


def split(names: int = 40, first: date = date(2012, 1, 3), until: date = date(2024, 12, 31)) -> Tuple[team.Study, team.Study]:
    """The years that the researchers may look at, and the later ones for the score. Real prices from the store."""
    from agent.trading import breadth, market, register
    from agent.trading.quant import alpha as engine
    from backtest.signals_past import cost_of
    from common import clock
    from common.db import connect
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT symbol FROM assets WHERE class = 'stock' AND currency = 'USD' AND tradable IS NOT FALSE AND dollar_volume IS NOT NULL ORDER BY dollar_volume DESC, symbol LIMIT %s", (names * 2,))
        asked = [r[0] for r in cur.fetchall()]
    sectors = register.sectors(asked)
    funds = sorted({f for s in asked if (f := market.SECTOR_FUND.get(sectors.get(s) or ""))})
    frames = breadth._loaded([market.MARKET, *funds, *asked], first - timedelta(days=800), clock.now())
    old = [s for s in asked if s in frames and frames[s].index[0] <= first - timedelta(days=380)][:names]
    t = breadth.table(frames, old, sectors, with_vols=True)
    days, cost = t["days"], cost_of(frames, t)
    start = max(next(i for i, d in enumerate(days) if d >= first), breadth.WINDOW - 1)
    at = [n for n in range(start, len(days)) if days[n] <= until][::team.EVERY]
    place = {n: i for i, n in enumerate(at)}
    outcomes, sources = {h: np.full((len(at), len(old)), np.nan) for h in team.HORIZONS}, {s: np.full((len(at), len(old)), np.nan) for s in breadth.SOURCES.values()}
    for h in team.HORIZONS:
        for d in engine.behaviour(**t["ask"], start=start, horizon=h):
            if d["day"] in place:
                for r in d["rows"]:
                    if r["outcome"] is not None:
                        outcomes[h][place[d["day"]], r["name"]] = r["outcome"] / r["sigma"]
                    if h == breadth.HORIZON:
                        for key, s in breadth.SOURCES.items():
                            sources[s][place[d["day"]], r["name"]] = np.nan if r[key] is None else r[key]
    cut = len(at) * 7 // 10
    gap = math.ceil(max(team.HORIZONS) / team.EVERY) + 1
    some = {s: frames[s] for s in old}
    return tuple(team.Study(some, days, {h: v[p] for h, v in outcomes.items()}, {s: v[p] for s, v in sources.items()}, cost, at[p]) for p in (slice(0, cut), slice(cut + gap, None)))      # type: ignore[return-value]


def verdict(together: Sequence[float], alone: Sequence[float]) -> Dict[str, Any]:
    d = np.asarray(together, float) - np.asarray(alone, float)
    error = float(d.std(ddof=1) / math.sqrt(len(d)))
    return {"team": float(np.mean(together)), "single": float(np.mean(alone)), "gain": float(d.mean()), "error": error, "questions": len(d), "better": bool(len(d) >= 20 and d.mean() > error)}


def examine(connect, ask: Callable[[str, str], str], shown: team.Study, later: team.Study, questions: Sequence[str] = QUESTIONS, calls: int = CALLS) -> Dict[str, Any]:
    marks: Dict[bool, List[float]] = {True: [], False: []}
    for q in questions:
        for together in (True, False):
            found = team.work(q, shown, ask, connect, calls, together)
            marks[together].append(later.test(found["proposal"])["t"] if found else 0.0)
    return verdict(marks[True], marks[False])


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--keep", action="store_true")
    q = a.parse_args()
    from common.db import connect
    ask = team.asker()
    shown, later = split()
    r = examine(connect, ask, shown, later)
    if q.keep:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO team_tests (model, result, better) VALUES (%s, %s, %s)", (ask.model, jsonb(r), r["better"]))        # type: ignore[attr-defined]
    print(json.dumps(r))


if __name__ == "__main__":
    main()
