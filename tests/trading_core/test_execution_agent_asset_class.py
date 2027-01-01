"""Regression: signals label stocks `equity_xstock`, which the executor refused, so no
agent order ever reached the risk gate."""

import asyncio

import pytest

from execution_agent import ExecutionAgent
from trading import controls, gate, oms
from trading.brokers import BrokerResult
from trading.executor import Executor
from trading.quant import gateway

NOW = 1_795_014_000.0

pytestmark = pytest.mark.usefixtures("compared")  # the fake broker is a real venue


class RecordingBroker:
    name = "fake"
    real = True

    def __init__(self):
        self.orders = []

    async def submit(self, order, reference_price):
        self.orders.append(order)
        return BrokerResult("filled", "b-1", float(order["quantity"]), reference_price, 0.0)


async def quotes(need):
    return {s: gateway.Quote(499.95, 500.05, ts=NOW - 1) for s in need}


def submit(broker, **order):
    ex = Executor(broker=broker, quote_fn=quotes, mode="paper", evidence=lambda k, p: None, clock=lambda: NOW)
    base = {"ticker": "SPY", "direction": "buy", "quantity": 10, "asset_class": "equity_xstock", "thesis": "bet", "evidence": {"n": 100.0, "z_bar": 0.1}}
    [res] = asyncio.run(ExecutionAgent(mode="paper", executor=ex).run([{**base, **order}], cycle_id="c1"))
    return res


def test_xstock_is_gated_as_equity_and_waits_for_approval(db):
    broker = RecordingBroker()
    r = submit(broker)
    assert r["state"] == "pending_approval" and broker.orders == []  # orchestrator is L1
    hist = oms.order_history(db, r["client_order_id"])
    assert len(hist["risk_decisions"]) == 1 and hist["risk_decisions"][0]["approved"]
    assert oms.get_order(db, r["client_order_id"])["asset_class"] == "equity"
    assert gate.replay(db, hist["risk_decisions"][0]["id"])["identical"]


def test_xstock_over_the_risk_limits_is_rejected(db):
    broker = RecordingBroker()
    assert submit(broker, quantity=100_000)["state"] == "risk_rejected"
    assert broker.orders == []


def test_kill_switch_stops_xstock_orders(db):
    controls.trip_kill_switch(db, "test", "test")
    db.commit()
    broker = RecordingBroker()
    assert submit(broker)["state"] == "risk_rejected"
    assert broker.orders == []


@pytest.mark.parametrize("asset_class", ["macro_proxy", "nonsense"])
def test_unmapped_asset_class_is_still_refused(db, asset_class):
    broker = RecordingBroker()
    assert submit(broker, asset_class=asset_class)["state"] == "invalid"
    assert broker.orders == []
