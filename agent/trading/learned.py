"""Learned corrections to theory and the five gates between practice and money (plan SBR3, SBR4).

A rule is learned outside (`research/rl`) and holds constants for one use. Here it is examined and, once it may act, asked what
it does; the engine answers (`learning.gate`, `learning.act`) and gives theory's action whenever an input is missing or lies outside
the training.

  simulator  on arrival
  replay     our own records in which a trial was drawn with a known chance (`explore_share`, off until the owner allows trials on paper)
  shadow     the rule is followed in thought for 60 sessions, beside theory followed in thought
  paper      it acts on paper for 60 sessions; the same comparison
  live       the owner's click, never by itself; no trials with real money

Each gate judges once; shadow and paper on their 60th session. A second look would be a second chance to be lucky, so a rule that fails
is stopped and the next one begins at the first gate. A fall beyond the plan written before paper stops it at once. An action
passes through the executor and the gate like any other: a hedge stays a proposal."""

from __future__ import annotations

import hashlib
import math
import json
from datetime import date
from typing import Any, Dict, List, Mapping, Optional

from loguru import logger

from common import clock

from . import controls, live, loss_plan, market, marks, steps
from .db import dict_cursor, jsonb

USES = {"hedge_band": "When an option hedge is due, and how far", "option_order": "First price, moves and waiting time of an option order"}
GATES = ("simulator", "replay", "shadow", "paper", "live")
SESSIONS = 60
THEORY = {"width": 1.0, "centre": 0.0}


class Refused(ValueError):
    """The text says why."""


def _engine():
    from quant_engine import learning
    return learning


def fingerprint(rule: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(rule, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# ── arrival and gates ────────────────────────────────────────────────────────
def register(conn, learnt: Mapping[str, Any], who: str) -> Dict[str, Any]:
    """Take a rule from the research image: check its fingerprint, count the attempt, and ask the first gate."""
    rule, card = learnt["rule"], learnt["card"]
    if fingerprint(rule) != learnt["fingerprint"]:
        raise Refused("the rule does not match its fingerprint")
    _engine().act(rule, {})                                  # raises when it goes beyond what a correction may do
    with conn.cursor() as cur:
        today = market.today(clock.now())
        cur.execute("INSERT INTO trial_log (family, params, first_day, last_day, days) VALUES (%s, %s, %s, %s, 0)", (f"rule:{rule['use']}", jsonb(rule["correction"]), today, today))
        cur.execute("SELECT id FROM learned_rules WHERE fingerprint = %s", (learnt["fingerprint"],))
        if (have := cur.fetchone()):
            return state(conn, have[0])                      # learned the same again: counted, not examined twice
        cur.execute("INSERT INTO learned_rules (use, rule, fingerprint, card, made_at) VALUES (%s, %s, %s, %s, to_timestamp(%s)) RETURNING id",
                    (rule["use"], jsonb(rule), learnt["fingerprint"], jsonb(card), clock.now()))
        rid = cur.fetchone()[0]
    _ask(conn, rid, {"gate": "simulator", "scores": card["scores"], "theory": card["theory"], "months": int(card["months"])}, who)
    return state(conn, rid)


def _ask(conn, rid: int, request: Mapping[str, Any], who: str) -> Dict[str, Any]:
    d = _engine().gate(request)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO rule_gates (rule_id, gate, request, decision, passed, who, at) VALUES (%s, %s, %s, %s, %s, %s, to_timestamp(%s))",
                    (rid, request["gate"], jsonb(dict(request)), jsonb(d), d["passed"], who, clock.now()))
    return d


def stop(conn, rid: int, reason: str, who: str) -> None:
    with conn.cursor() as cur:
        cur.execute("INSERT INTO rule_gates (rule_id, gate, request, decision, passed, who, at) VALUES (%s, 'stopped', '{}', %s, FALSE, %s, to_timestamp(%s))",
                    (rid, jsonb({"reason": reason}), who, clock.now()))


def state(conn, rid: int) -> Dict[str, Any]:
    """The rule, its gates so far, and its stage: the gate it stands before, `live`, or `stopped`."""
    with dict_cursor(conn) as cur:
        cur.execute("SELECT id, use, rule, fingerprint, card, made_at FROM learned_rules WHERE id = %s", (rid,))
        out = dict(cur.fetchone())
        cur.execute("SELECT gate, decision, passed, who, at FROM rule_gates WHERE rule_id = %s ORDER BY id", (rid,))
        out["gates"] = [dict(r) for r in cur.fetchall()]
    passed = {g["gate"] for g in out["gates"] if g["passed"]}
    stopped = any(g["gate"] == "stopped" or (g["gate"] != "live" and not g["passed"]) for g in out["gates"])
    out["stage"] = "stopped" if stopped else next((g for g in GATES if g not in passed), "live")
    out["acts"] = "live" in passed and not stopped
    return out


def newest(conn, use: str) -> Optional[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute("SELECT max(id) FROM learned_rules WHERE use = %s", (use,))
        rid = cur.fetchone()[0]
    return state(conn, rid) if rid else None


def gains(conn, rid: int, stage: str) -> List[float]:
    """Gain over theory of each session in this stage, all names together, in dollars."""
    with conn.cursor() as cur:
        cur.execute("SELECT sum(gain) FROM rule_days WHERE rule_id = %s AND stage = %s AND gain IS NOT NULL GROUP BY session ORDER BY session", (rid, stage))
        return [float(r[0]) for r in cur.fetchall()]


def plan(conn, rid: int) -> Optional[Dict[str, Any]]:
    """How far its gain may fall before it is stopped, drawn from its shadow days before it acts (TUR4)."""
    with conn.cursor() as cur:
        cur.execute("SELECT request->'loss_plan' FROM rule_gates WHERE rule_id = %s AND gate = 'shadow' AND passed ORDER BY id DESC LIMIT 1", (rid,))
        row = cur.fetchone()
    return row[0] if row else None


def advance(conn, r: Mapping[str, Any], equity: float) -> Dict[str, Any]:
    """Ask the next gate when there is enough to ask it with. Never the last one: that is the owner's."""
    rid, stage = r["id"], r["stage"]
    if stage == "replay":
        rows = episodes(conn, rid)
        if sum(1 for e in rows if e["rule"]) >= 200:         # fewer trials can never be worth 200 effective records
            request = {"gate": "replay", "episodes": rows, "missing": 0}
            if _engine().gate(request)["bound"] is not None:      # enough to judge, and then it is judged once
                _ask(conn, rid, request, "the examination")
    elif stage in ("shadow", "paper"):
        got = gains(conn, rid, stage)
        p = plan(conn, rid)
        if stage == "paper" and p:
            now = loss_plan.fall([g / p["equity"] for g in got])
            if now >= p["stop_at"]:
                stop(conn, rid, f"its gain has fallen by {now:.1%} of the account; its plan stops it at {p['stop_at']:.1%}", "the loss plan")
                return state(conn, rid)
        if len(got) >= SESSIONS:
            request: Dict[str, Any] = {"gate": stage, "gains": got[:SESSIONS]}
            if stage == "paper":
                request["exploring"] = share(conn)
            d = _engine().gate(request)
            extra = {}
            if stage == "shadow" and d["passed"]:
                s = loss_plan.suggest([g / equity for g in got[:SESSIONS]], 1)
                extra = {"loss_plan": {"stop_at": max(s["stop_at"], 1e-6), "halve_at": s["halve_at"], "equity": equity}} if s else {}
            with conn.cursor() as cur:
                cur.execute("INSERT INTO rule_gates (rule_id, gate, request, decision, passed, who, at) VALUES (%s, %s, %s, %s, %s, 'the examination', to_timestamp(%s))",
                            (rid, stage, jsonb({**request, **extra}), jsonb(d), d["passed"], clock.now()))
    return state(conn, rid)


def let_live(conn, rid: int, who: str) -> Dict[str, Any]:
    """The owner lets a rule act with real money. It changes no limit and sends nothing by itself."""
    r = state(conn, rid)
    if r["stage"] != "live" or r["acts"]:
        raise Refused("it has not passed on paper" if not r["acts"] else "it acts already")
    _ask(conn, rid, {"gate": "live", "paper_passed": True, "owner": True, "loss_plan": plan(conn, rid) is not None}, who)
    return state(conn, rid)


def replay(conn, gate_id: int) -> Dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute("SELECT request, decision FROM rule_gates WHERE id = %s AND gate <> 'stopped'", (gate_id,))
        row = cur.fetchone()
    if row is None:
        raise KeyError(gate_id)
    again = _engine().gate({k: v for k, v in row[0].items() if k != "loss_plan" or row[0]["gate"] == "live"})
    return {"identical": again == row[1], "recorded": row[1], "replayed": again}


# ── what it does ─────────────────────────────────────────────────────────────
def share(conn) -> float:
    return float(controls.setting(conn, "explore_share"))


def correction(conn, name: str, inputs: Mapping[str, Optional[float]], day: date) -> Dict[str, Any]:
    """{width, centre, by: theory or learned, reason, rule, chance}: the band for one name on one day. Theory unless a rule may act here."""
    out = {**THEORY, "by": "theory", "reason": None, "rule": None, "chance": 1.0}
    r = newest(conn, "hedge_band")
    if r is None or r["stage"] in ("stopped", "simulator"):
        return out
    act = _engine().act(r["rule"], {k: v if v is not None and math.isfinite(v) else None for k, v in inputs.items()})
    out["rule"] = r["id"]
    if not act["learned"]:
        return {**out, "reason": act["reason"]}
    learned = {**out, **act["action"], "by": "learned", "reason": act["reason"]}
    if live.live_allowed():
        return learned if r["acts"] else out
    if r["stage"] in ("paper", "live"):
        return learned
    e = share(conn) if r["stage"] == "replay" else 0.0
    if e <= 0:
        return out
    # Drawn from the name and the day, so that every cycle of a day takes the same side and the draw can be checked later.
    draw = int.from_bytes(hashlib.sha256(f"{r['fingerprint']}|{name}|{day}".encode()).digest()[:8], "big") / 2 ** 64
    return {**learned, "reason": "a trial on paper", "chance": e} if draw < e else {**out, "chance": 1 - e}


def _shift(x: float, delta: float, h: Mapping[str, Any], equity: float, aversion: float, c: Mapping[str, float]) -> tuple[float, float]:
    """(shares held beside the book's own after following the advice, the cost of getting there)."""
    from quant_engine import hedging
    i = h["inputs"]
    got = hedging.advise(h["symbol"], delta + x, h["gamma"], h["spot"], i["cost"], i["volatility"], i["years"], equity, rate=i["rate"], risk_aversion=aversion, correction={"width": c["width"], "centre": c["centre"]})
    return x + got["trade"], abs(got["trade"]) * h["spot"] * i["cost"]


def follow(conn, hedges: List[Mapping[str, Any]], now: float, equity: float, aversion: float) -> int:
    """Once a session, near its end: both advices are followed in thought from where they stood, and the day is scored. Names whose
    inputs are missing are left out of this day. Returns how many were written."""
    r = newest(conn, "hedge_band")
    if r is None or r["stage"] not in ("shadow", "paper") or not market.is_open(now) or market.is_open(now + 1200):
        return 0
    day, n = market.today(now), 0
    for h in hedges:
        if not h.get("inputs") or h.get("net_delta") is None:
            continue
        act = _engine().act(r["rule"], h["inputs"])
        with dict_cursor(conn) as cur:
            cur.execute("SELECT 1 FROM rule_days WHERE rule_id = %s AND name = %s AND session = %s", (r["id"], h["symbol"], day))
            if cur.fetchone():
                continue
            cur.execute("SELECT session, stage, parts FROM rule_days WHERE rule_id = %s AND name = %s ORDER BY session DESC LIMIT 1", (r["id"], h["symbol"]))
            before = cur.fetchone()
            at = steps.book(conn, names_of(conn, h["symbol"]))
            worth = at["worth"] - at["fees"]
            xs, costs = {}, {}
            for side, c in (("theory", THEORY), ("learned", act["action"])):
                x = float(before["parts"]["beside"][side]) if before else 0.0
                # What is held beside the book is shares held in thought: the book's own delta is net_delta.
                xs[side], costs[side] = _shift(x, h["net_delta"], h, equity, aversion, c)
            gain = None
            if before and _next_session(before["session"]) == day:
                p = before["parts"]
                change = {s: worth - p["worth"] + p["beside"][s] * (h["spot"] - p["spot"]) for s in xs}
                reward = {s: _engine().rewards([change[s]], [p["costs"][s]], equity, aversion)["total"] for s in xs}
                gain = reward["learned"] - reward["theory"]
            cur.execute("INSERT INTO rule_days (rule_id, name, session, stage, gain, parts, at) VALUES (%s, %s, %s, %s, %s, %s, to_timestamp(%s))",
                        (r["id"], h["symbol"], day, r["stage"], gain,
                         jsonb({"spot": h["spot"], "worth": worth, "beside": xs, "costs": costs, "by": "learned" if act["learned"] else "theory", "reason": act["reason"]}), now))
        n += 1
    advance(conn, state(conn, r["id"]), equity)
    return n


def _next_session(d: date) -> date:
    return market._sessions().add(d, 1)


def names_of(conn, name: str) -> set:
    """Every symbol that belongs to a name: its share and every option on it that was ever held."""
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT symbol FROM orders WHERE asset_class = 'option' AND filled_qty > 0 UNION SELECT DISTINCT ticker FROM positions WHERE asset_class = 'option'")
        return {name, *(s for (s,) in cur.fetchall() if steps.root(s) == name)}


def note_choice(conn, h: Mapping[str, Any], equity: float) -> None:
    """While trials are allowed: which side the draw took, with its chance, and what came of the last one (gate 2)."""
    c = h.get("correction") or {}
    if not c.get("rule") or not 0 < c.get("chance", 1.0) < 1:
        return
    at, key = steps.book(conn, names_of(conn, h["symbol"])), f"rule:{c['rule']}:{h['symbol']}"
    steps.settle(conn, key, at["worth"], at["fees"], equity)
    steps.choose(conn, key, policy=f"rule:{c['rule']}", version="1", state={k: c[k] for k in ("width", "centre")}, allowed=["theory", "learned"], action=c["by"], probability=c["chance"], **at)


def episodes(conn, rid: int) -> List[Dict[str, float]]:
    """Each settled choice as the engine's second gate wants it: under the rule the learned side is always taken, under theory never."""
    with conn.cursor() as cur:
        cur.execute("SELECT s.action, s.probability, r.reward FROM decision_steps s JOIN decision_results r ON r.step_id = s.id WHERE s.policy = %s ORDER BY s.id", (f"rule:{rid}",))
        return [{"reward": float(w), "rule": 1 / p if a == "learned" else 0.0, "theory": 1 / p if a == "theory" else 0.0} for a, p, w in cur.fetchall()]


def daily(conn, hedge_state: Mapping[str, Any], now: float) -> None:
    """After each look at the hedges in an open market. What it fails to keep is lost for the examination, never for the book."""
    hs = hedge_state.get("hedges") or []
    if not hs or newest(conn, "hedge_band") is None:
        return
    equity, aversion = marks.portfolio(conn)["nav"], float(controls.setting(conn, "hedge_risk_aversion"))
    for h in hs:
        note_choice(conn, h, equity)
    done = follow(conn, hs, now, equity, aversion)
    if not done and (r := newest(conn, "hedge_band")) and r["stage"] == "replay":
        advance(conn, r, equity)
    if done:
        logger.info(f"learned hedge: {done} names followed beside theory")


# ── the page ─────────────────────────────────────────────────────────────────
def view(conn) -> Dict[str, Any]:
    """Both uses with the newest rule, its gates and how far the next one is, and whether deeper learning may be built (SBR5)."""
    uses = []
    for use, title in USES.items():
        r, n, trials = newest(conn, use), 0, 0
        if r and r["stage"] in ("shadow", "paper"):
            n = len(gains(conn, r["id"], r["stage"]))
        if r and r["stage"] == "replay":
            trials = sum(1 for e in episodes(conn, r["id"]) if e["rule"])
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM trial_log WHERE family = %s", (f"rule:{use}",))
            tries = cur.fetchone()[0]
        uses.append({"use": use, "title": title, "rule": r, "sessions": n, "sessions_needed": SESSIONS, "trials": trials, "trials_needed": 200, "tries": tries})
    return {"uses": uses, "explore_share": share(conn), "live": live.live_allowed(), "deep": deep(conn), "net": net(conn)}


def net(conn) -> Dict[str, Any]:
    """The last trial of the graph network for each question (GDR6)."""
    with dict_cursor(conn) as cur:
        cur.execute("SELECT DISTINCT ON (source) source, at, admitted, card, request->'ladder' AS ladder, request->>'fingerprint' AS fingerprint FROM model_cards WHERE source LIKE 'model:graph_net%%' ORDER BY source, id DESC")
        last = [dict(r) for r in cur.fetchall()]
        cur.execute("SELECT count(*) AS n FROM trial_log WHERE family LIKE 'model:graph_net%%'")
        return {"last": last, "tries": cur.fetchone()["n"]}


def deep(conn) -> Dict[str, Any]:
    """Whether learning with the graph and the regime as input may be built: the plan's condition, not a wish (SBR5)."""
    with conn.cursor() as cur:
        cur.execute("SELECT coalesce(bool_or(admitted), FALSE) FROM (SELECT DISTINCT ON (source) admitted FROM model_cards WHERE source LIKE 'model:graph_net%%' ORDER BY source, id DESC) c")
        graph = cur.fetchone()[0]
        cur.execute("SELECT min(at) FROM rule_gates g WHERE gate = 'shadow' AND passed AND NOT EXISTS (SELECT 1 FROM rule_gates f WHERE f.rule_id = g.rule_id AND (f.gate = 'stopped' OR (f.gate = 'paper' AND NOT f.passed)))")
        since = cur.fetchone()[0]
    months = (clock.now() - since.timestamp()) / (30.44 * 86400) if since else 0.0
    return {"graph": graph, "months": months, "months_needed": 6, "may": bool(graph and months >= 6)}


__all__ = ["GATES", "Refused", "USES", "advance", "correction", "daily", "deep", "episodes", "fingerprint", "follow", "gains", "let_live", "newest", "note_choice", "plan", "register", "replay", "state", "stop", "view"]
