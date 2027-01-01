"""What each source's record proves so far, what is still needed, and the day it could be there (plan QMR1, FR1, HMR3, TUR1, TUR2).

Two kinds of source: those that forecast one instrument's own return (`signal_outcomes`) and those of `breadth.py`, which
forecast a stock against its market and sector. Both are read the same way: skill with its error, results that count,
results needed, and the simplest answers it must beat. A good card gives no weight; only proven skill does (DR3).
Worked out once after each session and stored, so the page shows one state and a later one can be compared with it."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd
from loguru import logger
from psycopg2.extras import RealDictCursor

from common import clock
from common.db import connect, reports

from . import breadth, costs, market, prices, vol
from ._compat import agent_module
from .db import jsonb

REAL_SKILLS = (0.015, 0.02, 0.03, 0.05)      # what price signals have shown (.010 to .018), and what one hopes for
PAIR_DAYS = 60
SPEED_DAYS = 360
NEWS_NOT_PROOF = "ensemble"


def _config():
    return agent_module("agency.config")


def _alpha():
    from .quant import alpha
    return alpha


def skill(rows: Sequence[Mapping[str, Any]], as_of: int, half_life: float, horizon: int, after_costs: bool = False) -> Dict[str, Any]:
    """`alpha.evidence` of rows with session number, name, score x, outcome y and its σ, both in units of σ: names that move
    more would count more otherwise. After costs each outcome is less what the trade cost, whichever way it went."""
    obs = [{"session": r["session"], "ticker": r["ticker"], "x": r["x"], "sigma": 1.0,
            "y": (r["y"] - (math.copysign(r["cost"], r["x"]) if after_costs else 0.0)) / r["sigma"]} for r in rows]
    return _alpha().evidence(obs, as_of, half_life, horizon) if obs else {"information": {"estimate": 0.0, "n_eff": 0.0, "n_obs": 0, "n_sessions": 0, "rho": 1.0}}


def judged(source: str, rows: Sequence[Mapping[str, Any]], horizon: int, half_life: float, today: date, controls: Optional[Sequence[Sequence[float]]] = None) -> Dict[str, Any]:
    """One source's card. `rows` oldest first: session (number), ticker, x, y, sigma, cost."""
    alpha, cfg, ss = _alpha(), _config(), agent_module("agency.sessions")
    as_of = ss.number(today)
    e, net = (skill(rows, as_of, half_life, horizon, k)["information"] for k in (False, True))
    w, after = (alpha.skill_weight(x["estimate"], x["n_eff"], 0.0, cfg.PRIOR_N, cfg.MIN_SKILL_PROB) for x in (e, net))
    out: Dict[str, Any] = {"source": source, "horizon": horizon, "results": e["n_obs"], "sessions": e["n_sessions"], "separate": e["n_eff"], "alike": e["rho"],
                           "ic": e["estimate"] if e["n_obs"] else None, "ic_error": 1 / math.sqrt(e["n_eff"]) if e["n_eff"] > 0 else None,
                           "ic_after_costs": net["estimate"] if e["n_obs"] else None, "p_skill": w["prob_positive"], "p_after_costs": after["prob_positive"],
                           "proven": w["weight"] > 0 and after["weight"] > 0, "says": "", "needed": None, "ready": None, "direction": None, "remainder": None}
    if not rows:
        return {**out, "says": "no forecast is old enough to be scored"}
    begun = rows[0]["session"]
    past = max(as_of - begun, 1)
    fresh = 0.5 ** (past / half_life)                               # what its record is worth grows by this much a session
    rate = e["n_eff"] * math.log(2) / (2 * half_life) * (1 + fresh) / (1 - fresh) if e["n_eff"] > 0 else 0.0
    ic = min(e["estimate"], net["estimate"])                         # what must be proven is what is left after the costs
    if ic > 0:
        out["needed"] = alpha.needed(min(ic, 0.99), cfg.PRIOR_N, cfg.MIN_SKILL_PROB)
        t = alpha.sessions_until(out["needed"], rate, half_life)
        if out["proven"]:
            out["says"] = "its record proves a skill"
        elif e["n_eff"] < 30:
            out["says"] = "too few separate results to name a day"
        elif t is None:
            out["says"] = "never at this pace: old results fade as fast as new ones come"
        else:
            day = ss.add(today, max(0, int(round(t)) - past))
            out["ready"], out["says"] = day.isoformat(), "if its skill stays what it was so far"
    elif e["estimate"] > 0:
        out["says"] = "what it knows does not pay for its trades, so waiting does not help"
    else:
        out["says"] = "no skill so far, so there is nothing to wait for"
    # One call for each session and name would count the same move many times: the session's calls are judged on every h-th one.
    apart = _every(rows, horizon)
    if len(apart) >= 30:
        out["direction"] = alpha.direction([r["x"] > 0 for r in apart], [r["y"] > 0 for r in apart])
    if controls is not None and e["n_eff"] >= 30:
        try:
            obs = [{"session": r["session"], "ticker": r["ticker"], "x": r["x"], "y": r["y"] / r["sigma"]} for r in rows]
            left = alpha.remainder(obs, controls, as_of, half_life, horizon)
            out["remainder"] = {"ic": left["estimate"], "separate": left["n_eff"], "differs": abs(left["estimate"] - e["estimate"]) > 1 / math.sqrt(max(left["n_eff"], 1.0))}
        except ValueError as exc:
            out["remainder"] = {"ic": None, "why": str(exc)}
    return out


def _every(rows: Sequence[Mapping[str, Any]], horizon: int) -> List[Mapping[str, Any]]:
    """For each name its forecasts that do not overlap, in the order of time: one after the other, name by name."""
    last: Dict[str, int] = {}
    out = []
    for r in sorted(rows, key=lambda r: (r["ticker"], r["session"])):
        if r["y"] == 0 or r["session"] - last.get(r["ticker"], -10 ** 9) < horizon:
            continue
        last[r["ticker"]] = r["session"]
        out.append(r)
    return out


def _half_life(conn) -> float:
    return agent_module("agency.store")._half_life(conn)


# ── what the two kinds have recorded ─────────────────────────────────────────
def _relative(conn, source: str) -> List[Dict[str, Any]]:
    n = agent_module("agency.sessions").number
    return [{"session": n(r["entry_session"]), "day": r["session"], "ticker": r["symbol"], "x": r["score"], "y": r["outcome"], "sigma": r["sigma_h"], "cost": r["cost"],
             "controls": [r["beta"], r["gamma"] or 0.0, r["momentum"] or 0.0, r["reversal"] or 0.0]} for r in breadth.history(conn, source)]


def _own(conn) -> Dict[tuple, List[Dict[str, Any]]]:
    n, legacy = agent_module("agency.sessions").number, _config().LEGACY_ROUND_TRIP_COST
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT source, horizon_days, session, ticker, score, fwd_return, sigma_h, cost FROM signal_outcomes
                       WHERE scored AND resolved_at IS NOT NULL AND excluded IS NULL AND sigma_h > 0 ORDER BY session, ticker""")
        out: Dict[tuple, List[Dict[str, Any]]] = {}
        for r in cur.fetchall():
            out.setdefault((r["source"], r["horizon_days"]), []).append({"session": n(r["session"]), "day": r["session"], "ticker": r["ticker"], "x": r["score"], "y": r["fwd_return"],
                                                                         "sigma": r["sigma_h"], "cost": legacy if r["cost"] is None else r["cost"]})
    return out


def _known_things(rows: Sequence[Mapping[str, Any]], closes: Mapping[str, pd.Series]) -> Optional[List[List[float]]]:
    """12-month momentum without the last month, and the five-day move turned round, of each row's instrument at its session."""
    out = []
    for r in rows:
        c = closes.get(r["ticker"])
        c = c[: pd.Timestamp(r["day"])] if c is not None else None
        if c is None or len(c) < 253:
            return None
        out.append([float(c.iloc[-22] / c.iloc[-253] - 1), float(1 - c.iloc[-1] / c.iloc[-6])])
    return out


# ── pairs, speed, volatility ─────────────────────────────────────────────────
def pairs(conn, sources: Sequence[str]) -> List[Dict[str, Any]]:
    """How alike each pair of relative sources is: scores, positions and daily profit over the last 60 sessions they share, each
    with its 95% limits. Fewer sessions: not enough history."""
    with conn.cursor() as cur:
        cur.execute("""SELECT s.source, s.session, s.symbol, s.score, d.outcome FROM relative_scores s JOIN relative_days d USING (session, symbol)
                       WHERE s.session IN (SELECT DISTINCT session FROM relative_days WHERE outcome IS NOT NULL ORDER BY session DESC LIMIT %s) AND d.outcome IS NOT NULL""", (PAIR_DAYS,))
        f = pd.DataFrame(cur.fetchall(), columns=["source", "session", "symbol", "score", "outcome"])
    out = []
    for i, a in enumerate(sources):
        for b in sources[i + 1:]:
            x, y = (f[f["source"] == s].set_index(["session", "symbol"]) for s in (a, b))
            both = x.join(y, lsuffix="_a", rsuffix="_b", how="inner")
            days = both.index.get_level_values(0).nunique() if len(both) else 0
            row: Dict[str, Any] = {"a": a, "b": b, "sessions": int(days)}
            if days >= PAIR_DAYS:
                profit = {k: (v["score"] * v["outcome"]).groupby(level=0).sum() / v["score"].abs().groupby(level=0).sum() for k, v in (("a", x), ("b", y))}
                p = pd.concat(profit, axis=1).dropna()
                # Names of one day move together: the limits count days, not names.
                by_day = [_alpha().alike(g["score_a"].tolist(), g["score_b"].tolist()) for _, g in both.groupby(level=0)]
                by_day = [v[0] for v in by_day if v]
                row["scores"] = float(np.mean(by_day)) if by_day else None
                row["profit"] = _alpha().alike(p["a"].tolist(), p["b"].tolist())
            out.append(row)
    return out


def speed(rows: Sequence[Mapping[str, Any]], daily: pd.DataFrame, cost: float) -> Optional[Dict[str, Any]]:
    """Would it earn more if it were traded more slowly? `daily`: what was left of each name's return, by session. None under 360."""
    s = pd.DataFrame([{"day": r["day"], "ticker": r["ticker"], "x": r["x"]} for r in rows])
    if s.empty or s["day"].nunique() < SPEED_DAYS:
        return None
    x = s.pivot(index="day", columns="ticker", values="x").sort_index()
    after = daily.sort_index().shift(-2).reindex(index=x.index, columns=x.columns)       # traded at the next close, earned the day after
    x, after = x[after.notna().any(axis=1)], after[after.notna().any(axis=1)]
    clean = lambda f: [[None if not math.isfinite(v) else float(v) for v in r] for r in f.to_numpy()]
    return _alpha().speed(clean(x), clean(after), cost)


def volatility_cards(names: Sequence[str], now: float) -> List[Dict[str, Any]]:
    """The volatility forecast of each of the agent's instruments against what came: variance of the next 5 sessions, and where
    the day's move fell in the distribution that the forecast for one day gives."""
    from .quant import vol as engine
    from statistics import NormalDist
    out = []
    for s in names:
        try:
            f = vol._bars(s, now)
            bars = f[["Open", "High", "Low", "Close"]].to_numpy().tolist()
            h = engine.forecast(bars, breadth.HORIZON, history=True)["history"]
            one = {x["day"]: x["corrected"] / math.sqrt(252) for x in engine.forecast(bars, 1, history=True)["history"]}
            move = np.log(f["Close"]).diff().to_numpy()
            u = [NormalDist().cdf(float(move[d + 1]) / v) for d, v in one.items() if d + 1 < len(move) and v > 0][-2520:]
            out.append({"symbol": s, "value": _alpha().point_card([x["corrected"] ** 2 for x in h][-2520:], [x["actual"] ** 2 for x in h][-2520:], breadth.HORIZON, level=True),
                        "spread": _alpha().share_card(u, 1)})
        except Exception as exc:
            logger.warning(f"volatility card of {s}: {type(exc).__name__}: {str(exc)[:120]}")
            out.append({"symbol": s, "why": str(exc)[:200] if isinstance(exc, (ValueError, LookupError)) else type(exc).__name__})
    return out


# ── the report ───────────────────────────────────────────────────────────────
def universe(conn, half_life: float) -> Dict[str, Any]:
    """How much a year of the 200 stocks can teach, with the correlation that was measured, and the years that a real skill needs."""
    alpha, cfg = _alpha(), _config()
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT day, rule, chosen, refused FROM universe_reviews WHERE universe = %s ORDER BY day DESC LIMIT 1", (breadth.UNIVERSE,))
        last = cur.fetchone()
        cur.execute("""SELECT count(DISTINCT session) AS sessions, count(*) AS forecasts, count(outcome) AS scored, avg(cost)::float8 AS cost, min(session) AS first,
                       max(session) AS last FROM relative_days""")
        n = dict(cur.fetchone())
    rho = breadth.correlation(conn)
    names = len(last["chosen"]) if last else 0
    out: Dict[str, Any] = {"names": names, "since": last["day"].isoformat() if last else None, "rule": last["rule"] if last else breadth.RULE, "refused": len(last["refused"]) if last else 0,
                           "measured": rho, **{k: (v.isoformat() if isinstance(v, date) else v) for k, v in n.items()}, "a_year": None, "years": []}
    if names and rho:
        out["a_year"] = alpha.breadth(names, rho["rho"], breadth.HORIZON)
        for ic in REAL_SKILLS:
            need = alpha.needed(ic, cfg.PRIOR_N, cfg.MIN_SKILL_PROB)
            t = alpha.sessions_until(need, out["a_year"] / 252, half_life)
            out["years"].append({"ic": ic, "needed": need, "years": need / out["a_year"], "with_fading": None if t is None else t / 252})
    return out


def report(now: Optional[float] = None) -> Dict[str, Any]:
    now = clock.now() if now is None else now
    day = prices.last_final(market.MARKET, now)
    with reports() as conn:
        half_life = _half_life(conn)
        own = _own(conn)
        relative = {s: _relative(conn, s) for s in breadth.SOURCES.values()}
        known, alike, held = universe(conn, half_life), pairs(conn, list(breadth.SOURCES.values())), breadth.book(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT session, symbol, residual FROM relative_days WHERE session > %s", (day - timedelta(days=1100),))
            left = pd.DataFrame(cur.fetchall(), columns=["session", "symbol", "left"])
        names = agent_module("trading.register").members(conn, "Agent")
    daily = left.pivot(index="session", columns="symbol", values="left") if len(left) else pd.DataFrame()
    first = min((r[0]["day"] for r in own.values()), default=None)
    closes: Dict[str, pd.Series] = {}
    if first:
        tickers = sorted({r["ticker"] for v in own.values() for r in v})
        for s, f in prices.load(tickers, first - timedelta(days=400), now=now, fetch=False).items():
            closes[s] = pd.Series(f["Close"].to_numpy(), index=pd.DatetimeIndex(f.index))
    cards = []
    for (source, h), rows in sorted(own.items()):
        if source != NEWS_NOT_PROOF:
            cards.append({**judged(source, rows, h, half_life, day, _known_things(rows, closes)), "kind": "own"})
    for source, rows in relative.items():
        drop = {"momentum_12_1": 2, "reversal_5d": 3}.get(source)             # a source is not compared with itself
        controls = [[v for i, v in enumerate(r["controls"]) if i != drop] for r in rows]
        c = judged(source, rows, breadth.HORIZON, half_life, day, controls or None)
        cards.append({**c, "kind": "relative", "speed": speed(rows, daily, (known["cost"] or 0.0) / 2) if rows else None})
    return {"session": day.isoformat(), "half_life": half_life, "needs": _config().MIN_SKILL_PROB, "sources": cards, "pairs": alike, "breadth": known, "book": held,
            "volatility": volatility_cards([s for s in names if prices.kind(s) == "equity"], now)}


def refresh(now: Optional[float] = None) -> bool:
    """After each session, once. A report that could not be made is asked for again; the page keeps the last one with its date."""
    now = clock.now() if now is None else now
    day = prices.last_final(market.MARKET, now)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT at, (SELECT max(made_at) FROM relative_days), (SELECT max(resolved_at) FROM relative_days) FROM evidence_reports WHERE session = %s", (day,))
        row = cur.fetchone()
        if row and not any(x and x > row[0] for x in row[1:]):
            return False
    body = report(now)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO evidence_reports (session, at, body) VALUES (%s, %s, %s) ON CONFLICT (session) DO UPDATE SET at = EXCLUDED.at, body = EXCLUDED.body""",
                    (day, breadth._utc(now), jsonb(body)))
    return True


def latest(conn, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """The newest report that was there at `now`: a test over the past must not read today's."""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT session, at, body FROM evidence_reports WHERE at <= %s ORDER BY session DESC LIMIT 1", (breadth._utc(clock.now() if now is None else now),))
        row = cur.fetchone()
        cur.execute("SELECT at, spec, result FROM signal_studies ORDER BY id DESC LIMIT 1")
        study = cur.fetchone()
    return None if row is None and study is None else {**(row["body"] if row else {}), "at": row["at"].isoformat() if row else None,
                                                       "study": {"at": study["at"].isoformat(), "spec": study["spec"], "result": study["result"]} if study else None}


def explained(conn) -> Dict[str, float]:
    """How much of a source's skill known things explain: what its weight is reduced by (TUR2). Only where the two differ by more
    than one error, and only downwards: a remainder that looks better than the whole is no reason to bet more."""
    last = latest(conn)
    out = {}
    for s in (last or {}).get("sources") or []:
        r = s.get("remainder") or {}
        if r.get("differs") and r.get("ic") is not None and r["ic"] < (s["ic"] or 0.0):
            out[s["source"]] = s["ic"] - r["ic"]
    return out


def days(conn, source: str, limit: int = 250) -> Dict[str, Any]:
    """One relative source: mean profit of each session's book of gross value 1, before and after costs, and its newest scores."""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT * FROM (SELECT d.session, count(*) AS names, (sum(s.score * d.outcome) / sum(abs(s.score)))::float8 AS gross,
                              (sum(s.score * d.outcome - abs(s.score) * d.cost) / sum(abs(s.score)))::float8 AS net
                       FROM relative_scores s JOIN relative_days d USING (session, symbol) WHERE s.source = %s AND d.outcome IS NOT NULL AND d.excluded IS NULL
                       GROUP BY d.session ORDER BY d.session DESC LIMIT %s) x ORDER BY session""", (source, limit))
        past = [{**r, "session": r["session"].isoformat()} for r in cur.fetchall()]
        cur.execute("""SELECT s.symbol, s.score, d.fund, d.beta, d.gamma, d.cost, d.session, d.due_session FROM relative_scores s JOIN relative_days d USING (session, symbol)
                       WHERE s.source = %s AND s.session = (SELECT max(session) FROM relative_scores WHERE source = %s) ORDER BY s.score DESC, s.symbol""", (source, source))
        now = [{**r, "session": r["session"].isoformat(), "due_session": r["due_session"].isoformat()} for r in cur.fetchall()]
    return {"source": source, "days": past, "scores": now}
