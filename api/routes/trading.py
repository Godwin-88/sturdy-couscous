"""Trading controls API: kill switch, risk limits, autonomy, approvals, audit.

Reads are open to the app; every change needs an admin key in the
`X-Admin-Key` header, matched against TRADING_ADMIN_KEYS (comma-separated).
With no keys configured, changes are refused (fail closed).
"""

from __future__ import annotations

import hmac
import os
import time
from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from agent.trading import controls, gate, oms, overrides
from agent.trading.db import connect, dict_cursor
from common import others
from common.db import reports
from agent.trading import comparison
from agent.trading.executor import Executor, list_pending
from agent.trading.quant import engine_version, gateway
from common.connectors import BrokerUnavailable

router = APIRouter(prefix="/trading", tags=["trading"])


def require_admin(x_admin_key: Optional[str] = Header(default=None)) -> str:
    keys = [k.strip() for k in os.getenv("TRADING_ADMIN_KEYS", "").split(",") if k.strip()]
    if not keys:
        raise HTTPException(503, "trading admin keys are not configured (TRADING_ADMIN_KEYS)")
    if not x_admin_key or not any(hmac.compare_digest(x_admin_key, k) for k in keys):
        raise HTTPException(401, "admin key required")
    return "admin:" + hmac.new(b"graphalpha", x_admin_key.encode(), "sha256").hexdigest()[:8]


def _jsonable(row: Dict[str, Any]) -> Dict[str, Any]:
    out = {}
    for k, v in row.items():
        if hasattr(v, "isoformat"):
            v = v.isoformat()
        elif v.__class__.__name__ == "Decimal":
            v = float(v)
        out[k] = v
    return out


@router.get("/controls")
def get_controls() -> Dict[str, Any]:
    with connect() as conn:
        ks = controls.get_kill_switch(conn)
        stored = controls.get_limit_overrides(conn)
        limits = controls.load_limits(conn).to_dict()
        agents = [_jsonable(r) for r in controls.list_autonomy(conn)]
        compared = comparison.status(conn, [b.name for b in Executor().real_brokers()])
    return {
        "brokers": compared,
        "kill_switch": {"on": ks.on, "reason": ks.reason, "changed_by": ks.changed_by,
                        "changed_at": ks.changed_at.isoformat() if ks.changed_at else None},
        "risk_limits": limits,
        "risk_limit_overrides": stored,
        "autonomy": agents,
        "autonomy_levels": controls.AUTONOMY_LEVELS,
        "engine": {"name": "quant_engine (Rust)", "version": engine_version()},
    }


class KillSwitchReq(BaseModel):
    on: bool
    reason: Optional[str] = Field(None, max_length=500)


@router.post("/kill-switch")
def kill_switch(req: KillSwitchReq, who: str = Depends(require_admin)):
    with connect() as conn:
        try:
            ks = controls.set_kill_switch(conn, req.on, req.reason if req.on else overrides.reason(req.reason), who)
        except ValueError as e:
            raise HTTPException(400, str(e))
    return {"on": ks.on, "reason": ks.reason, "changed_by": ks.changed_by}


class LimitsReq(BaseModel):
    overrides: Dict[str, Any]
    reason: str = Field(..., min_length=3, max_length=500)


@router.put("/risk-limits")
def put_limits(req: LimitsReq, who: str = Depends(require_admin)):
    with connect() as conn:
        try:
            limits = controls.save_limits(conn, req.overrides, who, reason=req.reason)
        except (ValueError, TypeError) as e:
            raise HTTPException(400, str(e))
    return {"risk_limits": limits.to_dict(), "changed_by": who}


@router.get("/backups")
def backup_status():
    """Last backups, the weekly restore test and what is wrong with them."""
    from agent.trading import backups

    with connect() as conn:
        return backups.status(conn)


@router.get("/settings")
def get_settings() -> List[Dict[str, Any]]:
    """The owner's decisions: value, default, who changed it, when and why."""
    with connect() as conn:
        return [{"name": n, **_jsonable(v)} for n, v in controls.get_settings(conn).items()]


class SettingReq(BaseModel):
    value: Any
    reason: str = Field(..., max_length=500)


@router.put("/settings/{name}")
def put_setting(name: str, req: SettingReq, x_admin_key: Optional[str] = Header(default=None)):
    """Change one decision. Attempts without an admin key are refused and recorded."""
    try:
        who, denied = require_admin(x_admin_key), None
    except HTTPException as exc:
        who, denied = "no admin key", exc
    with connect() as conn:  # commits the refusal as well
        refused = controls.set_setting(conn, name, req.value, who, req.reason)
    if denied:
        raise denied
    if refused:
        raise HTTPException(400, refused)
    return {"name": name, "value": req.value, "changed_by": who}


@router.get("/risk/record")
def risk_record(days: int = Query(250, ge=20, le=2000)):
    """What the risk figure said for each session and what happened, with its score and the raised charge."""
    from agent.trading import cases, scores

    with connect() as conn:
        rows = scores.record(conn)
        got, charge, case = scores.score(rows), scores.charge(conn), cases.open_case(conn, scores.KIND)
    return _jsonable({"rows": rows[-days:], "score": got, "charge": charge, "case": case["id"] if case else None,
                      "not_scored": sum(r["loss"] is None for r in rows[:-1])})


@router.get("/book")
def book():
    """Every holding, what it moves like, and how much of each loss limit is used, from our own books."""
    from agent.trading import book_view

    try:
        return book_view.view()
    except LookupError as exc:
        raise HTTPException(503, str(exc))


@router.get("/positions/extremes")
def position_extremes():
    """Per underlying: shares held after a very large rise or fall, the loss at expiry at
    -50% and +100%, and its option contracts by expiry and strike."""
    from agent.trading import expiry, market

    now = time.time()
    with connect() as conn:
        held = [h for h in gate.snapshot(conn, now).holdings if h.quantity and h.instrument.asset_class != "event"]
    options = [h for h in held if h.instrument.option]
    quotes = expiry.quotes_for([h.instrument for h in held])
    rows = []
    for h in options:
        o = h.instrument.option
        n, q, vol = market.sessions_until(o.expiry, now), quotes.get(o.underlying), market.daily_vol(o.underlying, now)
        sd = ((o.strike / ((q.bid + q.ask) / 2) - 1) / (vol * n**0.5)) if q and vol and n > 0 else None
        rows.append({"symbol": h.instrument.symbol, "underlying": o.underlying, "expiry": o.expiry.isoformat(),
                     "sessions": n, "strike": o.strike, "right": o.right, "contracts": h.quantity,
                     "strike_in_sd": sd})
    return {"underlyings": gateway.extremes(held, quotes), "options": rows}


@router.get("/expiry")
def expiry_report():
    """Short options in their last week, proposals to close, and expired options not settled yet."""
    from agent.trading import expiry

    with connect() as conn:
        return expiry.report(conn)


class AutonomyReq(BaseModel):
    level: int = Field(..., ge=0, le=3)
    max_auto_notional: Optional[float] = Field(None, gt=0)
    enabled: bool = True
    reason: str = Field(..., max_length=500)


@router.put("/agents/{agent_name}")
def put_autonomy(agent_name: str, req: AutonomyReq, who: str = Depends(require_admin)):
    with connect() as conn:
        try:
            why, was = overrides.reason(req.reason), controls.get_autonomy(conn, agent_name)
            a = controls.set_autonomy(conn, agent_name, req.level, who, req.max_auto_notional, req.enabled)
            overrides.record(conn, "agent", who, why, detail={"agent": agent_name, "from": was.level, "to": req.level if req.enabled else 0, "up_to": req.max_auto_notional})
        except ValueError as e:
            raise HTTPException(400, str(e))
    return a.__dict__


@router.get("/orders")
def orders(state: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    with connect() as conn:
        rows = overrides.close(conn, oms.list_orders(conn, [state] if state else None, min(max(limit, 1), 500)))
    return [_jsonable(r) for r in rows]


@router.get("/orders/{client_order_id:path}")
def order(client_order_id: str):
    with connect() as conn:
        h = oms.order_history(conn, client_order_id)
        if h["order"] is not None:
            h["steps"], h["deciding"] = oms.order_steps(conn, client_order_id), gate.deciding(conn, client_order_id)
            h["order"] = overrides.close(conn, [h["order"]])[0]
            if h["order"].get("sealed"):         # the checks name the forecast too: closed until the own estimate is written down
                h["risk_decisions"] = []
    if h["order"] is None:
        raise HTTPException(404, "no such order")
    return {k: (_jsonable(v) if isinstance(v, dict) else v and [_jsonable(x) for x in v]) for k, v in h.items()}


@router.get("/approvals")
def approvals():
    with connect() as conn:
        return [_jsonable(r) for r in overrides.close(conn, list_pending(conn))]


class EstimateReq(BaseModel):
    chance: float = Field(..., ge=0, le=1)


@router.post("/approvals/{client_order_id:path}/estimate")
def own_estimate(client_order_id: str, req: EstimateReq, who: str = Depends(require_admin)):
    """The person's own chance that this bet pays, once, before the platform's figures are opened."""
    with connect() as conn:
        try:
            overrides.estimate(conn, client_order_id, req.chance, who)
        except LookupError as e:
            raise HTTPException(409, str(e))
    return {"client_order_id": client_order_id, "chance": req.chance}


@router.get("/overrides")
def own_decisions() -> Dict[str, Any]:
    """Each decision against the platform, its reason and what it changed (plan SR11)."""
    with reports() as conn:
        return _jsonable(overrides.report(conn))


class DecisionReq(BaseModel):
    note: Optional[str] = Field(None, max_length=500)


@router.post("/approvals/{client_order_id:path}/approve")
async def approve(client_order_id: str, req: DecisionReq, who: str = Depends(require_admin)):
    with connect() as conn:
        row = oms.get_order(conn, client_order_id)
        if row and overrides.sealed(conn, [row]):
            raise HTTPException(409, "Write down your own estimate first. Then the platform's is shown.")
    try:
        r = await Executor().approve(client_order_id, who, req.note)
    except oms.InvalidTransition as e:
        raise HTTPException(409, str(e))
    return r.to_dict()


@router.post("/approvals/{client_order_id:path}/decline")
def decline(client_order_id: str, req: DecisionReq, who: str = Depends(require_admin)):
    try:
        why = overrides.reason(req.note)
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        r = Executor().decline(client_order_id, who, why)
        with connect() as conn:
            row = oms.get_order(conn, client_order_id)
            if ((row["payload"] or {}).get("thesis") or "bet") == "bet":
                overrides.record(conn, "declined", who, why, order=client_order_id)
    except oms.InvalidTransition as e:
        raise HTTPException(409, str(e))
    return r.to_dict()


@router.post("/reconcile")
async def reconcile_now(who: str = Depends(require_admin)):
    from agent.execution_agent import ExecutionAgent  # noqa: WPS433 (agent package import)

    r = await ExecutionAgent().reconcile()
    if r is None:
        return {"skipped": "reconciliation runs only against a real broker (Alpaca paper or live)"}
    return r


class AdoptReq(BaseModel):
    symbols: Optional[List[str]] = Field(default=None, description="breaks to adopt; all when omitted")
    dry_run: bool = True


@router.post("/positions/adopt")
async def adopt_positions(req: AdoptReq, who: str = Depends(require_admin)):
    """Book broker positions the ledger does not know, so reconciliation is clean.

    Dry-run by default: returns the plan (difference and price per symbol). With
    dry_run=false each difference is booked as a filled `adopt` order at the
    broker's average entry price (a transfer: cash does not move). The kill
    switch a break tripped stays on; turn it off once the plan is booked.
    """
    from agent.execution_agent import ExecutionAgent
    from agent.trading import external

    broker = ExecutionAgent().executor.broker_for("alpaca")
    if not broker.real or getattr(broker, "name", "") != "alpaca":
        raise HTTPException(409, "adopt needs a real broker (Alpaca paper or live)")
    if not broker.client.is_configured():
        raise HTTPException(409, "Alpaca is not connected")
    try:
        raw = await broker.client.get_positions()
    except BrokerUnavailable as exc:
        raise HTTPException(503, str(exc))
    with connect() as conn:
        return external.adopt(conn, raw, who, symbols=req.symbols, dry_run=req.dry_run)


class SettleReq(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    price: float = Field(ge=0)
    reason: str = Field(min_length=3, max_length=200)


class CapitalReq(BaseModel):
    amount: float = Field(description="above 0: money put in; below 0: money taken out")
    reason: str = Field(min_length=3, max_length=200)


@router.post("/capital")
def move_capital(req: CapitalReq, who: str = Depends(require_admin)):
    """Record a deposit or withdrawal, so that it is not read as a profit or a loss."""
    from agent.trading import external

    with connect() as conn:
        try:
            return external.move_capital(conn, req.amount, who, req.reason)
        except ValueError as exc:
            raise HTTPException(422, str(exc))


@router.post("/positions/settle")
def settle_position(req: SettleReq, who: str = Depends(require_admin)):
    """Close a position at its settlement price: an option expiry, an event contract
    resolving (0 or 1), an assignment. Booked as a filled `settle` order."""
    from agent.trading import external

    with connect() as conn:
        try:
            return external.settle(conn, req.symbol, req.price, who, req.reason)
        except KeyError:
            raise HTTPException(404, f"no open position in {req.symbol}")
        except ValueError as exc:
            raise HTTPException(400, str(exc))


@router.get("/decisions/{decision_id}/replay")
def replay(decision_id: int):
    """Re-run a stored risk decision; `identical` proves the gate is deterministic."""
    with connect() as conn:
        try:
            return gate.replay(conn, decision_id)
        except KeyError:
            raise HTTPException(404, "no such decision")


@router.get("/limits/defaults")
def default_limits():
    return gateway.default_limits()


# ── Agency: strategy status, promotion and calibration ───────────────────────


class PromotionReq(BaseModel):
    requested: str = Field(..., pattern="^(shadow|paper|live)$")
    thresholds: Optional[Dict[str, Any]] = None


@router.get("/strategies")
def strategies() -> List[Dict[str, Any]]:
    """Every scored signal source: status, measured skill, track record and deflated Sharpe."""
    from agent.agency import promotion

    with connect() as conn:
        return promotion.summary(conn)


@router.post("/strategies/{strategy}/promote")
def promote(strategy: str, req: PromotionReq, who: str = Depends(require_admin)):
    """Promote or demote a strategy. Promotion must pass the Rust gate (PSR/DSR, purged
    folds, track record length); demotion is always allowed. Every decision is stored."""
    from agent.agency import promotion

    if strategy == "ensemble":
        raise HTTPException(400, "the ensemble is not a strategy")
    with connect() as conn:
        return promotion.decide_and_apply(conn, strategy, req.requested, who, req.thresholds)


@router.get("/book/causes")
def causes_of_the_book() -> Dict[str, Any]:
    """Where the risk of what is held comes from: named causes, groups of linked names, and movements without a name."""
    from agent.trading import causes

    try:
        return causes.view()
    except LookupError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/days")
def days_of_the_book() -> Dict[str, Any]:
    """The result of each session by cause, newest first (plan TDR1)."""
    from agent.trading import days

    with reports() as conn:
        return {"days": days.listing(conn)}


@router.get("/days/{session}")
def day_of_the_book(session: date) -> Dict[str, Any]:
    from agent.trading import days

    with reports() as conn:
        got = days.one(conn, session)
    if got is None:
        raise HTTPException(404, f"{session} is not in the record")
    return got


class DayNote(BaseModel):
    note: str = Field(min_length=1, max_length=4000)


@router.post("/days/{session}/notes")
def note_of_a_day(session: date, body: DayNote, who: str = Depends(require_admin)) -> Dict[str, Any]:
    from agent.trading import days

    with connect() as conn:
        if days.one(conn, session) is None:
            raise HTTPException(404, f"{session} is not in the record")
        try:
            return {"id": days.write(conn, session, body.note, who, time.time())}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc


@router.get("/journal")
def trade_journal() -> Dict[str, Any]:
    """Every order with what was expected and what came, also for those that were refused (plan SR9)."""
    from agent.trading import journal, premium

    with reports() as conn:
        return {**journal.view(conn), "premium": premium.evidence(conn, time.time())}


@router.get("/protection")
def protection_of_the_book(floor: float = Query(0.9, ge=0.5, lt=1), months: float = Query(3, ge=0.5, le=24)) -> Dict[str, Any]:
    """Index puts that hold the book above a floor at their expiry, and what they cost (plan HR10)."""
    from agent.trading import protection

    try:
        return protection.view(floor, months)
    except LookupError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/plan")
def plan_of_the_book() -> Dict[str, Any]:
    """The agents' last whole-book decision: what each limit costs, old rule against new, and what each source brings (GOR5, MAR2)."""
    from agent.trading import whole_book

    with reports() as conn:
        v = whole_book.view(conn)
    return {**v, "plan": v["plan"] and _jsonable(v["plan"]), **({"session": v["session"].isoformat()} if v.get("session") else {})}


@router.get("/goals")
def goals(fraction: Optional[float] = Query(None, gt=0, lt=2)) -> Dict[str, Any]:
    """What the size in force, or another one, means for the owner's goal (SR8). The time needs a proven Sharpe ratio of our own."""
    from agent.trading import performance
    from agent.trading._compat import agent_module

    with reports() as conn:
        now = agent_module("agency.config").KELLY_MULTIPLIER
        r = performance.report(conn, time.time())["record"]
        sharpe = (r or {}).get("sharpe")
        in_force = controls.goals(conn, now, sharpe)
        return {"in_force": min(now, in_force["cap"] or now), **controls.goals(conn, fraction or min(now, in_force["cap"] or now), sharpe)}


@router.get("/performance")
def performance_of_the_book() -> Dict[str, Any]:
    """What the book earned, each figure with its error, and why it may not be shown to others yet."""
    from agent.trading import performance
    with connect() as conn:
        return performance.report(conn, time.time())


@router.get("/performance/export")
def performance_export():
    """The record for others; refused until it has costs, error band, period and label (plan NR7)."""
    from fastapi.responses import JSONResponse

    from agent.trading import performance
    with connect() as conn:
        r = performance.report(conn, time.time())
    if r["claim"] is None:
        raise HTTPException(409, "Not ready to be shown: " + "; ".join(r["withheld"]))
    return JSONResponse(r["claim"], headers={"Content-Disposition": "attachment; filename=graphalpha-record.json"})


@router.get("/tails")
def tails_of_the_book() -> Dict[str, Any]:
    from agent.trading import performance
    with connect() as conn:
        return performance.tails(conn, time.time())


class LossPlanReq(BaseModel):
    halve_at: float
    stop_at: float
    reason: str
    run_id: Optional[str] = None


@router.get("/strategies/{strategy}/loss-plan")
def loss_plan_of(strategy: str) -> Dict[str, Any]:
    """The plan, where the strategy stands against it, its bets, and what the tests over the past suggest."""
    from agent.trading import loss_plan

    with connect() as conn:
        st = loss_plan.state(conn, strategy)
        with dict_cursor(conn) as cur:
            cur.execute("""SELECT run_id::text, name, finished_at, spec->'trust' <> '{}'::jsonb AS trusted, result->'plans'->%s AS plan FROM backtest_runs
                           WHERE state = 'done' AND result->'plans' ? %s ORDER BY finished_at DESC LIMIT 5""", (strategy, strategy))
            tests = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT id, at, halve_at, stop_at, made_by, reason FROM loss_plans WHERE source = %s ORDER BY id DESC LIMIT 20", (strategy,))
            return {**st, "tests": tests, "history": [dict(r) for r in cur.fetchall()]}


@router.put("/strategies/{strategy}/loss-plan")
def put_loss_plan(strategy: str, req: LossPlanReq, who: str = Depends(require_admin)):
    """Where it is halved and stopped. Tighter at any time; looser only when it is not in a loss."""
    from agent.trading import loss_plan

    with connect() as conn:
        plan = None
        if req.run_id:
            with conn.cursor() as cur:
                cur.execute("SELECT result->'plans'->%s FROM backtest_runs WHERE run_id::text = %s", (strategy, req.run_id))
                row = cur.fetchone()
            if not row or not row[0]:
                raise HTTPException(404, "that test has no plan for this strategy")
            plan = row[0]
        try:
            return loss_plan.write(conn, strategy, req.halve_at, req.stop_at, req.reason, who, plan, req.run_id)
        except loss_plan.Refused as exc:
            raise HTTPException(409, str(exc))


@router.get("/strategies/promotions/{decision_id}/replay")
def replay_promotion(decision_id: int):
    from agent.agency import promotion

    with connect() as conn:
        try:
            return promotion.replay(conn, decision_id)
        except KeyError:
            raise HTTPException(404, "no such promotion decision")


@router.get("/calibration")
def calibration():
    """How well the sizing probabilities match outcomes: Brier, Murphy decomposition, reliability."""
    from agent.agency import store

    with connect() as conn:
        return {"report": store.calibration_report(conn)}


@router.get("/evidence")
def evidence():
    """What each source's record proves, what is still needed and when, worked out after the last session (trading/proof.py)."""
    from agent.trading import proof

    with connect() as conn:
        got = proof.latest(conn)
    return got or {"session": None, "why": "No session was worked out yet. The agent does it after each close."}


@router.get("/evidence/{source}")
def evidence_days(source: str, limit: int = 250):
    """Its skill session by session: the correlation of its scores with what came, newest last, and its newest scores."""
    from agent.trading import proof

    with connect() as conn:
        return proof.days(conn, source, max(1, min(limit, 1000)))


# ── Before others use it (plan NR8, NR9) ─────────────────────────────────────


class DutyReq(BaseModel):
    country: str = Field(..., max_length=2)
    service: str
    duty: str = Field(..., max_length=500)
    owner: str = Field(..., max_length=100)
    review_on: date
    done: bool = False
    note: str = Field("", max_length=1000)


class ClearanceReq(BaseModel):
    country: str = Field(..., max_length=2)
    service: str
    granted: bool
    signed_by: str = Field(..., max_length=100)
    signed_on: date
    valid_until: date
    document: str = Field(..., max_length=500)


@router.get("/others")
def before_others() -> Dict[str, Any]:
    """Duties and clearances for each country and service, what is missing, and how many gave consent. No names."""
    from agent.trading import market

    with connect() as conn:
        duties, clear, today = others.duties(conn), others.clearances(conn), market.today(time.time())
        pairs = sorted({(x["country"], x["service"]) for x in duties + clear})
        with dict_cursor(conn) as cur:
            cur.execute("""SELECT purpose, count(*) FILTER (WHERE given)::int AS given, count(*) FILTER (WHERE NOT given)::int AS taken_back
                           FROM (SELECT DISTINCT ON (person, purpose) purpose, given FROM consents ORDER BY person, purpose, id DESC) c GROUP BY purpose""")
            consents = [dict(r) for r in cur.fetchall()]
        return {"services": others.SERVICES, "purposes": others.PURPOSES, "duties": [_jsonable(x) for x in duties], "clearances": [_jsonable(x) for x in clear],
                "open": [{"country": c, "service": s, "missing": others.missing(conn, c, s, today)} for c, s in pairs], "consents": consents}


@router.post("/others/duties")
def put_duty(req: DutyReq, who: str = Depends(require_admin)):
    with connect() as conn:
        try:
            others.add_duty(conn, req.country, req.service, req.duty, req.owner, req.review_on, req.done, req.note, who)
        except ValueError as e:
            raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/others/clearances")
def put_clearance(req: ClearanceReq, who: str = Depends(require_admin)):
    with connect() as conn:
        try:
            others.add_clearance(conn, req.country, req.service, req.granted, req.signed_by, req.signed_on, req.valid_until, req.document, who)
        except ValueError as e:
            raise HTTPException(400, str(e))
    return {"ok": True}


@router.get("/learning")
def learning() -> Dict[str, Any]:
    """What was learned and how far each has come through the five gates; the last trial of the graph network; the research team."""
    from agent import research_team
    from agent.trading import learned

    with connect() as conn:
        return _jsonable({**learned.view(conn), "team": research_team.view(conn)})


@router.post("/learning/{rule_id}/live")
def let_rule_live(rule_id: int, who: str = Depends(require_admin)):
    """The fifth gate: the owner lets a learned rule act with real money. It sends nothing and turns no real money on."""
    from agent.trading import learned

    with connect() as conn:
        try:
            return _jsonable(learned.let_live(conn, rule_id, who))
        except (TypeError, learned.Refused) as e:
            raise HTTPException(404 if isinstance(e, TypeError) else 409, "there is no such rule" if isinstance(e, TypeError) else str(e))
