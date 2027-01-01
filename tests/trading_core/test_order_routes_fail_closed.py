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
    base = dict(ticker="AAPL", direction="buy", quantity=1.0, reason="a test order")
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
    body = crypto_routes.ConfirmRequest(proposal_token="t", pair="BTC/USD", side="buy", qty=0.1, reason="a test order")
    with pytest.raises(HTTPException) as e:
        asyncio.run(crypto_routes.confirm(body))
    assert e.value.status_code == 422 and "kill_switch" in e.value.detail


def _alpaca(monkeypatch, **result):
    class Broker:
        paper = True

        def is_configured(self):
            return True

        async def place_order(self, *a, **k):
            return types.SimpleNamespace(**({"order_id": "b1", "status": "accepted", "filled_qty": 0, "filled_avg_price": 0.0, "raw": {"client_order_id": "manual-1"}} | result))

    monkeypatch.setattr(agent_alpaca, "alpaca", Broker())


def test_an_accepted_order_is_not_reported_as_filled(audit, monkeypatch):
    """Regression: an order the broker had only accepted came back with the market's price as its fill."""
    _alpaca(monkeypatch)
    r = sig.place_order(req(order_type="limit", limit_price=90.0))
    assert r["status"] == "accepted" and r["fill_price"] is None and r["filled_qty"] == 0 and r["client_order_id"] == "manual-1"
    assert audit.rows[0][5] is None and audit.rows[0][6] is None


def test_a_fill_is_reported_with_its_own_price(audit, monkeypatch):
    _alpaca(monkeypatch, status="filled", filled_qty=1, filled_avg_price=101.25)
    r = sig.place_order(req())
    assert (r["status"], r["fill_price"], r["filled_qty"]) == ("filled", 101.25, 1)


def test_a_preview_without_a_price_is_refused(audit, monkeypatch):
    """Regression: the preview assumed $100 when it had no price."""
    class Store(dict):
        def setex(self, k, t, v):
            self[k] = v

    monkeypatch.setattr(sig.redis, "Redis", lambda **k: Store())
    monkeypatch.setattr(sig, "_price", lambda t: None)
    with pytest.raises(HTTPException) as e:
        sig.place_order(req(preview=True))
    assert e.value.status_code == 503 and "no market price" in e.value.detail
    monkeypatch.setattr(sig, "_price", lambda t: {"price": 50.0, "bid": 49.95, "ask": 50.05, "at": 1.0})
    monkeypatch.setattr(sig, "_traded", lambda t: (0.01, 1e6))
    v = sig.place_order(req(preview=True, quantity=10))["risk_preview"]
    # Half the spread is 10 bp of $500 = $0.50; the fee and the impact come on top.
    assert v["market_price"] == 50.0 and v["estimated_notional_usd"] == 500 and 0.5 < v["estimated_fee_usd"] < 1.5
