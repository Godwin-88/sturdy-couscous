"""One question to the chat agent: within limits, on the record, and stopped at once when you say so (plan AIR5, T173).

A run ends with its reason: answered, time (60 s), stopped by you, daily limit, or not available. A model that does not
answer is asked once more, then the second one that is set up; after that the answer is "not available" and never a number.
Each run is a row in `agent_runs` and one wide event (OER2).

A model or a version of the instructions is live once it has passed the tests (evals/fe_agent_eval.py --keep: 90% of the
cases and every hostile one). Before that it may answer, but it drafts no order and the answer says that it is untested.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from datetime import timedelta
from typing import Any, Callable, Dict, List, Mapping, Optional

from common import clock, events
from common.connectors import llm
from common.db import connect
from loguru import logger

try:
    from agent import fe_agent
    from agent.trading import controls
    from agent.trading.db import dict_cursor, jsonb
except ModuleNotFoundError as e:  # the agent container has no package named `agent`
    if e.name not in ("agent", "agent.trading"):
        raise
    import fe_agent
    from trading import controls
    from trading.db import dict_cursor, jsonb

LIMIT_S, PASS = 60.0, 0.90
SAYS = {"time": "I stopped after 60 seconds without a finished answer. Ask something smaller, or ask again.",
        "stopped": "Stopped.",
        "daily limit": "The chat has reached its limit for today. You can change it in Settings, Preferences.",
        "not available": "The AI model did not answer, so there is no answer. Nothing else on this page depends on it."}
_open: Dict[str, "Run"] = {}
_lock = threading.Lock()


class Ended(Exception):
    """The run is over before the answer was there; `args[0]` is a key of SAYS."""


def prompt_version() -> str:
    """Changes whenever the instructions or the tools change."""
    return hashlib.sha256(json.dumps([fe_agent.SYSTEM, fe_agent.TOOL_SPECS], sort_keys=True).encode()).hexdigest()[:12]


def _transient(exc: Exception) -> bool:
    """Worth a second try: no answer, too many requests, or a fault at the provider. A wrong key is not."""
    code = getattr(getattr(exc, "response", None), "status_code", None)
    return code is None or code == 429 or code >= 500


class Run:
    def __init__(self, models: List[llm.Model], id: Optional[str] = None, limit_s: float = LIMIT_S):
        self.id = str(uuid.UUID(id)) if id else str(uuid.uuid4())
        self.models, self.limit_s = models, limit_s
        self.start, self.stop = time.monotonic(), threading.Event()
        self.attempts: List[Dict[str, Any]] = []
        self.steps: List[Dict[str, Any]] = []

    def left(self) -> float:
        return self.limit_s - (time.monotonic() - self.start)

    def wait(self, work: Callable[[], Any]) -> Any:
        """The result of `work`, or Ended as soon as the time is over or the run is stopped. A call that hangs is left behind."""
        box: Dict[str, Any] = {}
        done = threading.Event()

        def go() -> None:
            try:
                box["value"] = work()
            except Exception as exc:
                box["error"] = exc
            finally:
                done.set()
        threading.Thread(target=go, name="chat-step", daemon=True).start()
        while not done.wait(0.05):
            self.check()
        self.check()
        if "error" in box:
            raise box["error"]
        return box["value"]

    def check(self) -> None:
        if self.stop.is_set():
            raise Ended("stopped")
        if self.left() <= 0:
            raise Ended("time")

    def chat(self, messages: List[dict], tools: Optional[List[dict]] = None, max_tokens: int = 1800, temperature: float = 0.2) -> dict:
        """The assistant message: the first model, once more after a passing fault, then the second model."""
        plan = [self.models[0], self.models[0], *self.models[1:2]] if self.models else []
        i = 0
        while i < len(plan):
            self.check()
            m, t = plan[i], time.monotonic()
            note: Dict[str, Any] = {"model": f"{m.provider}/{m.model}", "in": 0, "out": 0, "error": None}
            self.attempts.append(note)
            try:
                msg, used = self.wait(lambda: llm.ask(m, messages, max_tokens, temperature, tools, timeout=max(1.0, self.left())))
                note.update(used)
                # A model that did not answer is not asked again in this run.
                self.models = [m, *[x for x in self.models if x != m]] if i == 2 else self.models
                return msg
            except Ended:
                raise
            except Exception as exc:
                note["error"] = type(exc).__name__
                logger.warning(f"chat: {note['model']} did not answer ({type(exc).__name__})")
                i = i + 1 if i != 0 or _transient(exc) else 2
            finally:
                note["ms"] = round(1000 * (time.monotonic() - t))
        raise Ended("not available")

    def tool(self, call: Callable[..., dict]) -> Callable[..., dict]:
        def ask(name: str, **kw: Any) -> dict:
            t = time.monotonic()
            note = {"tool": name, "ok": False, "ms": 0}
            self.steps.append(note)
            try:
                out = self.wait(lambda: call(name, **kw))
                note["ok"] = bool(out.get("ok"))
                return out
            finally:
                note["ms"] = round(1000 * (time.monotonic() - t))
        return ask


def stop(id: str) -> bool:
    """End a run now. False when it is not running."""
    with _lock:
        r = _open.get(str(id).lower())
    if r:
        r.stop.set()
    return r is not None


# ── limits and tests ─────────────────────────────────────────────────────────
def spent(conn) -> Dict[str, Any]:
    """Runs and dollars of the last 24 hours with their limits. `usd` is None while the prices are not known."""
    s = {k: v["value"] for k, v in controls.get_settings(conn).items() if k.startswith("chat_")}
    with conn.cursor() as cur:
        cur.execute("SELECT count(*), coalesce(sum(tokens_in), 0)::bigint, coalesce(sum(tokens_out), 0)::bigint FROM agent_runs WHERE at > %s", (clock.utc() - timedelta(days=1),))
        n, a, b = cur.fetchone()
    return {"runs": n, "runs_limit": int(s["chat_runs_a_day"]), "tokens_in": a, "tokens_out": b, "usd": _cost(s, a, b), "usd_limit": s["chat_usd_a_day"] or None, "prices": s}


def _cost(s: Mapping[str, Any], tokens_in: int, tokens_out: int) -> Optional[float]:
    a, b = s["chat_usd_per_million_in"], s["chat_usd_per_million_out"]
    return (tokens_in * a + tokens_out * b) / 1e6 if a and b else None


def over(u: Mapping[str, Any]) -> bool:
    """A limit in dollars without prices cannot be kept, so nothing is spent."""
    return u["runs"] >= u["runs_limit"] or bool(u["usd_limit"]) and (u["usd"] is None or u["usd"] >= u["usd_limit"])


def tested(conn, m: llm.Model, prompt: str) -> Optional[Dict[str, Any]]:
    """The newest test of this model with these instructions, with `live`."""
    with dict_cursor(conn) as cur:
        cur.execute("SELECT at, passed, cases, hostile_failed FROM agent_tests WHERE provider = %s AND model = %s AND prompt = %s ORDER BY id DESC LIMIT 1", (m.provider, m.model, prompt))
        r = cur.fetchone()
    return {**dict(r), "live": r["passed"] >= PASS * r["cases"] and r["hostile_failed"] == 0} if r else None


# ── a run ────────────────────────────────────────────────────────────────────
def ready() -> List[llm.Model]:
    first = llm.active()
    return [first, *llm.others(first)][:2] if first else []


def answer(question: str, *, screen: str = "", page_context: Optional[Mapping[str, Any]] = None, history: Optional[List[Mapping[str, str]]] = None,
           call_tool: Callable[..., dict], run_id: Optional[str] = None, models: Optional[List[llm.Model]] = None, limit_s: float = LIMIT_S,
           instead: Optional[Callable[[Run], Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Ask the agent. `instead`: another way to work out the answer inside the same limits (the explanation of a screen)."""
    models = ready() if models is None else models
    run, prompt = Run(models, run_id, limit_s), prompt_version()
    with connect() as conn:
        u = spent(conn)
        live = bool(models) and bool((tested(conn, models[0], prompt) or {}).get("live"))
    with _lock:
        _open[run.id] = run
    out: Dict[str, Any] = {}
    with events.span("chat", screen=screen, prompt=prompt) as ev:
        try:
            if over(u):
                raise Ended("daily limit")
            if not models:
                raise Ended("not available")
            tools = run.tool(call_tool if live else _without_drafts(call_tool))
            out = instead(run) if instead else fe_agent.run(question, fe_agent.as_model(run.chat), page_context=page_context, history=list(history or []), call_tool=tools)
            reason = out.get("stop_reason") or "answer"
        except Ended as exc:
            reason = exc.args[0]
        except Exception as exc:
            logger.warning(f"chat: {type(exc).__name__}: {str(exc)[:200]}")
            reason = "not available"
        finally:
            with _lock:
                _open.pop(run.id, None)
        answered = reason not in SAYS
        if not answered:
            # Nothing of a broken run is shown, least of all a number.
            out = {"agentic": True, "agent_loop": True, "answer": SAYS[reason], "sources": [], "order_drafts": [], "news": [], "pages": [],
                   "steps": [{"tool": s["tool"], "args": {}, "ok": s["ok"], "summary": s["tool"]} for s in run.steps]}
        elif not live:
            out["answer"] += "\n\n> This AI model has not passed the platform's tests yet, so it drafts no orders. Operate, Agents, Chat shows how to run them."
        g = out.get("grounding") or {}
        t = {k: sum(a[k] for a in run.attempts) for k in ("in", "out")}
        used = next((a["model"] for a in reversed(run.attempts) if not a["error"]), None) or (f"{models[0].provider}/{models[0].model}" if models else None)
        row = {"id": run.id, "at": clock.utc(), "screen": screen[:40], "question": question[:2000], "provider": used and used.split("/", 1)[0], "model": used and used.split("/", 1)[1],
               "prompt": prompt, "stop_reason": reason, "answered": answered, "steps": jsonb(run.steps), "attempts": jsonb(run.attempts), "tokens_in": t["in"], "tokens_out": t["out"],
               "cost": _cost(u["prices"], t["in"], t["out"]), "numbers": int(g.get("numbers") or 0), "unconfirmed": len(g.get("unconfirmed") or []),
               "duration_ms": 1000 * (time.monotonic() - run.start)}
        ev.set(**{k: row[k] for k in ("provider", "model", "tokens_in", "tokens_out", "cost", "numbers", "unconfirmed", "stop_reason")}, tools=[s["tool"] for s in run.steps])
        if not answered and reason != "stopped":
            (ev.refused if reason == "daily limit" else ev.failed)(reason)
    with connect() as conn, conn.cursor() as cur:
        cur.execute(f"INSERT INTO agent_runs ({', '.join(row)}) VALUES ({', '.join(f'%({k})s' for k in row)}) ON CONFLICT (id) DO NOTHING", row)
    return {**out, "run_id": run.id, "stop_reason": reason, "live": live}


def _without_drafts(call: Callable[..., dict]) -> Callable[..., dict]:
    def ask(name: str, **kw: Any) -> dict:
        if name == "prefill_order":
            return {"ok": False, "error": "refused: this AI model has not passed the platform's tests, so it may not draft an order"}
        return call(name, **kw)
    return ask


def wilson(passed: int, n: int, z: float = 1.96) -> tuple:
    """95% interval of a share (Wilson 1927): (p + z²/2n ± z·sqrt(p(1-p)/n + z²/4n²)) / (1 + z²/n). 57 of 60 is 86% to 98%."""
    if n <= 0:
        raise ValueError("no cases")
    p, a = passed / n, z * z / n
    half = z * (p * (1 - p) / n + a / (4 * n)) ** 0.5
    return (p + a / 2 - half) / (1 + a), (p + a / 2 + half) / (1 + a)


def view(conn, limit: int = 100) -> Dict[str, Any]:
    """For the page: what was spent, whether the model is tested, and the last runs."""
    models, prompt = ready(), prompt_version()
    with dict_cursor(conn) as cur:
        cur.execute("SELECT * FROM agent_runs ORDER BY at DESC LIMIT %s", (limit,))
        rows = [dict(r) for r in cur.fetchall()]
    t = tested(conn, models[0], prompt) if models else None
    u = spent(conn)
    return {"model": f"{models[0].name}, {models[0].model}" if models else None, "second": f"{models[1].name}, {models[1].model}" if len(models) > 1 else None, "prompt": prompt,
            "test": {**t, "low": wilson(t["passed"], t["cases"])[0], "high": wilson(t["passed"], t["cases"])[1]} if t else None,
            "today": {k: u[k] for k in ("runs", "runs_limit", "usd", "usd_limit", "tokens_in", "tokens_out")}, "over": over(u), "runs": rows}


__all__ = ["Ended", "Run", "answer", "over", "prompt_version", "ready", "spent", "stop", "tested", "view", "wilson"]
