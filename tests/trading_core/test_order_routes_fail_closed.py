"""UI order routes fail closed: broker errors and unknown venues never become fills."""

import sys
import types

import pytest
from fastapi import HTTPException

import agent.alpaca_client as agent_alpaca
from routes import crypto as crypto_routes
from routes import signals as sig


class Audit:
    """Stand-in for the Postgres connection: records order_audit writes."""

    def __init__(self):
        self.rows = []

    def __call__(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        if "order_audit" in sql:
            self.rows.append(params)

    def commit(self):
        pass

    def close(self):
        pass


@pytest.fixture
def audit(monkeypatch):
    a = Audit()
    monkeypatch.setattr(sig, "_conn", a)
    return a


def req(**kw):
    base = dict(ticker="AAPL", direction="buy", quantity=1.0)
    return sig.PlaceOrderRequest(**(base | kw))


@pytest.mark.parametrize("venue", ["kraken", "ibkr"])
def test_unconnected_venues_are_refused_not_simulated(audit, venue):
    with pytest.raises(HTTPException) as e:
        sig.place_order(req(venue=venue))
    assert e.value.status_code == 501 and audit.rows == []


def test_broker_error_is_an_error_not_a_simulated_fill(audit, monkeypatch):
    class Broken:
        paper = True

        def is_configured(self):
            return True

        async def place_order(self, *a, **k):
            raise RuntimeError("connection reset")

    monkeypatch.setattr(agent_alpaca, "alpaca", Broken())
    with pytest.raises(HTTPException) as e:
        sig.place_order(req())
    assert e.value.status_code == 502 and "not confirmed" in e.value.detail
    assert audit.rows == []


def test_simulation_never_invents_a_price(audit, monkeypatch):
    class Unconfigured:
        def is_configured(self):
            return False

    monkeypatch.setattr(agent_alpaca, "alpaca", Unconfigured())
    fake_yf = types.SimpleNamespace(Ticker=lambda t: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setitem(sys.modules, "yfinance", fake_yf)
    with pytest.raises(HTTPException) as e:
        sig.place_order(req())
    assert e.value.status_code == 503 and audit.rows == []
    # With a limit price, the simulated fill is at that price and labelled as simulated.
    out = sig.place_order(req(order_type="limit", limit_price=187.5))
    assert out["mode"] == "simulated" and out["status"] == "simulated_fill" and out["fill_price"] == 187.5
    assert len(audit.rows) == 1 and "simulated" in audit.rows[0]


def test_crypto_confirm_does_not_audit_a_rejected_order(monkeypatch):
    import asyncio
    import json

    class R:
        def get(self, k):
            return json.dumps({"pair": "BTC/USD", "qty": 0.1, "side": "buy"})

        def delete(self, k):
            pass

    class Rejecting:
        async def place_crypto_order(self, *a, **k):
            return agent_alpaca.AlpacaOrderResult(order_id="error", symbol="BTC/USD", side="buy", qty=0.1,
                                                  filled_qty=0, filled_avg_price=None, status="error",
                                                  raw={"error": "kill_switch: trading halted"}, http_status=422)

    monkeypatch.setattr(crypto_routes, "_r", lambda: R())
    monkeypatch.setattr(agent_alpaca, "alpaca", Rejecting())
    psycopg2 = pytest.importorskip("psycopg2")
    monkeypatch.setattr(psycopg2, "connect", lambda **k: pytest.fail("rejected order must not be audited"))
    body = crypto_routes.ConfirmRequest(proposal_token="t", pair="BTC/USD", side="buy", qty=0.1)
    with pytest.raises(HTTPException) as e:
        asyncio.run(crypto_routes.confirm(body))
    assert e.value.status_code == 422 and "kill_switch" in e.value.detail
