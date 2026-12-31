"""Orders placed through AlpacaClient.place_* (UI routes, hedge agent) pass the gate too."""

import asyncio

import pytest

import alpaca_client as ac
from trading import controls, manual
from trading.quant import gateway

pytestmark = pytest.mark.usefixtures("compared")


class FakeAlpaca(ac.AlpacaClient):
    def __init__(self):
        super().__init__()
        self.key_id, self.secret_key, self.paper = "k", "s", True
        self.sent = []

    def is_configured(self):
        return True

    async def _submit_equity(self, symbol, side, qty, order_type="market", limit_price=None, client_order_id=None):
        self.sent.append(client_order_id)
        return ac.AlpacaOrderResult(order_id="alp-1", symbol=symbol, side=side, qty=qty, filled_qty=0,
                                    filled_avg_price=None, status="accepted", raw={}, http_status=200)


@pytest.fixture
def fixed_quotes(monkeypatch):
    async def fake(need, broker):
        return {i: gateway.Quote(199.95, 200.05, ts=__import__("time").time()) for i in need}

    monkeypatch.setattr("trading.executor.default_quotes", fake)
    monkeypatch.setattr("agent.trading.executor.default_quotes", fake)  # same module under agent.trading


def test_ui_order_is_gated_and_sent_with_client_order_id(db, fixed_quotes):
    cli = FakeAlpaca()
    r = asyncio.run(cli.place_order("AAPL", "buy", 10))
    assert r.status == "accepted" and r.http_status == 200
    assert len(cli.sent) == 1 and cli.sent[0].startswith("manual-")


def test_ui_order_rejected_by_gate_never_reaches_alpaca(db, fixed_quotes):
    controls.set_kill_switch(db, True, "halt", "ops")
    db.commit()
    cli = FakeAlpaca()
    r = asyncio.run(cli.place_order("AAPL", "buy", 10))
    assert r.status == "error" and r.http_status == 422 and "kill_switch" in r.raw["error"]
    assert cli.sent == []


def test_unconfigured_client_still_simulates_without_a_broker(db):
    cli = ac.AlpacaClient()
    cli.key_id = ""
    r = asyncio.run(cli.place_order("AAPL", "buy", 1))
    assert r.status == "simulated"
