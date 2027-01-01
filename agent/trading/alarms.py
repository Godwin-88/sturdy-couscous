"""What is wrong now, who was told, and a daily sign that telling works (plan OER3, GFR2).

The API's process watches the agent, so a stopped agent is noticed. Every minute `watch` compares the rules
with the open alarms: a new problem opens one alarm and sends one message, again after 4 hours, and one more
when it is over. Outside market hours only backups, the disk and the kill switch are watched. After each
session comes "all is well": if it does not come, the alarms themselves have failed.

A message says what happened, since when, what the platform has done, and where to look. No balance and no
position is in it.
"""

from __future__ import annotations

import os
import smtplib
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Callable, Dict, List, Optional

from common.connectors import configured, values
from loguru import logger

from . import backups, cases, comparison, controls, health, market, promises
from ._compat import agent_module
from .db import connect, dict_cursor, jsonb

AGAIN = timedelta(hours=4)
RETRY = timedelta(minutes=10)
GRACE_S = {"backup": 600.0, "agent": 0.0}   # a computer that was off makes its backup in the first minutes
ALWAYS = ("kill_switch", "backup", "disk", "risk_model")  # also outside market hours
OWN_CASE = ("risk_model", "expiry")       # their case came first, the alarm follows it
WATCH_LOCK = 0x614C41524D
_first: Dict[str, float] = {}
Send = Callable[[str, str], None]


def _alarm(code: str, urgent: bool, what: str, link: str, done: Optional[str] = None, **detail: Any) -> Dict[str, Any]:
    return {"code": code, "urgent": urgent, "what": what, "link": link, "done": done, "detail": detail}


def wrong(conn, now: float) -> Dict[str, Any]:
    """{alarms, over, open}: what is wrong now, which promises are kept again, and whether the market is open."""
    is_open = market.is_open(now)
    out: List[Dict[str, Any]] = []
    over = set()
    ks = controls.get_kill_switch(conn)
    if ks.on:  # the words before the colon: what follows can name positions
        out.append(_alarm("kill_switch", True, "The kill switch is on" + (f" ({ks.reason.split(':')[0][:80]})" if ks.reason else ""), "/protect/switch",
                          "No new risk is taken; orders that reduce risk still pass."))
    b = health._backup(conn)
    if b["ok"] is False:
        out.append(_alarm("backup", True, f"Backups: {b['says']}", "/operate/backups"))
    if (used := health.disk()) >= health.DISK_FULL:
        out.append(_alarm("disk", used > 0.95, f"The disk is {used:.0%} full", "/operate/health"))
    if m := cases.open_case(conn, "risk_model"):
        raised = float(m["evidence"].get("charge", 1)) > 1
        out.append(_alarm("risk_model", m["urgent"], m["what"], f"/operate/cases/{m['id']}",
                          "New orders are charged half as much risk again until the case is closed." if raised else None))
    measured = promises.measure(conn, now)
    promises.store(conn, now, measured)
    if not is_open:
        return {"alarms": out, "over": over, "open": False}
    if n := cases.fresh(conn, "expiry", now):
        out.append(_alarm("expiry", True, f"{n} sold option position{'s' if n > 1 else ''} should be closed before expiry", "/operate/cases", "Nothing is sent without you."))
    c = health.last_cycle(conn)
    opened = datetime.fromtimestamp(now, tz=timezone.utc).astimezone(agent_module("agency.sessions").NEW_YORK)
    since_open = (opened - opened.replace(hour=9, minute=30, second=0, microsecond=0)).total_seconds()
    limit = c["limit_s"] if c else health.MISSED_CYCLES * 300.0
    if since_open > limit and (c is None or c["age_s"] > limit):
        out.append(_alarm("agent", True, f"The agent is silent: no cycle for {health.ago(c['age_s'])}" if c else "The agent has not run a cycle yet",
                          "/operate/health", "Without cycles no order is proposed; orders at the broker stay as they are."))
    for r in comparison.status(conn, health._keep("brokers", 60, _brokers), now):
        if r["problem"]:
            out.append(_alarm("broker", True, f"Ledger and broker: {r['problem']}", "/protect/switch", "New risk there is refused until they agree."))
            break
    for p in measured:
        if p["level"]:
            span = f"{p['last_hour']} in the last hour" if p["level"] == "urgent" else f"{p['this_session']} in this session"
            why = f", mostly: {p['cause']}" if p["cause"] else ""
            out.append(_alarm(p["code"], p["level"] == "urgent", f"{p['broken'].capitalize()}: {span}{why}", p["link"], "Failed steps took no risk.",
                              failed=p["failed"], events=p["events"], allowed=round(p["allowed"], 1)))
        elif not p["over"]:
            over.add(p["code"])  # neither breaking nor over: an open alarm stays open
    return {"alarms": out, "over": over, "open": True}


def _brokers() -> List[str]:
    from .executor import Executor

    return [b.name for b in Executor().real_brokers()]


def update(conn, now: float) -> List[Dict[str, Any]]:
    """Open, refresh and close alarms; returns the messages that are due, already written down as not sent."""
    at = datetime.fromtimestamp(now, tz=timezone.utc)
    state = wrong(conn, now)
    found = {}
    for a in state["alarms"]:
        first = _first.setdefault(a["code"], now)
        if now - first >= GRACE_S.get(a["code"], 0.0):
            found[a["code"]] = a
    for code in list(_first):
        if code not in {a["code"] for a in state["alarms"]}:
            del _first[code]
    due: List[Dict[str, Any]] = []
    with dict_cursor(conn) as cur:
        cur.execute("SELECT * FROM alarms WHERE closed_at IS NULL")
        open_ = {r["code"]: dict(r) for r in cur.fetchall()}
        for code, a in found.items():
            if code in open_:
                worse = a["urgent"] and not open_[code]["urgent"]
                cur.execute("UPDATE alarms SET seen_at = %s, what = %s, done = %s, detail = %s, urgent = urgent OR %s WHERE id = %s RETURNING *",
                            (at, a["what"], a["done"], jsonb(a["detail"]), a["urgent"], open_[code]["id"]))
                row = dict(cur.fetchone())
                if worse:
                    due.append({"kind": "alarm", "alarm": row})
                    continue
                cur.execute("SELECT at, sent FROM alarm_messages WHERE alarm_id = %s ORDER BY id DESC LIMIT 1", (row["id"],))
                last = cur.fetchone()
                if last is None or at - last["at"] >= (AGAIN if last["sent"] else RETRY):
                    cur.execute("SELECT 1 FROM alarm_messages WHERE alarm_id = %s AND sent", (row["id"],))
                    due.append({"kind": "again" if cur.fetchone() else "alarm", "alarm": row})
            else:
                cur.execute("INSERT INTO alarms (code, urgent, what, done, link, detail, opened_at, seen_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
                            (code, a["urgent"], a["what"], a["done"], a["link"], jsonb(a["detail"]), at, at))
                due.append({"kind": "alarm", "alarm": dict(cur.fetchone())})
        for code, a in found.items():
            if code not in OWN_CASE:
                cases.note(conn, code, a["what"], a["link"], now, urgent=a["urgent"], evidence={**a["detail"], "done": a["done"]})
        for code, row in open_.items():
            # What is only watched while the market is open is not over because it has closed.
            if code in found or code in state["over"] or not (state["open"] or code in ALWAYS):
                continue
            cur.execute("UPDATE alarms SET closed_at = %s WHERE id = %s RETURNING *", (at, row["id"]))
            row = dict(cur.fetchone())
            cur.execute("SELECT 1 FROM alarm_messages WHERE alarm_id = %s AND sent", (row["id"],))
            if cur.fetchone():
                due.append({"kind": "over", "alarm": row})
        if (day := _well_due(cur, at)) is not None:
            due.append({"kind": "well", "alarm": None, "session": day, "report": _report(cur, day)})
        for m in due:
            cur.execute("INSERT INTO alarm_messages (alarm_id, kind, session, at, sent, error) VALUES (%s,%s,%s,%s,FALSE,'being sent') RETURNING id",
                        (m["alarm"]["id"] if m["alarm"] else None, m["kind"], m.get("session"), at))
            m["id"] = cur.fetchone()["id"]
    return due


def _well_due(cur, at: datetime):
    """The session that ended at least 15 minutes ago and has no "all is well" yet."""
    s = agent_module("agency.sessions")
    ny = at.astimezone(s.NEW_YORK)
    if not s.is_session(ny.date()) or (ny.hour, ny.minute) < (16, 15):
        return None
    cur.execute("SELECT at, sent FROM alarm_messages WHERE kind = 'well' AND session = %s ORDER BY id DESC LIMIT 1", (ny.date(),))
    last = cur.fetchone()
    return ny.date() if last is None or (not last["sent"] and at - last["at"] >= RETRY) else None


def _report(cur, day) -> Dict[str, Any]:
    cur.execute("""SELECT count(*) FILTER (WHERE outcome = 'ok') AS ok, count(*) FILTER (WHERE outcome <> 'ok') AS bad FROM system_events
                   WHERE name = 'cycle' AND (at AT TIME ZONE 'America/New_York')::date = %s AND (body ->> 'in_session')::bool""", (day,))
    cycles = dict(cur.fetchone())
    cur.execute("SELECT state, count(*) AS n FROM orders WHERE (created_at AT TIME ZONE 'America/New_York')::date = %s GROUP BY 1 ORDER BY 2 DESC", (day,))
    orders = {r["state"]: r["n"] for r in cur.fetchall()}
    cur.execute("SELECT what, urgent FROM alarms WHERE closed_at IS NULL ORDER BY urgent DESC, opened_at")
    return {"cycles": cycles, "orders": orders, "open": [dict(r) for r in cur.fetchall()]}


# ── Messages ─────────────────────────────────────────────────────────────────

def _app() -> str:
    return os.getenv("APP_URL", "http://localhost:5173").rstrip("/")


def text_of(m: Dict[str, Any]) -> tuple[str, str]:
    """(subject, text) of one message."""
    a = m["alarm"]
    if m["kind"] == "test":
        return "GraphAlpha: test message", "Alarms reach you. Nothing is wrong.\n"
    if m["kind"] == "well":
        r = m["report"]
        n, bad = r["cycles"]["ok"] + r["cycles"]["bad"], r["cycles"]["bad"]
        lines = [f"Session of {m['session']}: {n} cycles, {bad} failed.",
                 "Orders: " + (", ".join(f"{c} {s.replace('_', ' ')}" for s, c in r["orders"].items()) or "none") + "."]
        if r["open"]:
            lines += ["", "Still open:"] + [f"- {o['what']}" for o in r["open"]]
        subject = f"GraphAlpha: {len(r['open'])} alarm(s) still open" if r["open"] else "GraphAlpha: all is well"
        return subject, "\n".join(lines) + f"\n\n{_app()}/today\n"
    when = f"{a['opened_at'].astimezone(timezone.utc):%Y-%m-%d %H:%M} UTC"
    if m["kind"] == "over":
        return f"GraphAlpha: over: {a['what'][:80]}", f"{a['what']}\n\nThis began {when} and is over now.\n\n{_app()}/operate/alarms/{a['id']}\n"
    head = "URGENT" if a["urgent"] else "attention"
    return (f"GraphAlpha {head}: {a['what'][:80]}",
            f"{a['what']}\n\nSince {when}." + (" It is still so." if m["kind"] == "again" else "")
            + (f"\n{a['done']}" if a["done"] else "") + f"\n\n{_app()}{a['link']}\n")


def send_email(subject: str, text: str, v: Optional[Dict[str, str]] = None) -> None:
    """One message by the account on the Settings page. Raises when it did not leave."""
    v = v or values("email")
    host, port = v["server"].rsplit(":", 1)
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = " ".join(subject.split()), v["account"], v["to"]
    msg.set_content(text)
    with smtplib.SMTP(host, int(port), timeout=15) as s:
        s.starttls(context=ssl.create_default_context())
        s.login(v["account"], v["password"].replace(" ", ""))
        s.send_message(msg)


def _why(exc: Exception) -> str:
    """In words, and never with what the server repeated."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "the e-mail account refused the password"
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "the e-mail server refused the address"
    return f"not sent ({type(exc).__name__})"


def deliver(due: List[Dict[str, Any]], send: Optional[Send] = None) -> int:
    """Send what is due, one after the other; what fails is tried again after 10 minutes."""
    n = 0
    for m in due:
        try:
            if send is None and not configured("email"):
                raise LookupError
            subject, text = text_of(m)
            (send or send_email)(subject, text)
            error = None
            n += 1
        except LookupError:
            error = "no e-mail account is set up"
        except Exception as exc:
            error = _why(exc)
            logger.error(f"alarm message: {error}")
        with connect() as conn, conn.cursor() as cur:
            cur.execute("UPDATE alarm_messages SET sent = %s, error = %s WHERE id = %s", (error is None, error, m["id"]))
    return n


_no_database = {"since": 0.0, "told": 0.0}


def watch(now: Optional[float] = None, send: Optional[Send] = None) -> int:
    """One look. Only one process does it at a time. Without a database it can still send a message."""
    now = now if now is not None else time.time()
    try:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_try_advisory_xact_lock(%s)", (WATCH_LOCK,))
                if not cur.fetchone()[0]:
                    return 0
            due = update(conn, now)
        _no_database.update(since=0.0, told=0.0)
    except Exception as exc:
        logger.error(f"alarms not checked: {type(exc).__name__}: {exc}")
        first = _no_database["since"] = _no_database["since"] or now
        if now - first < 180 or now - _no_database["told"] < AGAIN.total_seconds():
            return 0
        a = {"what": "The alarms cannot be checked: the database does not answer", "urgent": True, "link": "/operate/health",
             "done": "No cycle runs and no order is sent without it.", "opened_at": datetime.fromtimestamp(first, tz=timezone.utc)}
        try:
            (send or send_email)(*text_of({"kind": "alarm", "alarm": a}))
            _no_database["told"] = now
            return 1
        except Exception as exc2:
            logger.critical(f"nobody could be told that the database is down: {_why(exc2)}")
            return 0
    return deliver(due, send)


def run_forever(stop: threading.Event, every: float = 60.0) -> None:
    while not stop.wait(every):
        try:
            watch()
        except Exception as exc:
            logger.exception(f"alarm watch failed: {exc}")
