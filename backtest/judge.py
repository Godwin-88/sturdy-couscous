"""Is a good result more than luck? (plan CR2, JR2, JR3, QMR3, TUR4, SR10, TDR10)

Every number comes from the engine (`alpha.record`, `alpha.search`, `risk.scenarios`); this file says what goes in, which
days may be looked at, and puts each answer in words."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence

from common.db import connect
from psycopg2.extras import Json

from agent.agency import config, sessions
from agent.trading import loss_plan
from agent.trading.quant import alpha
from quant_engine.risk import scenarios

YEAR = 252
LOCKED = 0.20               # of the days, the last ones: looked at once (JR2)
OVERFIT = 0.30              # share of paths on which the chosen variant ends in the lower half (JR3)
PATHS = 1000
MOST_VARIANTS = 48


class Refused(ValueError):
    """The test may not be made or used this way. The text says why."""


# ── the days that are kept closed ────────────────────────────────────────────
def begins() -> Optional[date]:
    """The first day on which the regime of the market is known: nothing can be tested before it."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT min(session) FROM regime_states")
        return cur.fetchone()[0]


def locked(family: str, last: date) -> Dict[str, Any]:
    """The closed days of a family: the last fifth of what there was on the day of its first attempt. Later attempts cannot
    move them. Days after them are new to everybody and may be used once the closed ones have been opened."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT at::date FROM trial_log WHERE family = %s ORDER BY id LIMIT 1", (family,))
        first = cur.fetchone()
        cur.execute("SELECT run_id::text, at, first_day, last_day, result FROM locked_looks WHERE family = %s", (family,))
        look = cur.fetchone()
    if look:
        return {"first": look[2], "last": look[3], "opened": {"run_id": look[0], "at": look[1].isoformat(), "result": look[4]}}
    end = min(last, sessions.add(first[0], -1)) if first else last
    start = begins()
    if start is None:
        raise Refused("the regime of the market has not been worked out yet: nothing can be tested")
    days = sessions.number(end) - sessions.number(start) + 1
    return {"first": sessions.add(end, -int(days * LOCKED) + 1), "last": end, "opened": None}


def attempts(family: str) -> Dict[str, int]:
    """Variants of this family tried before, and how many families were ever tried."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FILTER (WHERE family = %s), count(DISTINCT family) FROM trial_log", (family,))
        mine, families = cur.fetchone()
    return {"earlier": int(mine), "families": max(1, int(families))}


def allowed(variants: int, free: int, family: str, days: int) -> List[str]:
    """Why a search may not start: more variants than the years can carry, or more free numbers than observations (CR2)."""
    seen = attempts(family)
    return list(alpha.search_allowed(variants + seen["earlier"], days / YEAR, None, free, float(days))["refused"])


def log(rows: Sequence[Mapping[str, Any]]) -> None:
    with connect() as conn, conn.cursor() as cur:
        cur.executemany("INSERT INTO trial_log (family, run_id, params, first_day, last_day, days, sharpe) VALUES (%(family)s, %(run_id)s, %(params)s, %(first)s, "
                        "%(last)s, %(days)s, %(sharpe)s)", [{**r, "params": Json(r["params"])} for r in rows])


# ── one variant ──────────────────────────────────────────────────────────────
def returns(days: Sequence[Mapping[str, Any]], capital: float, key: str = "worth") -> List[float]:
    out, before = [], capital
    for d in days:
        out.append(d[key] / before - 1)
        before = d[key]
    return out


def excess(days: Sequence[Mapping[str, Any]], capital: float, key: str = "worth") -> List[float]:
    """Above three-month bills: money that lies still has shown nothing. Rounded to a
    trillionth: what the last digits of a cash balance leave is no result, and its ratio would be a large one."""
    return [round(r - b, 12) + 0.0 for r, b in zip(returns(days, capital, key), returns(days, capital, "bills"))]


def measure(days: Sequence[Mapping[str, Any]], capital: float, key: str = "worth") -> Dict[str, Any]:
    """The record of a curve; the Sharpe ratio and its error from the return above bills, everything else from the whole return."""
    r, over = alpha.record(returns(days, capital, key), YEAR), alpha.record(excess(days, capital, key), YEAR)
    r["sharpe"], r["sharpe_error"], r["excess_return"] = over["sharpe"], over["sharpe_error"], over["annual_return"]
    fall = r["drawdown"]
    for k in ("peak", "trough", "recovered"):       # the engine counts days from the start of the curve, 0 = the money put in
        i = fall[k]
        fall[k] = None if i is None else str(days[i - 1]["day"]) if 0 < i <= len(days) else "the start"
    return r


def groups(days: Sequence[Mapping[str, Any]], capital: float) -> Dict[str, List[Dict[str, Any]]]:
    """The same record by calendar year and by the regime of each day. A part is never called good on its own: it has its days."""
    r, m, out = returns(days, capital), returns(days, capital, "benchmark"), {"years": {}, "regimes": {}}
    for d, a, b in zip(days, r, m):
        for kind, name in (("years", str(d["day"].year)), ("regimes", d["regime"] or "Unknown")):
            g = out[kind].setdefault(name, {"name": name, "days": 0, "total": 1.0, "market": 1.0})
            g["days"] += 1
            g["total"] *= 1 + a
            g["market"] *= 1 + b
    return {k: [{**g, "total": g["total"] - 1, "market": g["market"] - 1} for g in v.values()] for k, v in out.items()}


# ── the whole run ────────────────────────────────────────────────────────────
def judge(variants: Sequence[Mapping[str, Any]], capital: float, family: str, seen: Mapping[str, int], free: int, seed: int = 0) -> Dict[str, Any]:
    """`variants`: {params, out}, `out` from `Loop.run`. What the search says, and the chosen variant in full."""
    over = [excess(v["out"]["days"], capital) for v in variants]
    n = len(over[0])
    found = alpha.search([{"params": list(v["params"].values()), "returns": r} for v, r in zip(variants, over)], YEAR, horizon=config.HORIZON_DAYS,
                         earlier_trials=seen["earlier"], families=seen["families"], independent=float(n)) if n >= 60 else None
    k = found["chosen"] if found else 0
    out, days = variants[k]["out"], variants[k]["out"]["days"]
    whole = returns(days, capital)
    names = sorted(out["weights"])
    traded = bool(names) and any(any(out["weights"][s]) for s in names)
    enough = n >= 60 and traded
    chance = scenarios.luck(whole, YEAR, weights=[out["weights"][s] for s in names], assets=[out["moves"][s] for s in names], paths=PATHS, seed=seed) if enough else None
    plan = scenarios.loss_plan(whole, YEAR, paths=PATHS, seed=seed) if n >= YEAR and traded else None
    r = measure(days, capital)
    tails = scenarios.tails(whole) if enough else None
    return {"chosen": k, "search": found, "seen": dict(seen), "free": free, "record": r, "market": measure(days, capital, "benchmark"), "luck": chance, "loss_plan": plan, "sources": out.get("sources") or [], "plans": plans(out, seed), "tails": tails,
            **groups(days, capital), "checks": checks(r, found, chance, tails, out, n, traded)}


def plans(out: Mapping[str, Any], seed: int) -> Dict[str, Any]:
    """Where each source would be halved and stopped (TUR4), from its own bets in this test."""
    found = {s: loss_plan.suggest(x, config.HORIZON_DAYS, seed) for s, x in (out.get("records") or {}).items()}
    return {s: p for s, p in found.items() if p}


def checks(r: Mapping[str, Any], found: Optional[Mapping[str, Any]], chance: Optional[Mapping[str, Any]], tails: Optional[Mapping[str, Any]],
           out: Mapping[str, Any], n: int, traded: bool) -> List[Dict[str, Any]]:
    """Each question with its answer: passed True, False, or None where it cannot be asked."""
    def one(name: str, passed: Optional[bool], says: str) -> Dict[str, Any]:
        return {"name": name, "passed": passed, "says": says}

    got = [one("book", True, f"every day's change of the book is explained; the largest gap was ${out['gap']:.4f}")]
    if not traded:
        return got + [one("trades", False, "nothing was bought: no source proved its skill in this time, and without proof there is no bet")]
    done = sum(1 for o in out["orders"] if o["filled"])
    got.append(one("trades", done >= 30, f"{done} trades" + ("" if done >= 30 else "; 30 are the least to learn from")))
    got.append(one("luck", None if chance is None else chance["p_value"] < 0.05,
                   "under 60 days" if chance is None else f"the same positions on shuffled markets do as well {chance['p_value']:.0%} of the time"))
    if found is None:
        got.append(one("attempts", None, "under 60 days"))
    else:
        s = found["sharpe"][found["chosen"]]
        got.append(one("attempts", s > found["luck"] and found["dsr"] >= 0.95,
                       f"luck alone gives {found['luck']:.2f} over {found['trials']} attempts; this has {s:.2f}, real with {found['dsr']:.0%}"))
        got.append(one("years", found["years"] >= found["years_needed"], f"{found['years']:.1f} years; {found['years_needed']:.1f} are needed for that many attempts"))
        if found["overfit"] is not None:
            got.append(one("overfit", found["overfit"] <= OVERFIT, f"on {found['overfit']:.0%} of the ways to split the days the best variant ends in the lower half"))
        if found["neighbours"]["count"]:
            x = found["neighbours"]
            got.append(one("neighbours", x["weak"] == 0, f"{x['weak']} of {x['count']} variants beside it do much worse"))
        for why in found["refused"]:
            got.append(one("refused", False, why))
    if tails is not None:
        keeps = tails["without_best"] > 0 or tails["total"] <= 0
        got.append(one("best days", keeps, f"without its best days the result is {tails['without_best']:+.1%} in place of {tails['total']:+.1%} (daily returns added up)"))
    if out["halted"]:
        got.append(one("halted", False, f"the kill switch stopped it on {out['halted']['day']}: {out['halted']['reason']}"))
    return got


def verdict(found: Sequence[Mapping[str, Any]], r: Mapping[str, Any], opened: bool) -> Dict[str, str]:
    """One line for the top of the page."""
    bad = [c for c in found if c["passed"] is False]
    if any(c["name"] == "trades" and c["says"].startswith("nothing") for c in bad):
        return {"word": "No trades", "tone": "plain", "says": "No signal proved its skill in this time, so nothing was bought."}
    if (r["sharpe"] or 0) <= 0:
        return {"word": "Lost against bills", "tone": "bad", "says": "Money in three-month bills did better."}
    if bad:
        return {"word": "Not proven", "tone": "warn", "says": f"{len(bad)} of {len(found)} checks are against it: {bad[0]['says']}."}
    if any(c["passed"] is None for c in found):
        return {"word": "Too short", "tone": "warn", "says": "There are too few days to tell it from luck."}
    return {"word": "Held on the closed days" if opened else "Promising", "tone": "good",
            "says": "It passed every check." if opened else "It passed every check so far. The closed days have not been looked at."}


def expected(sharpe: Optional[float]) -> Optional[float]:
    """Half of a tested Sharpe ratio is what to expect live (Jansen ch. 8; the engine uses the same share)."""
    return None if sharpe is None else sharpe / 2


__all__ = ["Refused", "allowed", "attempts", "judge", "locked", "log", "measure", "verdict"]
