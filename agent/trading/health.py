"""Is every part of the platform working, and how old is what it last did? (plan OER4)

`ok` is True, False or None: None means that it cannot be told, because the part that would know is itself
down. So a stopped part changes its own line and no other.
"""

from __future__ import annotations

import os
import shutil
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import backups, comparison, market, news, prices
from .db import connect, dict_cursor
from .quant import engine_build, engine_version

BACKUP_HOURS, DISK_FULL, MISSED_CYCLES = 26, 0.80, 3
_kept: Dict[str, Tuple[float, Any]] = {}
_lock = threading.Lock()


def _keep(name: str, seconds: float, ask: Callable[[], Any]) -> Any:
    """Screens and alarms ask often; a download or a broker is not asked more than once a minute."""
    with _lock:
        t, v = _kept.get(name, (float("-inf"), None))
        if time.monotonic() - t >= seconds:
            v = ask()
            _kept[name] = (time.monotonic(), v)
        return v


def _part(id: str, name: str, ok: Optional[bool], says: str, age_s: Optional[float] = None, link: str = "") -> Dict[str, Any]:
    return {"id": id, "name": name, "ok": ok, "says": says, "age_s": age_s, "link": link}


def ago(seconds: float) -> str:
    m = seconds / 60
    return f"{seconds:.0f} s" if seconds < 90 else f"{m:.0f} min" if m < 90 else f"{m / 60:.0f} h" if m < 2880 else f"{m / 1440:.0f} days"


def disk() -> float:
    d = shutil.disk_usage("/")
    return d.used / (d.used + d.free)


def last_cycle(conn) -> Optional[Dict[str, Any]]:
    """The newest cycle. `limit_s`: how old it may be."""
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT a.outcome, a.error, EXTRACT(EPOCH FROM NOW() - a.timestamp)::float8 AS age_s, a.duration_s, e.body
                       FROM agent_cycle_audit a LEFT JOIN LATERAL (SELECT body FROM system_events
                            WHERE trace_id = replace(a.cycle_id::text, '-', '') AND name = 'cycle' LIMIT 1) e ON TRUE
                       ORDER BY a.id DESC LIMIT 1""")
        r = cur.fetchone()
    if r is None:
        return None
    r = dict(r)
    interval = float((r["body"] or {}).get("interval_s") or os.getenv("AGENT_LOOP_INTERVAL_SECONDS", 300))
    return {**r, "interval_s": interval, "limit_s": MISSED_CYCLES * interval}


def _agent(conn) -> Dict[str, Any]:
    c = last_cycle(conn)
    if c is None:
        return _part("agent", "Agent", False, "no cycle has run yet", link="/operate/cycles")
    late = c["age_s"] > c["limit_s"]
    says = f"last cycle {ago(c['age_s'])} ago"
    if late:
        says += f"; one is expected every {ago(c['interval_s'])}"
    elif c["outcome"] == "failed":
        says += f", failed: {c['error']}"
    return _part("agent", "Agent", not late and c["outcome"] != "failed", says, c["age_s"], "/operate/cycles")


def _broker(conn) -> Dict[str, Any]:
    from .executor import Executor

    names = _keep("brokers", 60, lambda: [b.name for b in Executor().real_brokers()])
    if not names:
        return _part("broker", "Broker", True, "orders are simulated inside the platform", link="/settings/connections")
    rows = comparison.status(conn, names)
    bad = [r["problem"] for r in rows if r["problem"]]
    seen = [r["compared_at"] for r in rows if r["compared_at"]]
    return _part("broker", "Broker", not bad, "; ".join(bad) or f"{', '.join(names)} agreed with the ledger at {min(seen)[:16].replace('T', ' ')} UTC",
                 link="/protect/switch")


def _engine(conn) -> Dict[str, Any]:
    c = last_cycle(conn)
    mine, theirs = f"{engine_version()} ({engine_build()})", None
    if c and c["body"] and c["body"].get("engine_version"):
        theirs = f"{c['body']['engine_version']} ({c['body'].get('engine_build')})"
    if theirs and theirs != mine:
        return _part("engine", "Risk engine", False, f"the agent runs {theirs}, the API {mine}: run ./start.sh --rebuild")
    return _part("engine", "Risk engine", True, f"version {mine}")


def _backup(conn) -> Dict[str, Any]:
    s = backups.status(conn)
    ages = [r["age"] for k, r in s["runs"].items() if k in ("base", "dump") and r["age"] is not None]
    old = max(ages) if len(ages) == 2 else None
    bad = list(s["alarms"])
    if old is not None and old > BACKUP_HOURS * 3600 and not bad:
        bad.append(f"the last backup is {ago(old)} old")
    return _part("backup", "Backups", not bad, "; ".join(bad) or f"last backup {ago(old or 0)} ago", old, "/operate/backups")


def _news(conn, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    rows = news.feeds(conn, now)
    if not rows:
        return _part("news", "News", None, "no feed has been read yet", link="/research/news")
    silent = [r["feed"] + (f" ({r['problem']})" if r["problem"] else "") for r in rows if r["silent"]]
    last = max((r["last_new"] for r in rows if r["last_new"]), default=None)
    age = (now - last).total_seconds() if last else None
    says = f"{len(rows)} feeds" + (f", last item {ago(age)} ago" if age is not None else "")
    if silent:
        says += f"; nothing new for a day from {', '.join(silent)}"
    return _part("news", "News", len(silent) < len(rows), says, age, "/research/news")


def _redis() -> None:
    import redis

    redis.Redis(host=os.getenv("REDIS_HOST", "redis"), port=int(os.getenv("REDIS_PORT", 6379)), socket_timeout=2,
                socket_connect_timeout=2).ping()


def _graph() -> None:
    from common.graph import get_db

    list(get_db().execute_and_fetch("RETURN 1 AS n"))


def _theory(conn: Any = None) -> Dict[str, Any]:
    """Whether the chat can look up theory (plan AIR2): without the text index it finds nothing, and that must be seen."""
    try:
        from agent import theory
    except ModuleNotFoundError as e:
        if e.name != "agent":
            raise
        import theory
    try:
        why = theory.problem()
    except Exception as exc:
        return _part("theory", "Theory search", None, f"could not be checked ({type(exc).__name__})")
    return _part("theory", "Theory search", why is None, why or f"finds the right page for {theory.measured()['recall']:.0%} of the test questions")


def _database() -> None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_is_in_recovery() OR current_setting('transaction_read_only')::bool")
        if cur.fetchone()[0]:
            raise RuntimeError("it can be read but not written")


def _answers(id: str, name: str, ask: Callable[[], None]) -> Dict[str, Any]:
    t = time.perf_counter()
    try:
        ask()
        return _part(id, name, True, f"answers in {(time.perf_counter() - t) * 1000:.0f} ms")
    except Exception as exc:
        return _part(id, name, False, str(exc) if type(exc) is RuntimeError else f"does not answer ({type(exc).__name__})")


def _price_issues() -> Optional[int]:
    try:
        with connect() as conn:
            return len(prices.issues(conn))
    except Exception:
        return None


def parts(now: Optional[float] = None) -> List[Dict[str, Any]]:
    now = now if now is not None else time.time()
    out = [_answers("database", "Database", _database)]
    for id, name, ask in (("agent", "Agent", _agent), ("broker", "Broker", _broker), ("engine", "Risk engine", _engine), ("backup", "Backups", _backup), ("news", "News", _news)):
        if not out[0]["ok"]:
            out.append(_part(id, name, None, "not known without the database"))
            continue
        try:
            with connect() as conn:
                out.append(ask(conn))
        except Exception as exc:
            out.append(_part(id, name, None, f"could not be checked ({type(exc).__name__})"))
    why = _keep("prices", 60, lambda: market.problem(now))
    waiting = _keep("price_issues", 60, _price_issues) if out[0]["ok"] else None
    more = "" if not waiting else f"; {waiting} {'price needs' if waiting == 1 else 'prices need'} a look"
    out.append(_part("prices", "Price history", why is None, (why or f"complete to {market.last_session(now)}") + more, link="/operate/prices"))
    out.append(_answers("messages", "Message store (Redis)", _redis))
    out.append(_answers("graph", "Knowledge graph", _graph))
    out.append(_keep("theory", 60, _theory))
    used = disk()
    out.append(_part("disk", "Disk", used < DISK_FULL, f"{used:.0%} full"))
    return out
