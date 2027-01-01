"""The evening's comparison of live with its own replay (plan CR3): it adds up, finds a changed setting, and names it."""

import asyncio
import importlib
from datetime import date, datetime, time, timezone

import past_world
import pytest
from agent.agency import config, sessions, step
from agent.trading import cycle_inputs
from agent.trading.brokers import BrokerResult
from agent.trading.executor import Executor
from agent.trading.quant import gateway
from db_roles import as_admin

from backtest import loop, replay_day
from common import clock
from common.db import connect

DAY = date(2019, 2, 20)
NOW = datetime(2019, 2, 21, 12, tzinfo=timezone.utc).timestamp()
MANY = {"n_eff": 1e6, "n_obs": 10 ** 6, "n_sessions": 10 ** 6, "rho": 0.0}


@pytest.fixture(autouse=True)
def market(monkeypatch):
    for name in ("trading", "agent.trading"):
        importlib.import_module(f"{name}.market").forget()


@pytest.fixture
def ready(db, monkeypatch):
    past_world.fill_tables(db)
    for name in ("trading.prices", "agent.trading.prices"):             # nothing is downloaded: the store is filled here
        monkeypatch.setattr(importlib.import_module(name), "refresh", lambda *a, **k: {})
        monkeypatch.setattr(importlib.import_module(name), "_running", lambda *a: {})
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE price_bars, corporate_actions, cycle_inputs, replay_days, risk_cases, orders, positions, cash_entries, portfolio_state CASCADE")
        arrive(cur, lambda d: d < DAY)
        cur.execute("INSERT INTO portfolio_state (cash_balance, nav, reason) VALUES (100000, 100000, 'flow')")
        cur.execute("INSERT INTO cash_entries (amount, reason) VALUES (100000, 'opening')")
        cur.execute("UPDATE agent_config SET autonomy_level = 3 WHERE agent_name = 'orchestrator'")
    db.commit()
    yield db
    clock.set_time(None)


def arrive(cur, which):
    early = datetime(2018, 12, 31, tzinfo=timezone.utc)
    for s, n in past_world.market().names.items():
        rows = [(s, d, "yahoo", *map(float, v), early if d.year < 2019 else datetime.combine(d, time(23), tzinfo=timezone.utc)) for d, v in zip(n.days, n.raw) if which(d)]
        cur.executemany("INSERT INTO price_bars (symbol, session, source, open, high, low, close, volume, known_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", rows)


class Broker:
    name, real = "simulated", False

    def __init__(self, slip=0.0002, share=1.0):
        self.slip, self.share = slip, share

    async def submit(self, order, reference):
        sign, q = (1 if order["side"] == "buy" else -1), float(order["quantity"]) * self.share
        return BrokerResult("filled" if self.share == 1 else "partially_filled", broker_order_id=order["client_order_id"], filled_qty=q, avg_price=reference * (1 + sign * self.slip), fee=0.05)


def live(hour, cycle_id, broker, graph, move=1.002):
    """One live cycle, step by step as the orchestrator does it, at that hour."""
    clock.set_time(loop.at(DAY, time(hour)))
    seen = {"regime": "LowVolatility", "confidence": 0.9, "probabilities": {"calm": 0.9, "nervous": 0.1}, "session": str(sessions.add(DAY, -1)),
            "active_strategies": [r for r in graph.execute_and_fetch("RETURN s.name AS name", {"names": ["LowVolatility"], "min_n": 1e18})]}
    names = ["SPY", "XLF", "GLD", "QQQ", "XLE"]
    signals = asyncio.run(replay_day._signals({"regime": seen, "names": names}, cycle_id, graph))
    good = {s["strategy"]: {"regime": {**MANY, "estimate": 0.1}, "other": {**MANY, "estimate": 0.1}, "all": {**MANY, "estimate": 0.1}, "timing": {**MANY, "estimate": 0.08}, "states": [], "tail": {"applies": False, "mean": None}}
            for s in signals}
    provider = importlib.import_module("alpaca_data").provider
    ensemble, did = step.run(signals, seen, cycle_id, mode="paper", provider=provider, evidence_of=lambda *a, **k: good)
    risk = importlib.import_module("risk_agent").RiskAgent()
    risk._names = lambda *_: (set(names), dict.fromkeys(names, "x"))
    sized = asyncio.run(risk.run(signals=[e for e in ensemble if e["direction"] in ("buy", "sell")], cycle_id=cycle_id, hold=not ensemble))

    async def quotes(need):
        out = {}
        for s in need:
            p = float(provider.get_close_series(s, days=10).iloc[-1]) * move          # it has moved since the decision
            out[s] = gateway.Quote(p * 0.9999, p * 1.0001, ts=clock.now(), source="test")
        return out

    ex = importlib.import_module("execution_agent").ExecutionAgent(mode="paper", executor=Executor(broker, quotes, connect, mode="paper", evidence=None, clock=clock.now))
    asyncio.run(ex.run(sized, cycle_id=cycle_id))
    cycle_inputs.keep(cycle_id, seen, names, signals, did["given"], None, [], risk.given, sized)
    return sized


def evening(db, graph):
    clock.set_time(None)
    with as_admin(db), db.cursor() as cur:
        arrive(cur, lambda d: d == DAY)
    db.commit()
    assert replay_day.due(NOW) == [DAY]
    return replay_day.replay(DAY, NOW, graph)


def test_a_day_in_the_simulated_book_is_explained_without_a_rest(ready):
    graph = past_world.Graph()
    sized = live(10, "00000000-0000-0000-0000-000000000001", Broker(), graph)
    live(11, "00000000-0000-0000-0000-000000000002", Broker(share=0.5), graph)
    assert sized
    r = evening(ready, graph)
    assert r["problem"] is None and r["found"] == [], (r["problem"], r["found"])
    assert r["parts"]["data"] == r["parts"]["signal"] == r["parts"]["size"] == pytest.approx(0, abs=1e-6) and r["parts"]["gate"] == pytest.approx(0, abs=1e-6)
    assert r["live"] - r["replayed"] == pytest.approx(sum(r["parts"].values()), abs=1e-9)
    with ready.cursor() as cur:         # the live side is the ledger's own profit on these fills
        cur.execute("""SELECT o.symbol, sum(CASE WHEN o.side = 'buy' THEN f.quantity ELSE -f.quantity END)::float8, sum(CASE WHEN o.side = 'buy' THEN -f.quantity * f.price ELSE f.quantity * f.price END - f.fee)::float8
                       FROM fills f JOIN orders o USING (client_order_id) GROUP BY 1""")
        close = past_world.market()
        ledger = sum(q * close.traded(s, DAY)["Close"] + money for s, q, money in cur.fetchall())
    assert r["live"] == pytest.approx(ledger, abs=0.01) and abs(r["parts"]["price"]) > 1
    first = next(o for o in r["orders"] if o["live"])
    assert first["cost"] == pytest.approx(abs(first["live"]) * first["arrival"] * (1.0001 * 1.0002 - 1) + 0.05, rel=1e-3)          # half a spread of 1 bp, then 2 bp
    with connect() as conn:
        replay_day.store(conn, DAY, r, NOW)
    assert replay_day.due(NOW) == []
    with connect() as conn:
        assert replay_day.fills_agree(conn)[1].startswith("fills cost")


def test_a_changed_setting_in_one_copy_is_named_the_same_evening(ready, monkeypatch):
    graph = past_world.Graph()
    with monkeypatch.context() as m:
        m.setattr(config, "KELLY_MULTIPLIER", config.KELLY_MULTIPLIER * 0.03)
        for name in ("agency.config",):
            m.setattr(importlib.import_module(name), "KELLY_MULTIPLIER", config.KELLY_MULTIPLIER)
        live(10, "00000000-0000-0000-0000-000000000003", Broker(), graph)
    r = evening(ready, graph)
    assert r["problem"] is None and {f["part"] for f in r["found"]} == {"size"} and abs(r["parts"]["size"]) > 0
    with connect() as conn:
        replay_day.store(conn, DAY, r, NOW)
        replay_day.store(conn, DAY, r, NOW)
    with ready.cursor() as cur:
        cur.execute("SELECT what, link FROM risk_cases WHERE kind = 'replay'")
        (what, link), = cur.fetchall()
    assert "Kelly share" in what and link.endswith(str(DAY))


def test_a_price_corrected_later_is_a_difference_of_data_and_no_bug(ready):
    graph = past_world.Graph()
    live(10, "00000000-0000-0000-0000-000000000004", Broker(), graph)
    was = sessions.add(DAY, -1)
    with as_admin(ready), ready.cursor() as cur:
        later = datetime(2019, 2, 20, 23, 30, tzinfo=timezone.utc)
        cur.execute("UPDATE price_bars SET replaced_at = %s WHERE session = %s AND symbol IN ('SPY', 'XLF', 'GLD')", (later, was))
        cur.execute("""INSERT INTO price_bars (symbol, session, source, open, high, low, close, volume, known_at)
                       SELECT symbol, session, source, open, high * 1.1, low, close * 1.04, volume, %s FROM price_bars WHERE session = %s AND symbol IN ('SPY', 'XLF', 'GLD')""", (later, was))
    ready.commit()
    r = evening(ready, graph)
    assert r["problem"] is None and r["found"] == [] and abs(r["parts"]["data"]) > 0 and abs(r["parts"]["size"]) < 1e-6
