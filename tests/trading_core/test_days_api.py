"""The pages Days, Journal and Insurance read these answers."""
from datetime import date

import pytest
from agent.trading import days, protection
from fastapi import HTTPException
from routes import trading


def test_days_journal_and_a_note(db):
    with db.cursor() as cur:
        cur.execute("INSERT INTO book_days VALUES ('2026-10-05', now(), 1000000, 1000000, 1), ('2026-10-06', now(), 1000010, 1000010, 1)")
        cur.execute("INSERT INTO day_results (session, symbol, since, underlying, pnl, delta, gamma, vega, theta, income, trades, costs, unexplained) VALUES ('2026-10-06', '', '2026-10-05', '', 10, 0, 0, 0, 0, 10, 0, 0, 0)")
    db.commit()
    got = trading.days_of_the_book()["days"]
    assert [d["session"] for d in got] == ["2026-10-06", "2026-10-05"] and got[0]["pnl"] == 10 and got[1]["first"]
    d = trading.day_of_the_book(date(2026, 10, 6))
    assert d["check"]["adds_up"] and d["total"]["income"] == 10
    trading.note_of_a_day(date(2026, 10, 6), trading.DayNote(note="calm"), "admin:x")
    assert trading.day_of_the_book(date(2026, 10, 6))["notes"][0]["note"] == "calm"
    with pytest.raises(HTTPException) as e:
        trading.day_of_the_book(date(2020, 1, 2))
    assert e.value.status_code == 404
    j = trading.trade_journal()
    assert j["orders"] == [] and j["premium"]["weight"] == 0 and j["premium"]["mean"] is None


def test_a_floor_says_why_there_is_none(db, monkeypatch):
    from agent.trading import causes
    base = {"held": 0, "worth": 1e6, "risk": None, "why": None}
    monkeypatch.setattr(causes, "view", lambda now: base)
    assert "nothing is held" in trading.protection_of_the_book(0.9, 3)["why"]
    monkeypatch.setattr(causes, "view", lambda now: {**base, "risk": {"beta": -0.2, "gross": 1e5}})
    assert "does not fall with the market" in protection.view(0.9, 3)["why"]


def test_the_record_cannot_be_changed(db):
    import psycopg2
    for t in ("day_results", "trade_journal", "journal_results", "day_notes", "book_days"):
        with pytest.raises(psycopg2.errors.InsufficientPrivilege), db.cursor() as cur:
            cur.execute(f"DELETE FROM {t}")
        db.rollback()
