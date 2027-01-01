"""Research → Backtests: tests over the past with the live code. The work is done by `backtest/run.py` in its own process."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from psycopg2.extras import Json, RealDictCursor
from pydantic import BaseModel, Field

from common.db import connect

router = APIRouter(prefix="/backtest", tags=["backtest"])
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "backtest" / "run.py").exists())
MOST_WAITING = 20
LINE = ("run_id", "name", "state", "family", "progress", "message", "error", "created_at", "started_at", "finished_at", "start_date", "end_date", "engine", "spec")


class Order(BaseModel):
    name: str = Field("", max_length=80)
    start: str
    end: str
    names: List[str]
    capital: float = 10_000
    warmup: int = 504
    only: List[str] = []
    trust: Dict[str, float] = {}
    params: Dict[str, float] = {}
    vary: Dict[str, List[float]] = {}
    skill_every: int = 5
    open_locked: bool = False
    seed: int = 0


def _run():
    from backtest import run
    return run


def _line(r: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: r[k] for k in LINE}
    out["run_id"] = str(out["run_id"])
    res = r.get("result") or {}
    rec = res.get("record") or {}
    out["summary"] = None if not res else {
        "verdict": res["verdict"], "sharpe": rec["sharpe"], "sharpe_error": rec["sharpe_error"], "total": rec["total_return"], "annual": rec["annual_return"],
        "fall": rec["drawdown"]["depth"], "market": res["market"]["total_return"], "trades": res["variants"][res["chosen"]]["trades"], "variants": len(res["variants"]),
        "trusted": bool(res["trusted"]), "opened": res["opened"]}
    return out


def _one(cur, run_id: str) -> Dict[str, Any]:
    try:
        uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(404, "no such test")
    cur.execute("SELECT * FROM backtest_runs WHERE run_id = %s", (run_id,))
    row = cur.fetchone()
    if row is None:
        raise HTTPException(404, "no such test")
    return dict(row)


def wake() -> None:
    """Start the worker; it ends at once when another one is at work."""
    subprocess.Popen([sys.executable, "-m", "backtest.run"], cwd=ROOT, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     env={**os.environ, "DB_PROGRAM": "backtest"}, preexec_fn=lambda: os.nice(10))


@router.get("/options")
def options():
    """What can be chosen: signals, names, the numbers that may vary and the days there are."""
    from agent.trading import register
    from agent.trading._compat import agent_module
    from agent.agency import sessions
    from backtest import judge
    from backtest.loop import PARAMS
    from common.graph import get_db
    start = judge.begins()
    method = agent_module("signal_agent").method
    rows = get_db().execute_and_fetch("MATCH (s:Strategy) WHERE s.status = 'active' OPTIONAL MATCH (s)-[:ACTIVATED_BY]->(r:Regime) "
                                      "RETURN s.name AS name, s.description AS says, s.target_ticker AS target, s.signal_method AS signal_method, collect(DISTINCT r.name) AS regimes ORDER BY name")
    strategies = []
    for r in rows:
        strategies.append({"name": r["name"], "says": r["says"], "target": r["target"], "regimes": [x for x in r["regimes"] if x], "speaks": method(r) is not None})
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT u.name, array_agg(m.symbol ORDER BY m.symbol) FROM universes u JOIN universe_members m ON m.universe_id = u.id AND m.to_date IS NULL GROUP BY u.name ORDER BY u.name")
        lists = [{"name": n, "names": x} for n, x in cur.fetchall()]
    return {"strategies": strategies, "params": [{"id": k, "title": t, "low": lo, "high": hi, "now": getattr(*w()) if k != "cost" else 1.0} for k, (t, lo, hi, w) in PARAMS.items()],
            "names": register.agent_names(), "lists": lists, "begins": str(start) if start else None, "first": str(sessions.add(start, 505)) if start else None, "most": judge.MOST_VARIANTS}


@router.get("/runs")
def runs(limit: int = 100):
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM backtest_runs WHERE spec IS NOT NULL ORDER BY created_at DESC LIMIT %s", (max(1, min(500, limit)),))
        rows = [_line(r) for r in cur.fetchall()]
        cur.execute("SELECT count(*), count(DISTINCT family) FROM trial_log")
        n = cur.fetchone()
    if any(r["state"] == "waiting" for r in rows) and not any(r["state"] == "running" for r in rows):
        wake()          # its worker went down with the API
    return {"runs": rows, "attempts": n["count"]}


@router.post("/check")
def check(order: Order):
    """The days it would use, how often these signals were tried, and why it would be refused."""
    try:
        return {"ok": True, **_run().check(order.model_dump())}
    except (ValueError, LookupError) as exc:
        return {"ok": False, "refused": [str(exc)]}


@router.post("/runs")
def start(order: Order):
    spec = order.model_dump()
    found = check(order)
    if not found["ok"] or found["refused"]:
        raise HTTPException(422, "; ".join(found["refused"]))
    run_id = str(uuid.uuid4())
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM backtest_runs WHERE state = 'waiting'")
        if cur.fetchone()[0] >= MOST_WAITING:
            raise HTTPException(409, f"{MOST_WAITING} tests are waiting already")
        cur.execute("INSERT INTO backtest_runs (run_id, name, state, spec, family, start_date, end_date, initial_capital, use_graph, made_by) VALUES (%s, %s, 'waiting', %s, %s, %s, %s, %s, TRUE, 'owner')",
                    (run_id, order.name.strip() or f"{found['family']}, {found['first'][:4]} to {found['last'][:4]}", Json(spec), found["family"], found["first"], found["last"], order.capital))
    wake()
    return {"run_id": run_id}


@router.get("/runs/{run_id}")
def one(run_id: str):
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        r = _one(cur, run_id)
    return {**_line(r), "result": r["result"]}


@router.get("/runs/{run_id}/days")
def days(run_id: str):
    """Each variant's curve as columns; the chosen one with everything."""
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        r = _one(cur, run_id)
        chosen = (r["result"] or {}).get("chosen", 0)
        cur.execute("SELECT day, worth, benchmark, bills, invested, cash, traded, costs, regime, signals, silent FROM backtest_days WHERE run_id = %s AND variant = %s ORDER BY day", (run_id, chosen))
        rows = cur.fetchall()
        cur.execute("SELECT variant, array_agg(worth ORDER BY day) AS worth FROM backtest_days WHERE run_id = %s AND variant <> %s GROUP BY variant ORDER BY variant", (run_id, chosen))
        others = {str(x["variant"]): x["worth"] for x in cur.fetchall()}
    return {"columns": {k: [x[k] for x in rows] for k in (rows[0] if rows else {})}, "others": others, "capital": (r["spec"] or {}).get("capital", 0)}


@router.get("/runs/{run_id}/orders")
def orders(run_id: str):
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        _one(cur, run_id)
        cur.execute("SELECT n, day, symbol, side, quantity, filled, reference, opened, price, cost, state, reason, why, sources FROM backtest_orders WHERE run_id = %s ORDER BY n LIMIT 20000", (run_id,))
        return cur.fetchall()


@router.post("/runs/{run_id}/stop")
def stop(run_id: str):
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        _one(cur, run_id)
        cur.execute("UPDATE backtest_runs SET state = 'stopped', error = 'stopped by you', finished_at = now() WHERE run_id = %s AND state IN ('waiting', 'running')", (run_id,))
        return {"stopped": cur.rowcount == 1}


@router.delete("/runs/{run_id}")
def remove(run_id: str):
    """The run and its curves go; its attempts stay counted in `trial_log`."""
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        r = _one(cur, run_id)
        if r["state"] in ("waiting", "running"):
            raise HTTPException(409, "stop it first")
        cur.execute("SELECT 1 FROM locked_looks WHERE run_id = %s", (run_id,))
        if cur.fetchone():
            raise HTTPException(409, "this run opened the closed days and is kept as the proof")
        cur.execute("DELETE FROM backtest_runs WHERE run_id = %s", (run_id,))
    return {"removed": True}
