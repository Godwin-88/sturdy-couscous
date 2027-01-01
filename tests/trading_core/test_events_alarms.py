"""Plan OER2, OER3, OER4 and GFR2: what is recorded, when it is a problem, and who is told."""

import dataclasses
import json
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest
from common import events
from db_roles import as_admin
from fastapi.testclient import TestClient
from test_executor import NOW, RecordingBroker, intent, quotes_fn, run

from trading import alarms, health, market, promises
from trading.executor import Executor

pytestmark = pytest.mark.usefixtures("compared")
OPEN = datetime(2026, 12, 30, 14, 30, tzinfo=timezone.utc)  # a Wednesday, 9:30 in New York
SUNDAY = datetime(2026, 12, 27, 3, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def clean(db, monkeypatch):
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE system_events, system_event_days, alarms, alarm_messages, agent_cycle_audit RESTART IDENTITY CASCADE")
    db.commit()
    alarms._first.clear()
    alarms._no_database.update(since=0.0, told=0.0)
    for name in ("trading.health", "agent.trading.health"):
        if name in sys.modules:
            sys.modules[name]._kept.clear()
    monkeypatch.setattr(health, "disk", lambda: 0.4)
    monkeypatch.setattr(health, "_backup", lambda conn: {"id": "backup", "ok": True, "says": ""})
    monkeypatch.setattr(alarms, "_brokers", lambda: [])
    yield
    events.flush()


def rows(db, sql, *a):
    events.flush()
    db.rollback()
    with db.cursor() as cur:
        cur.execute(sql, a)
        return cur.fetchall()


def put(db, at, name="cycle", outcome="ok", ms=1000.0, reason=None, **body):
    with db.cursor() as cur:
        cur.execute("INSERT INTO system_events (at, trace_id, span_id, service, name, duration_ms, outcome, reason, cause, body) "
                    "VALUES (%s, md5(random()::text), 's', 'agent', %s, %s, %s, %s, %s, %s)", (at, name, ms, outcome, reason, reason, json.dumps(body)))
        if name == "cycle":
            cur.execute("INSERT INTO agent_cycle_audit (cycle_id, timestamp, outcome) VALUES (gen_random_uuid(), NOW(), %s)", (outcome,))


# ── Events ───────────────────────────────────────────────────────────────────

def test_one_identity_leads_from_an_order_to_its_price_and_its_gate(db):
    plain = quotes_fn()

    async def named(need):
        return {s: dataclasses.replace(q, source="alpaca") for s, q in (await plain(need)).items()}

    ex = Executor(broker=RecordingBroker(), quote_fn=named, mode="paper", clock=lambda: NOW, evidence=None)
    cycle = "0b0e7a52-6d3c-4c55-9a06-2f1f4be3a111"
    with events.trace(cycle):
        res = run(ex.submit(intent(cycle=cycle)))
    got = rows(db, "SELECT name, outcome, span_id, parent_id, body FROM system_events WHERE trace_id = %s ORDER BY id", cycle.replace("-", ""))
    names = [r[0] for r in got]
    assert {"quotes", "gate", "broker", "fill", "order"} <= set(names) and names[-1] == "order"
    order = got[-1]
    assert order[4]["client_order_id"] == res.client_order_id and order[3] is None
    assert all(r[3] == order[2] for r in got if r[0] in ("quotes", "gate", "broker", "fill"))
    gate = next(r for r in got if r[0] == "gate")[4]
    assert gate["price"] > 0 and gate["price_source"] == "alpaca" and gate["price_age_s"] >= 0 and gate["engine_version"]


def test_many_refusals_with_one_cause_are_one_line(db):
    ex = Executor(broker=RecordingBroker(), quote_fn=quotes_fn(), mode="paper", clock=lambda: NOW, evidence=None)

    async def none(_):
        return {}

    ex._quote_fn = none
    for n, sym in enumerate(["SPY", "QQQ", "GLD", "XLF"]):
        assert run(ex.submit(intent(symbol=sym, n=n))).state == "risk_rejected"
    assert len(rows(db, "SELECT cause, count(*) FROM system_events WHERE name = 'gate' AND outcome = 'refused' GROUP BY 1")) == 1
    assert rows(db, "SELECT count(*) FROM system_events WHERE name = 'quotes' AND outcome = 'unknown'") == [(4,)]


@pytest.mark.parametrize("text", ["GET https://x.io/v1?api_key=PKABCDEFGH12345678 failed", "Bearer sk-ant-abc123def456ghi789",
                                  "postgresql://ga_app:hunter2hunter2@db/x", "token: abcd1234efgh", "x" * 40])
def test_a_key_never_reaches_the_table(db, text):
    with events.span("order", password="hunter2hunter2", api_key="PKABCDEFGH12345678", symbol=text, venue="alpaca") as ev:
        ev.failed(text)
    reason, body = rows(db, "SELECT reason, body FROM system_events")[0]
    assert set(body) == {"symbol", "venue"}
    for secret in ("hunter2hunter2", "PKABCDEFGH12345678", "sk-ant-abc123def456ghi789", "abcd1234efgh", "x" * 40):
        assert secret not in reason + json.dumps(body)


def test_ids_are_kept_whole():
    coid = "0b0e7a52-6d3c-4c55-9a06-2f1f4be3a111:SPY:0"
    assert events.clean(coid) == coid


def test_a_failure_to_record_changes_no_order(db, monkeypatch):
    monkeypatch.setattr(events, "_write", lambda rows: 1 / 0)
    monkeypatch.setattr(events.Span, "row", lambda self: 1 / 0)
    ex = Executor(broker=RecordingBroker(), quote_fn=quotes_fn(), mode="paper", clock=lambda: NOW, evidence=None)
    t = time.perf_counter()
    assert run(ex.submit(intent())).state == "filled"
    assert time.perf_counter() - t < 5


def test_an_exception_is_recorded_and_still_raised(db):
    with pytest.raises(ValueError):
        with events.span("regime"):
            raise ValueError("no prices")
    assert rows(db, "SELECT outcome, reason FROM system_events") == [("failed", "ValueError: no prices")]


def test_recording_costs_little(db):
    """Under 2% of a cycle: a cycle has about 100 steps and takes over 10 s, so 2 ms for each step is the limit."""
    n = 500
    t = time.perf_counter()
    for i in range(n):
        with events.span("gate", symbol="SPY", price=500.0 + i):
            pass
    assert (time.perf_counter() - t) / n < 0.002
    assert events.flush(10) and rows(db, "SELECT count(*) FROM system_events") == [(n,)]


def test_after_90_days_totals_remain(db):
    now = datetime.now(timezone.utc)
    for d in (1, 100, 100, 101):
        put(db, now - timedelta(days=d), name="gate", ms=10.0)
    with db.cursor() as cur:  # with the platform's own rights
        cur.execute("SELECT tidy_system_events()")
        assert cur.fetchone()[0] == 3
        cur.execute("SELECT sum(n), sum(total_ms), count(*) FROM system_event_days")
        assert cur.fetchone() == (3, 30.0, 2)
        cur.execute("SELECT count(*) FROM system_events")
        assert cur.fetchone() == (1,)


# ── How a cycle ended ────────────────────────────────────────────────────────

def orchestrator(monkeypatch, audit, prices=None):
    import orchestrator as o

    me = o.Orchestrator.__new__(o.Orchestrator)
    me._tick = 0

    async def cycle(cycle_id):
        if isinstance(audit, Exception):
            raise audit
        return {"steps": [], **audit}

    me._cycle = cycle
    monkeypatch.setattr(market, "problem", lambda now: prices)
    return o, me


@pytest.mark.parametrize("audit, prices, outcome, error", [
    ({}, None, "ok", None),
    ({}, "SPY: last price is 5 sessions old", "unknown", "SPY: last price is 5 sessions old"),
    ({"error": "regime: no data"}, None, "failed", "regime: no data"),
    ({"steps": [{"agent": "Agency", "status": "failed", "error": "store down"}]}, None, "failed", "Agency: store down"),
    ({"steps": [{"agent": "HedgeAgent", "status": "failed", "error": "advice only"}]}, None, "ok", None),
])
def test_a_cycle_says_how_it_ended(db, monkeypatch, audit, prices, outcome, error):
    o, me = orchestrator(monkeypatch, audit, prices)
    count = {k: o.LOOP_COUNTER.labels(k)._value.get() for k in ("ok", "failed", "unknown")}
    run(me.run_cycle())
    assert rows(db, "SELECT outcome, error FROM agent_cycle_audit") == [(outcome, error)]
    assert rows(db, "SELECT outcome, reason FROM system_events WHERE name = 'cycle'") == [(outcome, error)]
    grown = {k: o.LOOP_COUNTER.labels(k)._value.get() - v for k, v in count.items()}
    assert grown == {**dict.fromkeys(("ok", "failed", "unknown"), 0), outcome: 1}


# ── Promises ─────────────────────────────────────────────────────────────────

def test_the_books_example():
    """Observability Engineering ch. 13: 99% of 43,800 events in 30 days; 285 failed in 26 days, then 130 a day."""
    allowed = promises.budget(0.99, 43_800)
    assert allowed == pytest.approx(438) and 1 - 285 / allowed == pytest.approx(0.349, abs=5e-4)
    assert promises.time_left(allowed, 285, 130) == pytest.approx(1.18, abs=0.01)
    assert promises.budget(0.99, 78 * 21) == pytest.approx(16.38)


def test_30_december_gives_one_urgent_alarm_at_the_fourth_failed_cycle(db):
    """The day the plan was written about: every cycle failed. One alarm, one message, not one for each cycle."""
    sent = []
    for k in range(14):
        at = OPEN + timedelta(minutes=5 * k, seconds=30)
        put(db, at, outcome="failed", reason="no quote")
        db.commit()
        alarms.watch((at + timedelta(seconds=20)).timestamp(), send=lambda s, t: sent.append((k + 1, s, t)))
    assert [n for n, *_ in sent] == [4] and "URGENT" in sent[0][1] and "no quote" in sent[0][2]
    assert rows(db, "SELECT code, urgent, closed_at IS NULL FROM alarms") == [("cycles", True, True)]


def test_three_failures_in_a_day_say_nothing_and_four_are_an_ordinary_alarm(db):
    for k in range(4):
        at = OPEN + timedelta(minutes=80 * k + 5)
        put(db, at, outcome="failed")
        put(db, at + timedelta(minutes=1))
        db.commit()
        alarms.watch((at + timedelta(minutes=2)).timestamp(), send=lambda *_: None)
        assert rows(db, "SELECT count(*) FROM alarms") == [(1 if k == 3 else 0,)]
    assert rows(db, "SELECT urgent FROM alarms") == [(False,)]


def test_only_market_hours_count_and_few_events_show_no_percentage(db):
    put(db, OPEN - timedelta(hours=1), outcome="failed")
    put(db, OPEN + timedelta(days=2), outcome="failed")  # New Year
    for i in range(99):
        put(db, OPEN + timedelta(minutes=i))
    m = promises.measure(db, (OPEN + timedelta(days=2, hours=1)).timestamp())[0]
    assert (m["events"], m["failed"], m["kept"]) == (99, 0, None)
    put(db, OPEN + timedelta(minutes=100))
    assert promises.measure(db, (OPEN + timedelta(hours=3)).timestamp())[0]["kept"] == 1.0


@pytest.mark.parametrize("name, good, bad", [
    ("quotes", {"step": "order"}, {"step": "order", "_outcome": "unknown"}),
    ("comparison", {"_outcome": "failed"}, {"_outcome": "unknown"}),   # a difference is known; only not knowing breaks the promise
    ("broker", {"state": "broker_rejected", "_outcome": "failed"}, {"state": "submitted", "_ms": 6000.0}),
    ("fill", {"_ms": 59_000.0}, {"_ms": 61_000.0})])
def test_what_breaks_each_promise(db, name, good, bad):
    for i, b in enumerate((good, bad)):
        b = dict(b)
        put(db, OPEN + timedelta(minutes=i), name=name, outcome=b.pop("_outcome", "ok"), ms=b.pop("_ms", 10.0), **b)
    put(db, OPEN, name="quotes", outcome="unknown", step="valuation")  # not an order's
    m = {p["code"]: p for p in promises.measure(db, (OPEN + timedelta(hours=1)).timestamp())}
    code = {"broker": "answers", "fill": "fills"}.get(name, name)
    assert (m[code]["events"], m[code]["failed"]) == (2, 1)


# ── Alarms: every rule once, as in a drill ───────────────────────────────────

def drill(db, at, monkeypatch, code):
    if code == "kill_switch":
        with db.cursor() as cur:
            cur.execute("UPDATE trading_controls SET kill_switch = TRUE, kill_switch_reason = 'reconciliation break: SPY (100 vs 90)'")
    elif code == "backup":
        monkeypatch.setattr(health, "_backup", lambda conn: {"ok": False, "says": "the last restore test failed"})
        monkeypatch.setitem(alarms.GRACE_S, "backup", 0.0)
    elif code == "disk":
        monkeypatch.setattr(health, "disk", lambda: 0.85)
    elif code == "agent":
        with db.cursor() as cur:
            cur.execute("INSERT INTO agent_cycle_audit (cycle_id, timestamp) VALUES (gen_random_uuid(), NOW() - INTERVAL '20 minutes')")
    elif code == "broker":
        monkeypatch.setattr(alarms, "_brokers", lambda: ["alpaca"])
        monkeypatch.setattr(alarms.comparison, "status", lambda *a: [{"problem": "not compared with alpaca since 14:05"}])
    elif code in ("risk_model", "expiry"):
        alarms.cases.note(db, code, "SPY: 100 contracts", "/operate/cases", at.timestamp(), urgent=True, evidence={"charge": 1.5}) if code == "expiry" else \
            alarms.cases.note(db, code, "Losses were larger than the risk figure", "/operate/cases", at.timestamp(), urgent=True, evidence={"charge": 1.5})
    else:
        name = {"answers": "broker", "fills": "fill"}.get(code, code.rstrip("s") if code == "cycles" else code)
        for i in range(4):
            put(db, at - timedelta(minutes=9 - i), name=name, outcome="unknown", reason="no answer", state="unknown", step="order")
    db.commit()


RULES = ["kill_switch", "backup", "disk", "risk_model", "expiry", "agent", "broker", "cycles", "quotes", "comparison", "answers", "fills"]


@pytest.mark.parametrize("code", RULES)
@pytest.mark.parametrize("when, is_open", [(OPEN + timedelta(hours=1), True), (datetime(2026, 12, 25, 16, tzinfo=timezone.utc), False)])
def test_every_rule_fires_once_and_on_a_holiday_only_four(db, monkeypatch, code, when, is_open):
    if code != "agent":
        put(db, when - timedelta(minutes=30))
    drill(db, when, monkeypatch, code)
    sent = []
    for m in (0, 1, 2):
        alarms.watch((when + timedelta(minutes=m)).timestamp(), send=lambda s, t: sent.append((s, t)))
    expected = is_open or code in alarms.ALWAYS
    assert rows(db, "SELECT code FROM alarms") == ([(code,)] if expected else [])
    assert len(sent) == int(expected)
    if sent:
        assert "Since 2026-" in sent[0][1] and "http" in sent[0][1]
        assert "100" not in sent[0][1] and "SPY" not in sent[0][1]  # no position in a message


def test_again_after_four_hours_and_once_when_it_is_over(db):
    sent = []
    send = lambda s, t: sent.append(s)  # noqa: E731
    with db.cursor() as cur:
        cur.execute("UPDATE trading_controls SET kill_switch = TRUE")
    db.commit()
    night = SUNDAY
    for m in (0, 60, 239, 241):
        alarms.watch((night + timedelta(minutes=m)).timestamp(), send)
    assert len(sent) == 2
    with db.cursor() as cur:
        cur.execute("UPDATE trading_controls SET kill_switch = FALSE")
    db.commit()
    for m in (250, 251):
        alarms.watch((night + timedelta(minutes=m)).timestamp(), send)
    assert len(sent) == 3 and "over" in sent[-1]


def test_a_message_that_did_not_leave_is_tried_again(db):
    def broken(*_):
        raise OSError("no network, password hunter2")

    with db.cursor() as cur:
        cur.execute("UPDATE trading_controls SET kill_switch = TRUE")
    db.commit()
    night, sent = SUNDAY, []
    alarms.watch(night.timestamp(), broken)
    assert rows(db, "SELECT sent, error FROM alarm_messages") == [(False, "not sent (OSError)")]
    alarms.watch((night + timedelta(minutes=5)).timestamp(), lambda *a: sent.append(a))
    assert not sent
    alarms.watch((night + timedelta(minutes=11)).timestamp(), lambda *a: sent.append(a))
    assert len(sent) == 1 and "URGENT" in sent[0][0]


def test_without_an_account_the_alarm_is_still_on_the_screen(db, monkeypatch):
    monkeypatch.setattr(alarms, "configured", lambda _: False)
    with db.cursor() as cur:
        cur.execute("UPDATE trading_controls SET kill_switch = TRUE")
    db.commit()
    assert alarms.watch(OPEN.timestamp()) == 0
    assert rows(db, "SELECT error FROM alarm_messages") == [("no e-mail account is set up",)]


def test_all_is_well_comes_once_after_each_session(db):
    sent = []
    put(db, OPEN + timedelta(hours=1), in_session=True)
    db.commit()
    close = OPEN + timedelta(hours=6, minutes=30)
    for m in (5, 16, 17, 60):
        alarms.watch((close + timedelta(minutes=m)).timestamp(), send=lambda s, t: sent.append((s, t)))
    assert [s for s, _ in sent] == ["GraphAlpha: all is well"] and "1 cycles, 0 failed" in sent[0][1]
    alarms.watch(datetime(2026, 12, 25, 22, tzinfo=timezone.utc).timestamp(), send=lambda s, t: sent.append((s, t)))
    assert len(sent) == 1  # a holiday has no session


def test_a_database_that_does_not_answer_is_told_without_it(monkeypatch, db):
    def down(*a, **k):
        raise ConnectionError("refused")

    monkeypatch.setattr(alarms, "connect", down)
    sent, t = [], OPEN.timestamp()
    for s in (0, 60, 200, 260, 4 * 3600 + 201):
        alarms.watch(t + s, send=lambda a, b: sent.append(a))
    assert len(sent) == 2 and "database" in sent[0]


def test_email_is_encrypted_and_its_errors_carry_no_password(monkeypatch):
    log = []

    class Smtp:
        def __init__(self, host, port, timeout):
            log.append((host, port))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context):
            assert context.check_hostname and context.verify_mode
            log.append("tls")

        def login(self, u, p):
            log.append((u, p))

        def send_message(self, m):
            log.append(m)

    monkeypatch.setattr(alarms.smtplib, "SMTP", Smtp)
    v = {"to": "me@example.com", "server": "smtp.gmail.com:587", "account": "me@example.com", "password": "abcd efgh ijkl mnop"}
    alarms.send_email("a\nBcc: other@example.com", "text", v)
    assert log[:3] == [("smtp.gmail.com", 587), "tls", ("me@example.com", "abcdefghijklmnop")]
    assert log[3]["To"] == "me@example.com" and log[3]["Bcc"] is None
    assert alarms._why(alarms.smtplib.SMTPAuthenticationError(535, b"bad abcd efgh")) == "the e-mail account refused the password"


# ── Health ───────────────────────────────────────────────────────────────────

GOOD = {"database": True, "agent": True, "broker": True, "engine": True, "backup": True, "news": True, "prices": True, "messages": True, "graph": True, "theory": True, "disk": True}


@pytest.fixture
def well(db, monkeypatch):
    put(db, datetime.now(timezone.utc))
    health.news.heard(db, "ft", datetime.now(timezone.utc), True, None)
    db.commit()
    monkeypatch.setattr(health, "_theory", lambda *_: health._part("theory", "Theory search", True, "finds the page"))
    for name in ("_redis", "_graph"):
        monkeypatch.setattr(health, name, lambda: None)
    monkeypatch.setattr(market, "problem", lambda now: None)


def seen():
    return {p["id"]: p["ok"] for p in health.parts()}


def test_each_stopped_part_changes_only_its_own_line(db, well, monkeypatch):
    assert seen() == GOOD

    def down():
        raise ConnectionError("refused")

    for id, change in {"messages": ("_redis", down), "graph": ("_graph", down), "disk": ("disk", lambda: 0.9)}.items():
        with monkeypatch.context() as m:
            m.setattr(health, *change)
            assert seen() == {**GOOD, id: False}
    with monkeypatch.context() as m:
        m.setattr(market, "problem", lambda now: "SPY: no price history")
        health._kept.clear()
        assert seen() == {**GOOD, "prices": False}
    health._kept.clear()
    with monkeypatch.context() as m:
        m.setattr(health, "connect", lambda *a: 1 / 0)
        assert seen() == {**GOOD, "database": False, **dict.fromkeys(("agent", "broker", "engine", "backup", "news"))}


def test_the_questions_themselves_are_right(monkeypatch):
    """Against a port where nobody listens the error is about the connection, not about our call."""
    for k in ("NEO4J_HOST", "REDIS_HOST"):
        monkeypatch.setenv(k, "127.0.0.1")
    for k in ("NEO4J_PORT", "REDIS_PORT"):
        monkeypatch.setenv(k, "1")
    for ask in (health._graph, health._redis):
        with pytest.raises(Exception) as e:
            ask()
        assert "nect" in str(e.value) or "vailable" in type(e.value).__name__, repr(e.value)


def test_a_silent_agent_and_an_old_engine_are_named(db, well):
    with db.cursor() as cur:
        cur.execute("UPDATE agent_cycle_audit SET timestamp = NOW() - INTERVAL '16 minutes'")
    db.commit()
    assert seen() == {**GOOD, "agent": False}
    with db.cursor() as cur:
        cur.execute("INSERT INTO agent_cycle_audit (cycle_id, outcome) VALUES ('0b0e7a52-6d3c-4c55-9a06-2f1f4be3a111', 'ok')")
        cur.execute("INSERT INTO system_events (at, trace_id, span_id, service, name, outcome, body) VALUES (NOW(), "
                    "'0b0e7a526d3c4c559a062f1f4be3a111', 's', 'agent', 'cycle', 'ok', '{\"engine_version\": \"0.0.1\", \"engine_build\": \"x\"}')")
    db.commit()
    assert seen() == {**GOOD, "engine": False}


def test_the_api_says_no_and_names_its_trace(db, monkeypatch):
    monkeypatch.setenv("ALARMS", "off")
    monkeypatch.setenv("TRADING_ADMIN_KEYS", "k1")
    import main
    from agent.trading import health as h

    monkeypatch.setattr(h, "parts", lambda: [{"id": "database", "name": "Database", "ok": False, "says": "", "age_s": None, "link": ""}])
    c = TestClient(main.app)
    assert c.get("/health").status_code == c.get("/health/live").status_code == 200
    assert c.get("/health/ready").status_code == 503
    assert c.get("/operate/health").json()["promises"] is None
    r = c.post("/trading/kill-switch", json={"on": True, "reason": "x"})
    assert r.status_code == 401
    got = rows(db, "SELECT trace_id, outcome, body FROM system_events WHERE name = 'request'")
    assert [(g[0], g[1], g[2]["status"]) for g in got] == [(r.headers["x-trace-id"], "refused", 401)]
    assert c.get(f"/operate/traces/{r.headers['x-trace-id']}").json()[0]["name"] == "request"
    assert c.get("/operate/traces/none").status_code == 404
    assert c.post("/operate/alarms/test").status_code == 401
    assert c.get("/operate/causes").json()[0]["n"] >= 1 and c.get("/operate/events", params={"outcome": "refused"}).json()
    with db.cursor() as cur:
        cur.execute("INSERT INTO alarms (code, urgent, what, link) VALUES ('disk', FALSE, 'The disk is 85% full', '/operate/health') RETURNING id")
        i = cur.fetchone()[0]
    db.commit()
    assert c.get("/operate/alarms").json()["alarms"][0]["code"] == "disk"
    assert c.get(f"/operate/alarms/{i}").json()["messages"] == [] and c.get("/operate/alarms/999").status_code == 404
