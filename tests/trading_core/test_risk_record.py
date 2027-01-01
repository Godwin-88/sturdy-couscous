"""The risk figure is written down before each session and scored after it; a problem stays a case until someone closes it."""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import psycopg2
import pytest
from db_roles import as_admin

from trading import alarms, cases, controls, gate, market, scores
from trading.quant import gateway

NY = ZoneInfo("America/New_York")


def at(day, hour, minute=0):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=NY).timestamp()


MON, TUE, WED = date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 18)


def worth(conn, nav, when, reason="mark", flow=0):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO portfolio_state (cash_balance, nav, reason, flow, updated_at) VALUES (%s,%s,%s,%s,to_timestamp(%s))", (nav, nav, reason, flow, when))
    conn.commit()


def view(charge=1.0, **over):
    risk = {"var": {"plain": 900.0, "scaled": 1000.0}, "because": "its history at today's volatility", "var_es": 950.0, "es": 1100.0, "simulated": None, "events": 0.0}
    return {"positions": [{}], "worth": 100_000.0, "unknown": [], "var": 1000.0 * charge, "charge": charge, "confidence": 0.99, "risk": risk, **over}


@pytest.fixture
def book(monkeypatch):
    from trading import book_view
    got = {"v": view()}
    monkeypatch.setattr(book_view, "view", lambda now: got["v"])
    return got


def rows(conn, sql, *a):
    with conn.cursor() as cur:
        cur.execute(sql, a)
        out = cur.fetchall()
    conn.commit()
    return out


def test_a_forecast_is_made_between_two_sessions_and_only_once(db, book):
    assert scores.forecast(at(MON, 12)) is None                       # the day has begun
    book["v"] = view(unknown=["SPY: no price"])
    assert "no price" in scores.forecast(at(MON, 21))
    book["v"] = view(charge=1.5)
    assert scores.forecast(at(MON, 21)) == f"risk forecast for {TUE}"
    assert scores.forecast(at(TUE, 8)) is None
    # The figure is scored as the model gave it, not with the raised charge.
    assert rows(db, "SELECT session, var, es FROM risk_forecasts") == [(TUE, 1000.0, 1100.0)]
    book["v"] = view(positions=[])
    assert scores.forecast(at(TUE, 21)) is None


def test_the_result_is_our_own_change_without_money_put_in(db, book):
    scores.forecast(at(MON, 21))
    worth(db, 99_000, at(TUE, 11))
    worth(db, 104_000, at(TUE, 12), "flow", 5_000)
    assert scores.results(at(TUE, 15)) == 0                           # not over yet
    worth(db, 103_500, at(TUE, 15, 50))
    worth(db, 1, at(TUE, 16, 1), "unknown")
    worth(db, 103_200, at(TUE, 16, 5))
    worth(db, 90_000, at(TUE, 18))                                    # later marks are not the close
    assert scores.results(at(TUE, 21)) == 1 and scores.results(at(TUE, 21)) == 0
    assert rows(db, "SELECT loss, flow, traded FROM risk_results") == [(1_800.0, 5_000, False)]
    got = scores.judge(db, at(TUE, 21))
    assert got["verdict"] == "short" and got["breaks"] == 1           # one day is never "passed"


def test_a_day_without_a_value_is_not_scored(db, book):
    scores.forecast(at(MON, 21))
    worth(db, 99_000, at(WED, 11))                                    # the computer was off all Tuesday evening
    assert scores.results(at(WED, 21)) == 0 and scores.record(db)[0]["loss"] is None


def fill_record(conn, breaks, n=250, end=MON):
    s = market._sessions()
    for i in range(n):
        day = s.add(end, i - n + 1)
        lost = 2_000 if i >= n - breaks else -100
        with conn.cursor() as cur:
            cur.execute("INSERT INTO risk_forecasts (session, made_at, worth, var, confidence, var_es, es, parts, engine_version) VALUES (%s, %s, 1e5, 1000, .99, 950, 1100, '{}', 'x') RETURNING id", (day, day))
            cur.execute("INSERT INTO risk_results VALUES (%s, %s, 1e5, 0, %s, FALSE)", (cur.fetchone()[0], day, lost))
    conn.commit()


def test_too_many_breaks_raise_the_charge_until_a_person_closes_the_case(db):
    assert scores.charge(db) == 1.0
    fill_record(db, 6)
    assert scores.judge(db, at(MON, 21))["verdict"] == "watch" and scores.charge(db) == 1.0
    with as_admin(db), db.cursor() as cur:                            # the platform itself cannot rewrite a result
        cur.execute("UPDATE risk_results SET loss = 2000 WHERE forecast_id IN (SELECT id FROM risk_forecasts ORDER BY session DESC LIMIT 11)")
    assert scores.judge(db, at(MON, 21))["verdict"] == "bad" and scores.charge(db) == 1.5
    db.commit()
    c = cases.open_case(db, "risk_model")
    assert c["urgent"] and c["times"] == 1
    # The gate charges it, writes it down, and the decision replays.
    now = at(TUE, 12)
    o = gateway.OrderProposal(gateway.equity("SPY"), "buy", 10)
    q = {"SPY": gateway.Quote(499.9, 500.1, now)}
    d = gate.check(db, o, q, client_order_id="r1", now=now)
    db.commit()
    with db.cursor() as cur:
        cur.execute("SELECT id, request FROM risk_decisions ORDER BY id DESC LIMIT 1")
        did, req = cur.fetchone()
    assert req["context"]["charge"] == 1.5 and req["context"]["rules"] == 6 and gate.replay(db, did)["identical"]
    raised = next(x for x in d.checks if x.name == "var_budget")
    assert "too low" in raised.detail
    # It closes only with a reason; the same record does not open it again, a new break does.
    with pytest.raises(ValueError):
        cases.close(db, c["id"], "me", "  ", now)
    cases.close(db, c["id"], "me", "Checked: one wild fortnight", now)
    db.commit()
    assert scores.charge(db) == 1.0
    scores.judge(db, now)
    assert cases.open_case(db, "risk_model") is None
    with db.cursor() as cur:
        cur.execute("INSERT INTO risk_forecasts (session, made_at, worth, var, confidence, var_es, es, parts, engine_version) VALUES (%s, %s, 1e5, 1000, .99, 950, 1100, '{}', 'x') RETURNING id", (TUE, MON))
        cur.execute("INSERT INTO risk_results VALUES (%s, %s, 1e5, 0, 3000, FALSE)", (cur.fetchone()[0], TUE))
    scores.judge(db, at(TUE, 21))
    assert scores.charge(db) == 1.5
    with pytest.raises(psycopg2.errors.CheckViolation), db.cursor() as cur:
        cur.execute("UPDATE risk_cases SET closed_at = NOW()")


def test_one_case_for_one_problem_however_often_it_returns(db, monkeypatch):
    now = at(TUE, 20)
    monkeypatch.setattr(alarms.health, "_backup", lambda conn: {"ok": True, "says": ""})
    monkeypatch.setattr(alarms.health, "disk", lambda: 0.1)
    controls.set_kill_switch(db, True, "test: by hand", "me")
    alarms.update(db, now)
    alarms.update(db, now + 60)
    controls.set_kill_switch(db, False, None, "me")
    alarms.update(db, now + 120)
    assert rows(db, "SELECT count(*) FROM alarms WHERE closed_at IS NULL") == [(0,)]
    c = cases.open_case(db, "kill_switch")
    assert c["times"] == 1 and "kill switch" in c["what"]                 # the alarm is over, the case is not
    controls.set_kill_switch(db, True, "test: again", "me")
    alarms.update(db, now + 9000)
    assert rows(db, "SELECT kind, times FROM risk_cases") == [("kill_switch", 2)]


def test_a_refused_order_names_the_check_its_limit_and_the_figure(db):
    """Plan OER5: without opening a log."""
    import json

    from trading import gate, oms

    checks = [{"name": "spread", "passed": True, "value": 400.0, "limit": 500.0, "detail": "spread 400 bps"}, {"name": "scenario", "passed": False, "value": 0.141, "limit": 0.10, "detail": "$1,832"}]
    oms.create_order(db, oms.NewOrder("life:1", "manual", "SPY", "buy", 1.0, "equity", "market", None, "simulated", "paper", None, {}))
    with db.cursor() as cur:
        cur.execute("INSERT INTO risk_decisions (client_order_id, approved, reason, engine_version, request, decision) VALUES ('life:1', FALSE, 'x', 'x', '{}', %s)", (json.dumps({"checks": checks}),))
        cur.execute("""INSERT INTO system_events (at, trace_id, span_id, parent_id, service, name, duration_ms, outcome, reason, body) VALUES
            (now(), repeat('a', 32), 'o', NULL, 'agent', 'order', 900, 'refused', 'x', '{"client_order_id": "life:1"}'),
            (now() + interval '1 s', repeat('a', 32), 'q', 'o', 'agent', 'quotes', 700, 'ok', NULL, '{"symbols": ["SPY"]}'),
            (now() + interval '2 s', repeat('a', 32), 'g', 'o', 'agent', 'gate', 50, 'refused', 'x', '{"client_order_id": "life:1", "price": 500.0, "price_age_s": 1.5}'),
            (now() + interval '3 s', repeat('a', 32), 'z', 'other', 'agent', 'broker', 50, 'ok', NULL, '{}')""")
    got = gate.deciding(db, "life:1")
    assert (got["name"], got["value"], got["limit"], got["unit"], got["passed"]) == ("scenario", 0.141, 0.10, "share", False)
    steps = oms.order_steps(db, "life:1")
    assert [s["name"] for s in steps] == ["quotes", "gate"] and steps[1]["body"]["price_age_s"] == 1.5
    with db.cursor() as cur:
        cur.execute("INSERT INTO risk_decisions (client_order_id, approved, reason, engine_version, request, decision) VALUES ('life:1', TRUE, 'x', 'x', '{}', %s)", (json.dumps({"checks": checks[:1]}),))
    assert gate.deciding(db, "life:1")["name"] == "spread"
