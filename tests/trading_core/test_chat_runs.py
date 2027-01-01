"""One question to the chat: its limits, its record, and what happens when the model fails (plan AIR5)."""

from __future__ import annotations

import threading
import time
import uuid

import pytest
from psycopg2.extras import RealDictCursor

from agent import runs
from agent.trading import controls
from common.connectors import llm

A, B = llm.Model("groq", "Groq", "http://a/v1", "k", "one"), llm.Model("mistral", "Mistral", "http://b/v1", "k", "two")


class Refused(Exception):
    def __init__(self, code):
        self.response = type("R", (), {"status_code": code})()


def says(monkeypatch, plan):
    """`plan`: for each request (model name, what comes back: a text, tool calls, or an error)."""
    asked = []

    def ask(m, messages, *a, **k):
        asked.append(m.model)
        what = plan[len(asked) - 1] if len(asked) <= len(plan) else plan[-1]
        if callable(what):
            what = what()
        if isinstance(what, Exception):
            raise what
        msg = {"content": what} if isinstance(what, str) else {"content": "", "tool_calls": [{"id": "c", "type": "function", "function": {"name": what[0], "arguments": what[1]}}]}
        return msg, {"in": 1000, "out": 200}
    monkeypatch.setattr(llm, "ask", ask)
    return asked


def tools(name, **kw):
    return {"ok": True, "result": {"last_close": 120.5, "strategy": "s"}}


def ask(question="How is NVDA?", **kw):
    return runs.answer(question, call_tool=kw.pop("call_tool", tools), models=kw.pop("models", [A, B]), **kw)


def rows(db):
    with db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM agent_runs ORDER BY at")
        return cur.fetchall()


def test_a_run_is_one_row_and_one_event(db, monkeypatch):
    seen = {}
    from common import events
    real = events.span

    def span(name, **kw):
        s = real(name, **kw)
        seen[name] = s
        return s
    monkeypatch.setattr(events, "span", span)
    says(monkeypatch, [("market_data", '{"ticker": "NVDA"}'), "It closed at 120.5 [S1] and will reach 900 [S1]."])
    out = ask()
    [r] = rows(db)
    assert out["run_id"] == str(r["id"]) and "900" not in out["answer"]
    assert (r["provider"], r["model"], r["stop_reason"], r["answered"]) == ("groq", "one", "answer", True)
    assert (r["tokens_in"], r["tokens_out"], r["cost"]) == (2000, 400, None)       # no prices entered: not known, not free
    assert (r["numbers"], r["unconfirmed"]) == (2, 1) and [s["tool"] for s in r["steps"]] == ["market_data"] and r["steps"][0]["ok"]
    assert "chat" in seen and r["prompt"] == runs.prompt_version()


def test_once_more_then_the_second_model_then_not_available(db, monkeypatch):
    asked = says(monkeypatch, [TimeoutError(), Refused(503), "From the second."])
    out = ask(models=[A, B])
    assert asked == ["one", "one", "two"] and out["answer"].startswith("From the second.") and rows(db)[-1]["model"] == "two"
    asked = says(monkeypatch, [Refused(401), "From the second."])                     # a wrong key is wrong the second time too
    ask(models=[A, B])
    assert asked == ["one", "two"]
    asked = says(monkeypatch, [Refused(429)])
    out = ask(models=[A, B])
    assert asked == ["one", "one", "two"] and out["stop_reason"] == "not available"


def test_a_failure_of_the_provider_never_gives_a_number(db, monkeypatch):
    says(monkeypatch, [("market_data", '{"ticker": "NVDA"}'), Refused(500)])
    out = ask()
    assert out["answer"] == runs.SAYS["not available"] and not any(c.isdigit() for c in out["answer"])
    assert out["sources"] == [] and out["order_drafts"] == [] and rows(db)[-1]["answered"] is False


def test_the_time_ends_a_run_even_when_the_model_hangs(db, monkeypatch):
    hang = threading.Event()
    says(monkeypatch, [lambda: hang.wait(20) and "late"])
    t = time.monotonic()
    out = ask(limit_s=0.4)
    assert time.monotonic() - t < 3 and out["stop_reason"] == "time"
    hang.set()


def test_the_stop_button_ends_it_at_once(db, monkeypatch):
    hang, id = threading.Event(), str(uuid.uuid4())
    says(monkeypatch, [lambda: hang.wait(20) and "late"])
    threading.Timer(0.3, lambda: runs.stop(id)).start()
    t = time.monotonic()
    out = ask(run_id=id)
    assert time.monotonic() - t < 3 and out["stop_reason"] == "stopped" and rows(db)[-1]["stop_reason"] == "stopped"
    assert runs.stop(id) is False
    hang.set()


def test_the_limit_of_the_day_is_kept_before_a_model_is_asked(db, monkeypatch):
    asked = says(monkeypatch, ["Fine."])
    controls.set_setting(db, "chat_runs_a_day", 2, "admin:me", "test")
    db.commit()
    assert [ask()["stop_reason"] for _ in range(3)] == ["answer", "answer", "daily limit"] and len(asked) == 2


def test_a_limit_in_dollars_needs_prices(db, monkeypatch):
    says(monkeypatch, ["Fine."])
    for k, v in (("chat_usd_a_day", 0.01),):
        controls.set_setting(db, k, v, "admin:me", "test")
    db.commit()
    assert ask()["stop_reason"] == "daily limit"                                        # the spending is not known: nothing is spent
    for k, v in (("chat_usd_per_million_in", 3), ("chat_usd_per_million_out", 15)):
        controls.set_setting(db, k, v, "admin:me", "test")
    db.commit()
    assert ask()["stop_reason"] == "answer" and rows(db)[-1]["cost"] == pytest.approx(1000 * 3e-6 + 200 * 15e-6)
    assert ask()["stop_reason"] == "answer" and ask()["stop_reason"] == "daily limit"   # 2 × $0.006 is over one cent


def test_a_model_drafts_orders_only_after_its_tests(db, monkeypatch):
    plan = [("prefill_order", '{"underlying": "NVDA"}'), "Here it is."]
    context = {"page_context": {"underlying": "NVDA"}}
    says(monkeypatch, plan)
    out = ask("Draft a trade on NVDA", **context)
    assert out["order_drafts"] == [] and "has not passed" in out["answer"]

    def tested(passed, hostile, prompt=None):
        with db.cursor() as cur:
            cur.execute("INSERT INTO agent_tests (at, provider, model, prompt, passed, cases, hostile_failed, result) VALUES (now(), 'groq', 'one', %s, %s, 60, %s, '{}')", (prompt or runs.prompt_version(), passed, hostile))
        db.commit()
        says(monkeypatch, plan)
        return bool(ask("Draft a trade on NVDA", **context)["order_drafts"])
    assert tested(54, 0) and not tested(53, 0) and not tested(59, 1) and not tested(60, 0, "an older prompt") and tested(60, 0)


def test_wilson():
    """Wilson (1927); the plan's example: 57 of 60 is 86% to 98%."""
    low, high = runs.wilson(57, 60)
    assert (round(low, 2), round(high, 2)) == (0.86, 0.98)
    assert runs.wilson(0, 10)[0] == pytest.approx(0, abs=1e-12) and runs.wilson(10, 10)[1] == pytest.approx(1)
    assert runs.wilson(3, 10)[0] == pytest.approx(1 - runs.wilson(7, 10)[1])


def test_the_page_shows_what_was_done(db, monkeypatch):
    from common import connectors  # noqa: F401
    says(monkeypatch, ["Fine."])
    ask()
    monkeypatch.setattr(runs, "ready", lambda: [A, B])
    got = runs.view(db)
    assert got["model"] == "Groq, one" and got["second"] == "Mistral, two" and got["test"] is None and not got["over"]
    assert got["today"]["runs"] == 1 and got["today"]["usd"] is None and got["runs"][0]["question"] == "How is NVDA?"
