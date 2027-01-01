"""Connectors set up on the Settings page: stored safely, really used, and orders go where chosen."""

import asyncio
import json
import sys

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from common import credentials
from common.connectors import checks, llm, registry, store, venues

ADMIN = "admin-key-for-tests"
PASS = "four quiet words here"


@pytest.fixture
def app(db, monkeypatch):
    monkeypatch.setenv("CONNECTORS_STORE", "on")
    monkeypatch.setenv("CREDENTIALS_MASTER_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("TRADING_ADMIN_KEYS", ADMIN)
    for f in registry.BY_ENV:
        monkeypatch.delenv(f, raising=False)
    store.cache.clear()
    with db.cursor() as cur:
        cur.execute("INSERT INTO connector_choices (name, value, updated_by) VALUES ('orders', '{}', 'migration') ON CONFLICT DO NOTHING")
    db.commit()
    from routes import settings

    settings._failures.update(n=0, until=0.0)
    a = FastAPI()
    a.include_router(settings.router)
    yield TestClient(a)
    store.cache.clear()


@pytest.fixture
def me(app):
    token = app.post("/api/settings/register", json={"username": "owner", "passphrase": PASS}).json()["token"]
    app.headers["Authorization"] = f"Bearer {token}"
    return app


@pytest.fixture
def works(monkeypatch):
    async def ok(cid, v):
        return {"ok": True, "message": "fine", "account": str(hash(v.get("key_id") or v.get("api_key")))}
    monkeypatch.setattr(checks, "check", ok)


def save(c, cid, **values):
    return c.put(f"/api/settings/connectors/{cid}", json={"values": values})


# ── Account ──────────────────────────────────────────────────────────────────

def test_only_one_owner_and_no_access_without_sign_in(app):
    assert app.get("/api/settings/account").json()["exists"] is False
    assert app.get("/api/settings/connectors").status_code == 401
    assert app.post("/api/settings/register", json={"username": "owner", "passphrase": "short"}).status_code == 400
    assert app.post("/api/settings/register", json={"username": "owner", "passphrase": PASS}).status_code == 200
    assert app.post("/api/settings/register", json={"username": "second", "passphrase": PASS}).status_code == 409


def test_wrong_passphrases_slow_down(app):
    app.post("/api/settings/register", json={"username": "owner", "passphrase": PASS})
    codes = [app.post("/api/settings/login", json={"username": "owner", "passphrase": "x" * 12}).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


def test_the_old_public_signing_secret_opens_nothing(me):
    import hashlib
    import hmac

    good = me.headers["Authorization"].split()[1]
    payload = good.rsplit(".", 1)[0]
    forged = hmac.new(b"graphalpha-dev-hmac-secret-change-me", payload.encode(), hashlib.sha256).hexdigest()
    r = me.get("/api/settings/connectors", headers={"Authorization": f"Bearer {payload}.{forged}"})
    assert r.status_code == 401


def test_a_new_passphrase_ends_earlier_sign_ins(me):
    assert me.post("/api/settings/reset-passphrase", json={"passphrase": PASS + "!"}, headers={"X-Admin-Key": "no"}).status_code == 401
    assert me.post("/api/settings/reset-passphrase", json={"passphrase": PASS + "!"}, headers={"X-Admin-Key": ADMIN}).status_code == 200
    assert me.get("/api/settings/connectors").status_code == 401


# ── Storage ──────────────────────────────────────────────────────────────────

def test_a_secret_goes_in_and_never_comes_out(me, works, db):
    secret = "sk-test-0123456789abcdef"
    assert save(me, "openai", api_key=secret, model="m1").json()["saved"] is True
    for path in ("connectors", "log"):
        assert secret not in me.get(f"/api/settings/{path}").text
    with db.cursor() as cur:
        cur.execute("SELECT row_to_json(c)::text FROM connector_settings c UNION ALL SELECT row_to_json(l)::text FROM connector_log l")
        assert not any(secret in r[0] for r in cur.fetchall())
    assert store.values("openai")["api_key"] == secret


def test_without_the_master_key_nothing_is_saved(me, works, monkeypatch, db):
    # credentials.py used to store the plain text in this case
    monkeypatch.setenv("AUTH_HMAC_SECRET", "x")
    token = credentials.issue_token(1, _hash(db))
    monkeypatch.delenv("CREDENTIALS_MASTER_KEY")
    me.headers["Authorization"] = f"Bearer {token}"
    assert save(me, "openai", api_key="sk-plain-text-key", model="m").status_code == 503
    with db.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM connector_settings")
        assert cur.fetchone()[0] == 0


def _hash(db):
    with db.cursor() as cur:
        cur.execute("SELECT passphrase_hash FROM users")
        return cur.fetchone()[0]


def test_a_saved_connector_is_used_whole_and_env_is_the_fallback(me, works, monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY_ID", "PKENV")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "env-secret")
    assert store.values("alpaca")["key_id"] == "PKENV"
    save(me, "alpaca", key_id="PKSAVED", secret_key="saved-secret")
    assert (store.env("ALPACA_API_KEY_ID"), store.env("ALPACA_API_SECRET_KEY")) == ("PKSAVED", "saved-secret")
    me.delete("/api/settings/connectors/alpaca")
    assert store.env("ALPACA_API_KEY_ID") == "PKENV"


@pytest.mark.parametrize("v", ["your_alpaca_paper_key_id", "# get from console", "change-me", "  "])
def test_a_placeholder_is_not_a_key(monkeypatch, v):
    monkeypatch.setenv("ALPACA_API_KEY_ID", v)
    assert store.env("ALPACA_API_KEY_ID") == ""


def test_the_alpaca_client_follows_the_settings_without_a_restart(me, works):
    from agent.alpaca_client import AlpacaClient

    c = AlpacaClient()
    assert not c.is_configured()
    save(me, "alpaca", key_id="PK1", secret_key="s1")
    assert c.is_configured() and (c.key_id, c.paper) == ("PK1", True)
    first = c.client
    save(me, "alpaca", key_id="PK2", secret_key="s2")
    assert c.client is not first and c.key_id == "PK2"


def test_a_database_failure_keeps_the_known_keys(me, works, monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY_ID", "PKENV")
    save(me, "alpaca", key_id="PK1", secret_key="s1")
    assert store.env("ALPACA_API_KEY_ID") == "PK1"
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none")
    store.cache.expire()
    assert store.env("ALPACA_API_KEY_ID") == "PK1"


def test_a_saved_key_is_not_sent_to_a_new_address(me, works):
    save(me, "custom_ai", base_url="https://one.example/v1", api_key="k-secret-123", model="m")
    r = me.post("/api/settings/connectors/custom_ai/check", json={"values": {"base_url": "https://evil.example/v1"}})
    assert r.status_code == 400 and "enter API key again" in r.json()["detail"]


def test_a_failed_check_is_saved_only_on_request(me, monkeypatch):
    async def bad(cid, v):
        return {"ok": False, "message": "refused"}
    monkeypatch.setattr(checks, "check", bad)
    r = save(me, "fred", api_key="abc").json()
    assert (r["saved"], r["can_force"]) == (False, True)
    r = me.put("/api/settings/connectors/fred", json={"values": {"api_key": "abc"}, "anyway": True}).json()
    assert r["saved"] is True
    state = {c["id"]: c["state"] for c in me.get("/api/settings/connectors").json()["connectors"]}
    assert state["fred"] == "problem"


def test_a_real_money_network_is_never_saved(me, monkeypatch):
    async def mainnet(http, url):
        return 5031
    monkeypatch.setattr(checks, "_rpc", mainnet)
    r = me.put("/api/settings/connectors/dreamdex", json={
        "values": {"rpc_url": "https://api.infra.mainnet.somnia.network", "private_key": "0x" + "1" * 64}, "anyway": True}).json()
    assert r["saved"] is False and r["can_force"] is False


def test_a_relay_gets_its_own_settings_only_with_the_token(me, works):
    save(me, "dreamdex", private_key="0xkey", send="1")
    assert me.get("/api/settings/service/dreamdex").status_code == 404
    h = {"X-Relay-Token": credentials.relay_token()}
    env = me.get("/api/settings/service/dreamdex", headers=h).json()
    assert env["SOMNIA_PRIVATE_KEY"] == "0xkey" and env["DRY_RUN"] == "0" and env["DREAMDEX_NETWORK"] == "testnet"
    assert me.get("/api/settings/service/alpaca", headers=h).status_code == 404


# ── AI ───────────────────────────────────────────────────────────────────────

def test_the_chosen_model_answers_for_the_whole_platform(me, works):
    assert llm.active() is None
    save(me, "groq", api_key="g", model="fast")
    save(me, "anthropic", api_key="a", model="claude-opus-5-6")
    assert me.put("/api/settings/ai", json={"provider": "anthropic"}).status_code == 200
    assert llm.active().provider == "anthropic"
    assert me.put("/api/settings/ai", json={"provider": "mistral"}).status_code == 409
    me.put("/api/settings/ai", json={"provider": "none"})
    assert llm.active() is None


def test_requests_leave_out_what_a_provider_refuses():
    """Claude 4.7+ refuses a temperature below 1; OpenAI renamed the limit; thinking uses part of it."""
    def req(cid):
        return llm.request(llm.build(cid, {"api_key": "k", "model": "m"}), [], 8, 0.0)
    assert "temperature" not in req("anthropic") and req("anthropic")["max_tokens"] > 1000
    assert "max_tokens" not in req("openai") and req("openai")["max_completion_tokens"] > 1000
    assert req("groq") == {"model": "m", "messages": [], "max_tokens": 8, "temperature": 0.0}


def test_a_refused_option_is_left_out_once(monkeypatch):
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append(body)
        if "temperature" in body:
            return httpx.Response(400, json={"error": {"message": "temperature is not supported"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ready"}}]})
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler)))
    assert llm.chat(llm.Model("custom_ai", "x", "http://x/v1", "", "m"), [], 5, 0.2)["content"] == "ready"
    assert len(sent) == 2


def test_a_thinking_model_gets_its_own_turn_back(monkeypatch):
    from agent import fe_agent

    seen = []
    signed = {"id": "c1", "type": "function", "function": {"name": "nope", "arguments": "{}"},
              "extra_content": {"google": {"thought_signature": "sig"}}}

    def fake(ai, messages, *a, **k):
        seen.append(json.loads(json.dumps(messages)))
        return {"content": "", "tool_calls": [signed], "reasoning_content": "because"} if len(seen) == 1 else {"content": "done"}
    monkeypatch.setattr(llm, "chat", fake)
    fe_agent.run("hello", fe_agent.chosen_model(None), call_tool=lambda *a, **k: {"ok": True})
    turn = next(m for m in seen[1] if m["role"] == "assistant")
    assert turn["tool_calls"][0]["extra_content"] == signed["extra_content"] and turn["reasoning_content"] == "because"


# ── Practice brokers ─────────────────────────────────────────────────────────

class Exchange:
    """Binance's testnet, as documented, with one resting state per order."""

    def __init__(self):
        self.orders, self.coins, self.fee_in_coin = {}, {"BTC": 1.0, "USDT": 10_000.0}, 0.0

    def __call__(self, request):
        p, path = dict(httpx.QueryParams(request.url.query)), request.url.path
        if path.endswith("exchangeInfo"):
            return httpx.Response(200, json={"symbols": [{"filters": [{"filterType": "LOT_SIZE", "minQty": "0.00001000", "stepSize": "0.00001000"}]}]})
        if path.endswith("bookTicker"):
            return httpx.Response(200, json={"bidPrice": "99.95", "askPrice": "100.05"})
        assert request.headers["X-MBX-APIKEY"] and "signature" in p
        if path.endswith("account"):
            return httpx.Response(200, json={"canTrade": True, "uid": 7, "balances": [
                {"asset": a, "free": str(q), "locked": "0"} for a, q in self.coins.items()]})
        if path.endswith("myTrades"):
            o = next(o for o in self.orders.values() if str(o["orderId"]) == p["orderId"])
            return httpx.Response(200, json=[{"commission": str(o["fee"]), "commissionAsset": "BTC", "price": "100"}])
        if request.method == "POST":
            q, sign = float(p["quantity"]), 1 if p["side"] == "BUY" else -1
            if q > 5:
                return httpx.Response(400, json={"code": -2010, "msg": "Account has insufficient balance"})
            fee = q * self.fee_in_coin if sign > 0 else 0.0
            self.coins["BTC"] += sign * q - fee
            self.orders[p["newClientOrderId"]] = {"orderId": len(self.orders) + 1, "executedQty": str(q), "status": "FILLED",
                                                  "cummulativeQuoteQty": str(q * 100), "fee": fee}
            return httpx.Response(200, json={"orderId": len(self.orders)})
        o = self.orders.get(p["origClientOrderId"])
        return httpx.Response(200, json=o) if o else httpx.Response(400, json={"code": -2013, "msg": "Order does not exist."})


@pytest.fixture
def exchange(monkeypatch):
    ex = Exchange()
    init = venues.Venue.__init__
    monkeypatch.setattr(venues.Venue, "__init__", lambda self, f, transport=None: init(
        self, {"api_key": "k", "secret_key": "s", **{k: v for k, v in f.items() if v}}, httpx.MockTransport(ex)))
    return ex


def choose(c, stocks="simulated", crypto="binance_testnet"):
    return c.put("/api/settings/orders", json={"stocks": stocks, "crypto": crypto})


def intent(side="buy", qty=0.123456789, symbol="BTC-USD", ac="crypto", **kw):
    from trading.executor import OrderIntent

    return OrderIntent("manual", symbol, side, qty, ac, **{"thesis": "bet", **kw})


@pytest.fixture
def routed(me, works, exchange, monkeypatch):
    save(me, "binance_testnet", api_key="k", secret_key="s")
    assert choose(me).status_code == 200, choose(me).text
    return exchange


def run(coro):
    return asyncio.run(coro)


def test_an_unknown_order_is_told_apart_from_a_refusal(exchange):
    from trading.practice import PracticeBroker

    b = PracticeBroker("binance_testnet", venues.Binance({}))
    order = {"client_order_id": "x1", "symbol": "BTC-USD", "side": "buy", "quantity": 6}
    assert run(b.submit(order, 100.0)).state == "broker_rejected"
    assert run(b.lookup(order)) is None

    def down(request):
        return httpx.Response(502, text="<html>")
    b = PracticeBroker("binance_testnet", venues.Venue.__new__(venues.Binance))
    b._venue.f, b._venue.host, b._venue.transport = {"api_key": "k", "secret_key": "s"}, venues.Binance.hosts[0], httpx.MockTransport(down)
    with pytest.raises(RuntimeError) as e:  # the executor books this as `unknown`
        run(b.submit(order, 100.0))
    assert not isinstance(e.value, venues.VenueError)


def test_only_practice_addresses_are_accepted():
    with pytest.raises(venues.VenueError):
        venues.Bybit({"base_url": "https://api.bybit.com"})


def test_signatures_match_the_published_examples():
    """Binance's documented example: this query and secret give this signature."""
    import hashlib
    import hmac

    secret = "NhqPtmdSJYdKjVHjA7PZj4Mge3R5YNiP1e3UZjInClVN65XAbvqqM6A7H5fATj0j"
    query = ("symbol=LTCBTC&side=BUY&type=LIMIT&timeInForce=GTC&quantity=1&price=0.1&recvWindow=5000&timestamp=1499827319559")
    assert hmac.new(secret.encode(), query.encode(), hashlib.sha256).hexdigest() == \
        "c8db56825ae71d6d79447849e617115f4a920fa2acdcab2b053c4b2838bd6b71"


@pytest.mark.parametrize("cls,fields,answers,want", [
    (venues.Bybit, {}, {"/v5/order/realtime": {"list": [{"orderId": "9", "cumExecQty": "0.5", "avgPrice": "100", "cumExecFee": "0.0005",
                                                        "side": "Buy", "orderStatus": "Filled"}]}}, 0.05),
    (venues.Okx, {"passphrase": "p"}, {"/api/v5/trade/order": [{"ordId": "9", "accFillSz": "0.5", "avgPx": "100", "fee": "-0.0005",
                                                             "feeCcy": "BTC", "state": "filled"}]}, 0.05),
])
def test_a_fee_taken_in_coins_is_booked_in_dollars(cls, fields, answers, want):
    def handler(request):
        got = answers[request.url.path]
        body = {"retCode": 0, "result": got, "time": 1} if cls is venues.Bybit else {"code": "0", "data": got}
        return httpx.Response(200, json=body)
    v = cls({"api_key": "k", "secret_key": "s", **fields}, httpx.MockTransport(handler))
    r = run(v.lookup("c", "BTC-USD"))
    assert (r["qty"], r["price"], r["end"]) == (0.5, 100.0, "filled") and r["fee"] == pytest.approx(want)


def test_tradier_never_crosses_zero_in_one_order():
    sent = []

    def handler(request):
        if request.url.path.endswith("profile"):
            return httpx.Response(200, json={"profile": {"account": {"account_number": "VA1"}}})
        if request.url.path.endswith("positions"):
            return httpx.Response(200, json={"positions": {"position": {"symbol": "SPY", "quantity": 10}}})
        sent.append(dict(httpx.QueryParams(request.content.decode())))
        return httpx.Response(200, json={"order": {"id": 5, "status": "ok"}})
    v = venues.Tradier({"api_key": "t"}, httpx.MockTransport(handler))
    with pytest.raises(venues.VenueError, match="crosses zero"):
        run(v.place("a", "SPY", "sell", 15, None))
    assert run(v.place("b", "SPY", "sell", 10, None)) == "5" and sent[0]["side"] == "sell"


# ── Where orders go ──────────────────────────────────────────────────────────

def test_a_route_needs_a_connected_broker_and_an_empty_book(me, works, exchange, db):
    assert choose(me).status_code == 409  # not connected
    save(me, "binance_testnet", api_key="k", secret_key="s")
    with db.cursor() as cur:
        cur.execute("INSERT INTO positions (ticker, venue, asset_class, direction, quantity, avg_entry_price, status) "
                    "VALUES ('BTC-USD', 'alpaca', 'crypto', 'buy', 1, 100, 'open')")
    db.commit()
    r = choose(me)
    assert r.status_code == 409 and "Close them" in r.json()["detail"]
    assert choose(me, crypto="simulated").status_code == 200  # same broker as before: allowed, and relabelled
    db.rollback()
    with db.cursor() as cur:
        cur.execute("SELECT venue FROM positions")
        assert cur.fetchone()[0] == "simulated"


def test_the_account_behind_a_route_cannot_change_under_a_position(routed, me, db):
    with db.cursor() as cur:
        cur.execute("INSERT INTO positions (ticker, venue, asset_class, direction, quantity, avg_entry_price, status) "
                    "VALUES ('BTC-USD', 'binance_testnet', 'crypto', 'buy', 1, 100, 'open')")
    db.commit()
    assert save(me, "binance_testnet", api_key="another", secret_key="s").status_code == 409
    assert me.delete("/api/settings/connectors/binance_testnet").status_code == 409


def test_an_order_goes_to_the_chosen_exchange_and_reconciles(routed, monkeypatch, db):
    """Rounded to the lot, gated, sent, filled, booked once, and equal to the exchange afterwards,
    although the exchange takes its fee out of the coins and started with a coin of its own."""
    from execution_agent import ExecutionAgent
    from trading.executor import Executor

    routed.fee_in_coin = 0.001
    r = run(Executor().submit(intent()))
    assert r.state == "filled", r.reason
    assert r.filled_qty == pytest.approx(0.12345)
    with db.cursor() as cur:
        cur.execute("SELECT venue, fees FROM orders")
        venue, fees = cur.fetchone()
        assert venue == "binance_testnet" and float(fees) == pytest.approx(0.12345 * 100 * 0.001)
        cur.execute("SELECT quantity FROM positions WHERE status = 'open' AND venue = 'binance_testnet'")
        assert float(cur.fetchone()[0]) == pytest.approx(0.12345)
    out = run(ExecutionAgent().reconcile())
    assert out["ok"] and out["checked"] == 1, out
    routed.coins["BTC"] -= 0.05  # coins vanish at the exchange
    assert run(ExecutionAgent().reconcile())["halted"]


def test_the_exchange_carries_crypto_only(routed):
    from trading.executor import Executor, default_quotes  # noqa: F401
    from trading import routes
    from trading.db import connect

    ex = Executor()
    assert ex.broker_for("alpaca", "crypto").name == "binance_testnet"
    assert ex.broker_for("alpaca", "equity").name == "simulated"
    with connect() as conn:
        assert routes.current(conn)["baseline"]["crypto"]["BTC"] == 1.0
    ex.mode = "live"  # live trading never follows a choice made on a web page
    assert ex.broker_for("alpaca", "crypto").name == "alpaca"
