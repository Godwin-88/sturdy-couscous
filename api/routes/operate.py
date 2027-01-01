"""What the platform did and whether it works: events, promises, health, alarms (plan OER2 to OER4, GFR2)."""

from __future__ import annotations

import time
from datetime import date
from typing import Any, Dict, List, Optional

from common.db import connect, reports
from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg2.extras import RealDictCursor
from pydantic import BaseModel, Field

from agent import contracts, runs
from agent.trading import alarms, cases, health, market, prices, promises
from routes.trading import _jsonable, require_admin

router = APIRouter(prefix="/operate", tags=["operate"])

COLUMNS = "id, at, trace_id, span_id, parent_id, service, name, duration_ms, outcome, reason, cause, body"


def _rows(sql: str, *args: Any) -> List[Dict[str, Any]]:
    with reports() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, args)
        return [_jsonable(dict(r)) for r in cur.fetchall()]


@router.get("/health")
def get_health() -> Dict[str, Any]:
    """Every part with its age, and the five promises."""
    parts = health.parts()
    kept: Optional[List[Dict[str, Any]]] = None
    if parts[0]["ok"]:
        with reports() as conn:
            kept = [_jsonable(p) for p in promises.measure(conn, time.time())]
    return {"ready": all(p["ok"] is not False for p in parts), "parts": parts, "promises": kept}


@router.get("/chat")
def get_chat(limit: int = Query(100, ge=1, le=500)) -> Dict[str, Any]:
    """The chat agent: limits of the day, tests of the model, and its last questions (plan AIR5)."""
    with reports() as conn:
        got = runs.view(conn, limit)
    return {**_jsonable({k: v for k, v in got.items() if k not in ("runs", "test", "today")}), "today": _jsonable(got["today"]), "test": got["test"] and _jsonable(got["test"]), "runs": [_jsonable(r) for r in got["runs"]]}


@router.get("/events")
def get_events(name: Optional[str] = Query(None, max_length=40), outcome: Optional[str] = Query(None, pattern="^(ok|refused|failed|unknown)$"),
               cause: Optional[str] = Query(None, max_length=400), order: Optional[str] = Query(None, max_length=128),
               hours: float = Query(24, gt=0, le=24 * 90), limit: int = Query(100, ge=1, le=500)) -> List[Dict[str, Any]]:
    return _rows(f"""SELECT {COLUMNS} FROM system_events WHERE at > NOW() - make_interval(secs => %s)
                       AND (%s::text IS NULL OR name = %s) AND (%s::text IS NULL OR outcome = %s) AND (%s::text IS NULL OR cause = %s)
                       AND (%s::text IS NULL OR body ->> 'client_order_id' = %s) ORDER BY at DESC, id DESC LIMIT %s""",
                 hours * 3600, name, name, outcome, outcome, cause, cause, order, order, limit)


@router.get("/causes")
def get_causes(hours: float = Query(24, gt=0, le=24 * 90)) -> List[Dict[str, Any]]:
    """What went wrong or was refused, equal reasons counted together."""
    return _rows("""SELECT name, outcome, cause, count(*) AS n, min(at) AS first, max(at) AS last FROM system_events
                    WHERE outcome <> 'ok' AND at > NOW() - make_interval(secs => %s)
                    GROUP BY 1, 2, 3 ORDER BY n DESC, last DESC LIMIT 50""", hours * 3600)


@router.get("/traces/{trace_id}")
def get_trace(trace_id: str) -> List[Dict[str, Any]]:
    """Every step of one cycle or request. A cycle's id is accepted with its dashes."""
    rows = _rows(f"SELECT {COLUMNS} FROM system_events WHERE trace_id = %s ORDER BY at, id LIMIT 1000", trace_id.replace("-", "").lower())
    if not rows:
        raise HTTPException(404, "Nothing is recorded under this number.")
    return rows


def _card(c: "contracts.Card", levels: Dict[str, Any]) -> Dict[str, Any]:
    known = levels.get(c.level) if c.level else None
    return {"name": c.name, "title": c.title, "purpose": c.purpose, "inputs": c.inputs, "outputs": dict(c.outputs), "tools": c.tools, "rights": c.rights,
            "limit_s": c.limit_s, "valid_s": c.valid_s, "without": c.without, "bets": c.bets, "level": (known if known is not None else 0) if c.level else None, "level_name": c.level}


_SAID = """SELECT a.cycle_id, a.timestamp AS at, s AS said FROM agent_cycle_audit a, jsonb_array_elements(a.sub_agents) s
           WHERE a.timestamp > NOW() - make_interval(days => %s) AND s ? 'valid_until' AND s->>'agent' = %s ORDER BY a.timestamp DESC LIMIT %s"""


def _levels() -> Dict[str, int]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT agent_name, autonomy_level FROM agent_config WHERE enabled")
        return dict(cur.fetchall())


@router.get("/team")
def get_team(days: int = Query(7, ge=1, le=90)) -> List[Dict[str, Any]]:
    """Every agent with its last message and how often it spoke, was silent, failed or came too late."""
    last = {r["agent"]: r for r in _rows("""SELECT DISTINCT ON (s->>'agent') s->>'agent' AS agent, a.timestamp AS at, a.cycle_id, s AS said
        FROM agent_cycle_audit a, jsonb_array_elements(a.sub_agents) s WHERE a.timestamp > NOW() - make_interval(days => %s) AND s ? 'valid_until'
        ORDER BY s->>'agent', a.timestamp DESC""", days)}
    counts: Dict[str, Dict[str, int]] = {}
    for r in _rows("""SELECT s->>'agent' AS agent, s->>'status' AS status, count(*) AS n FROM agent_cycle_audit a, jsonb_array_elements(a.sub_agents) s
                      WHERE a.timestamp > NOW() - make_interval(days => %s) AND s ? 'valid_until' GROUP BY 1, 2""", days):
        counts.setdefault(r["agent"], {})[r["status"]] = r["n"]
    levels = _levels()
    return [{**_card(c, levels), "last": last.get(n), "counts": counts.get(n, {})} for n, c in contracts.CARDS.items()]


@router.get("/team/{name}")
def get_agent(name: str) -> Dict[str, Any]:
    if name not in contracts.CARDS:
        raise HTTPException(404, "There is no such agent.")
    return {**_card(contracts.CARDS[name], _levels()), "messages": _rows(_SAID, 7, name, 50)}


@router.get("/prices")
def get_prices() -> Dict[str, Any]:
    """Prices that wait for a look, and what the store holds."""
    with reports() as conn:
        waiting = prices.issues(conn)
    held = _rows("""SELECT b.symbol, b.source, min(b.session) AS first, max(b.session) AS last, count(*) AS days
                    FROM price_bars b WHERE b.replaced_at IS NULL GROUP BY 1, 2 ORDER BY 1, 2 LIMIT 1000""")
    return {"issues": waiting, "names": held}


class ConfirmPrice(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)
    session: date
    reason: str = Field(min_length=3, max_length=300)


@router.post("/prices/confirm")
def confirm_price(body: ConfirmPrice, who: str = Depends(require_admin)) -> Dict[str, Any]:
    """The owner has checked a held price and found it right."""
    with connect() as conn:
        try:
            prices.confirm(conn, body.symbol, body.session, who, body.reason, time.time())
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
    market.forget()
    return {"confirmed": True}


@router.get("/alarms")
def get_alarms(limit: int = Query(100, ge=1, le=500)) -> Dict[str, Any]:
    from common.connectors import configured

    rows = _rows("""SELECT a.*, (SELECT count(*) FROM alarm_messages m WHERE m.alarm_id = a.id AND m.sent) AS messages,
                      (SELECT to_jsonb(m) - 'id' FROM alarm_messages m WHERE m.alarm_id = a.id ORDER BY m.id DESC LIMIT 1) AS last_message
                    FROM alarms a ORDER BY (closed_at IS NULL) DESC, opened_at DESC LIMIT %s""", limit)
    well = _rows("SELECT session, at, sent, error FROM alarm_messages WHERE kind = 'well' ORDER BY id DESC LIMIT 1")
    return {"alarms": rows, "email": configured("email"), "last_well": well[0] if well else None}


@router.get("/alarms/{alarm_id}")
def get_alarm(alarm_id: int) -> Dict[str, Any]:
    rows = _rows("SELECT * FROM alarms WHERE id = %s", alarm_id)
    if not rows:
        raise HTTPException(404, "There is no such alarm.")
    return {**rows[0], "messages": _rows("SELECT kind, at, sent, error FROM alarm_messages WHERE alarm_id = %s ORDER BY id", alarm_id)}


class CloseCase(BaseModel):
    reason: str = Field(..., min_length=5, max_length=500)


@router.get("/cases")
def get_cases(limit: int = Query(200, ge=1, le=500)) -> List[Dict[str, Any]]:
    return _rows("SELECT * FROM risk_cases ORDER BY (closed_at IS NULL) DESC, urgent DESC, seen_at DESC LIMIT %s", limit)


@router.post("/cases/{case_id}/close")
def close_case(case_id: int, body: CloseCase, who: str = Depends(require_admin)) -> Dict[str, Any]:
    """Close it with a reason. For a case about the risk figure this also ends the raised charge."""
    with connect() as conn:
        try:
            return cases.close(conn, case_id, who, body.reason, time.time())
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc


@router.post("/alarms/test")
def test_message(who: str = Depends(require_admin)) -> Dict[str, Any]:
    """Send one message now, to see that it arrives."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO alarm_messages (kind, sent, error) VALUES ('test', FALSE, 'being sent') RETURNING id")
        m = {"kind": "test", "alarm": None, "id": cur.fetchone()[0]}
    alarms.deliver([m])
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT sent, error FROM alarm_messages WHERE id = %s", (m["id"],))
        sent, error = cur.fetchone()
    return {"sent": sent, "error": error}
