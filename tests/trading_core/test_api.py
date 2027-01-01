"""Trading controls API on Postgres: admin auth fails closed, controls round-trip."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from routes.trading import router

ADMIN = {"X-Admin-Key": "s3cret-key"}


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("TRADING_ADMIN_KEYS", "other, s3cret-key")
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_changes_need_an_admin_key(client, monkeypatch):
    assert client.post("/trading/kill-switch", json={"on": True, "reason": "x"}).status_code == 401
    assert client.post("/trading/kill-switch", json={"on": True, "reason": "x"},
                       headers={"X-Admin-Key": "wrong"}).status_code == 401
    monkeypatch.setenv("TRADING_ADMIN_KEYS", "")
    assert client.post("/trading/kill-switch", json={"on": True, "reason": "x"}, headers=ADMIN).status_code == 503


def test_kill_switch_round_trip(client):
    assert client.post("/trading/kill-switch", json={"on": True}, headers=ADMIN).status_code == 400  # no reason
    r = client.post("/trading/kill-switch", json={"on": True, "reason": "vol spike"}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["on"]
    c = client.get("/trading/controls").json()
    assert c["kill_switch"]["on"] and c["kill_switch"]["reason"] == "vol spike"
    assert c["kill_switch"]["changed_by"].startswith("admin:")  # the key itself is never stored
    assert c["engine"]["name"].startswith("quant_engine")


def test_risk_limits_are_validated_and_versioned(client):
    assert client.put("/trading/risk-limits", json={"overrides": {"max_order_notional": -1}, "reason": "test"},
                      headers=ADMIN).status_code == 400
    assert client.put("/trading/risk-limits", json={"overrides": {"no_such_limit": 1}, "reason": "test"},
                      headers=ADMIN).status_code == 400
    r = client.put("/trading/risk-limits", json={"overrides": {"max_order_notional": 5000}, "reason": "smaller account"},
                   headers=ADMIN)
    assert client.put("/trading/risk-limits", json={"overrides": {}}, headers=ADMIN).status_code == 422  # no reason
    assert r.status_code == 200
    assert client.get("/trading/controls").json()["risk_limits"]["max_order_notional"] == 5000


def test_autonomy_and_approval_flow(client, db):
    import asyncio

    from trading.executor import Executor, OrderIntent
    from trading.quant import gateway

    assert client.put("/trading/agents/momentum", json={"level": 2, "reason": "a test"}, headers=ADMIN).status_code == 400
    assert client.put("/trading/agents/momentum", json={"level": 1}, headers=ADMIN).status_code == 422      # no reason
    assert client.put("/trading/agents/momentum", json={"level": 1, "reason": "a test"}, headers=ADMIN).json()["level"] == 1

    async def quotes(need):
        return {s: gateway.Quote(199.95, 200.05, ts=1_795_014_000.0) for s in need}

    ex = Executor(quote_fn=quotes, mode="paper", evidence=None, clock=lambda: 1_795_014_000.0)
    r = asyncio.run(ex.submit(OrderIntent("momentum", "AAPL", "buy", 5, cycle_id="c", client_order_id="c:AAPL:0", thesis="bet", meta={"rationale": "one source"})))
    assert r.state == "pending_approval"
    pend = client.get("/trading/approvals").json()
    assert [p["client_order_id"] for p in pend] == ["c:AAPL:0"]
    assert client.post("/trading/approvals/c:AAPL:0/decline", json={"note": "no"}).status_code == 401
    d = client.post("/trading/approvals/c:AAPL:0/decline", json={"note": "too dear"}, headers=ADMIN)
    assert d.status_code == 200 and d.json()["state"] == "declined"
    assert client.post("/trading/approvals/c:AAPL:0/decline", json={}, headers=ADMIN).status_code == 400            # no reason
    assert client.post("/trading/approvals/c:AAPL:0/decline", json={"note": "again"}, headers=ADMIN).status_code == 409
    h = client.get("/trading/orders/c:AAPL:0").json()
    assert [e["to_state"] for e in h["events"]] == ["proposed", "pending_approval", "declined"]
    dec_id = h["risk_decisions"][0]["id"]
    assert client.get(f"/trading/decisions/{dec_id}/replay").json()["identical"] is True
