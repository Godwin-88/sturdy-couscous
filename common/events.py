"""One wide event for each cycle, order and request, and for each step inside them (plan OER2).

    with trace(cycle_id):                       # everything below shares one identity
        with span("gate", symbol="SPY") as ev:  # one step: its time and how it ended
            ev.refused("no quote")              # or failed / unknown; an exception marks `failed`
            ev.set(price=501.2)

An event is written by a thread of its own, after the step: writing can fail or lag, and an order
never waits for it or changes with it. What must not be lost is in `risk_decisions` and `order_events`.
Only the names in FIELDS are kept, so a key or a person's data cannot get in by accident.
"""

from __future__ import annotations

import atexit
import contextvars
import json
import math
import os
import queue
import re
import secrets
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

from loguru import logger

from . import db

FIELDS = frozenset("""
    client_order_id symbol symbols side quantity order_type asset_class agent venue broker state autonomy_level decision_id
    notional price price_source price_age_s asked got missing filled_qty attempt lag_s
    engine_version engine_build mode regime confidence source sources signals strategies_failed articles new feeds_down not_read proposals events candidates tradable sized orders synced
    checked breaks halted tick in_session fresh failed step error_type method route status interval_s
    provider model prompt screen tools tokens_in tokens_out cost numbers unconfirmed stop_reason
""".split())
MAX_TEXT, MAX_LIST, QUEUE, BATCH = 300, 30, 5000, 200

_trace: contextvars.ContextVar = contextvars.ContextVar("trace_id", default=None)
_parent: contextvars.ContextVar = contextvars.ContextVar("span_id", default=None)
_queue: "queue.Queue[Dict[str, Any]]" = queue.Queue(QUEUE)
_lock = threading.Lock()
_writer: Optional[threading.Thread] = None
_writer_pid = 0
lost = 0  # events that found the queue full or could not be written

_UUID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}(?![A-Za-z0-9_-])"
_SECRET = re.compile(r"""(?ix) (://[^/\s:@]+:)[^@\s]+(@)                       # a password in an address
    | ((?:key|token|secret|password|passwd|signature|authorization|bearer)["']?\s*[=:\s]\s*["']?)[^\s&"',;)]{4,}  # key=…
    | \b(?!%s)[A-Za-z0-9_\-]{32,}\b                                          # anything as long as a key, but an id""" % _UUID)


def clean(text: Any) -> str:
    """Text without what looks like a key, short."""
    s = _SECRET.sub(lambda m: f"{m[1]}…{m[2]}" if m[1] else f"{m[3]}…" if m[3] else "…", str(text))
    return s[:MAX_TEXT]


def cause_of(reason: Optional[str], names: List[str]) -> Optional[str]:
    """The reason without the order's own names and numbers: 133 refusals with one cause read as one."""
    if not reason:
        return None
    for n in sorted({n for n in names if n}, key=len, reverse=True):
        reason = re.sub(rf"(?<![A-Za-z0-9]){re.escape(n)}(?![A-Za-z0-9])", "…", reason)
    return re.sub(r"\d[\d,.:\-T]*", "#", reason)


def _value(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int)):
        return v
    if isinstance(v, (list, tuple, set, frozenset)):
        return [_value(x) for x in list(v)[:MAX_LIST]]
    if isinstance(v, str):
        return clean(v)
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return clean(v)


class Span:
    def __init__(self, name: str, body: Dict[str, Any]):
        self.name, self.body = name, dict(body)
        self.outcome, self.reason = "ok", None
        self.trace_id = _trace.get() or uuid.uuid4().hex
        self.span_id, self.parent_id = secrets.token_hex(8), _parent.get()
        self.at, self._t0, self.duration_ms = time.time(), time.perf_counter(), None

    def set(self, **body: Any) -> "Span":
        self.body.update(body)
        return self

    def _end(self, outcome: str, reason: Any) -> "Span":
        self.outcome, self.reason = outcome, None if reason is None else str(reason)
        return self

    def refused(self, reason: Any = None) -> "Span":
        return self._end("refused", reason)

    def failed(self, reason: Any = None) -> "Span":
        return self._end("failed", reason)

    def unknown(self, reason: Any = None) -> "Span":
        return self._end("unknown", reason)

    def row(self) -> Dict[str, Any]:
        body = {k: _value(v) for k, v in self.body.items() if k in FIELDS and v is not None}
        reason = clean(self.reason) if self.reason else None
        names = [str(body.get(k) or "") for k in ("symbol", "client_order_id")] + [str(s) for s in body.get("symbols") or []]
        return {"at": self.at, "trace_id": self.trace_id, "span_id": self.span_id, "parent_id": self.parent_id, "service": service(),
                "name": self.name, "duration_ms": self.duration_ms, "outcome": self.outcome, "reason": reason,
                "cause": cause_of(reason, names), "body": json.dumps(body)}


def service() -> str:
    return os.getenv("SERVICE_NAME") or "agent"


@contextmanager
def trace(identity: Optional[str] = None) -> Iterator[str]:
    """Everything inside belongs together. A cycle's id (a UUID) is the same without its dashes."""
    t = str(identity or uuid.uuid4().hex).replace("-", "").lower()
    if not re.fullmatch(r"[0-9a-f]{32}", t):
        t = uuid.uuid5(uuid.NAMESPACE_OID, str(identity)).hex
    a, b = _trace.set(t), _parent.set(None)
    try:
        yield t
    finally:
        _trace.reset(a)
        _parent.reset(b)


def enter(ev: Span) -> tuple:
    return _trace.set(ev.trace_id), _parent.set(ev.span_id)


def leave(ev: Span, token: tuple) -> float:
    """What follows is not inside `ev` any more. Returns how long it took, in ms."""
    _trace.reset(token[0])
    _parent.reset(token[1])
    ev.duration_ms = (time.perf_counter() - ev._t0) * 1000
    return ev.duration_ms


@contextmanager
def span(name: str, **body: Any) -> Iterator[Span]:
    ev = Span(name, body)
    token = enter(ev)
    try:
        yield ev
    except BaseException as exc:
        if ev.outcome == "ok":
            ev.failed(f"{type(exc).__name__}: {exc}").set(error_type=type(exc).__name__)
        raise
    finally:
        leave(ev, token)
        record(ev)


def event(name: str, outcome: str = "ok", reason: Any = None, duration_ms: Optional[float] = None, **body: Any) -> None:
    """Something that happened, without a beginning of its own."""
    ev = Span(name, body)._end(outcome, reason)
    ev.duration_ms = duration_ms
    record(ev)


def record(ev: Span) -> None:
    """Never raises and never waits."""
    global lost
    try:
        _queue.put_nowait(ev.row())
        _start()
    except queue.Full:
        lost += 1
    except Exception as exc:
        lost += 1
        logger.debug(f"event {ev.name} not recorded: {type(exc).__name__}")


def _start() -> None:
    global _writer, _writer_pid
    if _writer is not None and _writer.is_alive() and _writer_pid == os.getpid():
        return
    with _lock:
        if _writer is None or not _writer.is_alive() or _writer_pid != os.getpid():
            _writer_pid = os.getpid()
            _writer = threading.Thread(target=_run, name="events", daemon=True)
            _writer.start()


def _run() -> None:
    while True:
        rows = [_queue.get()]
        time.sleep(0.2)  # let a few more come: one transaction for all of them
        while len(rows) < BATCH:
            try:
                rows.append(_queue.get_nowait())
            except queue.Empty:
                break
        try:
            _write(rows)
        finally:
            for _ in rows:
                _queue.task_done()


def _write(rows: List[Dict[str, Any]]) -> None:
    global lost
    from psycopg2.extras import execute_values

    try:
        with db.connect() as conn, conn.cursor() as cur:
            execute_values(cur, "INSERT INTO system_events (at, trace_id, span_id, parent_id, service, name, duration_ms, outcome, reason, cause, body) VALUES %s",
                           rows, template="(to_timestamp(%(at)s), %(trace_id)s, %(span_id)s, %(parent_id)s, %(service)s, %(name)s, "
                                          "%(duration_ms)s, %(outcome)s, %(reason)s, %(cause)s, %(body)s)")
    except Exception as exc:
        lost += len(rows)
        logger.warning(f"{len(rows)} events not written ({type(exc).__name__}); trading is not affected")


def flush(seconds: float = 3.0) -> bool:
    """Wait until what was recorded so far is written (tests, end of the program)."""
    end = time.monotonic() + seconds
    while _queue.unfinished_tasks and time.monotonic() < end:
        time.sleep(0.02)
    return not _queue.unfinished_tasks


atexit.register(lambda: flush(1.0))
