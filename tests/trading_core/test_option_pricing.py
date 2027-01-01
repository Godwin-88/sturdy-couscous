"""One market-data context for options (plan BR3, HR4, HR6, SR4, TDR11): curve, dividends, own volatility, quote tests."""

import asyncio
import importlib
import types
from datetime import date, datetime, timezone

import pytest

import options_market
from trading import costs, expiry, gate, prices
from trading import pricing_context as pc
from trading.brokers import SimulatedBroker
from trading.executor import Executor, OrderIntent
from trading.quant import gateway, options

NOW = datetime(2026, 11, 17, 16, 0, tzinfo=timezone.utc).timestamp()     # Tuesday, 11:00 New York
DAY = date(2026, 11, 17)
Q = gateway.Quote
CALL = "SPY270115C00500000"
REAL = {n: getattr(pc, n) for n in ("curve", "dividends")}               # before the fixture replaces them


def model(symbol, spot=500.0, vol=0.2, divs=(), width=0.10):
    """A quote around the engine's price at a known volatility."""
    o = pc.parse(symbol)
    p = options.greeks([options.Contract(spot, o.strike, pc.years(o.expiry, NOW), pc.rate(o.expiry, NOW), o.right, vol,
                                         dividends=[((d.ex_date - DAY).days / 365, d.cash) for d in divs])])[0]["price"]
    return Q(p - width / 2, p + width / 2, ts=NOW - 1, implied_vol=0.99, source="alpaca")       # the supplier's figure is wrong


SPY = Q(499.99, 500.01, ts=NOW - 1, source="alpaca")


# ── the curve ────────────────────────────────────────────────────────────────
@pytest.fixture
def real_curve(db, monkeypatch):
    monkeypatch.setattr(pc, "curve", REAL["curve"])
    monkeypatch.setattr(pc, "_curve", {"asked": 0.0, "day": None, "points": []})
    from db_roles import as_admin
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE yield_curve")
    db.commit()
    asked = []

    def site(days):
        def year(y):
            asked.append(y)
            if days is None:
                raise ConnectionError("silent")
            return {d: {"1M": 4.0, "3M": 4.2, "1Y": 4.4} for d in days if d.year == y}
        monkeypatch.setattr(pc.treasury, "year", year)
        return asked
    return site


def test_the_curve_is_stored_by_day_and_kept_when_the_site_is_silent(real_curve):
    asked = real_curve([date(2026, 11, 13), date(2026, 11, 16)])
    assert pc.curve(NOW) == (date(2026, 11, 16), [(pytest.approx(1 / 12), 4.0), (0.25, 4.2), (1.0, 4.4)])
    pc.curve(NOW)
    assert asked == [2026]                                                # the last session is there: not asked again
    # Two sessions later the site says nothing: the stored curve is still used. After four it is refused.
    real_curve(None)
    assert pc.curve(NOW + 2 * 86400)[0] == date(2026, 11, 16)
    with pytest.raises(pc.NoRate, match="4 sessions old"):
        pc.curve(NOW + 6 * 86400)


def test_without_any_curve_nothing_is_priced(real_curve):
    real_curve(None)
    out = pc.price({CALL: model_free(), "SPY": SPY}, NOW)[CALL]
    assert (out.implied_vol, out.pricing) == (None, None) and "no interest-rate curve" in out.problem


def model_free():
    return Q(10.0, 10.1, ts=NOW - 1, implied_vol=0.2, source="alpaca")


# ── dividends ────────────────────────────────────────────────────────────────
def quarterly(cash=1.0):
    return [(date(2025, 12, 19), cash), (date(2026, 3, 20), cash), (date(2026, 6, 19), cash), (date(2026, 9, 18), cash)]


def test_last_years_dividends_are_repeated_and_named_as_estimates():
    got = pc.project(quarterly(), DAY, date(2027, 7, 1))
    assert [d.ex_date for d in got] == [date(2026, 12, 18), date(2027, 3, 19), date(2027, 6, 18)]
    assert not any(d.announced for d in got)


def test_an_announced_dividend_replaces_its_estimate():
    got = pc.project([*quarterly(), (date(2026, 12, 10), 1.1)], DAY, date(2027, 4, 1))
    assert got == [pc.Dividend(date(2026, 12, 10), 1.1, True), pc.Dividend(date(2027, 3, 19), 1.0, False)]


def test_a_special_dividend_is_not_repeated_and_a_name_that_pays_nothing_has_none():
    got = pc.project(sorted([*quarterly(), (date(2026, 8, 3), 25.0)]), DAY, date(2027, 11, 1))
    assert {d.cash for d in got} == {1.0} and len(got) == 4
    assert pc.project([], DAY, date(2027, 11, 1)) == []


def test_dividends_are_read_per_todays_share(db, monkeypatch):
    """1.00 paid before a 4 for 1 split is .25 on today's share. An unknown name is not a name without dividends."""
    at = datetime.fromtimestamp(NOW, tz=timezone.utc)
    with db.cursor() as cur:
        cur.execute("INSERT INTO price_loads (symbol, source, from_date, to_date, loaded_at, full_at) VALUES ('XYZ','yahoo','2024-01-01','2026-11-16',%s,%s)", (at, at))
        for d, k, v in (("2026-03-20", "dividend", 1.0), ("2026-05-01", "split", 4.0), ("2026-06-19", "dividend", 0.25), ("2026-12-18", "dividend", 0.3)):
            cur.execute("INSERT INTO corporate_actions (symbol, ex_date, source, kind, value, known_at) VALUES ('XYZ',%s,'yahoo',%s,%s,%s)", (d, k, v, at))
    db.commit()
    got = prices.dividends(["XYZ", "NOBODY"], date(2025, 11, 1), NOW, fetch=False)
    assert got == {"XYZ": [(date(2026, 3, 20), 0.25), (date(2026, 6, 19), 0.25), (date(2026, 12, 18), 0.3)]}


def test_an_unknown_dividend_record_is_a_reason(monkeypatch):
    monkeypatch.setattr(pc, "dividends", lambda s, u, n: {})
    out = pc.price({CALL: model(CALL), "SPY": SPY}, NOW)[CALL]
    assert out.implied_vol is None and "dividends of SPY are not known" in out.problem


# ── quotes ───────────────────────────────────────────────────────────────────
def test_the_volatility_is_our_own_and_the_suppliers_is_ignored():
    q = pc.price({CALL: model(CALL), "SPY": SPY}, NOW)[CALL]
    assert q.implied_vol == pytest.approx(0.2, abs=1e-6) and q.problem is None
    assert q.pricing == {"rate": pytest.approx(0.0396, abs=1e-4), "dividends": [], "american": True}


def test_a_forgotten_dividend_would_have_changed_the_volatility(monkeypatch):
    """A put pays for the dividend; read without it, its volatility looks higher than it is."""
    put, divs = "SPY270115P00500000", [pc.Dividend(date(2026, 12, 18), 5.0, True)]
    q = {put: model(put, divs=divs), "SPY": SPY}
    assert pc.price(q, NOW)[put].implied_vol > 0.215
    monkeypatch.setattr(pc, "dividends", lambda s, u, n: {"SPY": divs})
    out = pc.price(q, NOW)[put]
    assert out.implied_vol == pytest.approx(0.2, abs=1e-6)
    assert out.pricing["dividends"] == [[pytest.approx(31 / 365), 5.0]]


@pytest.mark.parametrize("quote,word", [
    (Q(0.0, 0.05, ts=NOW - 1, last=0.03), "no bid"), (Q(5.0, 5.0, ts=NOW - 1), "not above the bid"), (Q(600, 610, ts=NOW - 1), "above"),
])
def test_a_bad_quote_says_why(quote, word):
    assert word in pc.price({CALL: quote, "SPY": SPY}, NOW)[CALL].problem


def test_a_deep_option_without_time_value_still_counts_as_the_stock_it_is():
    """Held, it must not switch off the whole book: its delta is one."""
    deep = "SPY261218C00300000"
    q = pc.price({deep: Q(199.5, 200.4, ts=NOW - 1), "SPY": SPY}, NOW)[deep]
    assert q.implied_vol == pc.LOWEST_VOL and q.problem
    g = options.greeks([pc.contract(deep, 500.0, q.implied_vol, q.pricing, NOW)])[0]
    assert g["delta"] == pytest.approx(1.0, abs=1e-6)


def test_the_stock_price_must_be_of_this_minute():
    old = Q(499.99, 500.01, ts=NOW - 90, source="alpaca")
    assert "90 seconds old" in pc.price({CALL: model(CALL), "SPY": old}, NOW)[CALL].problem


def test_a_new_order_is_tested_against_the_strikes_beside_it():
    below, above = "SPY270115C00495000", "SPY270115C00505000"
    good = [pc.Row(s, model(s).bid, model(s).ask) for s in (below, above)]
    book = {CALL: model(CALL), "SPY": SPY}
    assert pc.price(book, NOW, [CALL], lambda o: good)[CALL].problem is None
    stale = [pc.Row(below, model(CALL).bid - 1, model(CALL).ask - 1), good[1]]             # the 495 call for less than the 500
    assert "wrong order" in pc.price(book, NOW, [CALL], lambda o: stale)[CALL].problem
    assert pc.price(book, NOW, [], lambda o: stale)[CALL].problem is None                  # a holding is not tested this way

    def fails(o):
        raise ConnectionError
    assert "could not be tested" in pc.price(book, NOW, [CALL], fails)[CALL].problem


def test_quotes_taken_seconds_apart_do_not_condemn_the_strikes_near_the_money():
    """31 December 2026: all 88 SPY quotes within 3% of the price were refused, for being seconds apart. Strikes a dollar
    apart, five cents wide, each with the stock up to 15 cents elsewhere, as measured on that chain."""
    import random
    g = random.Random(7)
    rows = []
    for k in range(480, 521):
        for right in "CP":
            sym = f"SPY261218{right}{k * 1000:08d}"
            q = model(sym, spot=500 + g.uniform(-0.15, 0.15), width=0.05)
            rows.append(pc.Row(sym, q.bid, q.ask))
    out = pc.check("SPY", 499.99, 500.01, rows, NOW, [])
    assert [s for s, x in out.items() if x["problem"]] == []
    wrong = [r._replace(bid=r.bid + 2, ask=r.ask + 2) if r.symbol == "SPY261218C00500000" else r for r in rows]
    assert [s for s, x in pc.check("SPY", 499.99, 500.01, wrong, NOW, []).items() if x["problem"]] == ["SPY261218C00500000"]


# ── the gate and the screens ─────────────────────────────────────────────────
_n = iter(range(10_000))


def send(symbol, side, qty, quotes):
    async def quote_fn(symbols):
        return {s: q for s, q in quotes.items() if s in symbols}
    ex = Executor(broker=SimulatedBroker(), quote_fn=quote_fn, mode="paper", evidence=None, clock=lambda: NOW)
    return asyncio.run(ex.submit(OrderIntent("manual", symbol, side, qty, "option", cycle_id="p5", client_order_id=f"p5:{next(_n)}")))


def last_request(db):
    with db.cursor() as cur:
        cur.execute("SELECT id, request, decision FROM risk_decisions ORDER BY id DESC LIMIT 1")
        return cur.fetchone()


def test_same_option_same_delta_in_the_gate_and_on_every_screen(db, monkeypatch):
    divs = [pc.Dividend(date(2026, 12, 18), 1.8, False)]
    for name in ("trading.pricing_context", "agent.trading.pricing_context"):
        monkeypatch.setattr(importlib.import_module(name), "dividends", lambda s, u, n: {x: divs for x in s})
    quotes = {CALL: model(CALL, divs=divs), "SPY": SPY}
    r = send(CALL, "buy", 1, quotes)
    assert r.state == "filled", r.reason
    i, request, decision = last_request(db)
    in_gate = next(c["value"] for c in decision["checks"] if "delta" in c["name"])

    # The chain, the risk book and the hedger all read the options provider.
    provider = options_market.OptionsDataProvider()
    snap = types.SimpleNamespace(latest_quote=types.SimpleNamespace(bid_price=quotes[CALL].bid, ask_price=quotes[CALL].ask, timestamp=None),
                                 latest_trade=None, implied_volatility=0.99, open_interest=None)
    monkeypatch.setattr(provider, "is_configured", lambda: True)
    provider._data_client = types.SimpleNamespace(get_option_snapshot=lambda req: {CALL: snap})
    monkeypatch.setattr(options_market.time, "time", lambda: NOW)
    monkeypatch.setattr(importlib.import_module("trading.quotes"), "alpaca_quotes", lambda want: {"SPY": SPY})
    row = provider.get_snapshot(CALL)
    assert row["greeks"]["delta"] * 100 * 500 == pytest.approx(in_gate, rel=1e-9)
    assert (row["supplier_iv"], row["implied_volatility"]) == (0.99, pytest.approx(0.2, abs=1e-6))
    assert gate.replay(db, i)["identical"]


def test_a_quote_that_breaks_a_rule_stops_a_purchase_and_not_an_exit(db):
    assert send(CALL, "buy", 1, {CALL: model(CALL), "SPY": SPY}).state == "filled"
    wide = {CALL: Q(600, 601, ts=NOW - 1), "SPY": SPY}                  # dearer than the stock
    r = send(CALL, "buy", 1, wide)
    assert r.state == "risk_rejected" and "option_quote" in r.reason and "above" in r.reason
    assert send(CALL, "sell", 1, wide).state == "filled"
    assert gate.replay(db, last_request(db)[0])["identical"]


def test_without_a_curve_nothing_is_bought_and_a_holding_can_be_sold(db, monkeypatch):
    good = {CALL: model(CALL), "SPY": SPY}
    assert send(CALL, "buy", 1, good).state == "filled"

    def none(now=None):
        raise pc.NoRate("no interest-rate curve is known")
    monkeypatch.setattr(pc, "curve", none)
    assert send(CALL, "buy", 1, good).state == "risk_rejected"
    assert send(CALL, "sell", 1, good).state == "filled"


def test_no_default_volatility_reaches_a_new_request(db):
    send(CALL, "buy", 1, {CALL: Q(0.0, 0.0, ts=NOW - 1, last=9.0), "SPY": SPY})
    _, request, decision = last_request(db)
    assert request["context"]["rules"] == 5 and not decision["approved"]


# ── costs ────────────────────────────────────────────────────────────────────
def test_a_paper_round_trip_in_an_option_pays_the_spread_and_the_fees(db):
    near = "SPY261204C00520000"
    book = {near: Q(2.00, 2.10, ts=NOW - 1), "SPY": SPY}
    with db.cursor() as cur:
        cur.execute("SELECT SUM(amount) FROM cash_entries")
        before = float(cur.fetchone()[0])
    for side in ("buy", "sell"):
        r = send(near, side, 1, book)
        assert r.state == "filled", r.reason
    with db.cursor() as cur:
        cur.execute("SELECT SUM(amount) FROM cash_entries")
        lost = before - float(cur.fetchone()[0])
    assert lost == pytest.approx(10.0 + 2 * costs.OPTION_FEE, abs=1e-6)


def test_the_same_trade_costs_the_same_everywhere():
    """Paper fills, the sizer and the backtest read one schedule; crypto pays its real fee."""
    assert costs.trade("BTC-USD", 100, 1, "buy").fees == pytest.approx(0.0025)
    c = costs.trade("SPY", 100.0, 10, "buy", vol=0.01, adv=1e6)
    r = asyncio.run(SimulatedBroker().submit({"client_order_id": "x", "symbol": "SPY", "side": "buy", "quantity": 10, "asset_class": "equity"}, 100.0))
    bare = costs.trade("SPY", 100.0, 10, "buy")                         # no volume loaded: charged at the worst participation
    assert r.avg_price == pytest.approx(costs.fill(100.0, "buy", bare)) and r.avg_price > costs.fill(100.0, "buy", c)
    from backtest import engine
    fill, k = engine.fill_cost(100.0, 10, "buy", 1e6, None, ticker="SPY")
    assert fill == pytest.approx(costs.fill(100.0, "buy", k)) and k.fees == c.fees


# ── assignment ───────────────────────────────────────────────────────────────
def test_a_short_call_is_reported_before_the_dividend_its_holder_wants(db, monkeypatch):
    """Hull 15.12: exercise pays when the dividend is more than K(1 − e^(−r·t)) to the next date."""
    with db.cursor() as cur:
        cur.execute("INSERT INTO positions (ticker, direction, quantity, avg_entry_price, asset_class, status, venue) "
                    "VALUES ('SPY261218C00450000','sell',2,50,'option','open','alpaca')")
    db.commit()
    divs = [pc.Dividend(date(2026, 11, 20), 1.9, True)]
    monkeypatch.setattr(pc, "dividends", lambda s, u, n: {x: divs for x in s})
    quotes = {"SPY": SPY, "SPY261218C00450000": Q(50.0, 50.6, ts=NOW - 1)}
    got = expiry.report(db, NOW, quotes)["assignments"]
    assert [(a["symbol"], a["ex_date"], a["owed"], a["announced"]) for a in got] == [("SPY261218C00450000", "2026-11-20", pytest.approx(380.0), True)]
    # A small dividend is less than the interest on the strike; a call out of the money is never exercised.
    monkeypatch.setattr(pc, "dividends", lambda s, u, n: {x: [divs[0]._replace(cash=0.5)] for x in s})
    assert expiry.report(db, NOW, quotes)["assignments"] == []
    monkeypatch.setattr(pc, "dividends", lambda s, u, n: {x: divs for x in s})
    assert expiry.report(db, NOW, {**quotes, "SPY": Q(440, 440.1, ts=NOW)})["assignments"] == []


def test_every_expiry_is_asked_for_not_only_this_week(monkeypatch):
    """Alpaca answers up to the coming weekend unless a last day is given: SPY showed 1 expiry of 36 (2026-12-31)."""
    import types
    from datetime import date, timedelta

    om = pytest.importorskip("options_market")
    asked = []

    class Client:
        def get_option_contracts(self, req):
            asked.append(req)
            last = req.expiration_date_lte or date.today() + timedelta(days=3)
            days = [date.today() + timedelta(days=d) for d in (1, 30, 90, 400)]
            rows = [types.SimpleNamespace(model_dump=lambda d=d, k=k: {"expiration_date": d, "strike_price": k}) for d in days if d <= last for k in (99.0, 100.0)]
            return types.SimpleNamespace(option_contracts=rows, next_page_token=None)

    p = om.OptionsDataProvider.__new__(om.OptionsDataProvider)
    p._cache, p._trading_client = {}, Client()
    monkeypatch.setattr(om.OptionsDataProvider, "is_configured", lambda self: True)
    monkeypatch.setattr(om.OptionsDataProvider, "_spot", staticmethod(lambda u: 100.0))
    assert len(p.get_expirations("SPY")) == 4
    assert float(asked[0].strike_price_gte) == 97.0 and asked[0].expiration_date_lte > date.today() + timedelta(days=1000)
