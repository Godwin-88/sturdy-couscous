"""Portfolio and strategy kill switches, run every cycle (Rust `risk::breakers`).

Portfolio breaker. Drawdown from peak and loss since the day started, on the
ledger's equity series (`portfolio_state`), against the gate's limits. A trip
*latches* the persisted kill switch with the reason: the gate already refuses
new risk past a limit order by order, but a latch also stops everything after
the book recovers a little, until a person has looked and turned it off.

Strategy breaker (DR5). For every source trading on paper or live, a test that may be looked at after every bet: the mixture
sequential likelihood ratio of its net results in units of their known volatility (Robbins 1970). It trips at 1/alpha with a
loss, and a source without an edge *ever* trips with a chance of at most alpha, however often this runs (Ville 1939); the
t-test it replaces was repeated every cycle, so its 1% was 1% of each look. It is slower: at a true Sharpe ratio of -0.2 a bet
half of them are caught in 245 bets, where the t-test took 92. The drawdown limit is the fast protection. Option sellers and
records with rare large losses are judged by the probabilistic Sharpe ratio with one imagined loss instead (TFR4). A trip
demotes the strategy to shadow (it keeps being scored, it stops trading); the decision is stored and replays.

Contribution (MAR2). A source whose book was worse with it than without it, by more than one standard error over 120 sessions,
goes to shadow too.

Loss plan (TUR4). A strategy whose bets fall as far as its plan says is halved, then stopped (`loss_plan.py`); each opens a
case. This looks at the depth of the fall, the test above at the average: a strategy can fail either.

"""

from __future__ import annotations

import os
from typing import Any, Dict, Mapping, Optional
from urllib.parse import quote

from common import clock

from loguru import logger

from . import cases, controls, expiry, gate, loss_plan, quant, whole_book
from .quant import gateway

ALPHA = float(os.getenv("STRATEGY_BREAKER_ALPHA", "0.01"))
TAU = 0.2                   # spread of true edges a bet, in units of its volatility, that the ratio is averaged over
LEAST_SESSIONS = 120
MIN_OBS = int(os.getenv("STRATEGY_BREAKER_MIN_OBS", "30"))


def decide(req: Mapping[str, Any]) -> Dict[str, Any]:
    """The decision of one strategy breaker, from its request alone, so that it replays."""
    if "results" in req:
        r = gateway.sequential_breaker(req["results"], req["tau"], req["alpha"])
        return {**r, "reason": f"its {r['n']} bets lost money: odds of {r['worst']:,.0f} to 1 that it has an edge below zero (limit {r['limit']:,.0f})" if r["trip"] else "no proof of a loss"}
    if "contribution" in req:
        c = req["contribution"]
        trip = c["error"] is not None and c["mean"] + c["error"] < 0
        return {"trip": trip, **c, "reason": f"over {c['n']} sessions the book was worse with it: {c['mean']:+.3%} ± {c['error']:.3%} a session" if trip else "no proof that it takes away"}
    return gateway.strategy_breaker(req["returns"], **req["params"])


def portfolio(conn, valuation: Optional[Mapping[str, Any]] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """`valuation` is what `marks.value` just returned. Unknown is not "no loss": the breaker
    waits, says so, and the gate refuses new risk until every holding has a price again."""
    snap = gate.snapshot(conn, now)
    limits = controls.load_limits(conn)
    seen = {"equity": snap.equity, "peak": snap.peak_equity, "day_start": snap.day_start_equity,
            "drawdown": max(0.0, 1 - snap.equity / snap.peak_equity) if snap.peak_equity else None}
    if valuation and valuation.get("unknown"):
        return {"state": "unknown", "trip": False, "reason": valuation["unknown"], "latched": False,
                "kill_switch": bool(snap.kill_switch), **seen}
    d = gateway.portfolio_breaker(snap.equity, snap.peak_equity, snap.day_start_equity,
                                  limits.max_drawdown_pct, limits.max_daily_loss_pct)
    latched = False
    if d["trip"] and not snap.kill_switch:
        controls.trip_kill_switch(conn, f"portfolio breaker: {d['reason']}", "breaker")
        latched = True
        logger.critical(f"portfolio breaker tripped, kill switch latched: {d['reason']}")
    return {**d, "state": "ok", **seen, "latched": latched, "kill_switch": bool(snap.kill_switch or latched)}


def strategies(conn, who: str = "breaker") -> Dict[str, Any]:
    from ._compat import agent_module

    store = agent_module("agency.store")
    promotion = agent_module("agency.promotion")
    statuses = store.statuses(conn)
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT source FROM signal_outcomes WHERE source <> 'ensemble'")
        sources = sorted(r[0] for r in cur.fetchall())
    default = store.config.DEFAULT_STATUS
    trading = [s for s in sources if statuses.get(s, default) in ("paper", "live")]
    m = max(1, len(trading))
    brings = {r["source"]: r for r in whole_book.contributions(conn)["sources"]}
    if dear := whole_book.dearest(conn):
        cases.note(conn, "limit_price", f"One limit cost the most in each of the last {dear['sessions']} sessions: look whether it is set as you mean it", "/protect/risk/plan", clock.now(), evidence=dear)
    out: Dict[str, Any] = {"monitored": len(trading), "tripped": []}
    for s in trading:
        returns = store.track_record(conn, s)
        seller = s in store.config.OPTION_SELLERS
        if seller or quant.alpha.rare_loss(returns)["applies"]:
            req = {"returns": returns, "params": {"alpha": ALPHA, "n_strategies": m, "min_obs": MIN_OBS, "expected_edge": 0.0, "rules": 2, "sells_options": seller}}
        else:
            req = {"results": store.standard_record(conn, s), "tau": TAU, "alpha": ALPHA}
        d = decide(req)
        if not d["trip"] and (c := brings.get(s)) and c["n"] >= LEAST_SESSIONS:
            less = {"contribution": {k: c[k] for k in ("mean", "error", "n")}}
            if decide(less)["trip"]:
                req, d = less, decide(less)
        if d["trip"]:
            res = promotion.demote_by_breaker(conn, s, req, d, who)
            out["tripped"].append({"strategy": s, "reason": d["reason"], "decision_id": res["decision_id"]})
            logger.warning(f"strategy breaker: {s} demoted to shadow ({d['reason']})")
            continue
        plan = loss_plan.state(conn, s)
        if plan["plan"] and plan["size"] < 1.0:
            out.setdefault("held_back", []).append({"strategy": s, "size": plan["size"], "reason": plan["says"]})
            if plan["size"] == 0.0:
                req = loss_plan.stop_request(plan)
                d = loss_plan.decide(req)
                res = promotion.demote_by_breaker(conn, s, req, d, who)
                out["tripped"].append({"strategy": s, "reason": d["reason"], "decision_id": res["decision_id"]})
                logger.warning(f"loss plan: {s} demoted to shadow ({d['reason']})")
            cases.note(conn, "strategy", f"{s}: {plan['says']}", "/research/signals/" + quote(s), clock.now(), key=s, urgent=plan["size"] == 0.0,
                       evidence={"fall": plan["fall"], "bets": plan["bets"], "done": "Stopped; it goes on being scored without money." if plan["size"] == 0.0 else "Its share of each bet is halved."})
    return out


def run(conn, valuation: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Both breakers, then the options in their last week. A breaker that fails is reported by the cycle."""
    out = {"portfolio": portfolio(conn, valuation), "strategies": strategies(conn)}
    try:
        out["expiry"] = expiry.report(conn)
        for p in out["expiry"]["proposals"]:
            cases.note(conn, "expiry", f"{p['underlying']}, {p['expiry']}: a sold option {p['reason']}", "/protect/risk/options", clock.now(),
                       key=f"{p['underlying']} {p['expiry']}", urgent=True, evidence={"legs": p["legs"]})
    except Exception as exc:  # advice only: it must not undo the breakers above
        logger.exception(f"expiry report failed: {exc}")
        out["expiry"] = {"error": str(exc)}
    return out
