"""Was the risk figure right? One forecast for each session, its result, and the score (plan TFR2).

After a session the risk of the book for the next one is written down, before that session opens. After it has
closed, the change of our own net worth, without money put in or taken out, is the result. The engine scores the
record (`risk.backtest`: Kupiec, Christoffersen, Acerbi & Szekely).

Six breaks of the 99% figure in 250 days open a case. Ten, or losses far beyond the expected ones, also raise
the gate's charge by half, until a person closes the case with a reason. A good score never lowers anything, and
fewer than 250 days are "not enough history", never "passed".
"""

from __future__ import annotations

from datetime import date, datetime, time as time_of_day
from typing import Any, Dict, List, Optional

from common import clock
from common.db import connect
from loguru import logger

from . import cases, controls, market
from .db import dict_cursor, jsonb
from .quant import engine_version, gateway

KIND = "risk_model"
LINK = "/protect/risk/record"


def _opens(day: date) -> float:
    return datetime.combine(day, time_of_day(9, 30), market._sessions().NEW_YORK).timestamp()


def charge(conn) -> float:
    """What the gate multiplies VaR by now: above 1 only while a case about the model is open."""
    c = cases.open_case(conn, KIND)
    charge = float(c["evidence"].get("charge", 1.0)) if c else 1.0
    return max(1.0, charge, float(controls.setting(conn, "red_var_multiplier"))) if charge > 1 else 1.0


def forecast(now: float) -> Optional[str]:
    """Write down tomorrow's figure, once, between two sessions. Returns what was done, or None."""
    from . import book_view

    s = market._sessions()
    day = s.add(market.last_session(now), 1)
    if now >= _opens(day):
        return None                     # the day has begun: a figure now would know part of the answer
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM risk_forecasts WHERE session = %s", (day,))
        if cur.fetchone():
            return None
    v = book_view.view(now)
    if not v["positions"]:
        return None                     # nothing held, nothing to score
    if v["worth"] is None or v["unknown"] or v["risk"] is None:
        return f"no risk forecast for {day}: {'; '.join(v['unknown']) or 'the net worth is not known'}"
    r = v["risk"]
    sim = r["simulated"] or {"var": 0.0, "es": 0.0}
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO risk_forecasts (session, made_at, worth, var, confidence, var_es, es, parts, engine_version)
                       VALUES (%s, to_timestamp(%s), %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (session) DO NOTHING""",
                    (day, now, v["worth"], v["var"] / v["charge"], v["confidence"], r["var_es"] + r["events"], max(r["es"], sim["es"]) + r["events"],
                     jsonb({**r["var"], "simulated": sim["var"], "events": r["events"], "because": r["because"]}), engine_version()))
    return f"risk forecast for {day}"


def results(now: float) -> int:
    """The result of every forecast whose session is over: the first net worth known after its close, or the last
    of its final half hour. A session without one is not scored, and the page says how many there are."""
    s = market._sessions()
    done = 0
    with connect() as conn, dict_cursor(conn) as cur:
        cur.execute("""SELECT f.id, f.session, f.made_at, f.worth FROM risk_forecasts f LEFT JOIN risk_results r ON r.forecast_id = f.id
                       WHERE r.forecast_id IS NULL AND f.session <= %s ORDER BY f.session""", (market.last_session(now),))
        for f in cur.fetchall():
            close = _opens(f["session"]) + 6.5 * 3600
            cur.execute("""SELECT id, nav, updated_at FROM portfolio_state WHERE updated_at >= to_timestamp(%s) AND updated_at < to_timestamp(%s)
                             AND reason IS DISTINCT FROM 'unknown' AND nav IS NOT NULL
                           ORDER BY (updated_at >= to_timestamp(%s)) DESC, CASE WHEN updated_at >= to_timestamp(%s) THEN updated_at END, id DESC LIMIT 1""",
                        (close - 1800, _opens(s.add(f["session"], 1)), close, close))
            end = cur.fetchone()
            if end is None:
                continue
            cur.execute("SELECT COALESCE(sum(flow), 0) AS f FROM portfolio_state WHERE flow <> 0 AND updated_at > %s AND id <= %s", (f["made_at"], end["id"]))
            flow = cur.fetchone()["f"]
            cur.execute("SELECT EXISTS (SELECT 1 FROM fills WHERE filled_at > %s AND filled_at <= %s) AS t", (f["made_at"], end["updated_at"]))
            traded = cur.fetchone()["t"]
            cur.execute("INSERT INTO risk_results (forecast_id, at, worth, flow, loss, traded) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (f["id"], end["updated_at"], end["nav"], flow, float(f["worth"] - (end["nav"] - flow)), traded))
            done += cur.rowcount
    return done


def record(conn, limit: int = 2000) -> List[Dict[str, Any]]:
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT f.session, f.worth::float8 AS worth, f.var, f.var_es, f.es, f.parts->>'because' AS because, r.loss, r.traded
                       FROM risk_forecasts f LEFT JOIN risk_results r ON r.forecast_id = f.id ORDER BY f.session DESC LIMIT %s""", (limit,))
        return [dict(r) for r in reversed(cur.fetchall())]


def score(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    days = [{k: r[k] for k in ("loss", "var", "var_es", "es")} for r in rows if r["loss"] is not None]
    return gateway.backtest(days)


def judge(conn, now: float) -> Dict[str, Any]:
    """Score the record and open the case when it asks for one. After a person has closed the last case, only a
    break since then opens another."""
    rows = record(conn)
    got = score(rows)
    if got["verdict"] in ("watch", "bad"):
        breaks = [r["session"] for r in rows if r["loss"] is not None and r["loss"] > r["var"]]
        closed = cases.last_closed(conn, KIND)
        if cases.open_case(conn, KIND) or closed is None or (breaks and breaks[-1] >= closed.date()):
            bad = got["verdict"] == "bad"
            what = f"Losses were larger than the risk figure on {got['breaks']} of the last {min(got['n'], 250)} days; 2 or 3 in 250 are expected"
            cases.note(conn, KIND, what, LINK, now, urgent=bad, evidence={**got, "charge": max(got["charge"], charge(conn))})
    return got


def run(now: Optional[float] = None) -> List[str]:
    """What is due: results first, then the score, then the next forecast. Cheap when nothing is."""
    now = now if now is not None else clock.now()
    said = []
    if n := results(now):
        with connect() as conn:
            got = judge(conn, now)
        said.append(f"{n} risk result(s), {got['verdict']}")
    if f := forecast(now):
        said.append(f)
    for x in said:
        logger.info(x)
    return said


__all__ = ["charge", "forecast", "judge", "record", "results", "run", "score"]
