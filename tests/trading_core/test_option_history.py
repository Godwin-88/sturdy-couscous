"""Greeks of one contract day by day, and by strike (Workspace charts): what the engine put in must come out again."""
import math
from datetime import date, timedelta

import pandas as pd
import pytest

import chart_feeds as feeds
import option_history as oh
from agent.trading.quant import options
from routes import charts

CODE, EXPIRY = "SPY270115C00500000", date(2027, 1, 15)
DAYS = [date(2026, 11, 2) + timedelta(days=i) for i in range(11) if (date(2026, 11, 2) + timedelta(days=i)).weekday() < 5]
SPOT = {d: 480.0 + 4 * i for i, d in enumerate(DAYS)}
FLAT = [{"t": d.isoformat(), "y": {k: 4.0 for k in feeds.TERMS}} for d in DAYS]
VOL = 0.22


def contract(day, right="call", vol=VOL):
    tau = (EXPIRY - day).days / 365
    return options.Contract(SPOT[day], 500.0, tau, options.curve_rate(sorted((y, 4.0) for _, y in feeds.TERMS.values()), tau), right, vol)


@pytest.fixture
def market(monkeypatch):
    book = {d: options.greeks([contract(d)])[0]["price"] for d in DAYS}
    frame = lambda v: pd.DataFrame({"Close": list(v.values())}, index=pd.DatetimeIndex(list(v)))
    monkeypatch.setattr(oh.options_provider, "is_configured", lambda: True)
    monkeypatch.setattr(oh.options_provider, "get_bars", lambda code, days: frame(book))
    monkeypatch.setattr(oh.prices, "load", lambda names, start, **k: {} if k["adjusted"] else {"SPY": frame(SPOT)})
    monkeypatch.setattr(oh.prices, "dividends", lambda *a, **k: {"SPY": []})
    monkeypatch.setattr(feeds, "treasury", lambda rng="1Y": FLAT)
    monkeypatch.setattr(feeds, "since", lambda rows, rng: rows)
    feeds._cache.clear()
    return book


def test_the_volatility_that_made_the_price_comes_back(market):
    rows = oh.days(CODE, FLAT)
    assert [r["t"] for r in rows] == [d.isoformat() for d in DAYS]
    for d, r in zip(DAYS, rows):
        want = options.greeks([contract(d)])[0]
        assert r["iv"] == pytest.approx(100 * VOL, abs=0.01)              # solver tolerance on a price of several dollars
        assert all(r[g] == pytest.approx(want[g], rel=1e-3) for g in oh.GREEKS)
        assert 0 < r["delta"] < 1 and r["gamma"] > 0 > r["theta"] and r["vega"] > 0


def test_a_price_below_the_lowest_value_has_no_greeks_and_is_not_filled(market):
    market[DAYS[6]] = 0.5                                                  # the stock is above the strike: worth at least the difference
    assert SPOT[DAYS[6]] - 500 > 0.5
    row = oh.days(CODE, FLAT)[6]
    assert row["price"] == 0.5 and row["iv"] is None and all(row[g] is None for g in oh.GREEKS)


def test_no_interest_rate_means_no_greeks(market):
    assert all(r["iv"] is None and r["delta"] is None for r in oh.days(CODE, []))
    assert all(r["iv"] is None for r in oh.days(CODE, [{**FLAT[0], "t": "2026-10-01"}]))       # a curve a month old is none


def test_days_without_a_finished_close_are_left_out(market, monkeypatch):
    monkeypatch.setattr(oh.prices, "load", lambda *a, **k: {"SPY": pd.DataFrame({"Close": list(SPOT.values())[:-1]}, index=pd.DatetimeIndex(list(SPOT)[:-1]))})
    assert len(oh.days(CODE, FLAT)) == len(DAYS) - 1


def test_greeks_are_lines_like_any_other(market):
    d = charts.build("line", [feeds.parse(f"{CODE}@delta")], "6M", None)
    assert d["panes"][0]["title"] == "SPY 500C 15 Jan 27 delta" and len(d["t"]) == len(DAYS) and d["note"]
    two = charts.build("compare", [feeds.parse(f"option:{CODE}@vega"), feeds.parse(f"{CODE}@iv")], "6M", None, view="actual")
    assert [(p["title"], p["unit"]) for p in two["panes"]] == [("Volatility per year", "%"), ("Vega", "")]


def test_codes_are_strict():
    assert feeds.parse(CODE.lower()).text == f"option:{CODE}" and feeds.parse(f"option:{CODE}@price").text == f"option:{CODE}"
    for bad in ("option:SPY", f"{CODE}@rho", "option:SPY279915C00500000"):
        with pytest.raises(ValueError):
            feeds.parse(bad)
    with pytest.raises(ValueError):
        charts.Context(symbol=CODE)                                        # the page follows a name, not a contract


def test_greeks_by_strike_follow_the_model():
    pts = [(float(k), 20.0) for k in range(80, 121, 2)]
    got = {g: oh.by_strike(pts, 500.0, 500.0, 0.25, 0.04, g) for g in oh.GREEKS}
    delta = [v for _, v in got["delta"]]
    assert all(a > b for a, b in zip(delta, delta[1:])) and delta[0] > 0.95 and delta[-1] < 0.06     # falls with the strike
    d1 = (0.04 + 0.02) * 0.25 / (0.2 * 0.5)                                # Hull 19.4; without dividends an American call is European
    assert dict(map(tuple, got["delta"]))[100.0] == pytest.approx(0.5 * (1 + math.erf(d1 / math.sqrt(2))), abs=2e-3)   # error of the tree
    assert max(got["gamma"], key=lambda p: p[1])[0] in (98.0, 100.0, 102.0) and min(v for _, v in got["vega"]) > 0


def test_a_new_year_without_a_page_is_empty_not_a_failure(monkeypatch):
    from datetime import datetime, timezone

    import httpx

    from common import clock, treasury
    answer = lambda code: lambda url, **k: httpx.Response(code, text="Date\n", request=httpx.Request("GET", url))
    monkeypatch.setattr(treasury.httpx, "get", answer(404))
    monkeypatch.setattr(clock, "utc", lambda: datetime(2027, 1, 2, tzinfo=timezone.utc))
    assert treasury.year(2027) == {}
    for y, now in ((2026, datetime(2027, 1, 2, tzinfo=timezone.utc)), (2027, datetime(2027, 3, 2, tzinfo=timezone.utc))):
        monkeypatch.setattr(clock, "utc", lambda now=now: now)
        with pytest.raises(httpx.HTTPStatusError):
            treasury.year(y)
    monkeypatch.setattr(treasury.httpx, "get", answer(500))
    with pytest.raises(httpx.HTTPStatusError):
        treasury.year(2027)
