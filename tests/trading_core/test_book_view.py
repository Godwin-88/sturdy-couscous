"""The Holdings and Risk pages show the gate's own numbers, and say what cannot be known."""

import time
from dataclasses import replace
from datetime import date, timedelta

import pytest

from trading import book_view, gate, market, pricing_context as pc
from trading.quant import gateway, options


def hold(conn, symbol, qty, entry, price, kind="equity"):
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO positions (ticker, direction, quantity, avg_entry_price, current_price, status, asset_class, venue, marked_at, opened_at)
                       VALUES (%s, %s, %s, %s, %s, 'open', %s, 'alpaca', NOW(), NOW())""", (symbol, "buy" if qty > 0 else "sell", abs(qty), entry, price, kind))
    conn.commit()


def worth(conn, nav, reason="mark"):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO portfolio_state (cash_balance, nav, reason) VALUES (%s, %s, %s)", (nav, nav, reason))
    conn.commit()


def q(price, now, width=0.02):
    return gateway.Quote(price - width / 2, price + width / 2, ts=now, source="test")


def option(right, strike, now, spot=500.0, vol=0.2):
    day = date.today() + timedelta(days=45)
    s = f"SPY{day:%y%m%d}{right}{strike * 1000:08d}"
    o = pc.parse(s)
    p = options.greeks([options.Contract(spot, o.strike, pc.years(o.expiry, now), 0.04, o.right, vol)])[0]["price"]
    return s, q(p, now, 0.04), p


def test_nothing_held_is_no_risk(db):
    v = book_view.view()
    assert v["positions"] == [] and v["var"] == 0.0 and v["unknown"] == [] and v["worth"] == 1_000_000
    assert {x["id"]: x["used"] for x in v["limits"]} == dict.fromkeys(("drawdown", "day", "var", "gross", "scenario", "correlation", "vega", "options"), 0)


def test_the_value_at_risk_is_the_gate_s(db):
    """The page and the gate must not disagree about the same book: an order of one cent's worth leaves it as it is."""
    now = time.time()
    hold(db, "SPY", 1000, 480, 500)
    hold(db, "QQQ", -400, 410, 400)
    quotes = {"SPY": q(500, now), "QQQ": q(400, now)}
    v = book_view.view(now, quotes)
    order = gateway.OrderProposal(gateway.equity("SPY"), "buy", 1e-4)
    snap = gate.snapshot(db, now)
    limits = gateway.RiskLimits()
    snap.returns_history, ctx = market.context([order], snap.holdings, now, limits)
    d = gateway.evaluate_request({**gateway.build_request(order, snap, quotes, limits, now), "context": ctx})
    assert any(c.name == "var_budget" for c in d.checks), d.reason
    assert v["var"] > 0 and v["var"] / v["worth"] == pytest.approx(next(c for c in d.checks if c.name == "var_budget").value, rel=1e-5)
    d = gateway.evaluate_request({**gateway.build_request(gateway.OrderProposal(gateway.equity("SPY"), "buy", 1.0), snap, quotes, limits, now), "context": ctx})
    checks = {c.name: c.value for c in d.checks}
    assert checks["gross_exposure"] == pytest.approx(v["gross"] / v["worth"], abs=1e-3) and checks["concentration"] == pytest.approx(v["names"]["SPY"], abs=1e-3)
    assert v["gross"] == 660_000 and v["net"] == 340_000
    spy = v["positions"][0]
    assert (spy["symbol"], spy["share"], spy["gain"], spy["moves_like"]) == ("SPY", 0.5, 20_000, 500_000)


def test_options_move_like_their_delta_and_a_spread_like_the_difference(db):
    now = time.time()
    (a, qa, pa), (b, qb, pb) = option("P", 480, now), option("P", 460, now)
    hold(db, a, -2, pa, pa, "option")
    hold(db, b, 2, pb, pb, "option")
    v = book_view.view(now, {"SPY": q(500, now), a: qa, b: qb})
    rows = {r["symbol"]: r for r in v["positions"]}
    assert v["unknown"] == [] and rows[a]["moves_like"] > 0 > rows[b]["moves_like"] and rows[a]["greeks"]["theta"] > 0
    o = pc.parse(a)
    g = options.greeks([options.Contract(500.0, 480.0, pc.years(o.expiry, now), 0.04, "put", 0.2)])[0]
    assert rows[a]["moves_like"] == pytest.approx(-2 * 100 * g["delta"] * 500, rel=0.01)
    # Hull ch. 12: the spread loses at most the gap between its strikes, less what it brought in.
    assert v["extremes"]["SPY"]["pnl_half"] >= -2 * 100 * 20 - 1 and v["var"] > 0


def test_what_cannot_be_measured_is_named_and_not_counted_as_nothing(db, market):
    now = time.time()
    a, qa, pa = option("C", 520, now)
    hold(db, a, 1, pa, pa, "option")
    hold(db, "SPY", 10, 500, 500)
    v = book_view.view(now, {"SPY": q(500, now)})
    assert v["var"] is None and any(a in x and "no quote" in x for x in v["unknown"])
    assert next(x for x in v["limits"] if x["id"] == "var")["used"] is None
    v = book_view.view(now, {"SPY": q(500, now), a: replace(qa, bid=0.0)})
    assert v["var"] is None and v["unknown"]


def test_an_unknown_value_of_the_book_is_not_zero_loss(db):
    now = time.time()
    hold(db, "SPY", 10, 500, 500)
    worth(db, 900_000, "unknown")
    v = book_view.view(now, {"SPY": q(500, now)})
    assert v["worth"] is None and all(x["used"] is None for x in v["limits"]) and v["positions"][0]["share"] is None


def test_an_event_contract_counts_with_all_it_can_lose(db):
    hold(db, "EC:0xabc:U", 1000, 0.40, 0.45, "event")
    v = book_view.view()
    assert v["var"] == pytest.approx(450) and v["unknown"] == [] and v["positions"][0]["value"] == pytest.approx(450)


def test_the_limits_used_are_the_breaker_s(db):
    worth(db, 950_000)
    used = {x["id"]: (x["used"], x["limit"]) for x in book_view.view()["limits"]}
    assert used["drawdown"] == (pytest.approx(0.05), gateway.RiskLimits().max_drawdown_pct)


def test_a_coin_is_not_an_option(db):
    from agent.risk_book import build_risk_metrics
    m = build_risk_metrics([{"symbol": "BTC/USD", "qty": 0.1, "market_value": 9000, "side": "buy"}], 10_000)
    assert m["option_book"] == [] and m["net_pct_nav"] == 0.9
