"""Event contracts: the agent with a stand-in relay and stand-in prices, and the contract with the relay. Hermetic."""
import asyncio
import math
from contextlib import nullcontext

import agent.dreamdex_agent as dmod
import pytest
from agent.dreamdex_agent import DreamDEXAgent
from agent.trading import digitals

NOW = 1_790_000_040.0
ID = "0x" + "ab" * 32


def relay_row(**kw):
    """A row exactly as the relay sends it (dreamdex/src/sdkAdapter.ts, MarketRow)."""
    return {"marketId": ID, "symbol": "BTC-0-20SEP26-1420/USDso#YES", "asset": "BTC", "strike": 66_000, "intervalSec": 300, "closesAt": "2026-09-21T14:18:00.000Z", "status": 1,
            "up": {"bid": 0.52, "ask": 0.54, "last": 0.53}, "down": {"bid": 0.46, "ask": 0.48, "last": 0.47}, "askDepth": 12, **kw}


def minutes(spot=66_000.0, sigma=0.5, n=400, end=NOW):
    """Minute prices that go up and down by the same step: their five-minute volatility is the step of one return."""
    step = sigma * math.sqrt(300 / 31_536_000)
    last = end // 60 * 60
    return [(last - 60 * i, spot * math.exp(step if (i // 5) % 2 else 0)) for i in reversed(range(n))]


@pytest.fixture(autouse=True)
def prices(monkeypatch):
    digitals._minutes.clear()
    monkeypatch.setattr(digitals, "_download", lambda asset: minutes())


def test_a_real_relay_row_is_valued_on_the_right_clock():
    """Regression B6 to B8: the old clock gave five minutes the variance of 1.5 years, and the relay's names were never read."""
    r = digitals.rate(relay_row(strike=66_000 / 1.002), NOW)
    assert r["life"] == 300 and r["depth"] == 12 and r["window"] == "BTC 2026-09-21T14:18Z"
    sigma, t = r["sigma"], r["seconds"] / 31_536_000
    d2 = (math.log(1.002) - sigma**2 * t / 2) / (sigma * math.sqrt(t))
    assert r["fair"] == pytest.approx(0.5 * (1 + math.erf(d2 / math.sqrt(2))), abs=1e-10) and r["fair"] > 0.8
    assert r["side"] == "up" and r["edge"] == pytest.approx(r["fair"] - 0.55)
    assert r["pair"] == pytest.approx(1 - 0.55 - 0.49)


def test_nothing_is_invented():
    for bad in ({"synthetic": True}, {"strike": 0}, {"closesAt": None}, {"intervalSec": None}, {"asset": None}, {"closesAt": "2026-09-21T14:13:00Z"}):
        with pytest.raises(ValueError):
            digitals.rate(relay_row(**bad), NOW)
    assert digitals.rate(relay_row(down={}), NOW)["pair"] is None


def test_no_live_price_no_value(monkeypatch):
    def refused(rows):
        digitals._minutes.clear()
        monkeypatch.setattr(digitals, "_download", lambda asset: rows)
        with pytest.raises(digitals.NoPrice):
            digitals.rate(relay_row(), NOW)
    refused([])
    refused(minutes(end=NOW - 300))                                             # the last price is five minutes old
    refused(minutes(n=90))                                                      # too short for a volatility
    refused([r for r in minutes() if r[0] != NOW // 60 * 60 - 60 * 50])         # a gap is not filled
    refused([(t, 66_000.0) for t, _ in minutes()])                              # a price that never moves is not live
    digitals._minutes.clear()
    monkeypatch.setattr(digitals, "_download", lambda asset: 1 / 0)
    with pytest.raises(digitals.NoPrice):
        digitals.rate(relay_row(), NOW)


@pytest.fixture
def agent(monkeypatch):
    kept = {}
    monkeypatch.setattr(dmod, "ENABLED", True)
    monkeypatch.setattr(dmod.clock, "now", lambda: NOW)
    monkeypatch.setattr(dmod, "connect", lambda: nullcontext(None))
    monkeypatch.setattr(dmod.marks, "net_worth", lambda conn: 100_000.0)
    monkeypatch.setattr(digitals, "note", lambda conn, rows, now: len(list(rows)))
    monkeypatch.setattr(digitals, "offers", lambda conn, rows, equity, now: [{**r, "contracts": 3, "stake": 1.5, "reason": "ok"} for r in rows])
    monkeypatch.setattr(DreamDEXAgent, "_cache", lambda self, k, v: kept.__setitem__(k, v))
    monkeypatch.setattr(dmod.dreamdex_adapter, "get_markets", lambda: [relay_row(), relay_row(marketId="0x2", synthetic=True), relay_row(marketId="0x3", status=3)])
    monkeypatch.setattr(dmod.dreamdex_adapter, "last_problem", None)
    a = DreamDEXAgent()
    a.kept = kept
    return a


@pytest.mark.parametrize("state", ["Calm", "Nervous", "Crisis"])
def test_every_known_state_of_the_market_is_served(agent, state):
    got = asyncio.run(agent.run(regime=state))
    assert [c["market_id"] for c in got] == [ID]
    assert len(agent.kept["dreamdex_markets"]) == 3 and "made-up" in agent.kept["dreamdex_offers"]["skipped"][0]["reason"]


def test_an_unknown_state_makes_no_bet_and_keeps_the_forecasts(agent):
    assert asyncio.run(agent.run(regime="Unknown")) == []
    assert agent.kept["dreamdex_offers"]["offers"][0]["contracts"] == 0


def test_off_means_off_and_a_silent_relay_is_a_failure(agent, monkeypatch):
    monkeypatch.setattr(dmod.dreamdex_adapter, "get_markets", lambda: [])
    monkeypatch.setattr(dmod.dreamdex_adapter, "last_problem", "the relay did not give its markets")
    with pytest.raises(RuntimeError):
        asyncio.run(agent.run(regime="Calm"))
    monkeypatch.setattr(dmod, "ENABLED", False)
    assert asyncio.run(agent.run(regime="Calm")) == []
    assert not hasattr(DreamDEXAgent, "place_order")


# ── Layer 3: adapter↔relay contract test (mock relay, no network) ───────────
class _FakeResp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


class _FakeHttpx:
    """Minimal stand-in for the httpx module used by dreamdex_adapter."""

    def __init__(self):
        self.get_calls = []
        self.post_calls = []
        self._get_resp = _FakeResp({"mode": "paper", "network": "testnet",
                                    "wallet": "0xabc", "reachable": True})
        self._post_resp = _FakeResp({"ok": True, "state": "accepted",
                                     "orderId": "o1", "txHash": None})

    def get(self, url, **kw):
        self.get_calls.append(url)
        if url.endswith("/markets"):
            return _FakeResp({"markets": [{"marketId": "m1", "asset": "BTC",
                                           "strike": 66000, "interval_sec": 300,
                                           "status": 0, "up": {"ask": 0.55},
                                           "down": {"ask": 0.45}}]})
        if url.endswith("/positions"):
            return _FakeResp({"positions": [], "reconciliation": {"driftItems": []}})
        if url.endswith("/fills"):
            return _FakeResp({"fills": []})
        return self._get_resp

    def post(self, url, **kw):
        self.post_calls.append((url, kw.get("json")))
        return self._post_resp


def test_adapter_parses_markets(monkeypatch):
    """Contract: relay returns documents we understand; adapter surfaces them."""
    import agent.dreamdex_adapter as ad
    fake = _FakeHttpx()
    monkeypatch.setattr(ad, "httpx", fake)

    markets = ad.get_markets()
    assert len(markets) == 1
    assert markets[0]["marketId"] == "m1"
    assert markets[0]["up"]["ask"] == 0.55


def test_adapter_order_payload_shape(monkeypatch):
    """Contract: place_order sends {marketId, side, qty} and reads the fill."""
    import agent.dreamdex_adapter as ad
    fake = _FakeHttpx()
    monkeypatch.setattr(ad, "httpx", fake)

    res = ad.place_order("m1", "up", 3)
    url, payload = fake.post_calls[0]
    assert payload == {"marketId": "m1", "side": "up", "qty": 3}
    assert res["ok"] is True and res["state"] == "accepted"


def test_adapter_unreachable_returns_stub(monkeypatch):
    """Contract: relay down ⇒ graceful degradation (no raise, logged)."""
    import agent.dreamdex_adapter as ad

    class _Failing:
        def get(self, url, **kw):
            raise ConnectionError("refused")
        def post(self, url, **kw):
            raise ConnectionError("refused")
    monkeypatch.setattr(ad, "httpx", _Failing())

    assert ad.relay_status().get("reachable") is False
    assert ad.get_markets() == []
    assert ad.place_order("m1", "up", 1).get("ok") is False