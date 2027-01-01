"""200 stocks against market and sector (plan QMR1, SR7), what each record proves (FR1, HMR3, TUR2) and models that must earn a card (QMR4)."""

import importlib
import math
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import past_world
import pytest

breadth = importlib.import_module("agent.trading.breadth")
proof = importlib.import_module("agent.trading.proof")
register = importlib.import_module("agent.trading.register")
prices = importlib.import_module("agent.trading.prices")
sessions = importlib.import_module("agent.agency.sessions")
store = importlib.import_module("agent.agency.store")
promotion = importlib.import_module("agent.agency.promotion")
step = importlib.import_module("agent.agency.step")

DAY = date(2019, 10, 1)
NAMES = [f"N{i:02d}" for i in range(60)]
SECTOR = {s: ("Technology", "Energy")[i % 2] for i, s in enumerate(NAMES)}


def at(day, hour=22):
    return datetime(day.year, day.month, day.day, hour, tzinfo=sessions.NEW_YORK).timestamp()


def world(back=0.0):
    """SPY, two sector funds and 60 stocks that move with them; `back`: the share of a stock's own move that is undone each day."""
    rng, days = np.random.default_rng(7), past_world.DAYS
    m = rng.normal(0.0003, 0.01, len(days))
    fund = {f: b * m + rng.normal(0, 0.006, len(days)) for f, b in (("XLK", 1.2), ("XLE", 0.9))}
    ret = {"SPY": m, **fund}
    for i, s in enumerate(NAMES):
        f = ("XLK", "XLE")[i % 2]
        level, own = 0.0, []
        for e in rng.normal(0, 0.012, len(days)):
            was, level = level, (1 - back) * level + e
            own.append(level - was)
        ret[s] = (0.8 + i / 100) * m + 0.7 * (fund[f] - (1.2, 0.9)[i % 2] * m) + np.array(own)
    out = {}
    for i, (s, r) in enumerate(ret.items()):
        c = 50 * np.cumprod(1 + r)
        o = np.concatenate([[50], c[:-1]])
        out[s] = pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.003, "Low": np.minimum(o, c) * 0.997, "Close": c, "Volume": np.full(len(days), 1e6 * (1 + i))}, index=days)
    return out


@pytest.fixture
def ready(db, monkeypatch):
    from agent.trading.db import connect
    frames = world(0.05)

    def load(names, start, end=None, now=None, **k):
        last = prices.last_final("SPY", now)
        return {s: f.iloc[f.index.searchsorted(start):f.index.searchsorted(last, side="right")] for s in names if (f := frames.get(s)) is not None}
    monkeypatch.setattr(prices, "load", load)
    monkeypatch.setattr(register, "sectors", lambda names: {s: SECTOR.get(s) for s in names})
    with connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM universe_members WHERE universe_id IN (SELECT id FROM universes WHERE name = 'Breadth'); DELETE FROM universes WHERE name = 'Breadth'")
        for i, s in enumerate(NAMES):
            cur.execute("""INSERT INTO assets (symbol, name, class, currency, sector, tradable, calendar, dollar_volume, source, updated_at)
                           VALUES (%s, %s, 'stock', 'USD', %s, TRUE, 'nyse', %s, 'test', now())""", (s, s, SECTOR[s], 5e7 * (i + 1)))
    return frames


def rows(sql, *args):
    from agent.trading.db import connect, dict_cursor
    with connect() as conn, dict_cursor(conn) as cur:
        cur.execute(sql, args)
        return [dict(r) for r in cur.fetchall()]


def test_the_rule_looks_at_nothing_later_and_names_its_reasons():
    f = world()
    f["N00"] = f["N00"][[d >= date(2018, 6, 1) for d in f["N00"].index]]     # listed too late
    f["N01"] = f["N01"].assign(Close=5.0)
    f["N02"] = f["N02"][[d <= date(2019, 5, 1) for d in f["N02"].index]]                             # gone
    stocks = {s: f[s] for s in NAMES}
    chosen, refused = breadth.choose(stocks, DAY, {**breadth.RULE, "names": 20})
    assert len(chosen) == 20 and set(refused) == {"N00", "N01", "N02"} and "2 years" in refused["N00"] and "$10" in refused["N01"] and "recent" in refused["N02"]
    later = {s: g.assign(Volume=[v if d <= DAY else v * 1e6 * (int(s[1:]) % 7) for d, v in zip(g.index, g["Volume"])]) for s, g in stocks.items()}
    assert breadth.choose(later, DAY, {**breadth.RULE, "names": 20})[0] == chosen


def test_members_change_once_a_quarter_and_keep_their_dates(ready, monkeypatch):
    from agent.trading.db import connect
    monkeypatch.setattr(breadth, "RULE", {**breadth.RULE, "names": 55})
    monkeypatch.setattr(breadth.choose, "__defaults__", (breadth.RULE,))
    assert len(breadth.review(at(DAY))) == 55 and breadth.review(at(DAY + timedelta(days=30))) is None
    for s in ("N58", "N59"):
        ready[s]["Volume"] = 1.0
    second = date(2019, 12, 31)
    assert breadth.review(at(second)) is None                                # the same quarter
    monkeypatch.setattr(breadth, "_quarter", lambda d: (d.year, d.month))
    assert len(breadth.review(at(second))) == 55
    with connect() as conn:
        before, after = (set(register.members(conn, "Breadth", on=d)) for d in (DAY, second))
    assert {"N58", "N59"} <= before and not {"N58", "N59"} & after and len(before) == len(after) == 55


def test_forecasts_are_made_once_in_time_and_resolved_against_market_and_sector(ready):
    breadth.review(at(DAY))
    day = date(2019, 10, 2)
    assert breadth.forecast(at(day)) == 60 and breadth.forecast(at(day)) == 0
    nxt = sessions.add(day, 1)
    assert breadth.forecast(at(sessions.add(day, 2), 17)) == 0               # the next close of the last final day has passed
    d = rows("SELECT * FROM relative_days ORDER BY symbol")
    assert {r["entry_session"] for r in d} == {nxt} and {r["due_session"] for r in d} == {sessions.add(nxt, 5)} and {r["fund"] for r in d} == {"XLK", "XLE"}
    s = rows("SELECT source, count(*) AS n FROM relative_scores GROUP BY 1")
    assert {r["source"]: r["n"] for r in s}["reversal_5d"] >= 58 and {r["source"] for r in s} >= {"reversal_5d", "momentum_12_1"}
    # Costs of both legs: more than the name alone costs, less than three times.
    assert all(0.0005 < r["cost"] < 0.01 for r in d)
    assert breadth.resolve(at(sessions.add(nxt, 4))) == 0
    assert breadth.resolve(at(sessions.add(nxt, 5))) == 60 and breadth.resolve(at(sessions.add(nxt, 6))) == 0
    r = rows("SELECT * FROM relative_days WHERE symbol = 'N07'")[0]
    move = lambda n: ready[n]["Close"][r["due_session"]] / ready[n]["Close"][r["entry_session"]] - 1
    want = move("N07") - r["beta"] * move("SPY") - r["gamma"] * (move("XLE") - r["beta_sector"] * move("SPY"))
    assert r["outcome"] == pytest.approx(want, abs=1e-14) and r["excluded"] is None


def test_a_missing_price_waits_and_is_then_given_up(ready):
    breadth.review(at(DAY))
    day = date(2019, 10, 2)
    breadth.forecast(at(day))
    due = sessions.add(day, 6)
    ready["N05"] = ready["N05"].drop(index=due)
    assert breadth.resolve(at(due)) == 59
    assert breadth.resolve(at(sessions.add(due, 21))) == 1
    assert "no price" in rows("SELECT excluded FROM relative_days WHERE symbol = 'N05'")[0]["excluded"]


def test_the_book_it_would_hold_has_no_market_and_no_sector(ready):
    from agent.trading.db import connect
    breadth.review(at(DAY))
    breadth.forecast(at(date(2019, 10, 2)))
    with connect() as conn:
        b = breadth.book(conn)
    assert abs(b["left_market"]) < 0.05 and b["left_sector"] < 0.05          # plan QMR1; by construction it is rounding
    assert abs(b["left_market"]) < 1e-12 and b["names"] == 60 and set(b["funds"]) == {"XLK", "XLE"}


@pytest.fixture
def a_year(ready, monkeypatch):
    """140 sessions of forecasts on a market where a stock's own move is partly undone; without jumps, whose volatility takes long."""
    from agent.trading.db import connect
    monkeypatch.setattr(breadth, "_daily_vols", lambda f, days: [None] * len(days))
    breadth.review(at(date(2019, 4, 1)))
    days = [d for d in past_world.DAYS if date(2019, 4, 1) < d][:140]
    for d in days:
        breadth.forecast(at(d))
    breadth.resolve(at(days[-1]))
    with connect() as conn:
        yield conn, days[-1]


def test_the_report_finds_the_skill_that_was_planted_and_names_what_is_needed(a_year, monkeypatch):
    conn, last = a_year
    monkeypatch.setattr(proof, "volatility_cards", lambda names, now: [])
    conn.commit()
    assert proof.refresh(at(last)) and not proof.refresh(at(last))
    r = proof.latest(conn, at(last) + 60)
    s = {x["source"]: x for x in r["sources"]}
    back, trend = s["reversal_5d"], s["momentum_12_1"]
    assert back["ic"] > 3 * back["ic_error"] and back["p_skill"] > 0.95 and back["results"] > 7_500, back
    assert back["separate"] < back["results"] / 3 and back["direction"]["n"] > 1_000                # five days overlap
    assert trend["ic"] < 3 * trend["ic_error"]
    assert back["ic_after_costs"] < back["ic"] and back["needed"] > 0 and back["remainder"]["ic"] is not None and not back["remainder"]["differs"]
    b = r["breadth"]
    assert abs(b["measured"]["rho"]) < 0.05 and b["a_year"] > 500 and [y["ic"] for y in b["years"]] == list(proof.REAL_SKILLS)
    assert {p["sessions"] for p in r["pairs"] if "jump_drift" not in (p["a"], p["b"])} == {60} and len(r["pairs"]) == 3
    # A test over an earlier time does not see this report.
    assert proof.latest(conn, at(last) - 86_400) is None


def test_old_results_fade_so_a_weak_skill_may_never_be_proved():
    g = np.random.default_rng(1)
    def card(skill, names, half_life, days=260):
        out = []
        for t in range(days):
            x = g.normal(size=names).clip(-3, 3) / 3
            y = 3 * skill * x + g.normal(size=names)
            out += [{"session": sessions.number(date(2018, 1, 2)) + t, "day": None, "ticker": f"T{k}", "x": float(a), "y": float(b), "sigma": 1.0, "cost": 0.0} for k, (a, b) in enumerate(zip(x, y))]
        return proof.judged("s", out, 1, half_life, sessions.add(date(2018, 1, 2), days))
    weak = card(0.09, 5, 30)
    assert weak["ready"] is None and ("never" in weak["says"] or "no skill" in weak["says"])
    strong = card(0.12, 40, 252)
    assert strong["proven"] and strong["says"] == "its record proves a skill"
    # Skill that its costs eat is never given a date (found in the demo: it was given the same day).
    rows = [{"session": 4_000 + n, "day": None, "ticker": f"T{k}", "x": x, "y": 0.1 * x + float(g.normal()), "sigma": 1.0, "cost": 0.5} for n in range(300) for k in range(40) for x in [float(g.choice([-1, 1]))]]
    eaten = proof.judged("s", rows, 1, 252, sessions.add(sessions.EPOCH.astype(date) if hasattr(sessions.EPOCH, "astype") else sessions.EPOCH, 4_300))
    assert eaten["ic"] > 0.05 > 0 > eaten["ic_after_costs"] and eaten["ready"] is None and not eaten["proven"] and "pay for its trades" in eaten["says"]
    assert card(0.0, 1, 252, days=3)["says"] and proof.judged("s", [], 5, 252, DAY)["says"].startswith("no forecast")


def test_what_known_things_explain_lowers_a_weight_and_never_raises_it(db):
    combiner = importlib.import_module("agent.agency.combiner")
    e = {"regime": {"estimate": 0.08, "n_eff": 3000.0}, "other": {"estimate": 0.08, "n_eff": 3000.0}}
    whole, less, all_of_it = (combiner.skill_for({**e, "explained": x}) for x in (0.0, 0.03, 0.08))
    assert whole["weight"] > less["weight"] > 0 and all_of_it["weight"] == 0 and combiner.skill_for({**e, "explained": -1.0})["weight"] == whole["weight"]


def test_a_model_without_an_admitted_card_records_nothing(db):
    from agent.trading.db import connect
    g = np.random.default_rng(3)
    x = g.normal(size=(600, 2))
    y = 0.3 * x[:, 0] + 0.5 * x[:, 0] * x[:, 1] + g.normal(size=600)
    def request(inside, outside):
        return {"inputs": x.tolist(), "outcome": y.tolist(), "session": list(range(600)), "horizon": 5,
                "folds": [{"train": [0, b], "test": [b + 5, b + 200], "inside": inside(b), "outside": outside(b)} for b in (200, 400)]}
    learnt = request(lambda b: y[:b].tolist(), lambda b: y[:195].tolist())                       # its own years by heart
    true = 0.3 * x[:, 0] + 0.5 * x[:, 0] * x[:, 1]
    good = request(lambda b: true[:b].tolist(), lambda b: true[b + 5:b + 200].tolist())
    now = datetime(2019, 10, 2, 15, 0, tzinfo=timezone.utc)
    with connect() as conn:
        def record(cycle):
            return store.record_predictions(conn, cycle, "Neutral", now, [("model:net", "SPY", 0.5), ("Trend", "SPY", 0.5)], [], lambda t: 100.0)
        assert record("c1") == 1
        assert not promotion.admit(conn, "model:net", learnt)["admitted"] and record("c2") == 1
        assert promotion.admit(conn, "model:net", good)["admitted"] and record("c3") == 2
        with pytest.raises(ValueError, match="model:"):
            promotion.admit(conn, "net", good)
        conn.rollback()


def test_the_study_of_past_years_uses_the_live_function():
    from backtest import signals_past
    measure = lambda back: signals_past.measure(breadth.table(world(back), NAMES, SECTOR, with_vols=False), date(2017, 3, 1), date(2019, 12, 31), 0.0008)
    got = measure(0.05)
    frames = world(0.05)
    assert 0.001 < signals_past.cost_of(frames, breadth.table(frames, NAMES, SECTOR, with_vols=False)) < 0.01       # the platform's own price list
    back, trend = got["signals"]["reversal_5d"], got["signals"]["momentum_12_1"]
    assert back["whole"]["t"] > 3 and back["after_costs"]["ic"] < back["whole"]["ic"] and back["speed"]["chosen"] and math.isclose(got["rho"], 0, abs_tol=0.03)
    assert trend["whole"]["t"] < -3                    # where a level comes back, last year's winners fall: true in this world
    # A world without any skill shows none: |t| over 3.5 by chance once in 2,000.
    assert all(abs(s["whole"]["t"]) < 3.5 for s in measure(0.0)["signals"].values())


def test_neighbours_add_only_where_they_know_more_than_the_name_itself():
    """Groups of three share a level that comes back, each under its own noise: two linked names see it better than one. In a world
    where nothing is shared the links are chance and nothing is proven (plan GDR5)."""
    from backtest import signals_past
    rng, alone, shared = np.random.default_rng(11), world(0.0), world(0.0)
    days = len(next(iter(shared.values())))
    for g in range(0, 60, 3):
        level, own = 0.0, []
        for e in rng.normal(0, 0.012, days):
            was, level = level, 0.9 * level + e
            own.append(level - was)
        for s in NAMES[g:g + 3]:
            shared[s] = shared[s].assign(Close=shared[s]["Close"] * np.cumprod(1 + np.array(own)))
    ask = lambda f: signals_past.beside_neighbours(breadth.table(f, NAMES, SECTOR, with_vols=False), date(2017, 3, 1), date(2019, 12, 31))  # noqa: E731
    got = ask(shared)["reversal_5d"]
    assert got["adds"] and not got["renewing_helps"] and got["links"]["ic"] > 5 * got["links"]["error"] and abs(got["random"]["ic"]) < got["links"]["ic"] / 2, got
    none = ask(alone)
    assert not none["reversal_5d"]["adds"] and not none["momentum_12_1"]["adds"], none


def test_the_page_reads_the_report_and_the_days(a_year, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    conn, last = a_year
    monkeypatch.setattr(proof, "volatility_cards", lambda names, now: [])
    route = importlib.import_module("routes.trading")
    app = FastAPI()
    app.include_router(route.router)
    with TestClient(app) as c:
        path = next(r.path for r in route.router.routes if r.path.endswith("/evidence"))
        assert "after each close" in c.get(path).json()["why"]
        conn.commit()
        proof.refresh(at(last))
        assert len(c.get(path).json()["sources"]) == 3
        d = c.get(path + "/reversal_5d").json()
        assert len(d["days"]) > 120 and d["days"][0]["net"] < d["days"][0]["gross"] and d["scores"][0]["score"] > 0 > d["scores"][-1]["score"]
        assert c.get(path + "/nothing").json() == {"source": "nothing", "days": [], "scores": []}
