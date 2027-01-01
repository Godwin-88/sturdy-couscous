"""The daily result by cause (plan TDR1) and the journal of orders (plan SR9), on the real ledger."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from agent.trading import days, external, journal, marks, oms
from agent.trading.db import LEDGER, lock
from quant_engine import options
from quant_engine.risk.gateway import Quote

NY = ZoneInfo("America/New_York")
CALL = "SPY261120C00500000"
TERMS = {"rate": 0.04, "dividends": [], "american": True}
PARTS = days.PARTS


def at(day, h=15, m=50):
    return datetime(2026, 10, day, h, m, tzinfo=NY).timestamp()


def fill(db, coid, symbol, side, qty, price, asset="equity", fee=0.0, **payload):
    oms.create_order(db, oms.NewOrder(coid, "manual", symbol, side, qty, asset, "limit", price, "alpaca", "paper", None, {"thesis": "bet", **payload}))
    for s in ("accepted", "submitted"):
        oms.transition(db, coid, s)
    oms.record_fill(db, coid, "f1", qty, price, fee)
    db.commit()


def option(spot, sigma, now, half=0.05):
    left = (date(2026, 11, 20) - datetime.fromtimestamp(now, NY).date()).days / 365
    p = options.greeks([options.Contract(spot, 500, left, 0.04, "call", sigma)])[0]["price"]
    return Quote(p - half, p + half, now, implied_vol=sigma, underlying_price=spot, pricing=TERMS)


def close(db, day, **quotes):
    """The book is valued at 15:50 of an October day, and written down."""
    now = at(day)
    q = {k: (v(now) if callable(v) else v) for k, v in quotes.items()}
    v = marks.value(db, q, now)
    kept = days.keep(db, q, v, now)
    db.commit()
    return kept


def share(p):
    return lambda now: Quote(p - 0.01, p + 0.01, now)


def rows(db, day):
    return {r["symbol"]: r for r in days.one(db, date(2026, 10, day))["rows"]}


def test_the_parts_are_the_ledger_to_the_cent(db):
    """A share and ten sold calls, a trade, a fee, a dividend, interest and a deposit: each day adds up."""
    fill(db, "a", "MSFT", "buy", 100, 400, fee=1)
    fill(db, "b", CALL, "sell", 10, 12.0, "option", fee=6.5)
    assert close(db, 5, MSFT=share(401), **{CALL: lambda n: option(500, 0.20, n)})
    assert days.run(at(5, 17)) == []                       # the first day has nothing to compare with
    fill(db, "c", "MSFT", "buy", 50, 402, fee=0.5)
    lock(db, LEDGER)
    from decimal import Decimal
    oms.move_cash(db, Decimal("75.00"), "dividend", fill_id="dividend:MSFT:2026-10-06", by="corporate", state="corporate")
    oms.move_cash(db, Decimal("12.34"), "interest", fill_id="interest:2026-10-06", by="corporate", state="corporate")
    external.move_capital(db, 5000, "test", "more money")
    db.commit()
    assert close(db, 6, MSFT=share(404), **{CALL: lambda n: option(502, 0.19, n)})
    assert days.run(at(6, 17)) == [date(2026, 10, 6)]
    d = days.one(db, date(2026, 10, 6))
    assert d["check"]["adds_up"] and abs(d["check"]["gap"]) < 0.01
    assert d["total"]["pnl"] == pytest.approx(sum(d["total"][k] for k in PARTS), abs=1e-6)
    got = rows(db, 6)
    m = got["MSFT"]
    assert m["delta"] == pytest.approx(300) and m["trades"] == pytest.approx(100) and m["income"] == 75 and m["costs"] == pytest.approx(-0.5 - 0.5)
    assert abs(m["unexplained"]) < 1e-6
    c = got[CALL]
    assert c["delta"] < 0 and c["gamma"] < 0 and c["vega"] > 0 and c["theta"] > 0 and not c["large"]      # ten sold calls
    assert abs(c["unexplained"]) < 0.03 * abs(c["delta"])
    assert got[""]["income"] == pytest.approx(12.34)


def test_a_large_day_has_the_exact_split_and_a_missing_price_no_zero(db):
    fill(db, "b", CALL, "buy", 2, 12.0, "option")
    close(db, 5, **{CALL: lambda n: option(500, 0.20, n)})
    close(db, 6, **{CALL: lambda n: option(470, 0.30, n)})
    days.run(at(6, 17))
    r = rows(db, 6)[CALL]
    assert r["large"] and sum(r["exact"].values()) == pytest.approx(r["pnl"] - r["costs"], abs=1e-6)
    close(db, 7)                                           # no quote
    days.run(at(7, 17))
    d = days.one(db, date(2026, 10, 7))
    assert d["rows"] == [] and d["no_price"] == [CALL]
    close(db, 8, **{CALL: lambda n: option(475, 0.28, n)})
    days.run(at(8, 17))
    r = rows(db, 8)[CALL]
    assert r["since"] == "2026-10-06" and r["pnl"] == pytest.approx(r["delta"] + r["gamma"] + r["vega"] + r["theta"] + r["costs"] + r["unexplained"])
    total = sum(rows(db, n)[CALL]["pnl"] for n in (6, 8))
    with db.cursor() as cur:
        cur.execute("SELECT s.mark, e.mark FROM day_states s, day_states e WHERE s.session = '2026-10-05' AND e.session = '2026-10-08'")
        a, b = cur.fetchone()
    assert total == pytest.approx(200 * (b - a))           # nothing of the silent day is lost


def test_closed_opened_again_and_split(db):
    fill(db, "a", "MSFT", "buy", 10, 400)
    close(db, 5, MSFT=share(400))
    fill(db, "s", "MSFT", "sell", 10, 410)
    close(db, 6)
    days.run(at(6, 17))
    assert rows(db, 6)["MSFT"]["pnl"] == pytest.approx(10 * (410 - 399.99)) and days.one(db, date(2026, 10, 6))["check"]["adds_up"]
    fill(db, "a2", "MSFT", "buy", 10, 420)
    close(db, 7, MSFT=share(421))
    days.run(at(7, 17))
    r = rows(db, 7)["MSFT"]
    assert r["since"] is None and r["pnl"] == pytest.approx(10 * (420.99 - 420)) and r["delta"] == 0
    lock(db, LEDGER)
    from agent.trading import corporate
    corporate.ex_day(db, "MSFT", date(2026, 10, 8), [(date(2026, 10, 8), "split", 4.0)])
    db.commit()
    close(db, 8, MSFT=share(106))
    days.run(at(8, 17))
    r = rows(db, 8)["MSFT"]
    assert r["delta"] == pytest.approx(40 * (106 - 421 / 4)) and abs(r["unexplained"]) < 1e-6 and days.one(db, date(2026, 10, 8))["check"]["adds_up"]


def test_it_is_written_once_and_only_at_the_end_of_a_session(db):
    assert not days.due(at(5, 12)) and not days.due(at(4)) and days.due(at(5))
    assert close(db, 5) and not close(db, 5)
    with pytest.raises(ValueError):
        days.write(db, date(2026, 10, 5), "  ", "me", at(5))
    days.write(db, date(2026, 10, 5), "quiet", "me", at(5))
    assert days.listing(db)[0]["notes"] == 1


def test_what_no_cause_explains_is_reported():
    quiet = {"large": False, "pnl": 100.0, "unexplained": 60.0}
    assert days.odd([quiet]) == 60
    assert days.odd([{**quiet, "unexplained": 40.0}]) is None and days.odd([{**quiet, "large": True}]) is None and days.odd([{**quiet, "pnl": 700.0}]) is None
    assert days.odd([{**quiet, "unexplained": None}]) is None


def test_every_order_is_in_the_journal_and_a_refused_one_is_scored(db, monkeypatch):
    from agent.trading import prices

    fill(db, "taken", "MSFT", "buy", 10, 100, win_prob=0.6, expected_edge=0.01, round_trip_cost=0.001)
    oms.create_order(db, oms.NewOrder("no", "orchestrator", "MSFT", "sell", 10, "equity", "market", None, "alpaca", "paper", None,
                                      {"thesis": "bet", "expected_edge": 0.02, "round_trip_cost": 0.001}))
    oms.transition(db, "no", "risk_rejected", {"reason": "too large"}, reason="too large")
    oms.create_order(db, oms.NewOrder("out", "manual", "MSFT", "sell", 1, "equity", "market", None, "alpaca", "paper", None, {"thesis": "exit"}))
    with db.cursor() as cur:
        cur.execute("""INSERT INTO risk_decisions (client_order_id, approved, reason, request, decision, engine_version) VALUES ('no', FALSE, 'too large', '{"quotes": {"MSFT": {"bid": 100, "ask": 101}}}', '{}', 'test')""")
        cur.execute("SELECT count(*) FROM orders o LEFT JOIN trade_journal j USING (client_order_id) WHERE j.client_order_id IS NULL")
        assert cur.fetchone()[0] == 0
    db.commit()
    monkeypatch.setattr(prices, "closes", lambda names, a, b, **k: pd.DataFrame({names[0]: [103.0]}, index=[b]))
    monkeypatch.setattr(prices, "actions", lambda names, a, b: {n: [] for n in names})
    now = datetime.now().timestamp()
    assert journal.resolve(now) == 0                       # the sessions are not over
    assert journal.resolve(now + 30 * 86400) == 2 and journal.resolve(now + 30 * 86400) == 0
    v = journal.view(db)
    by = {o["client_order_id"]: o for o in v["orders"]}
    assert by["taken"]["result"] == pytest.approx(10 * 3 - 1) and by["taken"]["expected"] == pytest.approx(10)
    assert by["no"]["result"] == pytest.approx(-10 * 3 - 1) and by["no"]["taken"] is False       # refusing it was right
    assert by["out"]["result"] is None and by["out"]["ends_when"]
    assert v["groups"]["not_taken"]["n"] == 1 and v["groups"]["taken"]["won"] == 1


def test_the_edge_that_is_left_is_vega_times_the_difference():
    """Sinclair ch. 7: $1,900 of vega and 11.5 points are $21,850, to the curvature of the option in volatility."""
    now = at(5)
    q = option(500, 0.20, now)
    vega = options.greeks([options.Contract(500, 500, 46 / 365, 0.04, "call", 0.2)])[0]["vega"] * 100
    n = round(1900 / vega)
    got = journal.left([{"symbol": CALL, "quantity": n, "quote": q}], 0.315, now)
    assert got["edge"] == pytest.approx(1900 * 11.5, rel=0.03)
    assert got["closing"] == pytest.approx(n * (5 + 0.65))
    assert journal.left([{"symbol": CALL, "quantity": -n, "quote": q}], 0.315, now)["edge"] == pytest.approx(-got["edge"])
    assert abs(journal.left([{"symbol": CALL, "quantity": n, "quote": q}], 0.20, now)["edge"]) < 1e-9
