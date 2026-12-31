"""The Assets page: daily figures, places to trade, live prices. Checked against closed forms, not snapshots."""

import math
from datetime import date, datetime, timedelta, timezone

import httpx
import numpy as np
import pytest
from db_roles import as_admin

from agent.trading import prices, register, screener as sc, where

NOW = datetime(2026, 6, 26, 21, 0, tzinfo=timezone.utc).timestamp()
D0 = date(2025, 1, 1)


def days(closes, volume=1000.0):
    return [(D0 + timedelta(days=i), float(c), float(c) * volume) for i, c in enumerate(closes)]


# ── figures ──────────────────────────────────────────────────────────────────
def test_steady_growth_has_exact_returns_and_no_risk():
    g = 1.001
    m = sc.measure(days(100 * g ** np.arange(300)))
    assert m["day"] == pytest.approx(g - 1) and m["month"] == pytest.approx(g ** 21 - 1) and m["quarter"] == pytest.approx(g ** 63 - 1) and m["year"] == pytest.approx(g ** 252 - 1)
    assert m["volatility"] == pytest.approx(0, abs=1e-10) and m["drawdown"] == 0 and m["from_high"] == 0
    assert len(m["trend"]) == 26 and m["trend"][-1] == pytest.approx(m["price"]) and m["days"] == 253


def test_alternating_returns_have_the_known_volatility():
    """±a in turns over 60 returns: s² = a²·60/59, times 252 (sample deviation, Hull 15.4)."""
    a = 0.01
    m = sc.measure(days(100 * np.exp(np.cumsum([0] + [a if i % 2 else -a for i in range(60)]))))
    assert m["volatility"] == pytest.approx(a * math.sqrt(60 / 59) * math.sqrt(252), rel=1e-12)
    assert sc.measure(days(100 * np.exp(np.cumsum([0] + [a if i % 2 else -a for i in range(60)]))), 365)["volatility"] == pytest.approx(a * math.sqrt(60 / 59 * 365), rel=1e-12)


def test_beta_of_a_doubled_market_is_two_and_of_the_market_is_one():
    r = np.random.default_rng(3).normal(0, 0.01, 260)
    spy = days(100 * np.cumprod(np.r_[1, 1 + r]))
    known = {d: c for d, c, _ in spy}
    assert sc.measure(spy, spy=known)["beta"] == pytest.approx(1, abs=1e-12)
    assert sc.measure(days(50 * np.cumprod(np.r_[1, 1 + 2 * r])), spy=known)["beta"] == pytest.approx(2, abs=1e-12)


def test_the_worst_fall_is_measured_from_the_high_before_it():
    m = sc.measure(days([100] * 30 + [200] + [150] * 20 + [50] + [180] * 30))
    assert m["drawdown"] == -0.75 and m["from_high"] == pytest.approx(-0.1)


def test_a_figure_without_enough_days_is_empty():
    m = sc.measure(days([10, 11, 12]))
    assert m["day"] == pytest.approx(12 / 11 - 1) and [m[k] for k in ("month", "year", "volatility", "drawdown", "beta", "dollar_volume")] == [None] * 6 and m["trend"] == []
    assert sc.measure([]) is None and sc.measure([(D0, 0.0, 0.0), (D0, float("nan"), 0.0)]) is None


# ── the job ──────────────────────────────────────────────────────────────────
@pytest.fixture
def clean(db, monkeypatch):
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE assets, asset_stats, asset_venues, screener_runs")
    db.commit()
    sc._live.clear()
    return db


def put(conn, *names, **stats):
    with conn.cursor() as cur:
        for s, kind, volume in names:
            cur.execute("INSERT INTO assets (symbol, name, class, currency, calendar, tradable, exchange, dollar_volume, source, updated_at) VALUES (%s, %s, %s, 'USD', %s, TRUE, 'NYSE', %s, 'alpaca', NOW())",
                        (s, f"{s} name", kind, "every_day" if kind == "crypto" else "nyse", volume))
    conn.commit()


class Api:
    """Alpaca's bars, in pages, with one 'slow down' first."""
    def __init__(self):
        self.asked, self.refused = [], 1

    def __enter__(self): return self
    def __exit__(self, *a): pass

    def get(self, url, params):
        if self.refused:
            self.refused -= 1
            return httpx.Response(429)
        self.asked.append((url, dict(params)))
        names, second = params["symbols"].split(","), "page_token" in params
        start, end = date.fromisoformat(params["start"]), date.fromisoformat(params["end"])
        all_days = [d for d in prices.expected("BTC/USD" if "crypto" in url else "SPY", start, end)]
        half = all_days[len(all_days) // 2:] if second else all_days[:len(all_days) // 2]
        vol = {"SPY": 1e6, "BIG": 1e5, "TINY": 1.0, "BTC/USD": 1.0}
        return httpx.Response(200, json={"bars": {n: [{"t": f"{d}T05:00:00Z", "c": 100 + d.toordinal() % 7, "v": vol[n]} for d in half] for n in names if n in vol},
                                         "next_page_token": None if second else "p2"})


def test_the_whole_list_is_measured_and_only_liquid_names_for_a_year(clean, monkeypatch):
    put(clean, ("SPY", "fund", None), ("BIG", "stock", None), ("TINY", "stock", None), ("GONE", "stock", None), ("BTC/USD", "crypto", 5e9))
    api = Api()
    monkeypatch.setattr(sc, "_http", lambda: api)
    monkeypatch.setattr(sc.time, "sleep", lambda s: None)
    note = sc.figures(NOW)
    assert note == f"3 names to {prices.last_final('SPY', NOW)}, 2 with a full year"
    got = {r["symbol"]: r for r in register.search(clean)}
    assert got["BIG"]["stats_days"] == 253 and got["BIG"]["beta"] is not None and got["TINY"]["stats_days"] < 30 and got["TINY"]["year"] is None
    assert got["BTC/USD"]["price"] is None, "coins have their own part"
    assert got["BIG"]["dollar_volume"] == pytest.approx(1e5 * 103, rel=0.05) and got["GONE"]["price"] is None
    assert all(p.get("feed", "sip") == "sip" and p.get("adjustment", "all") == "all" for _, p in api.asked)
    assert got["BIG"]["status"]["view"] is None and got["BIG"]["status"]["optimise"] is None and "days of prices" in got["TINY"]["status"]["optimise"]


def test_coins_are_measured_where_they_trade_and_another_coin_is_not_believed(clean, monkeypatch):
    put(clean, ("BTC/USD", "crypto", None), ("ABC/USD", "crypto", None))
    last = prices.last_final("BTC/USD", NOW)
    year = lambda price: [(last - timedelta(days=i), price, 1e6) for i in range(-1, 366)]  # noqa: E731  (one day is not finished)
    monkeypatch.setattr(sc, "_http", Api)
    monkeypatch.setattr(sc.time, "sleep", lambda s: None)

    def refuse(s, d):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(sc, "_DAYS", {"binance": lambda s, d: year({"BTCUSDT": 101.0, "ABCUSDT": 7.0}[s]), "okx": refuse, "kraken": lambda s, d: year(3.0)})
    with clean.cursor() as cur:
        for s, v, t in (("BTC/USD", "binance", "BTCUSDT"), ("ABC/USD", "binance", "ABCUSDT"), ("NEW/USD", "okx", "NEW-USDT"), ("NEW/USD", "kraken", "NEWUSD")):
            cur.execute("INSERT INTO asset_venues VALUES (%s, %s, %s, 'USDT', NOW())", (s, v, t))
    clean.commit()
    monkeypatch.setattr(Api, "get", lambda self, url, params: httpx.Response(200, json={"bars": {n: [{"t": f"{last}T00:00:00Z", "c": 103, "v": 1}] for n in params["symbols"].split(",")}}))
    assert sc.coins(NOW) == f"3 coins to {last}"
    got = {r["symbol"]: r for r in register.search(clean)}
    assert got["BTC/USD"]["price"] == 101 and got["BTC/USD"]["dollar_volume"] == 1e6 and got["BTC/USD"]["stats_day"] == last and got["BTC/USD"]["days"] == 0
    assert got["ABC/USD"]["price"] == 103 and got["ABC/USD"]["dollar_volume"] is None, "7 is not the coin that Alpaca sells at 103"
    assert got["NEW/USD"]["price"] == 3 and got["NEW/USD"]["tradable"] is False and "does not trade it" in got["NEW/USD"]["status"]["trade"]
    assert got["BTC/USD"]["tradable"] is True and got["BTC/USD"]["source"] == "alpaca"


def test_a_failing_part_does_not_stop_the_others_and_waits_an_hour(clean, monkeypatch):
    done = []

    def fail():
        done.append("x")
        raise httpx.ConnectError("https://host/?key=secret")
    sc._part("a", 100, NOW, fail)
    sc._part("a", 100, NOW + 1800, fail)
    assert done == ["x"]
    sc._part("a", 100, NOW + 3700, lambda: done.append("y") or "good")
    sc._part("a", 100, NOW + 3750, fail)
    with clean.cursor() as cur:
        cur.execute("SELECT note FROM screener_runs")
        assert done == ["x", "y"] and cur.fetchone()[0] == "good"


def test_an_incomplete_directory_changes_nothing(clean, monkeypatch):
    put(clean, ("BIG", "stock", 1))
    monkeypatch.setattr(sc, "nasdaq_funds", lambda: {"BIG": True})
    with pytest.raises(RuntimeError):
        sc._kinds()
    monkeypatch.setattr(sc, "nasdaq_funds", lambda: {"BIG": True, **{f"X{i}": False for i in range(5000)}})
    sc._kinds()
    assert register.search(clean, symbol="BIG")[0]["class"] == "fund"


# ── search ───────────────────────────────────────────────────────────────────
def test_sorting_ranges_pages_and_missing_figures(clean):
    put(clean, *[(f"N{i}", "stock", i) for i in range(5)])
    with clean.cursor() as cur:
        for i in range(4):
            cur.execute("INSERT INTO asset_stats (symbol, session, price, volatility, days, source, updated_at) VALUES (%s, '2026-06-26', 10, %s, 253, 't', NOW())", (f"N{i}", i / 10))
    names = lambda **k: [r["symbol"] for r in register.search(clean, **k)]  # noqa: E731
    assert names(sort="volatility") == ["N3", "N2", "N1", "N0", "N4"] and names(sort="volatility", down=False) == ["N0", "N1", "N2", "N3", "N4"]
    assert names(min_volatility=0.1, max_volatility=0.2) == ["N2", "N1"] and register.count(clean, min_volatility=0.1) == 3
    assert names(limit=2) + names(limit=2, offset=2) + names(limit=2, offset=4) == ["N4", "N3", "N2", "N1", "N0"]
    assert names(q="n2", sort="volatility")[0] == "N2"
    with clean.cursor() as cur:
        uid = register.create(clean, "Calm", {"max_volatility": 0.1, "limit": 10})
        register._follow(cur, uid, {"max_volatility": 0.1, "limit": 10}, date(2026, 6, 26))
        assert register.members(clean, "Calm") == ["N0", "N1"]
    clean.rollback()


# ── where to trade ───────────────────────────────────────────────────────────
def test_walking_the_book():
    asks = [(101.0, 1.0), (100.0, 1.0)]
    assert where.fill(asks, 50) == pytest.approx(100) and where.fill(asks, 100) == pytest.approx(100)
    assert where.fill(asks, 201) == pytest.approx(201 / 2) and where.fill(asks, 202) is None


def test_the_cost_is_half_spread_and_fee(monkeypatch):
    books = {"alpaca": ([(99.0, 100)], [(101.0, 100)], None), "kraken": ([(99.9, 100)], [(100.1, 100)], 0.004), "okx": ([(99.95, 100)], [(100.05, 100)], None),
             "binance": ([(101.0, 1)], [(100.0, 1)], None), "bybit": ([(99.9, 1)], [(100.1, 0.1)], None)}
    monkeypatch.setattr(where, "rates", lambda now: {"USD": (1.0, 1.0)})
    monkeypatch.setattr(where, "BOOKS", {v: (lambda s, b=b: b) for v, b in books.items()} | {"coinbase": lambda s: 1 / 0})
    rows = where.compare([{"venue": v, "venue_symbol": "x", "quoted_in": "USD"} for v in [*books, "coinbase"]], 1000)
    by = {r["venue"]: r for r in rows}
    assert by["kraken"]["cost"] == pytest.approx(1.001 * 1.004 - 1) and by["alpaca"]["cost"] == pytest.approx(1.01 * 1.0025 - 1)
    assert [r["venue"] for r in rows[:3]] == ["kraken", "alpaca", "okx"], "a place whose fee is not known is not called the cheapest"
    assert by["okx"]["fee"] is None and by["binance"]["problem"] == "the quote is crossed" and "too thin" in by["bybit"]["problem"] and by["coinbase"]["problem"] == "did not answer"
    for bad in (0, -1, float("nan"), 1e9):
        with pytest.raises(ValueError):
            where.compare([], bad)


def test_a_price_in_a_dollar_coin_is_turned_into_dollars(monkeypatch):
    """100 dollars buy 100/0.999 USDT; the same coin at 1/0.999 of the price costs the same dollars."""
    monkeypatch.setattr(where, "rates", lambda now: {"USD": (1.0, 1.0), "USDT": (0.999, 0.999)})
    monkeypatch.setattr(where, "BOOKS", {"okx": lambda s: ([(99.9, 9)], [(100.1, 9)], None), "bybit": lambda s: ([(99.9 / 0.999, 9)], [(100.1 / 0.999, 9)], None), "binance": lambda s: ([(1, 1)], [(2, 1)], None)})
    by = {r["venue"]: r for r in where.compare([{"venue": v, "venue_symbol": "x", "quoted_in": q} for v, q in (("okx", "USD"), ("bybit", "USDT"), ("binance", "USDC"))], 100)}
    assert by["okx"]["cost"] == pytest.approx(0.001) and by["bybit"]["cost"] == pytest.approx(0.001) and by["bybit"]["average"] == pytest.approx(100.1)
    assert by["binance"]["cost"] is None and "USDC is not known" in by["binance"]["problem"]


def test_the_same_letters_can_be_two_coins(monkeypatch):
    monkeypatch.setattr(where, "rates", lambda now: {"USD": (1.0, 1.0)})
    monkeypatch.setattr(where, "BOOKS", {v: (lambda s, p=p: ([(p, 1e4)], [(p * 1.001, 1e4)], None)) for v, p in (("okx", 10.0), ("bybit", 10.01), ("binance", 2.0))})
    rows = where.compare([{"venue": v, "venue_symbol": "x", "quoted_in": "USD"} for v in ("okx", "bybit", "binance")], 100)
    assert rows[-1]["venue"] == "binance" and rows[-1]["cost"] is None and "another coin" in rows[-1]["problem"]


def test_pairs_are_read_in_one_spelling(monkeypatch):
    j = {"result": {"XXBTZUSD": {"wsname": "XBT/USD", "status": "online"}, "XXBTZEUR": {"wsname": "XBT/EUR", "status": "online"}, "XDGUSD": {"wsname": "XDG/USD", "status": "cancel_only"},
                    "SOLUSDT": {"wsname": "SOL/USDT", "status": "online"}}}
    monkeypatch.setattr(sc.httpx, "get", lambda *a, **k: httpx.Response(200, json=j, request=httpx.Request("GET", "http://x")))
    j["result"]["EURUSD"] = {"wsname": "EUR/USD", "status": "online"}
    assert sorted(sc.venue_pairs("kraken")) == [("BTC/USD", "XXBTZUSD", "USD"), ("SOL/USD", "SOLUSDT", "USDT")]


def test_live_prices_carry_their_time_and_a_crossed_quote_is_left_out(clean, monkeypatch):
    calls = []

    class Http:
        def __enter__(self): return self
        def __exit__(self, *a): pass

        def get(self, url, params):
            calls.append(params["symbols"])
            if "crypto" in url:
                return httpx.Response(200, json={"snapshots": {"BTC/USD": {"latestQuote": {"bp": 99, "ap": 101, "t": "T1"}, "latestTrade": {"p": 95, "t": "T0"}}}})
            return httpx.Response(200, json={"SPY": {"latestTrade": {"p": 700, "t": "T2"}, "latestQuote": {"bp": 701, "ap": 699, "t": "T2"}}, "OLD": None})
    monkeypatch.setattr(sc, "_http", Http)
    monkeypatch.setattr(sc, "_binance", lambda coins: {"NEW/USD": {"price": 3}} if coins == ["NEW/USD"] else {})
    assert sc.live(["NEW-USD"], NOW - 100) == {"NEW/USD": {"price": 3}}
    calls.clear()
    got = sc.live(["SPY", "BTC-USD", "OLD"], NOW)
    assert got["SPY"]["price"] == 700 and got["SPY"]["bid"] is None and got["BTC/USD"]["price"] == 100 and got["BTC/USD"]["at"] == "T1" and "OLD" not in got
    assert sc.live(["SPY", "BTC-USD", "OLD"], NOW + 4) == got and len(calls) == 2
    sc.live(["SPY"], NOW + 6)
    assert len(calls) == 3


# ── the addresses ────────────────────────────────────────────────────────────
@pytest.fixture
def web(clean, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes import assets as routes
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app), routes


def test_the_list_over_the_api(web, clean):
    c, _ = web
    put(clean, ("AAA", "stock", 5), ("BBB", "fund", 9), ("BTC/USD", "crypto", 7))
    with clean.cursor() as cur:
        cur.execute("INSERT INTO signal_outcomes (cycle_id, source, regime, ticker, score, horizon_days, entry_price, created_at, due_at) VALUES ('c', 'momentum', 'x', 'BTC-USD', 0.4, 5, 1, NOW(), NOW())")
    clean.commit()
    j = c.get("/assets", params={"sort": "symbol", "down": False}).json()
    assert [a["symbol"] for a in j["assets"]] == ["AAA", "BBB", "BTC/USD"] and j["found"] == 3 and j["kinds"] == {"stock": 1, "fund": 1, "crypto": 1}
    assert j["assets"][2]["signal"]["score"] == pytest.approx(0.4) and j["assets"][2]["signal"]["proven"] is False and j["assets"][0]["signal"] is None
    assert c.get("/assets", params={"sort": "1; DROP TABLE assets"}).status_code == 422 and c.get("/assets", params={"min_beta": "nan"}).status_code == 422
    assert c.get("/assets", params={"min_dollar_volume": 6}).json()["found"] == 2


def test_comparing_names_joins_them_by_day(web, monkeypatch):
    c, routes = web
    import pandas as pd
    x = np.exp(np.cumsum(np.random.default_rng(1).normal(0, 0.01, 100)))
    monkeypatch.setattr(routes.prices, "closes", lambda n, start, **k: pd.DataFrame({"A": 50 * x, "B": 10 * x ** 2, "C": 5 / x}, index=pd.bdate_range("2026-01-01", periods=100))[n])
    j = c.get("/assets/compare", params={"symbols": "A,B,C"}).json()
    assert j["correlation"][0] == pytest.approx([1, 1, -1], abs=1e-3) and j["growth"]["A"][0] == 100 and j["growth"]["A"][-1] == pytest.approx(100 * x[-1] / x[0], rel=1e-3)
    assert c.get("/assets/compare", params={"symbols": "A"}).status_code == 422
