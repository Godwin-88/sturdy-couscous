"""Research, Ideas: the record cannot be fitted to its result, and the next step follows from it."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.trading import ideas, oms
from psycopg2.extras import Json

TEXT = {"symbol": "spy", "view": "up", "claim": "SPY ends higher in 20 days", "why": "It has trended", "refute": "A close below 90", "sessions": 20, "stop": 90, "target": 120}


@pytest.fixture
def api(db, monkeypatch):
    from routes.ideas import router
    monkeypatch.setattr(ideas, "_last_price", lambda names, now: {n: 100.0 for n in names})
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def new(api, **kw):
    r = api.post("/ideas", json={**TEXT, **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def see(api, i):
    return api.get(f"/ideas/{i}").json()


def order(db, side="buy", qty=2.0, price=100.0, fee=0.5, symbol="SPY", ac="equity", to="filled", **payload):
    coid = f"manual-{uuid.uuid4().hex[:8]}"
    oms.create_order(db, oms.NewOrder(coid, "manual", symbol, side, qty, ac, payload={"thesis": "bet", **payload}))
    if to == "filled":
        oms.transition(db, coid, "accepted")
        oms.transition(db, coid, "submitted")
        oms.record_fill(db, coid, "f1", qty, price, fee)
    elif to != "proposed":
        oms.transition(db, coid, to)
    db.commit()
    return coid


def run(db, state="done", made=None, word="Not proven"):
    rid = str(uuid.uuid4())
    with db.cursor() as cur:
        cur.execute("INSERT INTO backtest_runs (run_id, name, state, spec, start_date, end_date, result, created_at) VALUES (%s, 'T', %s, %s, '2020-01-01', '2024-01-01', %s, %s)",
                    (rid, state, Json({"names": ["SPY"]}), Json({"verdict": {"word": word, "tone": "warn", "says": "2 checks are against it."}}) if state == "done" else None, made or datetime.now(timezone.utc)))
    db.commit()
    return rid


def put(api, i, kind, ref, code=200):
    r = api.post(f"/ideas/{i}/steps", json={"kind": kind, "ref": ref})
    assert r.status_code == code, r.text
    return r


def test_the_whole_way_from_sentence_to_lesson(api, db):
    assert api.get("/ideas/next").json()["idea"] is None
    i = new(api)
    assert see(api, i)["symbol"] == "SPY" and see(api, i)["next"]["do"] == "test"
    put(api, i, "test", run(db))
    x = see(api, i)
    assert x["next"]["do"] == "decide" and "Not proven" in x["next"]["why"]
    put(api, i, "order", order(db))
    x = see(api, i)
    assert x["next"]["do"] == "hold" and x["next"]["wait"] and x["book"]["held"] == [{"symbol": "SPY", "quantity": 2.0}]
    assert x["book"]["result"] is None and "price" in x["book"]["why"]                       # no fresh mark: not known, never 0
    assert api.post(f"/ideas/{i}/close", json={"end": "right", "lesson": "too early"}).status_code == 422
    put(api, i, "order", order(db, "sell", price=110.0))
    x = see(api, i)
    assert x["next"]["do"] == "close" and x["book"]["final"] and x["book"]["result"] == pytest.approx(2 * 10 - 1.0)
    assert api.get("/ideas/next").json()["idea"]["id"] == i
    assert api.post(f"/ideas/{i}/close", json={"end": "right", "lesson": "Patience paid"}).status_code == 200
    got = api.get("/ideas").json()
    assert got["count"] == {"open": 0, "right": 1, "wrong": 0, "unclear": 0, "dropped": 0} and got["ideas"][0]["closed"]["result"] == pytest.approx(19.0)
    assert api.post(f"/ideas/{i}/steps", json={"kind": "note", "text": "more"}).status_code == 422       # finished is finished


def test_the_text_stands_once_something_rests_on_it(api, db):
    i = new(api)
    assert api.put(f"/ideas/{i}", json={**TEXT, "claim": "SPY ends lower", "view": "down", "stop": 120, "target": 90}).status_code == 200
    assert see(api, i)["claim"] == "SPY ends lower"
    put(api, i, "order", order(db))
    assert api.put(f"/ideas/{i}", json=TEXT).status_code == 422
    with db.cursor() as cur, pytest.raises(Exception, match="permission denied"):            # not by the platform's login either
        cur.execute("UPDATE idea_steps SET body = '{}'")
    db.rollback()


def test_an_order_from_before_the_idea_is_no_evidence(api, db):
    early, old = order(db), run(db, made=datetime.now(timezone.utc) - timedelta(days=3))
    i = new(api)
    assert "before the idea" in put(api, i, "order", early, 422).text
    assert early not in [o["id"] for o in see(api, i)["candidates"]["orders"]]
    put(api, i, "test", old)
    x = see(api, i)
    assert x["tests"][0]["before"] and x["next"]["do"] == "test" and not x["fixed"]


def test_an_order_belongs_to_one_idea_of_its_name(api, db):
    a, b, other = new(api), new(api), new(api, symbol="QQQ")
    o = order(db)
    put(api, a, "order", o)
    put(api, a, "order", o)                                                                   # twice is once
    assert len(see(api, a)["orders"]) == 1
    assert "another idea" in put(api, b, "order", o, 422).text
    assert "QQQ" in put(api, other, "order", order(db), 422).text
    put(api, a, "order", "nothing", 404)


def test_options_count_a_hundred_shares_and_belong_to_their_underlying(api, db):
    i, c = new(api), "SPY280121C00100000"
    bought, sold = order(db, symbol=c, ac="option", qty=1, price=3.0, fee=1.0), order(db, "sell", symbol=c, ac="option", qty=1, price=2.0, fee=1.0)
    assert {bought, sold} <= {o["id"] for o in see(api, i)["candidates"]["orders"]}
    put(api, i, "order", bought)
    assert see(api, i)["next"]["do"] == "link" and see(api, i)["book"]["apart"]               # the book is flat, the record is not
    put(api, i, "order", sold)
    assert see(api, i)["book"]["result"] == pytest.approx(-102.0)


def test_open_result_uses_the_exit_price_of_the_book(api, db):
    i = new(api)
    put(api, i, "order", order(db))
    with db.cursor() as cur:
        cur.execute("INSERT INTO position_marks (position_id, symbol, status, price, marked_at) VALUES (1, 'SPY', 'fresh', 103, now())")
    db.commit()
    assert see(api, i)["book"]["result"] == pytest.approx(5.5) and not see(api, i)["book"]["final"]


@pytest.mark.parametrize("price, word", [(89.0, "wrong"), (121.0, "target")])
def test_own_rules_call_for_the_exit(api, db, monkeypatch, price, word):
    i = new(api)
    put(api, i, "order", order(db))
    monkeypatch.setattr(ideas, "_last_price", lambda names, now: {n: price for n in names})
    x = see(api, i)["next"]
    assert x["do"] == "sell" and word in x["why"] and x["rank"] == 0


def test_rules_read_the_direction_and_the_clock():
    c = {"symbol": "X", "view": "down", "stop": 110.0, "target": 90.0, "sessions": 5}
    assert "wrong" in ideas.rule_reached(c, 110.0, 1) and "target" in ideas.rule_reached(c, 90.0, 1)
    assert ideas.rule_reached(c, 100.0, 4) is None and "5 trading days" in ideas.rule_reached(c, None, 5)


def test_orders_that_wait_or_failed_come_with_their_step(api, db):
    i = new(api)
    o = order(db, to="pending_approval", win_prob=0.61, rationale="the platform likes it")
    put(api, i, "order", o)
    x = see(api, i)
    assert x["next"]["do"] == "approve" and "0.61" not in str(x) and "likes it" not in str(x)  # the own estimate comes first
    oms.transition(db, o, "declined")
    db.commit()
    assert see(api, i)["next"]["do"] == "refused"
    assert api.post(f"/ideas/{i}/close", json={"end": "right", "lesson": "never bought"}).status_code == 422
    assert api.post(f"/ideas/{i}/close", json={"end": "dropped", "lesson": "never bought"}).status_code == 200


@pytest.mark.parametrize("bad", [{"stop": 130}, {"claim": " "}, {"sessions": 0}, {"symbol": "a b"}, {"view": "other"}, {"stop": -1}, {"target": "nan"}])
def test_a_text_that_cannot_be_checked_is_refused(api, bad):
    assert api.post("/ideas", json={**TEXT, **bad}).status_code == 422


def test_unknown_ideas(api):
    assert api.get("/ideas/new").status_code == 404 and api.get(f"/ideas/{uuid.uuid4()}").status_code == 404
