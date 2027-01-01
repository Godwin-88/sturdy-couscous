"""Plan MAR3: agents hand over in one form, and a failed agent is never taken for a quiet one."""

import asyncio
import json
import threading
import time

import contracts
import pytest
from contracts import CARDS, FAILED, LATE, NOTHING, OK, Message, Refused, Team, missing, say


def run(coro):
    return asyncio.run(coro)


def rows(db, sql, *args):
    with db.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


# ── the form ─────────────────────────────────────────────────────────────────

GOOD = dict(agent="NewsAgent", version="1", cycle="c", data_at=100.0, status=OK, valid_until=200.0, content={"articles": 3}, units={"articles": "count"})


@pytest.mark.parametrize("change, why", [
    ({"units": {}}, "no unit for articles"), ({"data_at": None}, "no time of the data"), ({"valid_until": 50.0}, "holds"),
    ({"status": "fine"}, "unknown status"), ({"status": FAILED}, "without a reason"), ({"agent": "Stranger"}, "no card")])
def test_a_message_outside_the_form_is_refused(change, why):
    Message(**GOOD)
    with pytest.raises(Refused, match=why):
        Message(**{**GOOD, **change})


def test_every_figure_of_an_agent_has_a_unit_on_its_card():
    for c in CARDS.values():
        assert c.outputs and all(c.outputs.values()) and c.purpose and c.without and c.limit_s > 0
    with pytest.raises(Refused, match="no unit for mood"):
        say("NewsAgent", "c", OK, content={"mood": 1})


# ── asking ───────────────────────────────────────────────────────────────────

def count(got):
    return {"content": {"signals": len(got)}}


def test_ok_nothing_failed_and_late_are_four_answers():
    team = Team()

    async def two(): return [1, 2]
    async def none(): return []
    async def breaks(): raise OSError("no route")
    stop = threading.Event()
    async def hangs(): stop.wait(20)                       # blocks its thread, as a download without a time limit does

    async def go():
        out = [(await team.ask(team, "SignalAgent", f, count, "c"))[0] for f in (two, none, breaks)]
        t0 = time.monotonic()
        late, result = await team.ask(team, "SignalAgent", hangs, count, "c", limit_s=0.2)
        busy, _ = await team.ask(team, "SignalAgent", two, count, "c", limit_s=0.2)
        spent = time.monotonic() - t0
        stop.set()
        for _ in range(100):
            await asyncio.sleep(0.02)
            if team._busy["SignalAgent"].done():
                break
        again, _ = await team.ask(team, "SignalAgent", two, count, "c")
        return out, late, result, busy, spent, again
    out, late, result, busy, spent, again = run(go())
    assert [m.status for m in out] == [OK, NOTHING, FAILED] and "no route" in out[2].why
    assert late.status == LATE and result is None and "0 s" in late.why and busy.status == LATE and "earlier cycle" in busy.why and spent < 2
    assert again.status == OK


def test_a_voice_that_can_change_a_bet_holds_it_back():
    said = lambda name, status: say(name, "c", status, why="gone")                                       # noqa: E731
    assert missing([say("RegimeAgent", "c", OK, content={"confidence": 0.9}), said("SignalAgent", NOTHING)]) == []
    for name in ("RegimeAgent", "SignalAgent", "KGSignalGenerator"):
        assert missing([said(name, FAILED)]) and missing([said(name, LATE)])
    assert missing([said("NewsAgent", FAILED)]) == [] and missing([said("NewsAgent", FAILED)], {"news_sentiment"}) == ["News: gone"]
    for name in ("HedgeAgent", "DreamDEXAgent", "CreditGraphAgent", "DeFiAgent", "MacroCalendarAgent"):
        assert missing([said(name, FAILED)], {"news_sentiment"}) == []


# ── the loop with one agent killed at a time ─────────────────────────────────

class Fake:
    enabled = True

    def __init__(self, answer, calls=None):
        self.answer, self.failed, self.kill, self.stop = answer, {}, None, threading.Event()

    async def run(self, **_):
        if self.kill == "raises":
            raise OSError("killed")
        if self.kill == "hangs":
            self.stop.wait(20)
        return self.answer

    hedge_state = run

    async def option_pnl(self):
        return {}


@pytest.fixture
def loop(db, monkeypatch):
    import orchestrator as o
    import risk_agent
    from trading import market

    me = o.Orchestrator.__new__(o.Orchestrator)
    me._tick, me.halted, me.portfolio_peak, me._last_news, me.team = 0, False, 0.0, {}, Team()
    me._macro = o.not_known("not read yet")
    good = {"regime": "Trending", "confidence": 0.9, "probabilities": {"calm": 0.9}, "why": None, "active_strategies": [{"name": "momentum"}], "session": "2026-12-30"}
    me.regime_agent, me.news_agent = Fake(good), Fake({"articles": 4, "ticker_sentiment": {"SPY": -0.9}, "feeds_down": []})
    me.macro_agent = Fake({"events": 1, "pre_event_signals": {}, "upcoming": [], "why": None})
    me.kg_signals, me.signal_agent = Fake([{"strategy": "kg_f1", "ticker": "SPY", "score": 0.5}]), Fake([{"strategy": "momentum", "ticker": "SPY", "score": 0.5}])
    me.hedge_agent, me.dreamdex_agent, me.creditgraph_agent, me.defi_agent = Fake({"proposals": []}), Fake([]), Fake([]), Fake([])
    asked = {"proven": set(), "ordered": []}

    class Execution:
        async def sync_open_orders(self): return 0
        async def reconcile(self): return None
        async def mark_book(self): return {"equity": 10_000.0, "unknown": None}
        async def run(self, orders, cycle_id):
            asked["ordered"] += orders
            return [{"client_order_id": "x", "state": "accepted"}]

    class Risk:
        async def run(self, signals, cycle_id, hold=False, without=None): return list(signals)

    me.execution_agent = Execution()
    monkeypatch.setattr(risk_agent, "RiskAgent", Risk)
    monkeypatch.setattr(market, "problem", lambda now: None)
    monkeypatch.setattr(o, "MACRO_EVERY", 1)
    monkeypatch.setattr(o.register, "agent_names", lambda: ["SPY"])

    async def quiet(*a, **k): return None
    async def state(): return {}
    for name in ("_cache_news", "_cache_signals", "_publish_signals", "_write_status", "_cache_macro", "_persist_signal_archive", "_persist_kg_edge_snapshots"):
        setattr(me, name, quiet)
    monkeypatch.setattr(o, "publish_heartbeat", quiet)
    me._get_portfolio_state, me._run_breakers, me._inject_schema_v1 = state, lambda v: {}, lambda signals, *a: signals

    def weigh(signals, regime, regime_result, cycle_id, also=()):
        bets = [{"ticker": "SPY", "direction": "buy", "score": 0.5}] if signals else []
        return bets, {"ensemble": len(bets), "proven_sources": sorted(asked["proven"])}
    me._agency_step = weigh
    yield o, me, asked
    for a in vars(me).values():
        if isinstance(a, Fake):
            a.stop.set()


def steps(audit):
    return {s["agent"]: s for s in audit["steps"]}


def test_all_well_a_bet_is_made_and_every_agent_is_on_record(loop, db):
    o, me, asked = loop
    audit = run(me.run_cycle())
    assert audit["outcome"] == "ok" and len(asked["ordered"]) == 1
    [(stored,)] = rows(db, "SELECT sub_agents FROM agent_cycle_audit")
    stored = stored if isinstance(stored, list) else json.loads(stored)
    assert {s["agent"] for s in stored} == set(CARDS)
    assert all(s["status"] in contracts.STATUSES and s["valid_until"] > s["data_at"] > 0 and set(s["content"]) <= set(s["units"]) for s in stored)


KILLED = [("regime_agent", "RegimeAgent", "failed", False), ("news_agent", "NewsAgent", "ok", True), ("macro_agent", "MacroCalendarAgent", "ok", True),
          ("kg_signals", "KGSignalGenerator", "ok", False), ("signal_agent", "SignalAgent", "failed", False), ("hedge_agent", "HedgeAgent", "ok", True),
          ("dreamdex_agent", "DreamDEXAgent", "ok", True), ("creditgraph_agent", "CreditGraphAgent", "ok", True), ("defi_agent", "DeFiAgent", "ok", True)]


@pytest.mark.parametrize("how", ["raises", "hangs"])
@pytest.mark.parametrize("attr, name, outcome, bets", KILLED)
def test_each_agent_killed_in_turn(loop, monkeypatch, attr, name, outcome, bets, how):
    o, me, asked = loop
    getattr(me, attr).kill = how
    monkeypatch.setitem(CARDS, name, __import__("dataclasses").replace(CARDS[name], limit_s=0.3))
    t0 = time.monotonic()
    audit = run_and_release(me, attr)
    assert audit["spent"] < 5 and time.monotonic() - t0 < 10
    got = steps(audit)
    if name == "MacroCalendarAgent" and how == "raises":               # it answers that it does not know
        assert got[name]["status"] == FAILED and me._macro["pre_event_signals"] == {"the calendar is not known": -0.15}
    else:
        assert got[name]["status"] == (FAILED if how == "raises" else LATE) and got[name]["why"]
    assert audit["outcome"] == outcome, audit["error"]
    assert bool(asked["ordered"]) is bets
    assert all(s["status"] in (OK, NOTHING) for n, s in got.items() if n != name)
    if attr == "macro_agent":
        assert asked["ordered"][0]["risk_weight"] == 0.85              # smaller, as when a report is due


def run_and_release(me, attr):
    """The cycle's own time; the hanging thread is let go afterwards, or asyncio.run would wait for it."""
    async def go():
        t0 = time.monotonic()
        audit = await me.run_cycle()
        audit["spent"] = time.monotonic() - t0
        getattr(me, attr).stop.set()
        return audit
    return run(go())


def test_silent_news_holds_bets_back_once_it_has_earned_weight(loop):
    o, me, asked = loop
    me.news_agent.kill, asked["proven"] = "raises", {"news_sentiment"}
    audit = run(me.run_cycle())
    assert not asked["ordered"] and audit["held_back"]["bets"] == 1 and "News" in audit["held_back"]["why"][0] and audit["outcome"] == "ok"


def test_a_strategy_that_could_not_be_worked_out_is_a_missing_voice(loop):
    o, me, asked = loop
    me.signal_agent.failed, asked["proven"] = {"pairs": "KeyError"}, {"pairs"}
    assert not run(me.run_cycle()) ["executed"] and not asked["ordered"]
    asked["proven"] = set()
    run(me.run_cycle())
    assert asked["ordered"]


# ── agents that hid a failure ────────────────────────────────────────────────

def test_graph_signals_use_todays_prices_and_no_formulas_of_other_states(monkeypatch):
    """Found while building this: prices were kept from the first cycle for as long as the agent ran, and a graph that
    could not be read gave the formulas of every state."""
    import kg_signal_generator as kg
    import numpy as np
    import pandas as pd

    g = kg.KGSignalGenerator.__new__(kg.KGSignalGenerator)
    asked = []

    def bars(ticker, days):
        asked.append(ticker)
        return pd.DataFrame({k: np.full(40, 100.0 + len(asked)) for k in ("Close", "High", "Low", "Volume")})
    monkeypatch.setattr(kg.provider, "get_ohlcv", bars)
    assert g._fetch_prices(["SPY"])["SPY"]["Close"].iloc[0] == 101.0 and g._fetch_prices(["SPY"])["SPY"]["Close"].iloc[0] == 102.0
    g._counted, g.said = True, {}

    class Down:
        def execute_and_fetch(self, q, p=None):
            raise OSError("graph down")
    g.db = Down()
    with pytest.raises(OSError):
        run(g.run("Trending", ["SPY"]))


def test_formulas_are_worked_out_by_the_engine_and_silence_has_a_reason(monkeypatch):
    import kg_signal_generator as kg
    import numpy as np
    import pandas as pd

    good = {"formula_id": "trend", "name": "Trend", "rule": "price / lag(price, 20) - 1", "full_score": 0.1, "test_inputs": '{"price": [%s]}' % ",".join(["100"] * 20 + ["96.8"]), "test_value": -0.032, "test_within": 1e-9}

    class Db:
        def execute_and_fetch(self, q, p=None):
            return [{**good, "id": "trend"}] if p is None else [good, {**good, "formula_id": "lies", "test_value": 1.0}, {**good, "formula_id": "long", "rule": "price / mean_200 - 1", "test_inputs": '{"price": 2, "mean_200": 1}', "test_value": 1.0}]
    g = kg.KGSignalGenerator.__new__(kg.KGSignalGenerator)
    g.db, g.said, g._counted = Db(), {}, False
    bars = pd.DataFrame({k: np.linspace(100, 104, 60) for k in ("Close", "High", "Low", "Volume")})
    monkeypatch.setattr(kg.provider, "get_ohlcv", lambda t, days: bars)
    out = run(g.run("Trending", ["SPY"]))
    move = float(bars["Close"].iloc[-1] / bars["Close"].iloc[-21] - 1)
    assert [(s["strategy"], s["ticker"], round(s["score"], 12)) for s in out] == [("kg_trend", "SPY", round(move / 0.1, 12))]
    assert g.said["trend"] is None and "worked example" in g.said["lies"] and "mean_200 needs 200" in g.said["long"]


def test_five_silent_sessions_of_a_formula_open_one_case(db):
    from datetime import date
    from agent.trading import cases, formulas
    days = [date(2026, 9, d) for d in (14, 15, 16, 17, 18, 21)]
    for d in days[:4]:
        formulas.note(db, d, {"f_x": "no prices", "f_y": None}, 1e9)
    assert cases.open_case(db, "silent formula", "f_x") is None
    formulas.note(db, days[4], {"f_x": "no prices", "f_y": "no prices"}, 1e9)
    formulas.note(db, days[4], {"f_x": "no prices"}, 1e9)
    assert "said nothing for 5 sessions: no prices" in cases.open_case(db, "silent formula", "f_x")["what"] and cases.open_case(db, "silent formula", "f_y") is None


def test_the_cycle_notes_what_each_formula_said(db):
    """The names it uses were not imported once, and the warning hid it."""
    import orchestrator as o
    from types import SimpleNamespace
    me = o.Orchestrator.__new__(o.Orchestrator)
    me.kg_signals = SimpleNamespace(said={"f_x": None, "f_y": "no prices"})
    me._note_formulas()
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM formula_days")
        assert cur.fetchone()[0] == 2


def test_signals_without_prices_are_a_failure(monkeypatch):
    import pandas as pd
    import signal_agent as s

    a = s.SignalAgent.__new__(s.SignalAgent)
    monkeypatch.setattr(a, "_fetch_prices", lambda names: pd.DataFrame())
    with pytest.raises(RuntimeError, match="no prices"):
        run(a.run("Trending", [{"name": "momentum"}]))
    assert run(a.run("Unknown", [])) == []                              # no active strategy is not a failure


def test_the_team_page(loop, db):
    o, me, asked = loop
    me.news_agent.kill = "raises"
    run(me.run_cycle())
    from routes import operate

    team = {a["name"]: a for a in operate.get_team(7)}
    assert set(team) == set(CARDS) and team["NewsAgent"]["counts"] == {FAILED: 1} and team["NewsAgent"]["last"]["said"]["why"] == "OSError: killed"
    one = operate.get_agent("SignalAgent")
    assert one["messages"][0]["said"]["content"] == {"signals": 1, "strategies_failed": 0} and one["level"] is None
