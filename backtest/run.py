"""The worker: takes the waiting tests one after another, in a process of its own.

    python -m backtest.run            work until nothing waits
    python -m backtest.run <run_id>   this one

The API starts it when a test is ordered (`api/routes/backtest.py`). One works at a time: a test uses a whole processor."""

from __future__ import annotations

import asyncio
import itertools
import os
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / "agent")):
    if p not in sys.path:
        sys.path.insert(0, p)
os.environ.setdefault("DB_PROGRAM", "backtest")

from common import clock, db  # noqa: E402
from common.db import connect  # noqa: E402
from loguru import logger  # noqa: E402
from psycopg2.extras import Json, RealDictCursor, execute_values  # noqa: E402

from agent.agency import sessions  # noqa: E402
from agent.trading import market, sandbox  # noqa: E402
from agent.trading.past import Past  # noqa: E402
from agent.trading.quant import engine_version  # noqa: E402
from backtest import judge  # noqa: E402
from backtest.loop import PARAMS, Loop, Spec, Stopped, TestFailed, prepare  # noqa: E402

ONE_WORKER = 7_240_815          # advisory lock
TELL_EVERY = 2.0                # seconds between two signs of life


# ── what was ordered ─────────────────────────────────────────────────────────
def spec_of(order: Mapping[str, Any]) -> Spec:
    """A run's `spec` as the page wrote it, checked."""
    owner = sandbox.owner_state()
    names = tuple(dict.fromkeys(str(n).strip().upper() for n in order.get("names") or [] if str(n).strip()))
    if not 1 <= len(names) <= 200:
        raise judge.Refused("a test needs 1 to 200 names")
    capital = float(order.get("capital") or 10_000)
    if not 1_000 <= capital <= 1e9:
        raise judge.Refused("the capital must be from $1,000 to $1,000,000,000")
    trust = {str(k): float(v) for k, v in (order.get("trust") or {}).items()}
    if any(not 0 < v <= 0.2 for v in trust.values()):
        raise judge.Refused("a trusted information coefficient must be above 0 and at most 0.2; 0.05 is already a good one")
    warmup = 0 if trust else int(order.get("warmup", 504))
    if not 0 <= warmup <= 1260:
        raise judge.Refused("the warm-up is at most 1260 sessions")
    params = {str(k): float(v) for k, v in (order.get("params") or {}).items()}
    for k, v in params.items():
        check_param(k, v)
    return Spec(start=date.fromisoformat(str(order["start"])), end=date.fromisoformat(str(order["end"])), names=names, capital=capital, warmup=warmup, trust=trust,
                only=tuple(order.get("only") or ()), skill_every=max(1, min(21, int(order.get("skill_every", 5)))), limits=owner["limits"], settings=owner["settings"], params=params)


def check_param(k: str, v: float) -> None:
    if k not in PARAMS or not PARAMS[k][1] <= v <= PARAMS[k][2]:
        raise judge.Refused(f"{k} = {v:g} is not allowed" + (f": from {PARAMS[k][1]:g} to {PARAMS[k][2]:g}" if k in PARAMS else ""))


def variants(order: Mapping[str, Any]) -> List[Dict[str, float]]:
    """Every combination of the values to try; one without any."""
    vary = {k: [float(x) for x in v] for k, v in (order.get("vary") or {}).items() if v}
    for k, v in vary.items():
        for x in v:
            check_param(k, x)
    if "cost" in vary:
        raise judge.Refused("costs are not ours to choose: set them for the whole test")
    grid = [dict(zip(vary, c)) for c in itertools.product(*vary.values())]
    if len(grid) > judge.MOST_VARIANTS:
        raise judge.Refused(f"{len(grid)} variants; {judge.MOST_VARIANTS} are the most")
    return grid


def span(s: Spec, order: Mapping[str, Any]) -> Dict[str, Any]:
    """Which days the test may use: the closed ones are cut off, or opened, once (JR2)."""
    begin, last = judge.begins(), market.last_session(clock.now())
    if begin is None:
        raise judge.Refused("the regime of the market has not been worked out yet; the agent does it in its next cycle")
    first = sessions.add(begin, s.warmup + 1)
    if s.start < first:
        raise judge.Refused(f"with {s.warmup} sessions of warm-up a test can begin on {first} at the earliest")
    shut, end, note = judge.locked(s.family(), last), min(s.end, last), None
    if order.get("open_locked"):
        if shut["opened"]:
            raise judge.Refused(f"the closed days of these signals were opened on {shut['opened']['at'][:10]}: a second look would only find luck")
        if variants(order) != [{}]:
            raise judge.Refused("the closed days are opened for one variant, the chosen one")
        end = shut["last"]
    elif not shut["opened"] and end >= shut["first"]:
        end = sessions.add(shut["first"], -1)
        note = f"The days from {shut['first']} on stay closed: they can be opened once, for the final variant."
    if s.start >= end:
        raise judge.Refused(f"the days from {shut['first']} on stay closed for these signals, so a test must begin before")
    n = sessions.number(end) - sessions.number(s.start) + 1
    return {"end": end, "note": note, "locked": {"first": str(shut["first"]), "last": str(shut["last"]), "opened": shut["opened"]}, "days": n}


def check(order: Mapping[str, Any]) -> Dict[str, Any]:
    """What the page shows before the button: the days, the attempts, and why it would be refused."""
    s = spec_of(order)
    days, grid = span(s, order), variants(order)
    free = len([k for k, v in (order.get("vary") or {}).items() if len(v) > 1])
    return {"family": s.family(), "first": str(s.start), "last": str(days["end"]), "days": days["days"], "warmup": s.warmup, "note": days["note"], "locked": days["locked"],
            "variants": len(grid), **judge.attempts(s.family()), "refused": judge.allowed(len(grid), free, s.family(), days["days"]) if len(grid) > 1 else []}


# ── the work ─────────────────────────────────────────────────────────────────
class Report:
    """Progress for the page, and the person's stop."""

    def __init__(self, run_id: str, parts: int):
        self.run_id, self.parts, self.part, self.last = run_id, parts, 0, 0.0

    def __call__(self, share: float, says: str) -> None:
        if time.monotonic() - self.last < TELL_EVERY:
            return
        self.last = time.monotonic()
        with db.outside(), connect() as conn, conn.cursor() as cur:
            cur.execute("UPDATE backtest_runs SET progress = %s, message = %s, seen_at = now() WHERE run_id = %s RETURNING state",
                        ((self.part + share) / self.parts, (f"variant {self.part + 1} of {self.parts}: " if self.parts > 1 else "") + says, self.run_id))
            row = cur.fetchone()
        if row is None or row[0] == "stopped":
            raise Stopped("stopped by you")


def work(run_id: str, past: Optional[Past] = None, graph: Any = None) -> None:
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("UPDATE backtest_runs SET state = 'running', started_at = now(), seen_at = now(), engine = %s, message = 'loading' WHERE run_id = %s RETURNING spec",
                    (engine_version(), run_id))
        order = cur.fetchone()["spec"]
    try:
        s = spec_of(order)
        days, grid, family = span(s, order), variants(order), s.family()
        s = Spec(**{**s.__dict__, "end": days["end"]})
        seen = judge.attempts(family)
        free = len([k for k, v in (order.get("vary") or {}).items() if len(v) > 1])
        if len(grid) > 1 and (why := judge.allowed(len(grid), free, family, days["days"])):
            raise judge.Refused("; ".join(why))
        tell = Report(run_id, len(grid))
        past = past or prepare(s, lambda what: tell(0.0, f"loading {what}"))
        done = []
        for i, p in enumerate(grid):
            tell.part = i
            loop = Loop(Spec(**{**s.__dict__, "params": {**s.params, **p}}), past, graph, tell)
            done.append({"params": p, "out": asyncio.run(loop.run())})
        tell.part, tell.last = len(grid) - 1, 0.0
        tell(0.99, "judging")
        found = judge.judge(done, s.capital, family, seen, free, int(order.get("seed") or 0))
        store(run_id, s, order, days, done, found)
    except (TestFailed, judge.Refused, ValueError, LookupError) as exc:
        end(run_id, "failed", str(exc))
    except Stopped as exc:
        end(run_id, "stopped", str(exc))
    except Exception as exc:
        logger.exception(f"test {run_id} failed")
        end(run_id, "failed", f"the test broke: {type(exc).__name__}: {str(exc)[:300]}")


def end(run_id: str, state: str, why: str) -> None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE backtest_runs SET state = %s, error = %s, message = NULL, finished_at = now() WHERE run_id = %s", (state, why[:1000], run_id))


def store(run_id: str, s: Spec, order: Mapping[str, Any], days: Mapping[str, Any], done: Sequence[Mapping[str, Any]], found: Dict[str, Any]) -> None:
    opened = bool(order.get("open_locked"))
    table = []
    for i, v in enumerate(done):
        r = judge.measure(v["out"]["days"], s.capital)
        table.append({"params": v["params"], "sharpe": r["sharpe"], "total": r["total_return"], "fall": r["drawdown"]["depth"], "trades": sum(1 for o in v["out"]["orders"] if o["filled"])})
    chosen = done[found["chosen"]]["out"]
    worth = chosen["days"][-1]["worth"] - s.capital
    explained = sum(chosen["gains"].values())
    result = {**found, "verdict": judge.verdict(found["checks"], found["record"], opened), "expected": judge.expected(found["record"]["sharpe"]), "variants": table,
              "locked": days["locked"], "note": days["note"], "opened": opened, "halted": chosen["halted"], "stopped": chosen["stopped"], "silence": chosen["silence"],
              "names": sorted(({"symbol": k, "gain": g} for k, g in chosen["gains"].items()), key=lambda x: -x["gain"]), "gain": worth,
              "cash": {"interest": sum(d["interest"] for d in chosen["days"]), "dividends": sum(d["dividends"] for d in chosen["days"]),
                       "costs": sum(d["costs"] for d in chosen["days"]), "traded": sum(d["traded"] for d in chosen["days"]), "other": worth - explained},
              "trusted": dict(s.trust), "assumptions": ASSUMPTIONS + ([TRUSTED] if s.trust else []), "engine": engine_version()}
    first, last = chosen["days"][0]["day"], chosen["days"][-1]["day"]
    with connect(60) as conn, conn.cursor() as cur:
        for i, v in enumerate(done):
            if i != found["chosen"] and len(done) > 1:          # of the others only the curve is kept
                rows, orders = v["out"]["days"], []
            else:
                rows, orders = v["out"]["days"], v["out"]["orders"]
            execute_values(cur, "INSERT INTO backtest_days (run_id, variant, day, worth, cash, benchmark, bills, invested, traded, costs, interest, dividends, regime, signals, silent) VALUES %s",
                           [(run_id, i, *(d[k] for k in ("day", "worth", "cash", "benchmark", "bills", "invested", "traded", "costs", "interest", "dividends", "regime", "signals", "silent")))
                            for d in rows], page_size=1000)
            execute_values(cur, "INSERT INTO backtest_orders (run_id, variant, n, day, symbol, side, quantity, filled, reference, opened, price, cost, state, reason, why, sources) VALUES %s",
                           [(run_id, i, *(o[k] for k in ("n", "day", "symbol", "side", "quantity", "filled", "reference", "opened", "price", "cost", "state", "reason", "why")), Json(o["sources"]))
                            for o in orders], page_size=1000) if orders else None
        cur.execute("UPDATE backtest_runs SET state = 'done', progress = 1, message = NULL, finished_at = now(), result = %s, start_date = %s, end_date = %s WHERE run_id = %s AND state = 'running'",
                    (Json(result), first, last, run_id))
        if opened:
            cur.execute("INSERT INTO locked_looks (family, run_id, first_day, last_day, result) VALUES (%s, %s, %s, %s, %s)",
                        (s.family(), run_id, days["locked"]["first"], days["locked"]["last"], Json(closed_part(chosen["days"], s.capital, days["locked"]["first"]))))
    judge.log([{"family": s.family(), "run_id": run_id, "params": {**s.params, **v["params"]}, "first": first, "last": last, "days": len(v["out"]["days"]), "sharpe": t["sharpe"]}
               for v, t in zip(done, table)])


def closed_part(days: Sequence[Mapping[str, Any]], capital: float, first: str) -> Dict[str, Any]:
    """The record before and inside the closed days."""
    k = next((i for i, d in enumerate(days) if str(d["day"]) >= first), len(days))
    out = {}
    for name, part in (("before", days[:k]), ("closed", days[k:])):
        if len(part) < 2:
            continue
        base = {"worth": days[k - 1]["worth"], "bills": days[k - 1]["bills"]} if name == "closed" and k else {"worth": capital, "bills": capital}
        scaled = [{**d, "worth": d["worth"] / base["worth"], "bills": d["bills"] / base["bills"]} for d in part]
        r = judge.measure(scaled, 1.0)
        out[name] = {"days": len(part), "sharpe": r["sharpe"], "sharpe_error": r["sharpe_error"], "total": r["total_return"], "fall": r["drawdown"]["depth"]}
    return out


TRUSTED = "The chosen signals were believed from the first day. The live agent believes nothing before its record proves it, so this answers \"what if they work\", not \"do they work\"."
ASSUMPTIONS = [
    "Each decision is made before the open on finished days; orders fill at that day's first price with half the spread, impact and fee.",
    "An order takes at most a tenth of the day's volume; the rest is cancelled in the evening.",
    "The list of names is today's. Companies that failed or were bought are missing, which flatters a test of single shares; funds are hardly touched.",
    "The strategies in the knowledge graph are today's too: some were written by people who knew these years.",
    "News, company results and the economic calendar are not in it: their record began in December 2026.",
]


def next_waiting() -> Optional[str]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE backtest_runs SET state = 'failed', error = 'the worker stopped in the middle; start it again', finished_at = now()
                       WHERE state = 'running' AND seen_at < now() - interval '10 minutes'""")
        cur.execute("SELECT run_id::text FROM backtest_runs WHERE state = 'waiting' ORDER BY created_at LIMIT 1")
        row = cur.fetchone()
    return row[0] if row else None


def main(only: Optional[str] = None) -> int:
    import psycopg2

    logger.remove()
    logger.add(sys.stderr, level="WARNING")
    mine = psycopg2.connect(db.dsn())       # holds the one-worker lock for as long as the process lives
    with mine.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s)", (ONE_WORKER,))
        if not cur.fetchone()[0]:
            return 0                        # another one is at work and takes it
    mine.commit()
    sandbox.left_over()
    if only:
        work(only)
        return 0
    while run_id := next_waiting():
        work(run_id)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
