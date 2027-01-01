"""Plan step 2 on Postgres: the gate refuses risk it cannot see (HR1, TDR4, TDR5, TDR7, AR1, NR1, NR2)."""

import asyncio
import json
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

import os

import pytest

import alpaca_client as ac
from trading import assets, controls, expiry, gate, manual, market as gate_market, oms, option_orders, packages, reconcile
from trading.brokers import BrokerResult
from trading.executor import Executor, OrderIntent
from trading.quant import gateway, options

NOW = 1_795_014_000.0  # 2026-11-18 in New York, in market hours
CALL, PUT = "SPY261204C00500000", "SPY261204P00500000"
PRICES = {"SPY": (499.95, 500.05), "QQQ": (399.95, 400.05), "NEWCO": (99.95, 100.05), "AAPL": (199.95, 200.05),
          CALL: (9.95, 10.05), PUT: (9.95, 10.05), "SPY261204C00520000": (2.95, 3.05), "SPY261120C00500000": (4.95, 5.05)}


def run(coro):
    return asyncio.run(coro)


async def quotes(need):
    return {s: gateway.Quote(*PRICES[s], ts=NOW - 1, implied_vol=0.20 if len(s) > 12 else None)
            for s in need if s in PRICES}


class Filled:
    name, real = "fake", False

    def __init__(self):
        self.orders = []

    async def submit(self, order, reference_price):
        self.orders.append(dict(order))
        return BrokerResult("filled", f"b-{order['client_order_id']}", float(order["quantity"]), reference_price, 0.0)


def executor(broker=None, now=NOW):
    return Executor(broker=broker or Filled(), quote_fn=quotes, mode="paper", evidence=None, clock=lambda: now)


_n = iter(range(10_000))


def send(symbol, side, qty, asset_class="equity", ex=None, **kw):
    return run((ex or executor()).submit(OrderIntent("manual", symbol, side, qty, asset_class, cycle_id="s2",
                                                     client_order_id=f"s2:{next(_n)}", thesis="bet", **kw)))


def hold(db, symbol, qty, asset_class="equity", price=1.0):
    with db.cursor() as cur:
        cur.execute("INSERT INTO positions (ticker, direction, quantity, avg_entry_price, asset_class, status, venue) "
                    "VALUES (%s,%s,%s,%s,%s,'open','alpaca')",
                    (symbol, "buy" if qty > 0 else "sell", abs(qty), price, asset_class))
    db.commit()


def equity(db, nav):
    with db.cursor() as cur:
        cur.execute("UPDATE portfolio_state SET nav = %s, cash_balance = %s", (nav, nav))
    db.commit()


def last_decision(db):
    with db.cursor() as cur:
        cur.execute("SELECT id, request, decision FROM risk_decisions ORDER BY id DESC LIMIT 1")
        return cur.fetchone()


def var_of(db, orders):
    """VaR in dollars the gate charges for the book after `orders`."""
    d = gate.check(db, orders[0], run(quotes(PRICES)), legs=orders[1:], now=NOW)
    return next(c.value for c in d.checks if c.name == "var_budget"), d


def order(symbol, side, qty, asset_class="equity"):
    return OrderIntent("manual", symbol, side, qty, asset_class).proposal()


# ── HR1 ─────────────────────────────────────────────────────────────────────


class Options(ac.AlpacaClient):
    def __init__(self):
        super().__init__()
        self.key_id, self.secret_key, self.paper, self.sent = "k", "s", True, []

    def is_configured(self):
        return True

    async def _submit_option(self, *a, **k):
        self.sent.append((a, k))
        raise AssertionError("must not reach the broker")


STRADDLES = [{"symbol": CALL, "side": "sell", "qty": 1, "position_intent": "sell_to_open"},
             {"symbol": PUT, "side": "sell", "qty": 1, "position_intent": "sell_to_open"}]


def test_thirty_straddles_are_refused_from_every_entry_point(db, monkeypatch):
    """H1: with no history sent, 30 short straddles on $100,000 passed at 1.7% VaR."""
    equity(db, 100_000)
    controls.set_setting(db, "uncovered_calls", True, "admin:test", "so that only the VaR stands in the way")
    db.commit()
    cli = Options()
    out = run(packages.place(executor(), cli, agent_name="manual", pkg="p1", symbol=CALL, side="sell", qty=30,
                             order_type="market", limit_price=None, position_intent="sell_to_open",
                             order_class="mleg", legs=STRADDLES, thesis="bet"))
    assert out["state"] == "risk_rejected" and "var_budget" in out["reason"], out

    async def q(need, broker):
        return await quotes(PRICES)

    for mod in (manual, ac._trading()):
        monkeypatch.setattr(sys.modules[mod.Executor.__module__], "default_quotes", q)
        monkeypatch.setattr(mod.Executor, "__init__", _clocked(mod.Executor.__init__))
    r = run(cli.place_option_order(CALL, 30, "sell", order_class="mleg", legs=STRADDLES))
    assert r.status == "error" and "var_budget" in r.raw["error"]
    assert send(CALL, "sell", 30, "option").state == "risk_rejected"
    assert cli.sent == []


def _clocked(init):
    def wrapped(self, *a, **k):
        init(self, *a, **{**k, "clock": lambda: NOW})
    return wrapped


def test_a_new_listing_never_lowers_var(db, market):
    hold(db, "SPY", 200)
    market.last_rows["NEWCO"] = 5
    base, _ = var_of(db, [order("SPY", "buy", 1e-6)])
    for side in ("buy", "sell"):
        for qty in (1, 200):  # $100 and $20,000
            got, d = var_of(db, [order("NEWCO", side, qty)])
            assert got >= base - 1e-12, (side, qty)
            assert d.approved, d.reason
    ctx = last_decision(db)[1]["context"]
    assert list(ctx["proxies"]) == ["NEWCO"] and ctx["no_history"] == {}


def test_a_hedge_has_less_var_than_two_longs(db):
    hold(db, "SPY", 100)
    long_both, _ = var_of(db, [order("QQQ", "buy", 125)])
    hedged, _ = var_of(db, [order("QQQ", "sell", 125)])
    assert hedged < 0.7 * long_both


@pytest.mark.parametrize("fault", ["missing", "stale", "bad"])
def test_unusable_history_refuses_new_risk_but_not_an_exit(db, market, monkeypatch, fault):
    hold(db, "SPY", 100)
    if fault == "missing":
        market.missing.add("AAPL")
    elif fault == "stale":
        market.stale["AAPL"] = 5
    else:
        real = market.bars

        def bars(symbols, start, end):
            out = real(symbols, start, end)
            if "AAPL" in out:
                out["AAPL"].iloc[-30, 0] = float("nan")
            return out

        monkeypatch.setattr(gate_market, "fetch_bars", bars)
    r = send("AAPL", "buy", 1)
    assert r.state == "risk_rejected" and "risk_history" in r.reason and "AAPL" in r.reason
    hold(db, "AAPL", 10)
    assert send("AAPL", "sell", 5).state == "filled"
    # One unknown holding does not let anything else through unseen.
    assert "risk_history" in send("SPY", "buy", 1).reason


def test_no_download_means_no_new_risk(db, monkeypatch):
    def down(*a):
        raise ConnectionError("feed down")

    monkeypatch.setattr(gate_market, "fetch_bars", down)
    r = send("SPY", "buy", 1)
    assert r.state == "risk_rejected" and "price history unavailable" in r.reason


def test_history_is_downloaded_once_a_day(db, market):
    send("SPY", "buy", 1), send("SPY", "buy", 1)
    assert market.calls == 1


# ── TDR4, TDR5, TDR7 ────────────────────────────────────────────────────────


def test_uncovered_calls_need_the_owner(db):
    r = send(CALL, "sell", 1, "option")
    assert r.state == "risk_rejected" and "uncovered_calls" in r.reason and "unlimited" in r.reason
    hold(db, "SPY", 100)
    assert send(CALL, "sell", 1, "option").state == "filled"  # covered
    r = send("SPY", "sell", 50)  # selling the cover uncovers the call
    assert r.state == "risk_rejected" and "uncovered_calls" in r.reason
    assert controls.set_setting(db, "uncovered_calls", True, "admin:me", "covered elsewhere") is None
    db.commit()
    assert send("SPY", "sell", 50).state == "filled"


def test_extremes_of_the_book():
    held = [gateway.Holding(gate.instrument_for("SPY"), 100), gateway.Holding(gate.instrument_for(CALL, "option"), -1)]
    e = gateway.extremes(held, run(quotes(PRICES)))["SPY"]
    assert (e["up"], e["down"]) == (0, 100)
    assert e["pnl_half"] == pytest.approx(-25_000 + 1_000) and e["pnl_double"] == pytest.approx(1_000)


def test_no_new_short_option_in_its_last_week(db):
    hold(db, "SPY", 200)
    r = send("SPY261120C00500000", "sell", 1, "option")
    assert r.state == "risk_rejected" and "short_expiry" in r.reason and "2 session" in r.reason
    hold(db, "SPY261120C00500000", -1, "option")
    assert send("SPY261120C00500000", "buy", 1, "option").state == "filled"  # buying it back is always possible


def test_an_expired_option_cannot_be_opened(db):
    PRICES["SPY261117C00500000"] = (0.95, 1.05)
    try:
        assert "expired" in send("SPY261117C00500000", "buy", 1, "option").reason
    finally:
        del PRICES["SPY261117C00500000"]


def test_a_fifth_of_the_daily_volume_is_refused_and_an_exit_never_is(db, market):
    market.volume["AAPL"] = 500
    r = send("AAPL", "buy", 100)
    assert r.state == "risk_rejected" and "exit_days" in r.reason
    assert send("AAPL", "buy", 50).state == "filled"
    market.volume["QQQ"] = 0
    assert "exit_days" in send("QQQ", "buy", 1).reason
    hold(db, "QQQ", 100)
    assert send("QQQ", "sell", 100).state == "filled"


def test_open_interest_limits_options(db, market):
    market.open_interest = 100
    assert "open_interest" in send(CALL, "buy", 6, "option").reason
    assert send(CALL, "buy", 5, "option").state == "filled"
    gate_market._interest.clear()
    market.open_interest = None
    assert "open_interest" in send(PUT, "buy", 1, "option").reason


def test_ladder_runs_from_the_midpoint_to_the_far_side():
    assert option_orders.ladder(1.00, 1.08, "buy") == [1.04, 1.05, 1.06, 1.07, 1.08]
    assert option_orders.ladder(1.00, 1.08, "sell") == [1.04, 1.03, 1.02, 1.01, 1.00]
    assert option_orders.ladder(9.90, 10.10, "buy") == [10.0, 10.05, 10.1]  # five-cent grid above $3
    assert option_orders.ladder(0.0, 1.0, "buy") == [] == option_orders.ladder(1.1, 1.0, "buy")
    legs = [{"symbol": CALL, "side": "buy", "qty": 1}, {"symbol": "SPY261204C00520000", "side": "sell", "qty": 1}]
    p = option_orders.package_ladder(legs, run(quotes(PRICES)))
    assert p[0] == 7.0 and p[-1] == 7.1  # 10 − 3 at the midpoints, 10.05 − 2.95 at the far sides


def test_an_option_market_order_becomes_a_limit_order(db):
    broker = Filled()
    r = send(CALL, "buy", 2, "option", ex=executor(broker))
    assert r.state == "filled"
    sent = broker.orders[0]
    assert sent["order_type"] == "limit" and float(sent["limit_price"]) == 10.0
    ref = next(c for c in last_decision(db)[2]["checks"] if c["name"] == "order_notional")
    assert ref["value"] == pytest.approx(2 * 10.05 * 100)  # approved at the far side


class Desk:
    """A broker that fills `fills[k]` contracts of attempt k, then lets it be cancelled."""

    def __init__(self, fills):
        self.fills, self.sent = fills, {}

    async def get_order_by_client_id(self, cid):
        return self.sent.get(cid)

    async def cancel_by_client_id(self, cid):
        if self.sent[cid]["status"] == "new":
            self.sent[cid]["status"] = "canceled"

    async def send(self, cid, price, qty):
        f = min(self.fills[len(self.sent)], qty)
        self.sent[cid] = {"status": "filled" if f == qty else "new", "filled_qty": f, "filled_avg_price": price,
                          "price": price, "qty": qty, "legs": []}


def resting(db, qty=5):
    coid = f"opt:{next(_n)}"
    oms.create_order(db, oms.NewOrder(coid, "manual", CALL, "buy", qty, "option", "limit", 1.04, "alpaca", "paper",
                                      None, {"ladder": [1.04, 1.05, 1.08], "attempts": 1}))
    oms.transition(db, coid, "accepted")
    oms.transition(db, coid, "submitted")
    db.commit()
    return coid


@pytest.mark.parametrize("fills,end,total", [([2, 0, 3], "filled", 5), ([0, 1, 0], "cancelled", 1), ([5], "filled", 5)])
def test_repricing_counts_every_fill_once(db, fills, end, total):
    from trading.db import connect

    coid, desk = resting(db), Desk(fills)
    run(desk.send(coid, 1.04, 5))

    async def nap(_):
        pass

    def book(conn, info):
        oms.record_cumulative_fill(conn, coid, info["filled_qty"], info["filled_avg_price"])

    def close(conn, why):
        oms.transition(conn, coid, "cancelled", {"reason": why}, reason=why)

    run(option_orders.work(connect, desk, coid, lambda c: [oms.get_order(c, coid)], [1.04, 1.05, 1.08], 5, desk.send,
                           book, close, sleep=nap))
    row = oms.get_order(db, coid)
    assert (row["state"], float(row["filled_qty"])) == (end, total)
    if end == "cancelled":
        assert "send it again" in row["reason"]
    spent = sum(o["filled_qty"] * o["price"] for o in desk.sent.values())
    assert float(row["avg_fill_price"]) == pytest.approx(spent / total)


def test_repricing_stops_when_trading_is_halted(db):
    from trading.db import connect

    coid, desk = resting(db), Desk([0, 5])
    run(desk.send(coid, 1.04, 5))
    controls.set_kill_switch(db, True, "halt", "ops")
    db.commit()

    async def nap(_):
        pass

    ended = []
    run(option_orders.work(connect, desk, coid, lambda c: [oms.get_order(c, coid)], [1.04, 1.05], 5, desk.send,
                           lambda c, i: None, lambda c, why: ended.append(why), sleep=nap))
    assert ended == ["trading is halted"] and len(desk.sent) == 1


# ── Expiry week ─────────────────────────────────────────────────────────────


def at(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute, tzinfo=ZoneInfo("America/New_York")).timestamp()


def test_one_ordinary_day_against_the_premium_left():
    """At the money the ratio is 1/(2n): .10 at 5 sessions, .25 at 2, .50 at 1."""
    vol = 0.01
    for n, want in ((5, 0.10), (2, 0.25), (1, 0.50)):
        # Premium of an at-the-money option, 0.4·S·sigma·sqrt(T), from its own gamma: S²·sigma²·T·Gamma.
        g = options.greeks([options.Contract(100, 100, n / 252, 0.0, "call", vol * 252**0.5)])[0]["gamma"]
        price = g * 100**2 * vol**2 * n
        assert expiry.day_loss_ratio(100, 100, "call", price, vol, n, 0.0) == pytest.approx(want, rel=1e-6)


def q_at(spot):
    return {"SPY": gateway.Quote(spot, spot, ts=0), "SPY261120C00500000": gateway.Quote(4.9, 5.1, ts=0),
            "SPY261120C00520000": gateway.Quote(0.9, 1.1, ts=0)}


def test_near_strike_the_day_before_expiry_is_proposed_for_closing_as_a_spread(db):
    hold(db, "SPY261120C00500000", -1, "option")
    hold(db, "SPY261120C00520000", 1, "option")
    r = expiry.report(db, at(19, 15), q_at(499.5))
    assert [a["sessions"] for a in r["alerts"]] == [1]
    assert {(l["symbol"], l["side"]) for l in r["proposals"][0]["legs"]} == {
        ("SPY261120C00500000", "buy"), ("SPY261120C00520000", "sell")}
    assert expiry.report(db, at(19, 14, 59), q_at(499.5))["proposals"] == []  # too early
    assert expiry.report(db, at(19, 15), q_at(450.0))["proposals"] == []      # far from the strike
    assert len(expiry.report(db, at(20, 10), q_at(491.0))["proposals"]) == 1  # expiry day, within 2%
    assert expiry.report(db, at(20, 10), q_at(480.0))["proposals"] == []
    assert expiry.report(db, at(12, 10), q_at(499.5))["alerts"] == []         # six sessions left


def test_after_expiry_shares_are_possible_and_new_risk_waits(db):
    hold(db, "SPY261117P00500000", -2, "option")
    r = expiry.report(db, NOW, {})
    assert r["awaiting"] == [{"symbol": "SPY261117P00500000", "underlying": "SPY", "possible_shares": 200.0}]
    PRICES["SPY261117P00500000"] = (0.95, 1.05)
    try:
        d = send("SPY", "buy", 1)
        assert d.state == "risk_rejected" and "assignment_pending" in d.reason
        assert "assignment_pending" not in (send("AAPL", "buy", 1).reason or "")
    finally:
        del PRICES["SPY261117P00500000"]


def test_reconciliation_waits_for_the_assignment(db, monkeypatch):
    hold(db, "SPY261117P00500000", -2, "option")
    monkeypatch.setattr(reconcile.clock, "now", lambda: NOW)
    r = reconcile.run(db, [])  # the broker dropped the option; no notice yet
    assert r["ok"] and r["awaiting_assignment"][0]["assigned"] is False
    r = reconcile.run(db, [{"symbol": "SPY", "qty": 200}])
    assert r["ok"] and r["awaiting_assignment"][0]["assigned"] is True
    monkeypatch.setattr(reconcile.clock, "now", lambda: at(20, 12))  # three sessions later it is a break
    assert not reconcile.run(db, [])["ok"]


def test_shares_an_assignment_cannot_explain_are_a_break(db, monkeypatch):
    hold(db, "SPY261117P00500000", -2, "option")
    monkeypatch.setattr(reconcile.clock, "now", lambda: NOW)
    assert not reconcile.run(db, [{"symbol": "SPY", "qty": 150}])["ok"]


# ── AR1 ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("symbol", ["GC=F", "7203.T", "VOD.L", "EURUSD=X", "^GSPC", "BTC-EUR", "SAP.DE"])
def test_what_cannot_be_handled_is_refused_whatever_the_caller_says(db, symbol):
    for claimed in ("equity", "crypto"):
        r = send(symbol, "buy", 1, claimed)
        assert r.state == "invalid" and symbol in r.reason
    r = run(Options().place_order(symbol, "buy", 1))
    assert r.status == "error" and r.http_status == 400


def test_the_class_is_read_from_the_symbol():
    kinds = {"AAPL": "equity", "BRK.B": "equity", "BTC-USD": "crypto", "ETH/USD": "crypto", CALL: "option",
             "EC:0123456789ab:U": "event"}
    assert {s: assets.classify(s)[0] for s in kinds} == kinds
    it = OrderIntent("manual", "BTC-USD", "buy", 1, "equity", thesis="bet")
    assert it.problems() == [] and it.asset_class == "crypto"
    assert "is option" in OrderIntent("manual", CALL, "buy", 1, "equity").problems()[0]


# ── NR1, NR2 ────────────────────────────────────────────────────────────────


def test_decisions_carry_their_rules_and_old_ones_still_replay(db):
    send("SPY", "buy", 10), send(CALL, "sell", 1, "option")
    with db.cursor() as cur:
        cur.execute("SELECT id, request FROM risk_decisions")
        rows = cur.fetchall()
    for i, request in rows:
        assert request["context"]["rules"] == 6
        assert gate.replay(db, i)["identical"]
    # A decision from before the new rules has no context and none of the new limits.
    old = json.loads(json.dumps(rows[1][1]))
    del old["context"]
    for k in ("min_history", "allow_uncovered_calls", "min_sessions_short_option", "max_exit_days",
              "exit_participation", "max_open_interest_pct"):
        del old["limits"][k]
    d = gateway.evaluate_request(old)
    assert d.approved and not {c.name for c in d.checks} & {"uncovered_calls", "risk_history", "exit_days"}


def test_only_the_owner_changes_a_setting_and_refusals_are_kept(db):
    assert controls.setting(db, "uncovered_calls") is False
    assert "owner" in controls.set_setting(db, "uncovered_calls", True, "orchestrator", "please")
    assert "reason" in controls.set_setting(db, "uncovered_calls", True, "admin:me", " ")
    assert "true or false" in controls.set_setting(db, "uncovered_calls", "yes", "admin:me", "x")
    assert "number" in controls.set_setting(db, "worst_scenario_pct", 5, "admin:me", "x")
    assert controls.setting(db, "uncovered_calls") is False
    assert controls.set_setting(db, "evidence_half_life", 126, "admin:me", "faster markets") is None
    s = controls.get_settings(db)["evidence_half_life"]
    assert (s["value"], s["changed_by"], s["reason"]) == (126, "admin:me", "faster markets")
    with db.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM owner_settings WHERE refused IS NOT NULL")
        assert cur.fetchone()[0] == 4
    with pytest.raises(ValueError, match="uncovered_calls"):
        controls.save_limits(db, {"allow_uncovered_calls": True}, "admin:me")


def test_settings_api_records_an_attempt_without_a_key(db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes.trading import router

    monkeypatch.setenv("TRADING_ADMIN_KEYS", "k1")
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    body = {"value": True, "reason": "try"}
    assert c.put("/trading/settings/uncovered_calls", json=body).status_code == 401
    with db.cursor() as cur:
        cur.execute("SELECT changed_by, refused FROM owner_settings")
        assert cur.fetchall() == [("no admin key", "only the owner can change this")]
    assert c.put("/trading/settings/uncovered_calls", json=body, headers={"X-Admin-Key": "k1"}).status_code == 200
    got = {s["name"]: s for s in c.get("/trading/settings").json()}
    assert got["uncovered_calls"]["value"] is True and got["worst_scenario_pct"]["in_use"] is True and got["stock_book_orders"]["in_use"] is False
    assert c.get("/trading/controls").json()["risk_limits"]["allow_uncovered_calls"] is True


def test_every_migration_can_be_applied_again(db, database_url):
    """start.sh applies them all on each start in the owner's name, and the logins before and after."""
    import subprocess
    from pathlib import Path

    folder = Path(__file__).resolve().parents[2] / "infra/postgres/migrations"
    for f in ["roles.sql", *sorted(p.name for p in folder.glob("[0-9]*.sql")), "roles.sql"]:
        role = "" if f == "roles.sql" else "-c role=ga_owner"
        r = subprocess.run(["psql", database_url, "-Xqv", "ON_ERROR_STOP=1", "-f", str(folder / f)], capture_output=True, text=True,
                           env={**os.environ, "PGOPTIONS": f"{role} -c client_min_messages=warning"})
        assert r.returncode == 0 and not r.stderr, f"{f}: {r.stderr}"
