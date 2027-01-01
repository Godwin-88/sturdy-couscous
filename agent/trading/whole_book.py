"""The whole book in one decision (plan QMR2 as GOR1, FPR1, GOR5, MAR2).

Every bet and everything held goes into one problem, solved with proof by the engine (`quant_engine.portfolio.book`):

  maximise  mᵀw − ½(1/f)·wᵀΣw − cᵀ|w − w⁰|   under the gate's limits.

Units: w is a share of net worth, one period is the forecast horizon H (sessions), c is one way.

- *Mean.* A bet pays its way in and, sooner or later, its way out, and a holding has only the way out before it. So the mean of a
  bet is its net edge plus one way, and the way in is charged by the solver: a new bet is worth its edge after the round trip, and
  a holding is kept while it is worth more than nothing. One name without a limit then gets DR2's Kelly size, costs included.
- *Covariance.* Ledoit and Wolf on 250 shared days, at today's volatilities, times H and times b²: an optimiser prefers what is
  underestimated, so its own books turn out riskier than forecast. b starts at 1.3, is never below 1, and is measured from 60
  sessions on (FPR1).
- *What the agent may not touch* (a person's holdings, an order on its way) is in the problem at its weight.

No proof: nothing is opened or enlarged in that cycle. A holding without a bet is sold either way."""

from __future__ import annotations

import math
from datetime import date
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import pandas as pd
from quant_engine import portfolio as engine

from common import clock

from . import market
from ._compat import agent_module
from .db import dict_cursor, jsonb

DAYS = 250                  # shared daily returns that a correlation needs
START_B, ENOUGH = 1.3, 60
UNKNOWN_VOL = 0.03          # a day, for what has no price record of its own
KEEP_DAYS = 90
IDLE = 1e-9                 # a price of a limit below this is the solver's rounding


def joined(prices: Mapping[str, pd.Series], names: Iterable[str], last: date) -> pd.DataFrame:
    """Daily returns of `names` on the finished days that all of them have. The name with the shortest record is left out until
    250 are shared; what is missing from the columns has no correlation that could be relied on."""
    own = {}
    for n in names:
        s = prices.get(n)
        if s is None:
            continue
        s = s[[d.date() <= last for d in s.index]].dropna()
        if len(s) > DAYS:
            own[n] = s
    while own:
        f = pd.concat(own, axis=1, join="inner").sort_index()
        if len(f) > DAYS:
            r = f.iloc[-(DAYS + 1):].pct_change().iloc[1:]
            still = [c for c in r if r[c].std() == 0]
            if not still:
                return r
            own = {k: v for k, v in own.items() if k not in still}
        else:
            own.pop(min(own, key=lambda k: (len(own[k]), k)))
    return pd.DataFrame()


def covariance(names: Sequence[str], returns: pd.DataFrame, vols: Mapping[str, Optional[float]], scale: float) -> List[List[float]]:
    """For the period in which `scale` = b·√H. A name outside `returns` stands alone: its risk counts, and nothing hedges it."""
    vol = [vols.get(n) or UNKNOWN_VOL for n in names]
    out = [[(v * scale) ** 2 if i == j else 0.0 for j in range(len(names))] for i, v in enumerate(vol)]
    known = [i for i, n in enumerate(names) if n in returns]
    if known:
        block = engine.covariance([returns[names[i]].tolist() for i in known], [vol[i] for i in known], scale)
        for a, i in enumerate(known):
            for b, j in enumerate(known):
                out[i][j] = block[a][b]
    return out


def _room(limit: float, held: float, fixed: float, drift: float) -> float:
    """A limit for what can still be chosen. What is fixed above it cannot be mended here, and what prices alone carried a little
    over it is not sold for that."""
    limit = max(limit, fixed)
    return max(limit, held) if held <= limit * (1 + drift) else limit


def request(bets: Mapping[str, Mapping[str, Any]], own: Mapping[str, float], others: Mapping[str, float], waiting: Iterable[str], returns: pd.DataFrame,
            vols: Mapping[str, Optional[float]], sectors: Mapping[str, Optional[str]], limits: Mapping[str, float], *, kelly: float, horizon: int, b: float,
            drift: float = 0.0) -> Dict[str, Any]:
    """The problem as the engine takes it, complete, so that it can be solved again. `bets`: by name `mean` and `cost` for the
    horizon. `own` and `others`: weights held by the agent and by anyone else. `limits`: gross, name, sector, var (daily), z, short."""
    waiting = set(waiting)
    names = sorted({*bets, *own, *others})
    assets, rows = [], []
    fixed = {n: others.get(n, 0.0) + (own.get(n, 0.0) if n in waiting else 0.0) for n in names}
    held = {n: others.get(n, 0.0) + own.get(n, 0.0) for n in names}
    for i, n in enumerate(names):
        a: Dict[str, Any] = {"name": n, "holding": held[n]}
        bet = bets.get(n)
        if bet is None or n in waiting:
            a["locked"] = fixed[n]
        else:
            a.update(mean=bet["mean"], cost=bet["cost"], short=bool(limits.get("short", True)) and bet["mean"] < 0, cap=_room(limits["name"], abs(held[n]), abs(fixed[n]), drift), open=n in returns)
            if fixed[n]:            # another's holding: the agent adds to it or stays out, and never sells it
                side = {"lower": fixed[n]} if bet["mean"] >= 0 else {"upper": fixed[n]}
                rows.append({"name": f"not ours:{n}", "coef": [float(i == j) for j in range(len(names))], **side})
        assets.append(a)

    def room(limit: float, members: Iterable[str]) -> float:
        members = list(members)
        return _room(limit, sum(abs(held[n]) for n in members), sum(abs(fixed[n]) for n in members), drift)

    by_sector: Dict[str, List[str]] = {}
    for n in names:
        by_sector.setdefault(sectors.get(n) or "unknown", []).append(n)
    return {"assets": assets, "covariance": covariance(names, returns, vols, b * math.sqrt(horizon)), "kelly": kelly, "gross": room(limits["gross"], names),
            "var_limit": limits["var"] * math.sqrt(horizon), "z": limits.get("z", 2.326), "exposures": rows,
            "groups": [{"name": s, "members": [names.index(n) for n in ns], "limit": room(limits["sector"], ns)} for s, ns in sorted(by_sector.items())]}


def solve(req: Mapping[str, Any]) -> Dict[str, Any]:
    """Raises ValueError when there is no proven answer."""
    return engine.book(**req)


def weights(req: Mapping[str, Any], answer: Mapping[str, Any]) -> Dict[str, float]:
    return {a["name"]: w for a, w in zip(req["assets"], answer["weights"])}


def worth(req: Mapping[str, Any], w: Mapping[str, float]) -> Dict[str, float]:
    """Value and risk of holding `w`, judged by the forecasts of `req` and without its limits."""
    r = engine.book([{**a, "locked": w.get(a["name"], 0.0)} for a in req["assets"]], req["covariance"], req["kelly"])
    return {"value": r["value"], "volatility": r["volatility"]}


def limit_prices(req: Mapping[str, Any], answer: Mapping[str, Any], nav: float, horizon: int) -> List[Dict[str, Any]]:
    """What each limit costs: expected profit a year, in dollars, for a limit 10% looser (GOR5). Information only."""
    out = []
    for p in answer["prices"]:
        if p["limit"].startswith("not ours"):
            continue
        price = p["price"] if p["price"] > IDLE else 0.0
        out.append({"limit": p["limit"], "bound": p["bound"], "used": p["used"], "a_year": price * 0.1 * p["bound"] * nav * 252 / horizon})
    for x in out:
        if x["limit"] == "var":         # shown for a day, as the gate's limit is
            x["bound"], x["used"] = x["bound"] / math.sqrt(horizon), x["used"] / math.sqrt(horizon)
    return sorted(out, key=lambda x: (-x["a_year"], x["limit"]))


# ── what is kept ─────────────────────────────────────────────────────────────
def store(conn, cycle_id: str, plan: Mapping[str, Any], now: Optional[float] = None) -> None:
    now = clock.now() if now is None else now
    day = market.today(now)
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO book_plans (cycle_id, at, session, nav, status, why, request, answer, alone, without, volatility)
                       VALUES (%s, to_timestamp(%s), %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (cycle_id) DO NOTHING""",
                    (cycle_id, now, day, plan["nav"], plan["status"], plan.get("why"), jsonb(plan["request"]), jsonb(plan["answer"]) if plan["answer"] else None, jsonb(plan["alone"]),
                     jsonb(plan.get("without") or {}), plan.get("volatility")))
        cur.execute("DELETE FROM book_plans p WHERE session < %s::date - %s AND EXISTS (SELECT 1 FROM book_plans q WHERE q.session = p.session AND q.id > p.id)", (day, KEEP_DAYS))


def latest(conn) -> Optional[Dict[str, Any]]:
    with dict_cursor(conn) as cur:
        cur.execute("SELECT * FROM book_plans ORDER BY id DESC LIMIT 1")
        row = cur.fetchone()
    return dict(row) if row else None


def view(conn) -> Dict[str, Any]:
    """The last plan for the eye: what each limit costs, what is held by it beside what each name alone would have got (the rule
    until step 9), and what each source brings. Nothing here changes a limit."""
    p = latest(conn)
    if p is None:
        return {"plan": None, "limits": [], "rows": [], "sources": [], "shared": None}
    horizon = agent_module("agency.config").HORIZON_DAYS
    w = weights(p["request"], p["answer"]) if p["answer"] else {}
    rows = [{"symbol": a["name"], "before": a["holding"], "weight": w.get(a["name"]), "alone": p["alone"].get(a["name"]), "expected": a.get("mean") or None} for a in p["request"]["assets"]]
    return {"plan": {"id": p["id"], "at": p["at"], "nav": p["nav"], "status": p["status"], "why": p["why"], "volatility": p["volatility"], "proof": p["answer"]["proof"] if p["answer"] else None, "fraction": p["request"]["kelly"]},
            "limits": limit_prices(p["request"], p["answer"], p["nav"], horizon) if p["answer"] else [],
            "rows": sorted(rows, key=lambda r: -max(abs(r["weight"] or 0.0), abs(r["alone"] or 0.0), abs(r["before"]))), **contributions(conn)}


def dearest(conn, sessions: int = 20) -> Optional[Dict[str, Any]]:
    """The limit that was the dearest in each of the last `sessions` sessions, since a person last looked; None when there is none."""
    from . import cases

    closed = cases.last_closed(conn, "limit_price")
    plans = [p for p in _by_session(conn) if closed is None or p["session"] > market.today(closed.timestamp())][-sessions:]
    if len(plans) < sessions or any(not p["answer"] for p in plans):
        return None
    top = [limit_prices(p["request"], p["answer"], p["nav"], agent_module("agency.config").HORIZON_DAYS)[:1] for p in plans]
    if any(not t or t[0]["a_year"] <= 0 for t in top) or len({t[0]["limit"] for t in top}) > 1:
        return None
    return {**top[-1][0], "sessions": sessions, "mean_a_year": math.fsum(t[0]["a_year"] for t in top) / sessions}


def replay(conn, plan_id: int) -> Dict[str, Any]:
    with dict_cursor(conn) as cur:
        cur.execute("SELECT request, answer FROM book_plans WHERE id = %s", (plan_id,))
        row = cur.fetchone()
    if row is None:
        raise KeyError(plan_id)
    try:
        again = solve(row["request"])
    except ValueError as exc:
        return {"id": plan_id, "identical": row["answer"] is None, "why": str(exc)}
    return {"id": plan_id, "identical": again == row["answer"]}


def _by_session(conn) -> List[Dict[str, Any]]:
    """The last plan of each session, oldest first."""
    with dict_cursor(conn) as cur:
        cur.execute("SELECT DISTINCT ON (session) session, nav, status, request, answer, alone, without, volatility FROM book_plans ORDER BY session, id DESC")
        return [dict(r) for r in cur.fetchall()]


def measured(pairs: Sequence[Tuple[float, float]]) -> float:
    """b: what the books of the optimiser really moved over what was forecast for them, √mean((r/σ)²); `pairs` are (return of
    the next session, forecast for it). 1.3 until 60 are known; between 1 and 3 after that."""
    x = [(r / s) ** 2 for r, s in pairs if s and s > 0 and math.isfinite(r)]
    return START_B if len(x) < ENOUGH else min(3.0, max(1.0, math.sqrt(math.fsum(x) / len(x))))


def _returns(names: Iterable[str], start: date) -> pd.DataFrame:
    from . import prices

    got = prices.load(sorted(names), start, fetch=False)
    return pd.concat({k: v["Close"] for k, v in got.items()}, axis=1).sort_index().ffill().pct_change() if got else pd.DataFrame()


def followed(conn) -> List[Dict[str, Any]]:
    """What each session's plan did on the next one, from the prices alone: {session, all, by source}. A plan is held for a day;
    the cost is that of its own trades. A day on which a name has no price is left out."""
    plans = [p for p in _by_session(conn) if p["answer"]]
    if len(plans) < 2:
        return []
    r = _returns({a["name"] for p in plans for a in p["request"]["assets"]}, plans[0]["session"])
    days = {d: i for i, d in enumerate(r.index)}
    out = []
    for p, q in zip(plans, plans[1:]):
        if p["session"] not in days or q["session"] not in days or days[q["session"]] != days[p["session"]] + 1:
            continue
        move = r.loc[q["session"]]
        cost, held = {a["name"]: a.get("cost") or 0.0 for a in p["request"]["assets"]}, {a["name"]: a["holding"] for a in p["request"]["assets"]}

        def earned(w: Mapping[str, float]) -> float:
            return math.fsum(x * float(move.get(n, math.nan)) for n, x in w.items() if x) - math.fsum(cost.get(n, 0.0) * abs(w.get(n, 0.0) - h) for n, h in held.items())

        whole = earned(weights(p["request"], p["answer"]))
        if not math.isfinite(whole):
            continue
        out.append({"session": p["session"], "return": whole, "forecast": p["volatility"], "without": {s: whole - earned(x["weights"]) for s, x in (p["without"] or {}).items()}})
    return out


def multiplier(conn) -> float:
    with conn.cursor() as cur:
        cur.execute("SELECT count(DISTINCT session) FROM book_plans WHERE answer IS NOT NULL")
        if cur.fetchone()[0] <= ENOUGH:
            return START_B
    return measured([(f["return"], f["forecast"]) for f in followed(conn)])


def contributions(conn) -> Dict[str, Any]:
    """What each source brings: the book with it less the book without it (MAR2; Shoham and Leyton-Brown's difference reward).
    Expected and risk from the last plan, realised from every session. The parts do not add up when sources overlap: the rest is
    shared. `n`, mean and error a session tell luck from merit."""
    plans = _by_session(conn)
    last = next((p for p in reversed(plans) if p["answer"]), None)
    if last is None:
        return {"sources": [], "shared": None}
    days = followed(conn)
    value, vol = last["answer"]["value"], last["answer"]["volatility"]
    horizon_scale = value or None
    rows = []
    for s, x in sorted((last["without"] or {}).items()):
        got = [f["without"][s] for f in days if s in f["without"]]
        n = len(got)
        mean = math.fsum(got) / n if n else None
        error = math.sqrt(math.fsum((g - mean) ** 2 for g in got) / (n - 1) / n) if n > 1 else None
        rows.append({"source": s, "expected": value - x["value"], "share": (value - x["value"]) / horizon_scale if horizon_scale else None, "risk": vol - x["volatility"], "realised": math.fsum(got) if n else None,
                     "mean": mean, "error": error, "n": n})
    return {"sources": rows, "expected": value, "risk": vol, "shared": value - math.fsum(r["expected"] for r in rows) if rows else None, "session": last["session"]}


__all__ = ["DAYS", "contributions", "covariance", "dearest", "followed", "joined", "latest", "limit_prices", "measured", "multiplier", "replay", "request", "solve", "store", "view", "weights", "worth"]
