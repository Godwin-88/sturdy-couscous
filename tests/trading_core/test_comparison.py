"""Plan OER1: a broker that cannot be read is "unknown", never an empty account."""

import asyncio
import types
from pathlib import Path

import psycopg2
import pytest

import alpaca_client
from common.connectors import BrokerUnavailable
from trading import comparison, controls, gate, reconcile
from trading.brokers import BrokerResult, SimulatedBroker
from trading.executor import Executor, OrderIntent
from trading.quant import gateway

NOW = 1_795_014_000.0
MIGRATION = Path(__file__).resolve().parents[2] / "infra/postgres/migrations/011_comparison_state.sql"


class Client:
    paper = True

    def __init__(self, held=None):
        self.held, self.reads = held, 0

    def is_configured(self):
        return True

    async def get_positions(self):
        self.reads += 1
        if isinstance(self.held, Exception):
            raise self.held
        return self.held or []


class Alpaca:
    name, real = "alpaca", True

    def __init__(self, held=None):
        self.client, self.sent = Client(held), []

    async def submit(self, order, reference_price):
        self.sent.append(order)
        return BrokerResult("filled", f"b-{len(self.sent)}", float(order["quantity"]), reference_price, 0.0)


REFUSED = BrokerUnavailable("Alpaca did not give the positions: request is not authorized")


async def quotes(need):
    return {s: gateway.Quote(499.95, 500.05, ts=NOW - 1) for s in need}


def order(broker, side="buy", qty=1, coid="c:SPY:0"):
    ex = Executor(broker=broker, quote_fn=quotes, mode="paper", evidence=None, clock=lambda: NOW)
    return asyncio.run(ex.submit(OrderIntent("manual", "SPY", side, qty, client_order_id=coid, thesis="bet")))


def hold(db, qty=100, venue="alpaca"):
    with db.cursor() as cur:
        cur.execute("INSERT INTO positions (ticker, venue, asset_class, direction, quantity, avg_entry_price, current_price, status) "
                    "VALUES ('SPY', %s, 'equity', 'buy', %s, 500, 500, 'open')", (venue, qty))
    db.commit()


def seen(db, state, minutes_ago, venue="alpaca", reason=None):
    with db.cursor() as cur:
        cur.execute("INSERT INTO reconciliation_runs (ok, state, venue, reason, checked, created_at) "
                    "VALUES (%s, %s, %s, %s, 0, to_timestamp(%s))", (state == "ok", state, venue, reason, NOW - 60 * minutes_ago))
    db.commit()


def rows(db, sql):
    db.rollback()
    with db.cursor() as cur:
        cur.execute(sql)
        return cur.fetchall()


def compare(broker, **kw):
    from trading.db import connect

    return asyncio.run(comparison.compare(connect, broker, now=NOW, **kw))


def test_refused_keys_give_unknown_and_leave_the_switch_alone(db):
    hold(db)  # an empty answer would have been a break of 100 SPY
    out = compare(Alpaca(REFUSED))
    assert out["state"] == "unknown" and not out["ok"] and out["breaks"] == [] and out["checked"] == 0
    assert "not authorized" in out["reason"]
    assert rows(db, "SELECT ok, state, venue, halted FROM reconciliation_runs") == [(False, "unknown", "alpaca", False)]
    assert not controls.get_kill_switch(db).on


def test_an_empty_account_is_still_a_break(db):
    hold(db)
    out = compare(Alpaca([]))
    db.rollback()
    assert out["state"] == "break" and out["halted"] and controls.get_kill_switch(db).on


def test_other_errors_show_their_type_only(db):
    out = compare(Alpaca(RuntimeError("GET https://broker/?signature=abc")))
    assert out["reason"] == "RuntimeError"


@pytest.mark.parametrize("minutes, state", [(14, "filled"), (16, "risk_rejected")])
def test_new_risk_needs_a_good_comparison_of_the_last_quarter_hour(db, minutes, state):
    hold(db)
    seen(db, "ok", minutes)
    broker = Alpaca(REFUSED)
    r = order(broker)
    assert r.state == state, r.reason
    if state == "risk_rejected":
        assert "not compared with alpaca since" in r.reason and "not authorized" in r.reason and broker.sent == []


def test_an_exit_passes_while_the_broker_cannot_be_read(db):
    hold(db)
    seen(db, "ok", 600)
    assert order(Alpaca(REFUSED), side="sell", qty=100).state == "filled"


def test_an_order_asks_once_more_before_it_is_refused(db):
    hold(db)
    broker = Alpaca([{"symbol": "SPY", "qty": 100}])
    assert order(broker).state == "filled" and broker.client.reads == 1
    assert order(broker, coid="c:SPY:1").state == "filled" and broker.client.reads == 1  # still fresh


def test_a_broker_that_just_failed_is_not_asked_by_every_order(db):
    broker = Alpaca(REFUSED)
    assert [order(broker, coid=f"c:SPY:{n}").state for n in range(3)] == ["risk_rejected"] * 3
    assert broker.client.reads == 1


def test_a_found_difference_is_not_healed_by_an_older_good_run(db):
    seen(db, "ok", 5)
    seen(db, "break", 2)
    hold(db)
    assert "found a difference" in comparison.problem(comparison.last(db, "alpaca", NOW))


def test_a_comparison_from_the_future_or_of_another_venue_proves_nothing(db):
    seen(db, "ok", -60)
    seen(db, "ok", 1, venue="tradier")
    assert comparison.problem(comparison.last(db, "alpaca", NOW))
    assert comparison.problem(comparison.last(db, "tradier", NOW)) is None


def test_a_fill_on_its_way_is_not_called_a_break_before_an_order(db):
    with db.cursor() as cur:
        cur.execute("INSERT INTO orders (client_order_id, agent_name, symbol, side, quantity, venue, state) "
                    "VALUES ('x', 'manual', 'SPY', 'buy', 5, 'alpaca', 'submitted')")
    db.commit()
    held = [{"symbol": "SPY", "qty": 5}]
    out = compare(Alpaca(held), while_ordering=True)
    assert out["state"] == "unknown" and "SPY" in out["reason"]
    assert compare(Alpaca(held + [{"symbol": "AAPL", "qty": 1}]))["state"] == "break"  # the cycle still judges


def test_every_decision_replays_with_and_without_a_comparison(db):
    seen(db, "ok", 16)
    order(Alpaca(REFUSED))
    order(SimulatedBroker(), coid="c:SPY:1")
    got = rows(db, "SELECT id, approved, request ? 'comparison' FROM risk_decisions ORDER BY id")
    assert [g[1:] for g in got] == [(False, True), (True, False)]
    for g in got:
        assert gate.replay(db, g[0])["identical"]


def test_the_simulation_and_the_relay_need_no_comparison():
    assert not comparison.needed(SimulatedBroker())
    assert not comparison.needed(types.SimpleNamespace(real=True, name="dreamdex"))
    assert comparison.needed(Alpaca())


def test_the_alpaca_client_raises_instead_of_answering_empty(monkeypatch):
    class APIError(Exception):
        message = "request is not authorized"

    class Trading:
        def get_all_positions(self):
            raise APIError("raw text with an address")

        get_account = get_all_positions

    monkeypatch.setattr(alpaca_client.AlpacaClient, "is_configured", lambda self: True)
    monkeypatch.setattr(alpaca_client.AlpacaClient, "client", property(lambda self: Trading()))
    c = alpaca_client.AlpacaClient()
    for read in (c.get_positions, c.get_account):
        with pytest.raises(BrokerUnavailable, match="request is not authorized") as e:
            asyncio.run(read())
        assert "address" not in str(e.value)


def test_the_migration_keeps_old_runs_and_can_run_twice(database_url):
    conn = psycopg2.connect(database_url)
    try:
        with conn.cursor() as cur:
            cur.execute("CREATE SCHEMA old_shape; SET LOCAL search_path = old_shape")
            cur.execute("CREATE TABLE reconciliation_runs (id BIGSERIAL PRIMARY KEY, ok BOOLEAN NOT NULL, checked INT NOT NULL, "
                        "breaks JSONB NOT NULL DEFAULT '[]', halted BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())")
            cur.execute("INSERT INTO reconciliation_runs (ok, checked) VALUES (TRUE, 1), (FALSE, 1)")
            cur.execute(MIGRATION.read_text())
            cur.execute("INSERT INTO reconciliation_runs (ok, checked) VALUES (FALSE, 0)")  # a writer that does not know the column
            cur.execute(MIGRATION.read_text())
            cur.execute("SELECT state, venue FROM reconciliation_runs ORDER BY id")
            assert cur.fetchall() == [("ok", None), ("break", None), ("unknown", None)]
    finally:
        conn.rollback()
        conn.close()


def test_a_fill_at_alpaca_reaches_the_ledger(db):
    """The agent asked for its broker by a name that had been removed: every cycle failed and no fill was read."""
    import execution_agent

    class Slow(Alpaca):
        async def submit(self, order, reference_price):
            self.sent.append(order)
            return BrokerResult("accepted", "b-1")
    broker = Slow([])
    result = order(broker, qty=2)
    assert result.state == "submitted", result.reason

    async def reported(coid):
        assert coid == "c:SPY:0"
        return {"id": "b-1", "status": "filled", "filled_qty": 2.0, "filled_avg_price": 500.0}
    broker.client.get_order_by_client_id = reported
    agent = execution_agent.ExecutionAgent(mode="paper", executor=Executor(broker=broker, quote_fn=quotes, mode="paper", evidence=None, clock=lambda: NOW))
    assert asyncio.run(agent.sync_open_orders()) == 1
    db.rollback()
    with db.cursor() as cur:
        cur.execute("SELECT o.state, p.quantity::float8 FROM orders o JOIN positions p ON p.ticker = o.symbol")
        assert cur.fetchall() == [("filled", 2.0)]


def on_its_way(db, side, qty, filled=0, coid="w1"):
    with db.cursor() as cur:
        cur.execute("INSERT INTO orders (client_order_id, agent_name, venue, symbol, asset_class, side, quantity, filled_qty, state) "
                    "VALUES (%s, 'manual', 'alpaca', 'SPY', 'equity', %s, %s, %s, 'submitted')", (coid, side, qty, filled))
    db.commit()


def compare_at(db, held, now):
    return reconcile.run(db, [{"symbol": "SPY", "qty": held}] if held else [], venue="alpaca", now=now)


def test_a_sale_being_filled_does_not_stop_trading_and_a_lasting_difference_does(db):
    """The first paper sale tripped the kill switch: the broker had filled it, the ledger had not booked it yet."""
    hold(db, 1)
    on_its_way(db, "sell", 1)
    r = compare_at(db, 0, NOW)
    assert r["state"] == "unknown" and "SPY are still being filled" in r["reason"] and not controls.get_kill_switch(db).on
    assert compare_at(db, 0, NOW + 299)["state"] == "unknown"
    assert compare_at(db, 0, NOW + 301)["state"] == "break" and controls.get_kill_switch(db).on


@pytest.mark.parametrize("side,qty,held", [("sell", 1, 1), ("sell", 5, 11), ("buy", 5, 9), ("buy", 5, 16)])
def test_an_open_order_excuses_only_what_it_can_fill(db, side, qty, held):
    """10 in the ledger: too much, too little, or the wrong way round is a break at once."""
    hold(db, 10)
    on_its_way(db, side, qty)
    assert compare_at(db, held, NOW)["state"] == "break" and controls.get_kill_switch(db).on


def test_a_partly_filled_order_excuses_only_the_rest(db):
    hold(db, 10)
    on_its_way(db, "buy", 5, filled=3)
    assert compare_at(db, 12, NOW)["state"] == "unknown"
    assert compare_at(db, 13, NOW + 1)["state"] == "break"
