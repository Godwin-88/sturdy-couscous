"""Alpaca's answers in Alpaca's own types.

The first real paper order (2026-12-31) was filled, and storing the answer failed: alpaca-py gives the
order id as a UUID, and every test had used text. The share was booked two minutes later by the sync.
"""

import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import pytest

pytest.importorskip("alpaca")
import requests
from alpaca.common.exceptions import APIError
from alpaca.trading.models import Order

import alpaca_client
from trading import oms
from trading.brokers import AlpacaBroker
from trading.executor import Executor, OrderIntent
from trading.quant import gateway

NOW = 1_795_014_000.0
pytestmark = pytest.mark.usefixtures("compared")


def answer(req, status="filled", filled="1", price="500"):
    at = datetime(2026, 12, 31, 17, 44, tzinfo=timezone.utc)
    return Order(id=uuid4(), client_order_id=req.client_order_id, created_at=at, updated_at=at, submitted_at=at, asset_id=uuid4(),
                 symbol=req.symbol, asset_class="us_equity", qty="1", filled_qty=filled, filled_avg_price=price, order_class="simple",
                 order_type="market", type="market", side=req.side, time_in_force="day", status=status, extended_hours=False)


@pytest.fixture
def client(monkeypatch):
    c = alpaca_client.AlpacaClient()

    class Api:
        reply = staticmethod(answer)

        def submit_order(self, req):
            out = self.reply(req)
            if isinstance(out, Exception):
                raise out
            return out
    api = Api()
    monkeypatch.setattr(alpaca_client.AlpacaClient, "is_configured", lambda self: True)
    monkeypatch.setattr(alpaca_client.AlpacaClient, "client", api, raising=False)
    c.__dict__["client"] = api
    c.paper = True
    return c


def submit(client, coid, side="buy"):
    async def quotes(need):
        return {s: gateway.Quote(499.95, 500.05, ts=NOW - 1) for s in need}
    ex = Executor(broker=AlpacaBroker(client), quote_fn=quotes, mode="paper", evidence=None, clock=lambda: NOW)
    return asyncio.run(ex.submit(OrderIntent("manual", "SPY", side, 1, client_order_id=coid, thesis="bet")))


def row(db, coid):
    db.rollback()
    return oms.get_order(db, coid)


def test_a_filled_order_is_booked_at_once(db, client):
    r = submit(client, "a1")
    assert r.state == "filled", r.reason
    o = row(db, "a1")
    assert float(o["avg_fill_price"]) == 500 and len(o["broker_order_id"]) == 36


def test_a_rejection_is_stored_with_its_raw_answer(db, client):
    client.client.reply = lambda req: answer(req, "rejected", "0", None)
    assert submit(client, "a2").state == "broker_rejected" and row(db, "a2")["state"] == "broker_rejected"


class Http(Exception):
    def __init__(self, code):
        self.response = type("R", (), {"status_code": code})()


@pytest.mark.parametrize("exc,state", [
    (requests.ConnectionError("reset after the request was sent"), "unknown"), (requests.ReadTimeout("no answer"), "unknown"),
    (requests.JSONDecodeError("not JSON", "", 0), "unknown"),
    (APIError('{"code": 50010000, "message": "internal"}', Http(500)), "unknown"), (APIError('{"code": 50410000, "message": "late"}', Http(504)), "unknown"),
    (APIError('{"code": 40310000, "message": "insufficient buying power"}', Http(403)), "submit_failed"),
    (APIError('{"code": 42210000, "message": "bad"}', Http(422)), "submit_failed"), (ValueError("refused before sending"), "submit_failed")])
def test_no_clear_answer_is_not_called_unsent(db, client, exc, state):
    """An order that Alpaca may hold must stay open here until Alpaca has been asked."""
    client.client.reply = lambda req: exc
    assert submit(client, "a3").state == state and row(db, "a3")["state"] == state


def test_an_option_order_follows_the_same_rule(client):
    client.client.reply = lambda req: requests.ReadTimeout("no answer")
    r = asyncio.run(client._submit_option("SPY270115C00500000", 1, "buy", client_order_id="o1"))
    assert r.status == "error" and r.raw["unclear"] is True
    client.client.reply = lambda req: answer(req)
    r = asyncio.run(client._submit_option("SPY270115C00500000", 1, "buy", client_order_id="o2"))
    assert isinstance(r.order_id, str) and isinstance(r.raw["id"], str)
