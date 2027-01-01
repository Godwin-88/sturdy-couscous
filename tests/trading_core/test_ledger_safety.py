"""Plan JR1, PGR1 and PGR2 on Postgres: the book at market, one booking at a time, and
limits that count orders on their way."""

import asyncio
import threading
from contextlib import contextmanager
from decimal import Decimal

import psycopg2
import pytest

from trading import controls, external, gate, marks, monitor, oms
from trading import db as tdb
from trading.brokers import BrokerResult
from trading.executor import Executor, OrderIntent
from trading.quant import gateway

NOW = 1_795_014_000.0  # Wednesday 2026-11-18, 10:00 in New York

pytestmark = pytest.mark.usefixtures("compared")
CALL = "AAPL270115C00220000"


def run(coro):
    return asyncio.run(coro)


class Broker:
    name, real = "fake", True

    def __init__(self, prices=None):
        self.prices, self.calls = prices, []

    async def submit(self, order, reference_price):
        self.calls.append(order["client_order_id"])
        if self.prices is None:
            return BrokerResult("submitted", "b-" + order["client_order_id"])
        return BrokerResult("filled", "b-" + order["client_order_id"], float(order["quantity"]),
                            self.prices[order["symbol"]], 0.0)


class Desk:
    """An executor with prices and a clock the test moves."""

    def __init__(self, broker=None, **prices):
        self.now, self.prices = NOW, {"AAPL": 200.0, "SPY": 500.0, **prices}
        self.broker = broker or Broker(self.prices)
        self.ex = Executor(broker=self.broker, quote_fn=self.quotes, mode="paper", evidence=lambda k, p: None,
                           clock=lambda: self.now)
        self.n = 0

    async def quotes(self, need):
        return {s: gateway.Quote(p, p, ts=self.now - 1) for s in need if (p := self.prices.get(s)) is not None}

    def order(self, symbol, side, qty, coid=None):
        self.n += 1
        return run(self.ex.submit(OrderIntent("manual", symbol, side, qty, cycle_id="t",
                                              client_order_id=coid or f"t:{symbol}:{self.n}", thesis="bet")))

    def mark(self, conn, after=0.0):
        self.now += after
        v = marks.value(conn, run(self.quotes(list(self.prices))), self.now)
        conn.commit()
        return v


def limits(db, **kw):
    controls.save_limits(db, {"max_concentration_pct": 1.0, "var_limit_pct": 1.0, **kw}, "admin:test", reason="test")
    db.commit()


def yesterday(db):
    with db.cursor() as cur:
        cur.execute("UPDATE portfolio_state SET updated_at = to_timestamp(%s) - INTERVAL '1 day'", (NOW,))
    db.commit()


def one(db, sql, *args):
    with db.cursor() as cur:
        cur.execute(sql, args)
        r = cur.fetchone()
    db.commit()
    return r[0] if len(r) == 1 else r


# ── JR1: the book at market ─────────────────────────────────────────────────


def test_a_crash_is_seen_trips_the_breaker_and_stops_new_risk(db):
    """240 AAPL at 200 fall to 20: net worth 952,000 + 4,800 = 956,800, a loss of 4.3% today."""
    yesterday(db)
    limits(db, max_daily_loss_pct=0.03)
    d = Desk()
    assert d.order("AAPL", "buy", 240).state == "filled"
    d.prices["AAPL"] = 20.0
    first = d.mark(db)
    assert first["unknown"] and "AAPL" in first["unknown"]          # seen once: not believed yet
    out = monitor.portfolio(db, first, now=d.now)
    assert out["state"] == "unknown" and not out["trip"] and not controls.get_kill_switch(db).on
    v = d.mark(db, after=31)
    assert v["unknown"] is None and v["equity"] == pytest.approx(956_800, abs=20)
    out = monitor.portfolio(db, v, now=d.now)
    db.commit()
    assert out["trip"] and controls.get_kill_switch(db).on
    r = d.order("SPY", "buy", 1)
    assert r.state == "risk_rejected"


def test_the_gate_values_the_book_itself(db):
    """No cycle ran since the crash: the order's own gate decision sees the loss."""
    yesterday(db)
    limits(db, max_daily_loss_pct=0.03)
    d = Desk()
    d.order("AAPL", "buy", 240)
    d.prices["AAPL"] = 20.0
    assert "book_value" in d.order("SPY", "buy", 1).reason
    d.now += 31
    r = d.order("SPY", "buy", 1)
    assert r.state == "risk_rejected" and "daily_loss" in r.reason
    row = one(db, "SELECT MAX(id) FROM risk_decisions")
    assert gate.replay(db, row)["identical"]


def test_one_bad_quote_leaves_no_trace(db):
    yesterday(db)
    d = Desk()
    d.order("AAPL", "buy", 240)
    d.prices["AAPL"] = 2.0
    assert d.mark(db)["unknown"]
    d.prices["AAPL"] = 201.0
    v = d.mark(db, after=31)
    assert v["unknown"] is None and v["equity"] == pytest.approx(1_000_240)
    s = marks.equity_series(db, d.now)
    assert s["peak"] == pytest.approx(1_000_000) and s["last"] == pytest.approx(1_000_240)
    assert one(db, "SELECT doubt_price IS NULL FROM positions")


def test_no_price_for_16_minutes_stops_buying_but_not_selling(db):
    limits(db)
    d = Desk()
    d.order("AAPL", "buy", 100)
    d.order("SPY", "buy", 10)
    d.mark(db)
    del d.prices["SPY"]
    assert d.mark(db, after=14 * 60)["unknown"] is None
    assert "SPY" in d.mark(db, after=2 * 60)["unknown"]
    r = d.order("AAPL", "buy", 1)
    assert r.state == "risk_rejected" and "book_value" in r.reason
    assert d.order("AAPL", "sell", 40).state == "filled"
    assert gate.replay(db, one(db, "SELECT MAX(id) FROM risk_decisions"))["identical"]


def test_shorts_and_options_count_with_their_sign_and_multiplier(db):
    with db.cursor() as cur:
        cur.execute("INSERT INTO positions (ticker, direction, quantity, avg_entry_price, current_price, asset_class) "
                    "VALUES ('SPY', 'sell', 100, 500, 500, 'equity'), (%s, 'sell', 2, 5, 5, 'option')", (CALL,))
    v = marks.value(db, {"SPY": gateway.Quote(509.0, 510.0, ts=NOW), CALL: gateway.Quote(5.8, 6.0, ts=NOW)}, NOW)
    want = 1_000_000 - 100 * 510 - 2 * 100 * 6
    assert v["unknown"] is None and v["equity"] == pytest.approx(want)
    p = marks.portfolio(db)
    assert p["nav"] == pytest.approx(want) == pytest.approx(marks.equity_series(db, NOW)["last"])
    assert p["unrealised_pnl_usd"] == pytest.approx(-100 * 10 - 2 * 100 * 1)


def test_a_deposit_is_not_a_profit_and_a_withdrawal_not_a_loss(db):
    yesterday(db)
    for amount in (500_000, -700_000):
        external.move_capital(db, amount, "admin", "test")
        s = marks.equity_series(db, NOW)
        assert s["last"] == s["peak"] == s["day_start"]
        assert not monitor.portfolio(db, now=NOW)["trip"]
    assert marks.cash(db) == 800_000 == float(one(db, "SELECT SUM(amount) FROM cash_entries"))
    with pytest.raises(ValueError):
        external.move_capital(db, -800_001, "admin", "too much")


def test_the_peak_survives_and_an_unconfirmed_high_sets_none(db):
    """Peak: values at fills and at the end of a day, not every quote in between."""
    yesterday(db)
    with db.cursor() as cur:
        for day, nav, why in ((0.2, 1_050_000, "mark"), (0.15, 1_020_000, "mark"), (0.1, 9e6, "unknown"),
                              (0.0, 1_200_000, "mark")):
            cur.execute("INSERT INTO portfolio_state (cash_balance, nav, reason, updated_at) "
                        "VALUES (1000000, %s, %s, date_trunc('day', to_timestamp(%s), 'UTC') - %s * INTERVAL '1 day')",
                        (nav, why, NOW, day))
    s = marks.equity_series(db, NOW)
    assert s == {"last": 1_200_000, "peak": 1_020_000, "day_start": 1_020_000}


# ── PGR1: one booking at a time ─────────────────────────────────────────────


def _accepted(db, coid, symbol, side, qty):
    oms.create_order(db, oms.NewOrder(coid, "manual", symbol, side, qty, "equity", "market", None, "alpaca", "paper",
                                      "t", {}))
    oms.transition(db, coid, "accepted", {})
    oms.transition(db, coid, "submitted", {})


def test_no_fill_is_lost_when_eight_book_at_once(db, database_url):
    """200 rounds of 8 fills at the same moment: cash and positions match the fills to the cent."""
    rounds, workers = 200, 8
    for w in range(workers):
        _accepted(db, f"w{w}", ["AAPL", "SPY"][w % 2], "sell" if w % 4 > 1 else "buy", rounds * 2)
    db.commit()
    conns = [psycopg2.connect(database_url) for _ in range(workers)]
    barrier, errors = threading.Barrier(workers), []

    def work(w):
        try:
            for i in range(rounds):
                barrier.wait(30)
                with conns[w]:
                    oms.record_fill(conns[w], f"w{w}", f"f{i}", 2, 100 + w + i / 100, 0.01)
        except Exception as exc:
            errors.append(exc)
            barrier.abort()

    threads = [threading.Thread(target=work, args=(w,)) for w in range(workers)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    [c.close() for c in conns]
    assert not errors
    sign = "CASE WHEN o.side = 'buy' THEN 1 ELSE -1 END"
    fills = "FROM fills f JOIN orders o USING (client_order_id)"
    want = Decimal(1_000_000) - one(db, f"SELECT SUM(f.quantity * f.price * {sign} + f.fee) {fills}")
    assert one(db, "SELECT COUNT(*) FROM fills") == rounds * workers
    assert one(db, "SELECT cash_balance FROM portfolio_state ORDER BY id DESC LIMIT 1") == want
    assert one(db, "SELECT SUM(amount) FROM cash_entries") == want
    for sym in ("AAPL", "SPY"):
        held = one(db, "SELECT COALESCE(SUM(CASE WHEN direction = 'buy' THEN quantity ELSE -quantity END), 0) "
                       "FROM positions WHERE status = 'open' AND ticker = %s", sym)
        assert held == one(db, f"SELECT SUM(f.quantity * {sign}) {fills} WHERE o.symbol = %s", sym)


@contextmanager
def held_lock(database_url, key):
    conn = psycopg2.connect(database_url)
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_lock(%s)", (key,))
    try:
        yield
    finally:
        conn.close()


def test_a_fill_waits_when_the_ledger_is_busy_and_is_booked_later(db, database_url, monkeypatch):
    limits(db)
    d = Desk()
    real = d.broker.submit
    locks = []

    async def submit(order, ref):  # the ledger becomes busy while the broker works
        cm = held_lock(database_url, tdb.LEDGER)
        cm.__enter__()
        locks.append(cm)
        monkeypatch.setitem(tdb.LOCK_SECONDS, tdb.LEDGER, 0.05)
        return await real(order, ref)

    d.broker.submit = submit
    r = d.order("AAPL", "buy", 10, "busy")
    assert r.state == "submitted" and one(db, "SELECT cumulative_qty FROM pending_fills WHERE booked_at IS NULL") == 10
    assert marks.cash(db) == 1_000_000
    db.commit()
    assert oms.book_pending(tdb.connect) == 0
    locks[0].__exit__(None, None, None)
    assert oms.book_pending(tdb.connect) == 1 and oms.book_pending(tdb.connect) == 0
    assert oms.get_order(db, "busy")["state"] == "filled" and marks.cash(db) == 998_000
    assert d.broker.calls == ["busy"]


# ── PGR2: orders on their way ───────────────────────────────────────────────


@pytest.mark.parametrize("held,limit", [(900, 250_000), (0, 90_000)])
def test_two_buys_at_once_cannot_pass_a_limit_with_room_for_one(db, database_url, held, limit):
    """Two buys of 240 AAPL at 200 with room for one: exactly one passes, every time. With nothing
    held no position row makes the two wait for each other, so only the gate's lock does."""
    limits(db, max_position_notional=limit, max_orders_per_minute=100_000)
    with db.cursor() as cur:
        cur.execute("INSERT INTO positions (ticker, direction, quantity, avg_entry_price, current_price, asset_class) "
                    "SELECT 'AAPL', 'buy', %s, 200, 200, 'equity' WHERE %s > 0", (held, held))
    db.commit()
    trials, desks = 100, [Desk(Broker()), Desk(Broker())]
    barrier, got, errors = threading.Barrier(2), [[], []], []

    def work(k):
        try:
            for i in range(trials):
                barrier.wait(30)
                got[k].append(desks[k].order("AAPL", "buy", 240, f"r{i}-{k}"))
                if barrier.wait(30) == 0:  # one of them clears the way for the next trial
                    c = psycopg2.connect(database_url)
                    with c, c.cursor() as cur:
                        cur.execute("UPDATE orders SET state = 'cancelled' WHERE state = 'submitted'")
                    c.close()
        except Exception as exc:
            errors.append(exc)
            barrier.abort()

    threads = [threading.Thread(target=work, args=(k,)) for k in (0, 1)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    for a, b in zip(*got):
        assert sorted((a.state, b.state)) == ["risk_rejected", "submitted"]
        assert "position_notional" in (a if a.state == "risk_rejected" else b).reason
    assert one(db, "SELECT COUNT(*) FROM orders WHERE state = 'risk_rejected'") == trials


def test_resting_orders_use_up_the_limit_and_cancelling_frees_it(db):
    limits(db, max_position_notional=250_000)
    d = Desk(Broker())
    states = [d.order("AAPL", "buy", 480, f"o{n}").state for n in range(3)]
    assert states == ["submitted", "submitted", "risk_rejected"]
    oms.transition(db, "o0", "cancelled", {})
    db.commit()
    assert d.order("AAPL", "buy", 480, "o3").state == "submitted"
    assert gate.replay(db, one(db, "SELECT MAX(id) FROM risk_decisions"))["identical"]


def test_two_exits_cannot_sell_more_than_is_held(db):
    limits(db)
    with db.cursor() as cur:
        cur.execute("INSERT INTO positions (ticker, direction, quantity, avg_entry_price, current_price, asset_class) "
                    "VALUES ('AAPL', 'buy', 100, 200, 200, 'equity')")
    db.commit()
    d = Desk(Broker())
    assert d.order("AAPL", "sell", 60).state == "submitted"
    r = d.order("AAPL", "sell", 60)
    assert r.state == "risk_rejected" and "exit_quantity" in r.reason
    assert d.order("AAPL", "sell", 40).state == "submitted"


def test_a_busy_gate_refuses_and_nothing_reaches_the_broker(db, database_url, monkeypatch):
    monkeypatch.setitem(tdb.LOCK_SECONDS, tdb.GATE, 0.05)
    d = Desk()
    with held_lock(database_url, tdb.GATE):
        r = d.order("AAPL", "buy", 1)
    assert r.state == "risk_rejected" and "busy" in r.reason and d.broker.calls == []


def test_quotes_and_history_load_before_the_lock(db, database_url):
    """The network is slow: nobody may wait for it behind the gate's lock."""
    d = Desk()
    free = []

    async def quotes(need):
        c = psycopg2.connect(database_url)
        with c.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s)", (tdb.GATE,))
            free.append(cur.fetchone()[0])
        c.close()
        return await d.quotes(need)

    d.ex._quote_fn = quotes
    assert d.order("AAPL", "buy", 1).state == "filled"
    assert free == [True]
