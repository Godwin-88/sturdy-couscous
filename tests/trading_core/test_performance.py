"""The record of the book: no ratio too early, errors on every figure, and nothing leaves that could mislead (SR10, TDR10, TFR6, NR7)."""

import math
import random
from datetime import date, datetime, timezone

import pytest
from agent.agency import sessions
from agent.trading import performance, pricing_context
from db_roles import as_admin
from fastapi import HTTPException
from quant_engine import alpha

START = date(2025, 1, 2)


@pytest.fixture(autouse=True)
def flat(monkeypatch):
    monkeypatch.setattr(pricing_context, "bill_rate", lambda *_: 0.0)


NOW = datetime(2026, 12, 30, tzinfo=timezone.utc).timestamp()


def write(db, returns, flow_on=None, flow=0.0, weekend=False):
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE portfolio_state, fills, orders, positions CASCADE")
        worth, d = 10_000.0, START
        cur.execute("INSERT INTO portfolio_state (cash_balance, nav, reason, flow, updated_at) VALUES (10000, 10000, 'flow', 10000, %s)", (datetime.combine(d, datetime.min.time().replace(hour=15), tzinfo=timezone.utc),))
        for i, r in enumerate(returns):
            d = sessions.add(d, 1)
            at = datetime(d.year, d.month, d.day, 20, tzinfo=timezone.utc)
            f = flow if i == flow_on else 0.0
            worth = worth * (1 + r) + f
            cur.execute("INSERT INTO portfolio_state (cash_balance, nav, reason, flow, updated_at) VALUES (%s, %s, %s, %s, %s)", (worth, worth, "flow" if f else "mark", f, at))
    db.commit()
    return d


def test_money_put_in_is_no_profit_and_short_records_have_no_ratio(db):
    write(db, [0.01] * 10, flow_on=4, flow=5000.0)
    r = performance.report(db, NOW)
    assert [round(p["return"], 6) for p in r["days"][1:]] == [0.01] * 10
    assert r["n"] == 10 and not r["enough"] and r["record"]["sharpe"] is None and r["luck"] is None and r["tails"] is None
    assert r["claim"] is None and "10 of at least 60" in r["withheld"][0]


def test_a_weekend_belongs_to_monday(db):
    last = write(db, [0.0, 0.01])           # Friday 3 and Monday 6 January 2025
    assert last == date(2025, 1, 6)
    with as_admin(db), db.cursor() as cur:
        cur.execute("INSERT INTO portfolio_state (cash_balance, nav, reason, updated_at) VALUES (9000, 9000, 'mark', '2025-01-11T18:00:00Z')")
    got = performance.days(db)
    assert [p["day"] for p in got] == [START, date(2025, 1, 3), date(2025, 1, 6), date(2025, 1, 13)]
    # On that Saturday Monday has not been held yet, so it is no day of the record.
    assert [p["day"] for p in performance.days(db, date(2025, 1, 11))] == [START, date(2025, 1, 3), date(2025, 1, 6)]


@pytest.mark.parametrize("years,band", [(1, 1.0), (4, 0.5), (10, 0.32)])
def test_the_error_of_a_ratio_falls_with_the_root_of_the_years(years, band):
    """√((1 + ½SR²)/n) per day, times √252 (Lo 2002): a true ratio of .5 is known to ±1.0, ±.5 and ±.32."""
    n = 252 * years
    sd, mu = 0.01, 0.5 * 0.01 / math.sqrt(252)
    x = [mu + sd * (1 if i % 2 else -1) * math.sqrt((n - 1) / n) for i in range(n)]
    r = alpha.record(x, 252)
    assert r["sharpe"] == pytest.approx(0.5, abs=0.01) and r["sharpe_error"] == pytest.approx(band, abs=0.02)
    five = [math.prod(1 + v for v in x[i:i + 5]) - 1 for i in range(0, n - 4, 5)]
    assert len(five) < 60 or alpha.record(five, 252 / 5)["sharpe"] is not None


def test_rare_large_losses_need_250_days_and_are_not_judged_by_a_ratio(db):
    write(db, ([0.002] * 20 + [-0.03]) * 5)
    r = performance.report(db, NOW)
    assert r["rare"] and r["n"] == 105 and r["least"] == 250 and not r["enough"] and r["claim"] is None
    assert r["record"]["worst_over_average_win"] == pytest.approx(15, rel=0.01) and r["record"]["skew"] < -3


def test_what_leaves_has_costs_error_period_and_label(db):
    rng = random.Random(4)
    write(db, [rng.gauss(0.0008, 0.01) for _ in range(300)])
    r = performance.report(db, NOW)
    c = r["claim"]
    assert c["basis"] == "paper money" and c["net_of_costs"] and c["first"] == str(START) and c["days"] == 300 and c["sharpe_error"] > 0
    lo, hi = c["return_a_year_95"]
    assert lo < r["record"]["total_return"] / (300 / 252) < hi and hi - lo == pytest.approx(2 * 1.96 * r["record"]["annual_vol"] / math.sqrt(300 / 252))
    full = r["record"]
    for kw, text in (({"label": None}, "real"), ({"first": None}, "period"), ({"net": False}, "before costs"), ({"record": {**full, "sharpe_error": None}}, "error band"), ({"why_not": "trusted"}, "trusted")):
        args = {"label": "paper money", "record": full, "first": START, "last": START, **kw}
        with pytest.raises(performance.Refused, match=text):
            performance.claim(args.pop("label"), args.pop("record"), args.pop("first"), args.pop("last"), **args)
    assert "no expectation" in performance.claim("test over the past", full, START, START)["note"]


def test_a_trusted_or_unfinished_test_cannot_be_exported(db):
    import json
    from routes import backtest
    rng = random.Random(4)
    record = alpha.record([rng.gauss(0.0005, 0.01) for _ in range(300)], 252)
    with db.cursor() as cur:
        for i, (state, trusted, cost) in enumerate([("done", {}, 1.0), ("done", {"Trend": 0.1}, 1.0), ("running", {}, 1.0), ("done", {}, 0.0)]):
            result = {"record": record, "trusted": trusted, "search": {"trials": 7, "dsr": 0.6}, "checks": [], "assumptions": ["x"]}
            cur.execute("INSERT INTO backtest_runs (run_id, state, spec, result, start_date, end_date, initial_capital) VALUES (%s, %s, %s, %s, '2020-01-02', '2021-03-15', 1)",
                        (f"00000000-0000-0000-0000-0000000000a{i}", state, json.dumps({"params": {"cost": cost}}), json.dumps(result)))
    db.commit()
    good = json.loads(backtest.export("00000000-0000-0000-0000-0000000000a0").body)
    assert good["basis"] == "test over the past" and good["attempts"] == 7 and "no expectation" in good["note"]
    for i, text in ((1, "trusted"), (2, "no result"), (3, "costs")):
        with pytest.raises(HTTPException, match=text):
            backtest.export(f"00000000-0000-0000-0000-0000000000a{i}")
