"""Workspace charts: comparison rules, honest refusals, and layouts of at most six charts."""
import math
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import chart_feeds as feeds
from routes import charts

END = datetime(2026, 12, 30, tzinfo=timezone.utc)


def daily(n=400, weekends=False, start=100.0, drift=0.001, cur="USD"):
    out, p = [], start
    for i in range(n):
        d = END - timedelta(days=n - 1 - i)
        p *= math.exp(drift + 0.01 * math.sin(i * 1.7))
        if weekends or d.weekday() < 5:
            out.append({"t": d.strftime("%Y-%m-%d"), "o": p, "h": p * 1.01, "l": p * 0.99, "c": p, "v": 10.0})
    return out, cur


BOOK = {"SPY": daily(), "QQQ": daily(drift=0.002), "BTC-USD": daily(weekends=True, start=50000), "VOD.L": daily(cur="GBp"),
        "GBPUSD=X": ([{**b, "c": 1.25} for b in daily()[0]], "USD"), "NOVOL": ([{**b, "v": 0.0} for b in daily()[0]], "USD")}


@pytest.fixture
def client(db, monkeypatch):
    def bars(symbol, rng, every):
        if symbol not in BOOK:
            raise feeds.NoData(f"Yahoo Finance has no prices for {symbol} in this period. Check the symbol.")
        return BOOK[symbol][0], BOOK[symbol][1], "1d"
    monkeypatch.setattr(feeds.Yahoo, "bars", staticmethod(bars))
    monkeypatch.setattr(feeds, "treasury", lambda rng="1Y": [{"t": b["t"], "y": {"10Y": 4 + i / 1000, "2Y": 4.5}} for i, b in enumerate(daily()[0])])
    monkeypatch.setattr(feeds, "since", lambda rows, rng: rows)
    monkeypatch.setattr(feeds, "env", lambda *a, **k: None)
    monkeypatch.setattr(feeds.httpx, "get", lambda *a, **k: pytest.fail("a test asked the internet"))
    feeds._cache.clear()
    app = FastAPI()
    app.include_router(charts.router)
    return TestClient(app)


def get(client, **q):
    r = client.get("/charts/data", params=q)
    assert r.status_code == 200, r.text
    return r.json()


def test_catalog_is_consistent(client):
    c = client.get("/charts/catalog").json()
    assert c["max_panels"] == 6 and len({t["id"] for t in c["types"]}) == len(c["types"]) == len({t["code"] for t in c["types"]})
    fred = next(s for s in c["sources"] if s["id"] == "fred")
    assert "Settings" in fred["why_not"]                 # offered, with what it needs


def test_prices_of_any_kind_start_at_100_and_weekends_go(client):
    d = get(client, type="compare", symbols="SPY,BTC-USD")
    (p,) = d["panes"]
    assert p["base"] == 100 and all(s["y"][0] == 100 for s in p["series"])
    assert len(d["t"]) == len(BOOK["SPY"][0]) and "weekends" in d["note"]


def test_a_yield_is_never_on_the_scale_of_a_price(client):
    d = get(client, type="compare", symbols="SPY,treasury:10Y,QQQ,SPY@volume")
    assert [(p["title"], [s["i"] for s in p["series"]]) for p in d["panes"]] == [("Growth, start = 100", [0, 2]), ("Rate", [1]), ("Volume", [3])]
    assert d["panes"][1]["unit"] == "%" and d["panes"][1]["series"][0]["y"][0] == 4   # a yield is not rebased
    one = get(client, type="compare", symbols="SPY,treasury:10Y")
    assert one["panes"][0]["title"] == "Price, USD"      # one price alone keeps its real level


def test_scaled_view(client):
    d = get(client, type="compare", symbols="SPY,BTC-USD", view="scaled")
    assert "not a result" in d["note"] and d["panes"][0]["series"][0]["y"][0] == 100


def test_other_currencies_are_converted_and_said(client):
    d = get(client, type="spread", symbols="SPY,VOD.L")
    spy, vod = BOOK["SPY"][0], BOOK["VOD.L"][0]
    assert d["panes"][0]["series"][0]["y"][-1] == pytest.approx(spy[-1]["c"] - vod[-1]["c"] * 1.25 / 100)
    assert "US dollars" in d["note"]


def test_a_price_is_not_taken_from_a_yield(client):
    d = get(client, type="spread", symbols="SPY,treasury:10Y")
    assert d["status"] == "unavailable" and "different kinds" in d["reason"]


def test_every_price_chart_draws(client):
    for t in charts.CATALOG:
        if t["sources"] is charts.PRICES and t["id"] not in ("correlation", "scatter", "market-profile"):
            d = get(client, type=t["id"], symbols="SPY", range="1Y" if "1Y" in t["ranges"] else "MAX")
            assert d["status"] == "ok" and d["source"] and d["as_of"], t["id"]
    for t in ("correlation", "scatter", "ratio"):
        assert get(client, type=t, symbols="SPY,QQQ")["status"] == "ok"


@pytest.mark.parametrize("q,why", [
    (dict(type="ticks", symbols="AAPL"), "paid data feed"), (dict(type="depth", symbols="SPY"), "paid data feed"),
    (dict(type="volume-profile", symbols="NOVOL"), "no traded volume"), (dict(type="line", symbols="NOPE"), "Check the symbol"),
    (dict(type="mix"), "step 11"), (dict(type="line", symbols="fred:GDP"), "Settings"), (dict(type="line", symbols="alpaca:SPY"), "Settings"),
    (dict(type="holdings-map"), "hold nothing"), (dict(type="line", symbols="kraken:SPY"), "crypto only"),
])
def test_what_cannot_be_drawn_says_why(client, q, why):
    d = get(client, **q)
    assert d["status"] == "unavailable" and why in d["reason"], d


@pytest.mark.parametrize("q", [
    dict(type="nope"), dict(type="line"), dict(type="line", symbols="SPY,QQQ"), dict(type="line", symbols="treasury:99Y"),
    dict(type="line", symbols="SPY/../x"), dict(type="candles", symbols="SPY@volume"), dict(type="candles", symbols="treasury:10Y"),
    dict(type="months", symbols="SPY", range="1D"), dict(type="renko", symbols="SPY", size=-1), dict(type="renko", symbols="SPY", size="nan"),
])
def test_bad_requests_are_refused(client, q):
    assert client.get("/charts/data", params=q).status_code in (404, 422)


def book(db, *rows):
    with feeds.connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM portfolio_state")
        for i, (nav, reason, flow) in enumerate(rows):
            cur.execute("INSERT INTO portfolio_state (cash_balance, nav, reason, flow, updated_at) VALUES (%s,%s,%s,%s, NOW() - make_interval(days => %s))",
                        (nav, nav, reason, flow, len(rows) - i))


def test_money_put_in_is_shown_apart_and_an_unknown_value_is_a_gap(client, db):
    book(db, (1000, "mark", 0), (1100, "mark", 0), (999, "unknown", 0), (2100, "flow", 1000), (2310, "mark", 0))
    d = get(client, type="net-worth", range="1M")
    assert d["panes"][0]["series"][0]["y"] == [1000, 1100, None, 2100, 2310]
    s = {x["name"]: x["v"] for x in get(client, type="bridge", range="1M")["steps"]}
    assert s == {"Start": 1000, "In or out": 1000, "Trading": 310, "Fees": 0, "Now": 2310}
    g = get(client, type="line", symbols="ledger:RESULT", range="1M")["panes"][0]["series"][0]["y"]
    assert g == pytest.approx([100, 110, 110, 121])


def panel(i, **k):
    return {"id": f"p{i}", "type": "candles", "symbols": ["spy"], "range": "1Y", **k}


def test_layouts_round_trip_and_stop_at_six(client):
    r = client.post("/charts/workspaces", json={"name": " My  charts ", "panels": [panel(i) for i in range(6)], "context": {"symbol": "aapl", "range": "6M", "source": "kraken"}})
    w = r.json()
    assert r.status_code == 201 and w["id"] == "my-charts" and w["name"] == "My charts" and w["panels"][0]["symbols"] == ["SPY"]
    assert w["context"] == {"symbol": "AAPL", "range": "6M", "source": "kraken"} and w["panels"][0]["linked"] is True
    assert client.post("/charts/workspaces", json={"name": "My charts"}).json()["id"] == "my-charts-2"
    assert client.put("/charts/workspaces/my-charts", json={"name": "x", "panels": [panel(i) for i in range(7)]}).status_code == 422
    assert client.put("/charts/workspaces/my-charts", json={"name": "x", "panels": [panel(1), panel(1)]}).status_code == 422
    assert client.put("/charts/workspaces/my-charts", json={"name": "x", "panels": [panel(1, type="nope")]}).status_code == 422
    assert client.put("/charts/workspaces/none", json={"name": "x"}).status_code == 404
    with pytest.raises(Exception, match="check"), feeds.connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE chart_workspaces SET panels = '[1,2,3,4,5,6,7]' WHERE id = 'my-charts'")
    assert client.delete("/charts/workspaces/my-charts").status_code == 200
    assert "my-charts" not in [x["id"] for x in client.get("/charts/workspaces").json()]


def test_first_visit_has_a_workspace(client):
    assert any(w["id"] == "markets" and 0 < len(w["panels"]) <= 6 for w in client.get("/charts/workspaces").json())


def test_the_books_own_answer_never_stands_in_a_figure(client, db):
    from routes.positions import ledger_portfolio
    with feeds.connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM portfolio_state")
    empty = ledger_portfolio()
    assert empty["nav"] is None and empty["cash"] is None and empty["value_unknown"]
    book(db, (1000, "mark", 0), (1200, "mark", 0), (900, "mark", 0))
    d = ledger_portfolio()
    assert d["nav"] == 900 and d["drawdown_pct"] == pytest.approx(0.25) and [p["equity"] for p in d["nav_history"]] == [1000, 1200, 900]
    book(db, (1000, "mark", 0), (900, "unknown", 0))
    d = ledger_portfolio()
    assert d["nav"] is None and d["value_unknown"] and d["cash"] == 900 and len(d["nav_history"]) == 1
