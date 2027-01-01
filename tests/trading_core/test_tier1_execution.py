"""Tier-1 execution paths on Postgres: DreamDEX through the gate, spreads as one
package with booked legs, adopting broker positions and settling expiries."""

from datetime import date, timedelta
import asyncio

import pytest

import alpaca_client as ac
from trading import controls, events, external, gate, manual, oms, packages, reconcile
from trading.brokers import BrokerResult
from trading.executor import Executor, OrderIntent
from trading.quant import gateway

NOW = 1_795_014_000.0

pytestmark = pytest.mark.usefixtures("compared")
MID = "0x" + "ab" * 32


@pytest.fixture(autouse=True)
def window(monkeypatch):
    """The contract has most of its hour left and its strike is not near (`test_digitals.py` tests how that is found)."""
    import agent.trading.digitals as theirs
    from trading import digitals as ours
    for m in {ours, theirs}:
        monkeypatch.setattr(m, "windows", lambda symbols, now, fetch=True: {s: {"window": "BTC-1H", "left": 0.9, "deviations": 2.0} for s in symbols})


def run(coro):
    return asyncio.run(coro)


def market(status=1, up=(0.39, 0.40), down=(0.60, 0.61)):
    return {"marketId": MID, "symbol": "BTC-UP-1H", "status": status,
            "up": {"bid": up[0], "ask": up[1], "last": up[0]}, "down": {"bid": down[0], "ask": down[1], "last": 0}}


class FakeRelay:
    def __init__(self, result=None, markets=None):
        self.calls, self.result, self._markets = [], result, markets if markets is not None else [market()]

    def place_order(self, market_id, side, qty):
        self.calls.append((market_id, side, qty))
        return self.result or {"ok": True, "state": "filled", "intentId": f"int-{len(self.calls)}",
                               "estPrice": 0.40, "dryRun": True}

    def get_markets(self):
        return self._markets


def event_executor(relay):
    async def q(need):
        return events.event_quotes(need, relay.get_markets(), now=NOW)

    return Executor(broker=events.DreamdexBroker(relay), quote_fn=q, mode="paper", evidence=lambda k, p: None,
                    clock=lambda: NOW)


def ev_intent(qty=100, outcome="up", n=0):
    sym = events.symbol_for(MID, outcome)
    return OrderIntent("manual", sym, "buy", qty, "event", venue="dreamdex", cycle_id="ev",
                       client_order_id=f"ev:{sym}:{n}", meta={"market_id": MID, "outcome": outcome}, thesis="bet")


def position(db, ticker):
    with db.cursor() as cur:
        cur.execute("SELECT direction, quantity, asset_class FROM positions WHERE ticker=%s AND status='open'",
                    (ticker,))
        return cur.fetchone()


def cash_nav(db):
    with db.cursor() as cur:
        cur.execute("SELECT cash_balance, nav FROM portfolio_state ORDER BY id DESC LIMIT 1")
        c, n = cur.fetchone()
        return float(c), float(n)


# ── T1.1 DreamDEX is a venue of the executor, not a side door ────────────────

def test_event_symbol_fits_the_ledger_and_is_deterministic():
    s = events.symbol_for(MID, "up")
    assert len(s) <= 20 and events.is_event_symbol(s) and s == events.symbol_for(MID, "UP")
    assert s != events.symbol_for(MID, "down")
    assert gate.instrument_for(s).asset_class == "event"


def test_dreamdex_order_is_gated_and_its_fill_booked(db):
    relay = FakeRelay()
    r = run(event_executor(relay).submit(ev_intent(100)))
    assert r.state == "filled", r.reason
    assert relay.calls == [(MID, "up", 100)]
    d, q, ac_ = position(db, events.symbol_for(MID, "up"))
    assert (d, float(q), ac_) == ("buy", 100.0, "event")
    cash, _ = cash_nav(db)
    assert cash == pytest.approx(1_000_000 - 40.0)  # 100 × 0.40, multiplier 1


def test_kill_switch_stops_dreamdex_before_the_relay(db):
    controls.set_kill_switch(db, True, "halt", "ops")
    db.commit()
    relay = FakeRelay()
    r = run(event_executor(relay).submit(ev_intent()))
    assert r.state == "risk_rejected" and "kill_switch" in r.reason
    assert relay.calls == []


def test_resolved_market_has_no_quote_and_is_refused(db):
    relay = FakeRelay(markets=[market(status=3)])
    r = run(event_executor(relay).submit(ev_intent()))
    assert r.state == "risk_rejected" and "market_data" in r.reason
    assert relay.calls == []


def test_unreachable_relay_is_unknown_not_rejected(db):
    relay = FakeRelay(result={"ok": False, "state": "rejected", "reason": "relay_unreachable: timeout"})
    r = run(event_executor(relay).submit(ev_intent()))
    assert r.state == "unknown"


def test_relay_refusal_is_broker_rejected_and_books_nothing(db):
    relay = FakeRelay(result={"ok": False, "state": "rejected", "reason": "market not trading on-chain"})
    r = run(event_executor(relay).submit(ev_intent()))
    assert r.state == "broker_rejected" and position(db, events.symbol_for(MID, "up")) is None


def test_dreamdex_api_route_cannot_bypass_the_gate(db, monkeypatch):
    """Regression: POST /dreamdex/order used to call the relay directly."""
    import agent.trading.events as route_events  # the module object the route imports
    import routes.dreamdex as dd

    relay = FakeRelay()
    monkeypatch.setattr(route_events, "_adapter", lambda: relay)
    from fastapi import HTTPException
    with pytest.raises(HTTPException, match="write down why"):          # an own bet needs its reason (SR11)
        run(dd.order({"marketId": MID, "side": "up", "qty": 5}))
    controls.set_kill_switch(db, True, "halt", "ops")
    db.commit()
    resp = run(dd.order({"marketId": MID, "side": "up", "qty": 5, "reason": "a test"}))
    assert resp.status_code == 422 and relay.calls == []
    controls.set_kill_switch(db, False, None, "ops")
    db.commit()
    real = route_events.event_quotes
    monkeypatch.setattr(route_events, "event_quotes", lambda need, markets=None, now=None: real(need, relay.get_markets()))
    resp = run(dd.order({"marketId": MID, "side": "up", "qty": 5, "reason": "a test"}))
    assert resp.status_code == 200 and relay.calls == [(MID, "up", 5)]


# ── T1.2 spreads: one package decision, booked legs ──────────────────────────

# A date well ahead of today: a fixed one expires, and the gate then rightly refuses it.
_EXPIRY = f"{date.today() + timedelta(days=45):%y%m%d}"
CALL_LO, CALL_HI = f"AAPL{_EXPIRY}C00200000", f"AAPL{_EXPIRY}C00210000"


class SpreadAlpaca(ac.AlpacaClient):
    def __init__(self, status="filled", legs=None):
        super().__init__()
        self.key_id, self.secret_key, self.paper = "k", "s", True
        self.sent, self.status = [], status
        self.legs = legs if legs is not None else [
            {"symbol": CALL_LO, "filled_qty": 2, "filled_avg_price": 9.0, "status": "filled"},
            {"symbol": CALL_HI, "filled_qty": 2, "filled_avg_price": 5.0, "status": "filled"}]

    def is_configured(self):
        return True

    async def _submit_option(self, contract_symbol, qty, side, position_intent="buy_to_open", order_type="market",
                             limit_price=None, order_class="simple", legs=None, client_order_id=None):
        self.sent.append((client_order_id, [l["symbol"] for l in legs or []]))
        return ac.AlpacaOrderResult(order_id="mleg-1", symbol=contract_symbol, side=side, qty=qty, filled_qty=qty,
                                    filled_avg_price=4.0, status=self.status, raw={"legs": self.legs},
                                    http_status=200)


@pytest.fixture
def option_quotes(monkeypatch):
    prices = {CALL_LO: 9.0, CALL_HI: 5.0, "AAPL": 200.0}

    async def fake(need, broker):
        import time

        return {s: gateway.Quote(p - 0.05, p + 0.05, ts=time.time()) for s, p in prices.items()}

    monkeypatch.setattr("trading.executor.default_quotes", fake)
    monkeypatch.setattr("agent.trading.executor.default_quotes", fake)


SPREAD = [{"symbol": CALL_LO, "side": "buy", "qty": 1, "position_intent": "buy_to_open"},
          {"symbol": CALL_HI, "side": "sell", "qty": 1, "position_intent": "sell_to_open"}]


def test_spread_is_one_decision_one_order_and_both_legs_booked(db, option_quotes):
    cli = SpreadAlpaca()
    r = run(cli.place_option_order(CALL_LO, 2, "buy", order_class="mleg", legs=SPREAD))
    assert r.status == "filled", r.raw
    assert len(cli.sent) == 1 and cli.sent[0][1] == [CALL_LO, CALL_HI]
    pkg = cli.sent[0][0]
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM risk_decisions WHERE client_order_id=%s", (pkg,))
        assert cur.fetchone()[0] == 1  # the package, not two independent legs
    assert position(db, CALL_LO)[:2] == ("buy", 2)
    assert position(db, CALL_HI)[:2] == ("sell", 2)
    # Net debit (9 − 5) × 2 × 100 left cash.
    assert cash_nav(db)[0] == pytest.approx(1_000_000 - 800.0)
    assert {l["state"] for l in r.raw["legs_booked"]} == {"filled"}


def test_rejected_spread_sends_nothing_and_books_nothing(db, option_quotes):
    controls.set_kill_switch(db, True, "halt", "ops")
    db.commit()
    cli = SpreadAlpaca()
    r = run(cli.place_option_order(CALL_LO, 2, "buy", order_class="mleg", legs=SPREAD))
    assert r.status == "error" and r.http_status == 422 and cli.sent == []
    assert position(db, CALL_LO) is None


def test_package_sync_books_late_leg_fills(db, option_quotes):
    cli = SpreadAlpaca(status="accepted", legs=[])
    run(cli.place_option_order(CALL_LO, 2, "buy", order_class="mleg", legs=SPREAD))
    pkg = cli.sent[0][0]
    assert position(db, CALL_LO) is None
    info = {"status": "filled", "legs": [
        {"symbol": CALL_LO, "filled_qty": 2, "filled_avg_price": 9.0},
        {"symbol": CALL_HI, "filled_qty": 2, "filled_avg_price": 5.0}]}
    assert packages.book_broker_legs(db, pkg, info) == 2
    assert packages.book_broker_legs(db, pkg, info) == 0  # exactly once
    assert position(db, CALL_HI)[:2] == ("sell", 2)


# ── T1.3 adopt broker positions, settle expiries ─────────────────────────────

def test_adopt_books_the_break_and_reconciliation_is_clean(db):
    broker = [{"symbol": "AAPL", "qty": 10, "avg_entry_price": 190.0}]
    plan = external.adopt(db, broker, "ops", dry_run=True)
    assert plan["plan"][0]["book_qty"] == 10 and position(db, "AAPL") is None
    out = external.adopt(db, broker, "ops", dry_run=False)
    assert out["reconciled"] and out["remaining_breaks"] == []
    cash, nav = cash_nav(db)
    assert cash == pytest.approx(1_000_000) and nav == pytest.approx(1_000_000 + 1900)  # a transfer in
    assert reconcile.run(db, broker)["ok"]


def test_adopt_skips_ledger_only_positions(db):
    external.adopt(db, [{"symbol": "AAPL", "qty": 10, "avg_entry_price": 190.0}], "ops", dry_run=False)
    out = external.adopt(db, [], "ops", dry_run=False)
    assert "settle" in out["plan"][0]["skipped"] and not out["reconciled"]


def test_settle_closes_an_expired_option_at_zero(db, option_quotes):
    cli = SpreadAlpaca()
    run(cli.place_option_order(CALL_LO, 2, "buy", order_class="mleg", legs=SPREAD))
    out = external.settle(db, CALL_LO, 0.0, "ops", "expired worthless")
    assert out["closed_qty"] == 2 and position(db, CALL_LO) is None
    with pytest.raises(KeyError):
        external.settle(db, CALL_LO, 0.0, "ops", "again")


def test_event_settles_only_at_zero_or_one(db):
    run(event_executor(FakeRelay()).submit(ev_intent(100)))
    sym = events.symbol_for(MID, "up")
    with pytest.raises(ValueError):
        external.settle(db, sym, 0.5, "ops", "resolved")
    cash0 = cash_nav(db)[0]
    external.settle(db, sym, 1.0, "ops", "resolved up")
    assert position(db, sym) is None and cash_nav(db)[0] == pytest.approx(cash0 + 100.0)


def test_ordinary_fill_at_zero_is_refused(db):
    run(event_executor(FakeRelay()).submit(ev_intent(1)))
    with db.cursor() as cur:
        cur.execute("SELECT client_order_id FROM orders LIMIT 1")
        coid = cur.fetchone()[0]
    with pytest.raises(ValueError):
        oms.record_fill(db, coid, "x", 1, 0.0)


# ── T1.5 the risk screen shows the ledger or says it cannot ──────────────────

def test_risk_endpoint_reads_the_gate_view(db, monkeypatch):
    import routes.agent as agent_routes

    import agent.alpaca_client as route_alpaca  # the module the route imports

    monkeypatch.setattr(route_alpaca.alpaca, "is_configured", lambda: False)
    with db.cursor() as cur:
        cur.execute("INSERT INTO portfolio_state (cash_balance, nav) VALUES (950000, 950000)")
    controls.set_kill_switch(db, True, "drawdown latch", "breaker")
    db.commit()
    r = agent_routes.agent_risk()
    assert r["halted"] and r["halt_reason"] == "drawdown latch"
    assert r["nav"] == pytest.approx(950000) and r["nav_source"] == "ledger"
    assert r["drawdown_current"] == pytest.approx(0.05)
    assert r["drawdown_limit"] == pytest.approx(gateway.RiskLimits().max_drawdown_pct)


def test_risk_endpoint_fails_closed_without_the_ledger(monkeypatch):
    """Regression: a failed ledger read used to return NAV 10,000, not halted."""
    from fastapi import HTTPException

    import routes.agent as agent_routes

    def broken():
        raise RuntimeError("connection refused")

    monkeypatch.setattr(agent_routes, "_conn", broken)
    with pytest.raises(HTTPException) as e:
        agent_routes.agent_risk()
    assert e.value.status_code == 503 and "ledger" in e.value.detail
