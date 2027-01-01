"""The three price signals of `trading/breadth.py` over past years, on returns less market and sector (plan SR7, 9.4).

    python -m backtest.signals_past [--names 50] [--from 2011-01-01] [--until 2026-09-30] [--keep]

The names are today's largest, so all of them survived: that flatters every figure. And these years have been looked at
before. So the study can rule a signal out and never in: no weight, no order and no admission reads it. `--keep` stores it
for the page. It uses the engine's function that makes the live forecasts, on prices as they stood."""

from __future__ import annotations

import argparse
import math
from datetime import date, timedelta
from typing import Any, Dict, List, Sequence

import numpy as np

from agent.agency import config
from agent.trading import breadth, edges, market, register
from agent.trading.db import jsonb
from agent.trading.quant import alpha, portfolio
from common import clock
from common.db import connect


def cost_of(frames, t: Dict[str, Any]) -> float:
    """What a trade of both legs costs on average there and back, from `trading/costs.py` at the newest prices: old years cost more,
    so this flatters them as well."""
    got = alpha.behaviour(**{**t["ask"], "vols": []}, start=len(t["days"]) - 1, horizon=breadth.HORIZON)[-1]["rows"]
    beside = {f: breadth.round_trip(f, frames[f], config.COST_REF_NOTIONAL) for f in [market.MARKET, *t["funds"]]}
    each = [breadth.both_legs(breadth.round_trip(t["names"][r["name"]], frames[t["names"][r["name"]]], config.COST_REF_NOTIONAL), beside[market.MARKET],
                              beside.get(t["fund_of"][r["name"]], 0.0), r) for r in got]
    return float(np.mean(each))


def measure(t: Dict[str, Any], first: date, until: date, cost: float, half_life: float = 1e9) -> Dict[str, Any]:
    """Each signal's skill on `breadth.table`'s input between two days, whole and in halves, with its error from `alpha.evidence`."""
    days: List[date] = t["days"]
    start = max(next(i for i, d in enumerate(days) if d >= first), breadth.WINDOW - 1)
    got = [d for d in alpha.behaviour(**t["ask"], start=start, horizon=breadth.HORIZON) if d["rows"] and days[d["day"]] <= until]
    middle = got[len(got) // 2]["day"]
    left = {(d["day"], r["name"]): r["left"] for d in got for r in d["rows"]}
    wide = [[left.get((d["day"], i)) for d in got] for i in range(len(t["names"]))]
    whole = [v for v in wide if None not in v]
    out: Dict[str, Any] = {"first": days[got[0]["day"]].isoformat(), "last": days[got[-1]["day"]].isoformat(), "names": len(t["names"]), "sessions": len(got),
                           "rho": alpha.mean_correlation(whole) if len(whole) > 1 else None, "signals": {}}
    for key, source in breadth.SOURCES.items():
        rows = [(d["day"], r) for d in got for r in d["rows"] if r[key] and r["outcome"] is not None]

        def skill(keep, after: float = 0.0) -> Dict[str, float]:
            obs = [{"session": n, "ticker": str(r["name"]), "x": r[key], "y": (r["outcome"] - math.copysign(after, r[key])) / r["sigma"], "sigma": 1.0} for n, r in rows if keep(n)]
            e = alpha.evidence(obs, got[-1]["day"], half_life, breadth.HORIZON)["information"] if len(obs) > 1 else {"estimate": 0.0, "n_eff": 0.0, "n_obs": 0}
            return {"ic": e["estimate"], "t": e["estimate"] * math.sqrt(e["n_eff"]), "separate": e["n_eff"], "results": e["n_obs"]}
        s = {"whole": skill(lambda n: True), "after_costs": skill(lambda n: True, cost), "first_half": skill(lambda n: n < middle), "second_half": skill(lambda n: n >= middle)}
        scores = [[None] * len(t["names"]) for _ in got]
        at = {d["day"]: i for i, d in enumerate(got)}
        for n, r in rows:
            scores[at[n]][r["name"]] = r[key]
        after = [[left.get((d["day"] + 2, i)) for i in range(len(t["names"]))] for d in got]
        s["speed"] = alpha.speed(scores[:-2], after[:-2], cost / 2) if len(got) > 400 else None
        s["profit"] = float(np.mean([math.copysign(r["outcome"], r[key] * r["outcome"]) for _, r in rows])) if rows else None
        out["signals"][source] = s
    return out


def beside_neighbours(t: Dict[str, Any], first: date, until: date, seed: int = 0) -> Dict[str, Any]:
    """Do the scores of linked names tell more than a name's own (plan GDR5)? For each signal the mean score of the neighbours, with
    the part that the own score explains taken out, against the same outcome. Links: the names that moved most alike over the
    past year, found again each quarter from days that were over. Beside it two controls: as many links drawn at random, and the
    links of the first quarter kept for ever. `adds`: 95% above zero and one standard error above random links. `renewing_helps`: one
    standard error above the frozen ones; links that never change are just as good when they are old."""
    days: List[date] = t["days"]
    start = max(next(i for i, d in enumerate(days) if d >= first), breadth.WINDOW - 1)
    got = [d for d in alpha.behaviour(**t["ask"], start=start, horizon=breadth.HORIZON) if d["rows"] and days[d["day"]] <= until]
    size, held, kinds = len(t["names"]), {}, ("links", "random", "frozen")

    def links(n: int) -> List[tuple]:
        part = slice(n - breadth.WINDOW + 1, n + 1)
        whole = {str(i): r[part] for i, r in enumerate(t["ask"]["returns"]) if None not in r[part]}
        pairs = [(int(e.a), int(e.b), e.weight) for e in edges.moves_with(whole, t["ask"]["market"][part])]
        return pairs + [(b, a, w) for a, b, w in pairs]

    rows: Dict[str, List[tuple]] = {s: [] for s in breadth.SOURCES.values()}
    frozen, quarter = None, None
    for d in got:
        q = breadth._quarter(days[d["day"]])
        if q != quarter:
            quarter, now = q, links(d["day"])
            frozen = frozen or now
            held = {"links": now, "random": portfolio.random_links(size, now, seed), "frozen": frozen}
        for key, source in breadth.SOURCES.items():
            own: List[Any] = [None] * size
            for r in d["rows"]:
                own[r["name"]] = r[key]
            near = {k: portfolio.neighbours(held[k], own) for k in kinds}
            rows[source] += [(d["day"], r["name"], r[key], *(near[k][r["name"]] for k in kinds), r["outcome"] / r["sigma"]) for r in d["rows"]
                             if r["outcome"] is not None and r[key] is not None and all(near[k][r["name"]] is not None for k in kinds)]
    out = {}
    for source, v in rows.items():
        if len(v) < 1000:
            continue
        own, s = [x[2] for x in v], {}
        for k, name in enumerate(kinds):
            near = [x[3 + k] for x in v]
            a, b = alpha.fit([[1.0, x] for x in own], near)
            obs = [{"session": x[0], "ticker": str(x[1]), "x": z - a - b * x[2], "y": x[6], "sigma": 1.0} for x, z in zip(v, near)]
            e = alpha.evidence(obs, got[-1]["day"], 1e9, breadth.HORIZON)["information"]
            s[name] = {"ic": e["estimate"], "error": 1 / math.sqrt(max(e["n_eff"], 1.0))}
        real = s["links"]
        s["adds"] = bool(real["ic"] > 1.645 * real["error"] and real["ic"] - s["random"]["ic"] > real["error"])
        s["renewing_helps"] = bool(s["adds"] and real["ic"] - s["frozen"]["ic"] > real["error"])
        out[source] = s
    return out


def run(names: int, first: date, until: date) -> Dict[str, Any]:
    now = clock.now()
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT symbol FROM assets WHERE class = 'stock' AND currency = 'USD' AND tradable IS NOT FALSE AND dollar_volume IS NOT NULL
                       ORDER BY dollar_volume DESC, symbol LIMIT %s""", (names * 2,))
        asked = [r[0] for r in cur.fetchall()]
    sectors = register.sectors(asked)
    funds = sorted({f for s in asked if (f := market.SECTOR_FUND.get(sectors.get(s) or ""))})
    begin = first - timedelta(days=800)
    frames = breadth._loaded([market.MARKET, *funds, *asked], begin, now)
    old = [s for s in asked if s in frames and frames[s].index[0] <= first - timedelta(days=380)][:names]     # there from the start
    t = breadth.table(frames, old, sectors)
    cost = cost_of(frames, t)
    return {"spec": {"names": old, "from": first.isoformat(), "until": until.isoformat(), "cost": cost, "horizon": breadth.HORIZON}, "result": {**measure(t, first, until, cost), "neighbours": beside_neighbours(t, first, until)}}


def keep(got: Dict[str, Any]) -> None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO signal_studies (at, spec, result) VALUES (%s, %s, %s)", (clock.utc(), jsonb(got["spec"]), jsonb(got["result"])))


def main(argv: Sequence[str] | None = None) -> None:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--names", type=int, default=50)
    a.add_argument("--from", dest="first", type=date.fromisoformat, default=date(2011, 1, 3))
    a.add_argument("--until", type=date.fromisoformat, default=date(2026, 9, 30))
    a.add_argument("--keep", action="store_true")
    q = a.parse_args(argv)
    got = run(q.names, q.first, q.until)
    r = got["result"]
    print(f"{r['names']} names, {r['first']} to {r['last']}, correlation of what is left {r['rho']:+.3f}, cost there and back {got['spec']['cost']:.2%}")
    for s, v in r["signals"].items():
        print(f"{s:16s} IC {v['whole']['ic']:+.4f} (t {v['whole']['t']:+.1f})  after costs {v['after_costs']['ic']:+.4f} (t {v['after_costs']['t']:+.1f})"
              f"  halves {v['first_half']['ic']:+.4f} {v['second_half']['ic']:+.4f}  best speed {v['speed']['chosen'] if v['speed'] else '-'}")
    for s, v in r["neighbours"].items():
        print(f"{s:16s} neighbours add {v['links']['ic']:+.4f} ± {v['links']['error']:.4f}, random links {v['random']['ic']:+.4f}, frozen {v['frozen']['ic']:+.4f}: {'adds' if v['adds'] else 'not proven'}")
    if q.keep:
        keep(got)


if __name__ == "__main__":
    main()
