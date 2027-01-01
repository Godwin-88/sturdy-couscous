"""The worker and the judgement of a test over the past (plan CR2, JR2, JR3, SR10, TDR10)."""

import math
import random
from datetime import date, timedelta

import past_world
import pytest
from psycopg2.extras import Json
from test_backtest_loop import market, ready  # noqa: F401

ORDER = {"start": "2019-01-02", "end": "2019-04-30", "names": past_world.NAMES, "capital": 100_000, "trust": {"Trend": 0.1}}


def ordered(db, **kw):
    order = {**ORDER, **kw}
    with db.cursor() as cur:
        cur.execute("INSERT INTO backtest_runs (name, state, spec, family) VALUES ('t', 'waiting', %s, 'all') RETURNING run_id::text", (Json(order),))
        run_id = cur.fetchone()[0]
    db.commit()
    return run_id


def row(db, run_id):
    with db.cursor() as cur:
        cur.execute("SELECT state, error, result FROM backtest_runs WHERE run_id = %s", (run_id,))
        out = cur.fetchone()
    db.commit()
    return out


def test_a_run_is_worked_judged_and_counted(ready):
    from backtest import judge, run
    run_id = ordered(ready)
    run.work(run_id, past_world.market(), past_world.Graph())
    state, error, r = row(ready, run_id)
    assert (state, error) == ("done", None)
    with ready.cursor() as cur:
        cur.execute("SELECT count(*), max(worth) FROM backtest_days WHERE run_id = %s", (run_id,))
        days, _ = cur.fetchone()
        cur.execute("SELECT count(*) FROM backtest_orders WHERE run_id = %s", (run_id,))
        orders = cur.fetchone()[0]
        cur.execute("SELECT worth FROM backtest_days WHERE run_id = %s ORDER BY day DESC LIMIT 1", (run_id,))
        last = cur.fetchone()[0]
    ready.commit()
    assert days == r["record"]["n"] and orders > 0
    # The result by name, with interest and whatever belongs to no name, is the whole result.
    assert sum(x["gain"] for x in r["names"]) + r["cash"]["other"] == pytest.approx(last - 100_000, abs=0.01)
    assert r["cash"]["other"] == pytest.approx(r["cash"]["interest"], abs=0.01)
    assert r["luck"] and 0 < r["luck"]["p_value"] <= 1 and r["trusted"] == {"Trend": 0.1}
    # The invented prices are random walks: nothing turns back there, and the value signal now says nothing (HMR4).
    assert {x["source"] for x in r["sources"]} == {"Trend", "kg_dist"} and all(0 <= x["chance"] <= 1 for x in r["sources"])
    assert r["expected"] == pytest.approx(r["record"]["sharpe"] / 2)
    assert judge.attempts("all") == {"earlier": 1, "families": 1}
    # A source nobody has paid for with real forecasts is never promoted by this: the attempts count against it.
    from agent.agency import promotion
    with ready.cursor() as cur:
        before = promotion.n_trials(ready)
    judge.log([{"family": "all", "run_id": run_id, "params": {}, "first": date(2019, 1, 2), "last": date(2019, 4, 30), "days": 80, "sharpe": 1.0}])
    assert promotion.n_trials(ready) == before + 1


def test_the_last_fifth_of_the_days_is_opened_once(ready, monkeypatch):
    from backtest import judge, run
    last = date(2020, 6, 30)
    monkeypatch.setattr(run.market, "last_session", lambda *_: last)
    monkeypatch.setattr(run.clock, "now", lambda: 1.6e9)
    got = run.check({**ORDER, "end": "2020-06-30"})
    shut = date.fromisoformat(got["locked"]["first"])
    assert date.fromisoformat(got["last"]) < shut and "stay closed" in got["note"]
    begin = judge.begins()
    from agent.agency import sessions
    whole = sessions.number(last) - sessions.number(begin) + 1
    assert sessions.number(last) - sessions.number(shut) + 1 == int(whole * 0.2)
    # Opened: one variant only, and never again.
    assert run.check({**ORDER, "end": "2020-06-30", "open_locked": True})["last"] == "2020-06-30"
    with pytest.raises(judge.Refused, match="one variant"):
        run.check({**ORDER, "open_locked": True, "vary": {"kelly": [0.1, 0.2]}})
    with ready.cursor() as cur:
        cur.execute("INSERT INTO locked_looks (family, run_id, first_day, last_day, result) VALUES ('all', gen_random_uuid(), %s, %s, '{}')", (shut, last))
    ready.commit()
    with pytest.raises(judge.Refused, match="second look"):
        run.check({**ORDER, "open_locked": True})
    assert run.check({**ORDER, "end": "2020-06-30"})["last"] == "2020-06-30"        # after the look they are known, and free


def test_an_order_that_cannot_be_tested_is_refused_with_the_reason(ready):
    from backtest import judge, run
    for change, why in (({"names": []}, "1 to 200"), ({"params": {"kelly": 3}}, "not allowed"), ({"vary": {"cost": [1, 2]}}, "costs are not ours"), ({"trust": {"Trend": 0.5}}, "at most 0.2"),
                        ({"start": "2001-01-02"}, "earliest"), ({"vary": {"kelly": [0.05 + i / 100 for i in range(49)]}}, "the most")):
        with pytest.raises(judge.Refused, match=why):
            run.check({**ORDER, **change})
    # Two values of one number on 82 days: fewer than the 252 observations that a free number needs.
    assert run.check({**ORDER, "vary": {"kelly": [0.1, 0.2]}})["refused"]


def test_a_stop_of_the_person_is_obeyed_and_not_overwritten(ready, monkeypatch):
    from backtest import run
    monkeypatch.setattr(run, "TELL_EVERY", 0.0)
    run_id = ordered(ready)
    real = run.Report.__call__

    def stopped(self, share, says):
        with ready.cursor() as cur:
            cur.execute("UPDATE backtest_runs SET state = 'stopped' WHERE run_id = %s", (run_id,))
        ready.commit()
        real(self, share, says)
    monkeypatch.setattr(run.Report, "__call__", stopped)
    run.work(run_id, past_world.market(), past_world.Graph())
    assert row(ready, run_id)[:2] == ("stopped", "stopped by you")


# ── the judgement, on made-up curves ─────────────────────────────────────────
def curve(n, drift, seed, vol=0.01):
    rng, worth, other, days = random.Random(seed), 1000.0, 1000.0, []
    moves = []
    for i in range(n):
        m = rng.gauss(0.0, vol)
        worth, other = worth * (1 + drift + m), other * (1 + m)
        moves.append(m + drift)
        days.append({"day": date(2015, 1, 1) + timedelta(days=i), "worth": worth, "benchmark": other, "bills": 1000.0, "regime": "Calm" if i % 2 else "Crisis"})
    orders = [{"filled": 1.0}] * 40
    return {"days": days, "orders": orders, "weights": {"X": [1.0] * n}, "moves": {"X": moves}, "gains": {"X": worth - 1000}, "gap": 0.0, "halted": None}


def test_the_best_of_many_lucky_curves_is_not_proven():
    from backtest import judge
    tries = [{"params": {"kelly": i / 50, "band": 0.1}, "out": curve(1000, 0.0, i)} for i in range(1, 25)]
    got = judge.judge(tries, 1000.0, "f", {"earlier": 0, "families": 1}, 1)
    best = got["search"]["sharpe"][got["chosen"]]
    assert best > 0.5                               # it looks good on its own
    said = {c["name"]: c["passed"] for c in got["checks"]}
    assert said["attempts"] is False and judge.verdict(got["checks"], got["record"], False)["word"] == "Not proven"


def test_parts_of_a_curve_multiply_to_the_whole():
    from backtest import judge
    out = curve(800, 0.0005, 3)
    for kind in ("years", "regimes"):
        parts = judge.groups(out["days"], 1000.0)[kind]
        assert math.prod(1 + p["total"] for p in parts) == pytest.approx(out["days"][-1]["worth"] / 1000) and sum(p["days"] for p in parts) == 800
    r = judge.measure(out["days"], 1000.0)
    worths = {str(d["day"]): d["worth"] for d in out["days"]} | {"the start": 1000.0}
    assert 1 - worths[r["drawdown"]["trough"]] / worths[r["drawdown"]["peak"]] == pytest.approx(r["drawdown"]["depth"])


def test_money_in_bills_has_no_sharpe_ratio_to_show():
    """SR10: return above bills 0 is no skill, though the curve rises without a fall."""
    from backtest import judge
    days = [{"day": date(2015, 1, 1) + timedelta(days=i), "worth": 1000 * 1.0001 ** (i + 1), "bills": 1000 * 1.0001 ** (i + 1)} for i in range(300)]
    r = judge.measure(days, 1000.0)
    assert r["total_return"] > 0.02 and not r["sharpe"]
    # Found on real prices: cent fractions in the last digits gave an idle book a ratio of 0.47.
    for i, d in enumerate(days):
        d["worth"] *= 1 + (1e-15 if i % 3 else -1e-15)
    assert not judge.measure(days, 1000.0)["sharpe"]
