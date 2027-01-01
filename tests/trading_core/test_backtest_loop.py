"""The loop over the past runs the live code and its book adds up (plan HMR1, BR6)."""

import asyncio
import importlib
import math
import re
from datetime import date
from pathlib import Path

import past_world
import pytest

from common import clock, db as pool

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def market(monkeypatch):
    """The real market module: the loop brings its own prices (the other tests replace it)."""
    for name in ("trading", "agent.trading"):
        importlib.import_module(f"{name}.market").forget()


@pytest.fixture
def ready(db):
    past_world.fill_tables(db)
    return db


def spec(**kw):
    from backtest.loop import Spec
    return Spec(**{"start": date(2019, 1, 2), "end": date(2019, 3, 29), "names": past_world.NAMES, "capital": 100_000.0, "warmup": 0, "trust": {"Trend": 0.10}, **kw})


def run(s, past=None, graph=None):
    from backtest.loop import Loop
    loop = Loop(s, past or past_world.market(), graph or past_world.Graph())
    return loop, asyncio.run(loop.run())


def test_every_day_of_the_book_is_explained_to_the_cent(ready):
    """ΔV = Σ φ (ΔS + D) + interest − costs, through a 2:1 split and two ex-dates (Baxter & Rennie ch. 3, 4.2)."""
    loop, out = run(spec(end=date(2019, 5, 31)))
    days, orders = out["days"], out["orders"]
    assert len(days) == 104 and out["gap"] < 0.01
    bought = [o for o in orders if o["state"] == "filled" and o["symbol"] == "SPY" and o["side"] == "buy"]
    paid = {d["day"]: d["dividends"] for d in days if d["dividends"]}
    assert bought and list(paid) == list(past_world.EX[:2]) and sum(d["interest"] for d in days) > 0
    assert paid[past_world.EX[0]] > 0 > paid[past_world.EX[1]]          # held long on the first, short on the second: a short pays
    assert any(o["symbol"] == "SPY" and o["day"] < past_world.SPLIT for o in orders)
    # Each order was decided on the close before and filled at the next open, dearer than it.
    for o in bought:
        assert o["price"] > o["opened"] and o["reference"] != o["opened"] and o["cost"] > 0
    with ready.cursor() as cur:     # nothing of it reached the platform's own ledger
        cur.execute("SELECT (SELECT count(*) FROM orders), (SELECT count(*) FROM signal_outcomes), (SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'bt\\_%')")
        assert cur.fetchone() == (0, 0, 0)
    assert clock.feed is None and not clock.replaced() and pool._prepare is None


def test_the_same_test_gives_the_same_result(ready):
    a, b = run(spec(end=date(2019, 2, 28)))[1], run(spec(end=date(2019, 2, 28)))[1]
    assert a == b


def test_all_cash_earns_the_bill_rate(ready):
    """Without a proven source nothing is bought, and the money grows with the bill rate: excess return 0."""
    _, out = run(spec(trust={}, end=date(2019, 7, 2)))
    end = out["days"][-1]
    assert not out["orders"] and end["worth"] == pytest.approx(end["bills"], abs=0.05)
    assert end["worth"] / 100_000 - 1 == pytest.approx(math.exp(math.log(1.01) * 4 * 182 / 365) - 1, abs=2e-4)     # 4% paid quarterly


def test_a_test_of_the_past_sees_no_later_price(ready):
    """Orders up to a day are the same when every later price is another one, or missing (CR1)."""
    last, whole = date(2019, 2, 28), past_world.market()

    def orders(past):       # a later split changes the last binary digit of an earlier score, and nothing more
        return [{**o, "sources": [{**x, "score": round(x["score"], 12), "weight": round(x["weight"], 12)} for x in o["sources"]]} for o in run(spec(end=last), past)[1]["orders"]]
    want = orders(whole)
    assert want and orders(whole.change(last, 3.0)) == want and orders(whole.cut(last)) == want


def test_what_the_live_agent_learned_later_is_hidden(ready):
    """The graph says that Trend lost money, a record of later years; the loop must not know it."""
    from backtest.loop import FrozenGraph
    g = FrozenGraph(past_world.Graph())
    ask = {"names": ["LowVolatility"], "min_n": 30.0}
    assert {r["name"] for r in g.execute_and_fetch("… RETURN s.name AS name", ask)} == {"Trend", "Value"}
    g.write("LowVolatility", {"Trend": {"ic_post": -0.02, "n_eff": 50.0}}, "")
    assert {r["name"] for r in g.execute_and_fetch("… RETURN s.name AS name", ask)} == {"Value"}


def test_a_large_order_gets_a_tenth_of_the_day(ready):
    """The sizer itself refuses a trade this dear, so the broker is asked directly."""
    from backtest.loop import Loop, world
    s = spec()
    loop = Loop(s, past_world.market(volume=5e4), past_world.Graph())
    with world(s, loop.past, s.start):
        loop._agents()
        loop.broker.day = s.start
        order = {"client_order_id": "a", "symbol": "SPY", "side": "buy", "quantity": 8000, "asset_class": "equity"}
        got = asyncio.run(loop.broker.submit(order, 100.0))
        small = asyncio.run(loop.broker.submit({**order, "client_order_id": "b", "quantity": 100}, 100.0))
    opened = loop.past.traded("SPY", s.start)["Open"]
    assert got.filled_qty == pytest.approx(5000) and got.state == "partially_filled" and got.avg_price >= small.avg_price > opened


def test_what_was_not_filled_is_cancelled_in_the_evening(ready, monkeypatch):
    from backtest import loop
    monkeypatch.setattr(loop, "SHARE_OF_DAY", 1e-5)            # 50 shares a day
    _, out = run(spec(end=date(2019, 1, 8)))
    # Each day asks for what is still missing: 50 come, the rest is cancelled, and the last order is small enough to come whole.
    orders = out["orders"]
    assert [o["filled"] for o in orders] == pytest.approx([min(50.0, o["quantity"]) for o in orders]) and out["gap"] < 0.01
    assert [o["state"] for o in orders] == ["cancelled" if o["quantity"] > 50 else "filled" for o in orders] and sum(o["state"] == "cancelled" for o in orders) >= 3
    assert all(a["quantity"] - b["quantity"] == pytest.approx(50, abs=5) for a, b in zip(orders, orders[1:]))        # no day asks twice for what came


def test_what_cannot_be_borrowed_is_not_sold_short(ready):
    from agent.trading.brokers import BrokerResult
    from backtest.loop import Loop, world
    s = spec()
    loop = Loop(s, past_world.market(), past_world.Graph())
    with world(s, loop.past, s.start):
        loop._agents()
        loop.broker.day = s.start
        order = {"client_order_id": "a", "symbol": "XLE", "side": "sell", "quantity": 1, "asset_class": "equity"}
        got = asyncio.run(loop.broker.submit(order, 100.0))
        assert isinstance(got, BrokerResult) and got.state == "broker_rejected" and "borrowed" in got.reason
        assert asyncio.run(loop.broker.submit({**order, "symbol": "XLF"}, 100.0)).state == "filled"


def test_the_sandbox_cannot_write_to_the_platform(ready):
    """A table that the loop forgot to copy is refused, not written."""
    import psycopg2
    from backtest.loop import Loop, world
    s = spec()
    with world(s, Loop(s, past_world.market(), past_world.Graph()).past, s.start):
        with pool.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT now(), (SELECT count(*) FROM price_bars)")
            assert cur.fetchone()[0].date() == s.start
            with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                cur.execute("DELETE FROM news_items")


def test_a_day_that_does_not_add_up_stops_the_test(ready, monkeypatch):
    from agent.trading import corporate
    from backtest.loop import TestFailed
    real = corporate.interest
    monkeypatch.setattr(corporate, "interest", lambda *a: real(*a) + 0.02)
    with pytest.raises(TestFailed, match="is not"):
        run(spec(end=date(2019, 1, 11)))


def test_costs_lower_the_result_and_nothing_else(ready):
    free, dear = (run(spec(params={"cost": c}, end=date(2019, 2, 28)))[1] for c in (0.0, 3.0))
    assert sum(o["cost"] or 0 for o in free["orders"]) == 0 and dear["days"][-1]["worth"] < free["days"][-1]["worth"]


def test_no_strategy_size_or_limit_lives_in_the_test_folder():
    for p in (ROOT / "backtest").glob("*.py"):
        text = p.read_text()
        assert not re.search(r"\.rolling\(|pct_change\(|np\.clip\(|kelly_fraction\s*=|max_position\w*\s*=", text), p
    names = {p.name for p in (ROOT / "backtest").glob("*.py")}
    assert not names & {"engine.py", "event_engine.py", "strategies.py", "risk_sim.py", "overlays.py"}


def test_the_loop_does_not_look_at_the_wall_clock():
    """Every module that decides asks `common.clock`."""
    root = ROOT / "agent"
    for name in ("trading/gate.py", "trading/market.py", "trading/prices.py", "trading/marks.py", "trading/oms.py", "trading/executor.py", "trading/monitor.py",
                 "trading/register.py", "trading/vol.py", "trading/regimes.py", "trading/quotes.py", "trading/pricing_context.py", "trading/scores.py", "trading/corporate.py",
                 "agency/step.py", "agency/store.py", "agency/combiner.py", "signal_agent.py", "kg_signal_generator.py", "regime_agent.py", "risk_agent.py", "execution_agent.py",
                 "alpaca_data.py"):
        text = (root / name).read_text()
        found = re.findall(r".*(?:\btime\.time\(|datetime\.(?:utc)?now\(|date\.today\().*", text)
        allowed = [x for x in found if name == "alpaca_data.py"]       # its own cache of weekly and hourly bars
        assert found == allowed, (name, found)


