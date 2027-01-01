"""Plan HMR2 and BR5: our own price history, as it was known, on the instrument's own calendar."""

import math
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg2
import pytest

from agent.trading import market, prices
from agent.trading.prices import Raw

NOW = datetime(2026, 6, 26, 21, 0, tzinfo=timezone.utc).timestamp()   # a Friday before 20:30 in New York: Thursday is final
FIRST = date(2026, 1, 2)
DAY = 86400.0


def bars(closes, start=FIRST, crypto=False, volume=1e6):
    want = prices.expected("BTC/USD" if crypto else "SPY", start, date(2027, 12, 31))[:len(closes)]
    c = np.asarray(closes, float)
    return pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": float(volume)}, index=want)


def walk(n, seed=1, sd=0.01, start=100.0):
    return start * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, sd, n)))


@pytest.fixture
def source(db, monkeypatch):
    """`have` is what the supplier answers; `asked` what it was asked."""
    class Supplier:
        have, asked, down = {}, [], False

        def __call__(self, symbols, start, now):
            self.asked.append((tuple(symbols), start))
            if self.down:
                raise ConnectionError("no route")
            return {s: Raw(r.bars[[d >= start for d in r.bars.index]], [a for a in r.actions if a[0] >= start])
                    for s in symbols if (r := self.have.get(s))}
    s = Supplier()
    s.have, s.asked = {}, []
    monkeypatch.setitem(prices.SOURCES, "yahoo", s)
    monkeypatch.setattr(prices, "_order", lambda symbol: ["yahoo"])
    monkeypatch.setattr(prices, "_run", {})
    return s


# ── adjusted returns ─────────────────────────────────────────────────────────
def test_a_two_for_one_split_makes_no_return():
    f = bars([100.0, 102.0, 51.5])
    a = prices.adjust(f, [(f.index[2], "split", 2.0)])
    assert a["Close"].tolist() == [50.0, 51.0, 51.5]
    assert a["Volume"].tolist() == [2e6, 2e6, 1e6]
    assert math.isclose(a["Close"].iloc[2] / a["Close"].iloc[1], 2 * 51.5 / 102.0)


def test_a_dividend_is_part_of_the_return():
    """BR5: u = ln((S + D)/S₋₁) on the ex-date, exactly; the last price stays as traded."""
    f = bars([50.0, 52.0, 51.0, 51.3])
    a = prices.adjust(f, [(f.index[2], "dividend", 0.75)])["Close"]
    assert math.isclose(math.log(a.iloc[2] / a.iloc[1]), math.log((51.0 + 0.75) / 52.0), rel_tol=1e-12)
    assert math.isclose(a.iloc[1] / a.iloc[0], 52.0 / 50.0, rel_tol=1e-12) and a.iloc[-1] == 51.3


def test_two_actions_multiply():
    f = bars([400.0, 404.0, 101.0, 102.0])
    a = prices.adjust(f, [(f.index[2], "split", 4.0), (f.index[3], "dividend", 1.0)])["Close"]
    assert math.isclose(a.iloc[2] / a.iloc[1], 1.0, rel_tol=1e-12)
    assert math.isclose(a.iloc[3] / a.iloc[2], 103.0 / 101.0, rel_tol=1e-12)


def test_yahoo_is_turned_back_into_traded_prices(monkeypatch):
    """Nvidia, 10 for 1 on 2024-06-10: it traded at 1,208.88 the day before and paid $0.10, not $0.01, in March."""
    import yfinance
    days = pd.DatetimeIndex(["2024-03-05", "2024-06-07", "2024-06-10"])
    f = pd.DataFrame({"Open": [85.0, 119.77, 120.37], "High": [87.0, 121.69, 123.10], "Low": [84.0, 118.02, 117.01],
                      "Close": [85.96, 120.888, 121.79], "Adj Close": [85.9, 120.8, 121.7], "Volume": [5.2e8, 412386000.0, 313434100.0],
                      "Dividends": [0.01, 0.0, 0.0], "Stock Splits": [0.0, 0.0, 10.0]}, index=days)
    monkeypatch.setattr(yfinance, "download", lambda *a, **k: pd.concat({"NVDA": f}, axis=1))
    raw = prices._yahoo(["NVDA"], date(2024, 3, 1), NOW)["NVDA"]
    assert raw.bars["Close"].tolist() == [859.6, 1208.88, 121.79]
    assert raw.bars["Volume"].tolist() == [5.2e7, 41238600.0, 313434100.0]
    assert raw.actions == [(date(2024, 6, 10), "split", 10.0), (date(2024, 3, 5), "dividend", pytest.approx(0.1))]
    back = prices.adjust(raw.bars, raw.actions)["Close"]
    assert math.isclose(back.iloc[2] / back.iloc[1], 121.79 / 120.888, rel_tol=1e-9)


# ── as it was known ──────────────────────────────────────────────────────────
def test_the_past_reads_the_same_after_a_correction(source):
    c = walk(120)
    source.have["SPY"] = Raw(bars(c), [])
    before = prices.load(["SPY"], FIRST, now=NOW)["SPY"]
    fixed = c.copy()
    fixed[50] *= 1.004
    source.have["SPY"] = Raw(bars(fixed), [])
    later = NOW + 8 * DAY   # the weekly reading of everything
    now = prices.load(["SPY"], FIRST, now=later)["SPY"]
    assert now["Close"].iloc[50] == pytest.approx(fixed[50])
    then = prices.load(["SPY"], FIRST, as_of=NOW + 60)["SPY"]
    pd.testing.assert_frame_equal(then, before)
    assert prices.load(["SPY"], FIRST, as_of=NOW - 60) == {}, "nothing was known before the first reading"


def test_a_later_split_does_not_change_what_was_known(source):
    c = walk(120)
    source.have["SPY"] = Raw(bars(c), [])
    before = prices.load(["SPY"], FIRST, now=NOW)["SPY"]
    more = np.append(c, c[-1] / 2)
    f = bars(more)
    source.have["SPY"] = Raw(f, [(f.index[-1], "split", 2.0)])
    now = prices.load(["SPY"], FIRST, now=NOW + 4 * DAY)["SPY"]
    assert now["Close"].iloc[-2] == pytest.approx(c[-1] / 2) and now.attrs["held"] == {}
    pd.testing.assert_frame_equal(prices.load(["SPY"], FIRST, as_of=NOW + 60)["SPY"], before)


def test_a_stored_price_cannot_be_changed_or_deleted(source, db):
    source.have["SPY"] = Raw(bars(walk(30)), [])
    prices.load(["SPY"], FIRST, now=NOW)
    for sql, what in [("UPDATE price_bars SET close = close * 2, high = high * 2", "never changed"), ("DELETE FROM price_bars", "permission denied"),
                      ("UPDATE corporate_actions SET value = 3", None)]:
        if what:
            with pytest.raises(psycopg2.Error, match=what), db.cursor() as cur:
                cur.execute(sql)
            db.rollback()


def test_rounding_is_not_a_correction_and_one_load_serves_the_day(source, db):
    c = walk(100)
    source.have["SPY"] = Raw(bars(c), [])
    prices.load(["SPY"], FIRST, now=NOW)
    prices.load(["SPY"], FIRST, now=NOW + 60)
    assert len(source.asked) == 1
    source.have["SPY"] = Raw(bars(c * (1 + 1e-6)), [])
    prices.load(["SPY"], FIRST, now=NOW + 8 * DAY)
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM price_bars WHERE replaced_at IS NOT NULL")
        assert cur.fetchone()[0] == 0


def test_only_the_new_days_are_asked_for(source):
    source.have["SPY"] = Raw(bars(walk(200)), [])
    prices.load(["SPY"], FIRST, now=NOW)
    prices.load(["SPY"], FIRST, now=NOW + 3 * DAY)
    assert source.asked[1][1] == date(2026, 6, 25) - timedelta(days=prices.OVERLAP)


def test_unfinished_days_are_not_stored_but_can_be_asked_for(source):
    c = walk(200)
    source.have["SPY"] = Raw(bars(c), [])
    f = prices.load(["SPY"], FIRST, now=NOW)["SPY"]
    assert f.index[-1] == date(2026, 6, 25)
    source.have["SPY"] = Raw(source.have["SPY"].bars[[d <= date(2026, 6, 26) for d in source.have["SPY"].bars.index]], [])
    g = prices.load(["SPY"], FIRST, now=NOW + 60, today=True)["SPY"]
    assert g.index[-1] == date(2026, 6, 26) and len(g) == len(f) + 1
    assert prices.load(["SPY"], FIRST, now=NOW + 60)["SPY"].index[-1] == date(2026, 6, 25)


def test_no_answer_is_no_price(source):
    source.down = True
    assert prices.load(["SPY"], FIRST, now=NOW) == {}
    with pytest.raises(prices.NoPrices, match="SPY"):
        prices.closes(["SPY"], FIRST, now=NOW)


def test_what_is_stored_is_used_when_the_source_is_down(source):
    source.have["SPY"] = Raw(bars(walk(200)), [])
    prices.load(["SPY"], FIRST, now=NOW)
    source.down = True
    assert prices.load(["SPY"], FIRST, now=NOW + 4 * DAY)["SPY"].index[-1] == date(2026, 6, 25)


# ── checks on arrival ────────────────────────────────────────────────────────
@pytest.mark.parametrize("change", [{"High": 1.0}, {"Low": 1e4}, {"Close": -5.0}, {"Close": float("inf")}, {"Volume": -1.0}])
def test_an_impossible_bar_is_refused_and_named(source, db, change):
    f = bars(walk(60))
    for k, v in change.items():
        f.loc[f.index[40], k] = v
    source.have["SPY"] = Raw(f, [])
    got = prices.load(["SPY"], FIRST, now=NOW)["SPY"]
    assert f.index[40] not in got.index and got.attrs["missing"] == [f.index[40]]
    assert [(i["kind"], i["session"]) for i in prices.issues(db)] == [("bad_bar", f.index[40].isoformat())]
    source.have["SPY"] = Raw(bars(walk(60)), [])
    prices.load(["SPY"], FIRST, now=NOW + 8 * DAY)
    db.rollback()
    assert prices.issues(db) == []


def test_a_missing_session_is_named_and_not_filled(source):
    f = bars(walk(60))
    source.have["SPY"] = Raw(f.drop(f.index[30]), [])
    got = prices.load(["SPY"], FIRST, now=NOW)["SPY"]
    assert len(got) == 59 and got.attrs["missing"] == [f.index[30]]


def test_a_jump_waits_for_the_next_session(source):
    c = np.append(walk(100), 0.0)
    c[-1] = c[-2] * 0.84
    f = bars(c, start=date(2026, 2, 2))
    end = f.index[-1]
    source.have["XYZ"] = Raw(f, [])
    now = datetime.combine(end + timedelta(days=1), datetime.min.time(), timezone.utc).timestamp() + 6 * 3600
    got = prices.load(["XYZ"], date(2026, 2, 2), now=now)["XYZ"]
    assert list(got.attrs["held"]) == [end] and "times its usual day" in got.attrs["held"][end]
    assert end not in got.index and got.attrs["missing"] == []
    assert "not confirmed yet" in market._judge(got, end)      # and the gate takes no new risk in it
    source.have["XYZ"] = Raw(bars(np.append(c, c[-1] * 1.01), start=date(2026, 2, 2)), [])
    got = prices.load(["XYZ"], date(2026, 2, 2), now=now + 5 * DAY)["XYZ"]
    assert got.attrs["held"] == {} and end in got.index and market._judge(got, got.index[-1]) is None


@pytest.mark.parametrize("ratio", [0.5, 0.1, 2 / 3, 10.0])
def test_a_split_nobody_recorded_stays_held(source, ratio):
    c = walk(100)
    c[80:] *= ratio
    source.have["XYZ"] = Raw(bars(c), [])
    f = bars(c)
    got = prices.load(["XYZ"], FIRST, now=NOW)["XYZ"]
    assert f.index[80] in got.attrs["held"]
    source.have["XYZ"] = Raw(f, [(f.index[80], "split", 1 / ratio)])
    got = prices.load(["XYZ"], FIRST, now=NOW + 8 * DAY)["XYZ"]
    assert got.attrs["held"] == {} and got["Close"].pct_change().abs().max() < 0.05


def test_the_owner_can_confirm_a_held_price(source, db):
    c = walk(100)
    c[80:] *= 0.5
    source.have["XYZ"] = Raw(bars(c), [])
    d = bars(c).index[80]
    assert d in prices.load(["XYZ"], FIRST, now=NOW)["XYZ"].attrs["held"]
    prices.confirm(db, "XYZ", d, "owner", "results", NOW)
    db.commit()
    assert prices.load(["XYZ"], FIRST, now=NOW + 8 * DAY)["XYZ"].attrs["held"] == {}
    with pytest.raises(LookupError):
        prices.confirm(db, "XYZ", bars(c).index[10], "owner", "results", NOW)


def test_a_fall_of_a_fifth_or_a_rise_of_a_quarter_is_no_split():
    """Nvidia rose 24.4% on 2023-05-25; 5 for 4 and 4 for 5 are too rare to assume."""
    assert not any(map(prices._like_a_split, (1.244, 1.25, 0.8, 0.75, 0.84)))
    assert all(map(prices._like_a_split, (0.5, 0.505, 2 / 3, 0.1, 0.05, 2.0, 10.0)))


def test_the_exchange_was_closed_on_days_of_mourning():
    """Found by reading eleven years of real prices: every name lacked 2018-12-05 and 2025-01-09."""
    s = prices._sessions()
    assert not any(s.is_session(d) for d in (date(2018, 12, 5), date(2025, 1, 9), date(2012, 10, 29), date(2001, 9, 11)))
    assert s.number(date(2025, 1, 10)) - s.number(date(2025, 1, 8)) == 1


def test_ordinary_days_are_not_held(source):
    """Student t with 4 degrees of freedom, as wild as stocks: none in 5 names over 400 days."""
    rng = np.random.default_rng(7)
    for i in range(5):
        source.have[f"T{'ABCDE'[i]}"] = Raw(bars(100 * np.exp(np.cumsum(0.01 * rng.standard_t(4, 400))), start=date(2024, 6, 3)), [])
    got = prices.load(list(source.have), date(2024, 6, 3), now=NOW)
    assert len(got) == 5 and all(f.attrs["held"] == {} for f in got.values())


def test_two_sources_are_compared(source, db, monkeypatch):
    c = walk(100)
    other = c.copy()
    other[60] *= 1.007    # 70 bp apart
    other[61] *= 1.004    # 40 bp: within reach
    monkeypatch.setitem(prices.SOURCES, "alpaca", lambda s, start, now: {x: Raw(bars(c), []) for x in s})
    monkeypatch.setattr(prices, "_order", lambda s: ["alpaca", "yahoo"])
    source.have["SPY"] = Raw(bars(other), [])
    got = prices.load(["SPY"], FIRST, now=NOW)["SPY"]
    assert got.attrs["source"] == "alpaca"
    assert [(i["kind"], i["session"]) for i in prices.issues(db)] == [("sources_differ", bars(c).index[60].isoformat())]


def test_a_second_source_confirms_a_jump(source, monkeypatch):
    c = walk(110)
    c[-1] = c[-2] * 0.7
    f = bars(c, start=date(2026, 1, 20))
    now = datetime.combine(f.index[-1] + timedelta(days=1), datetime.min.time(), timezone.utc).timestamp() + 6 * 3600
    monkeypatch.setitem(prices.SOURCES, "alpaca", lambda s, start, now: {x: Raw(f, []) for x in s})
    monkeypatch.setattr(prices, "_order", lambda s: ["alpaca", "yahoo"])
    assert list(prices.load(["XYZ"], f.index[0], now=now)["XYZ"].attrs["held"]) == [f.index[-1]]
    source.have["XYZ"] = Raw(f * [1.001, 1.001, 1.001, 1.001, 1], [])
    assert prices.load(["XYZ"], f.index[0], now=now + 60)["XYZ"].attrs["held"] == {}


# ── calendars ────────────────────────────────────────────────────────────────
def test_no_weekend_rows_for_a_stock_and_all_days_for_a_coin(source):
    source.have["SPY"] = Raw(bars(walk(120)), [])
    source.have["BTC/USD"] = Raw(bars(walk(170, 2, 0.03), crypto=True), [])
    got = prices.load(["SPY", "BTC-USD"], FIRST, now=NOW)
    assert all(d.weekday() < 5 for d in got["SPY"].index) and date(2026, 1, 19) not in got["SPY"].index   # Martin Luther King Day
    assert got["BTC-USD"].index[-1] == date(2026, 6, 20) and got["BTC-USD"].attrs["missing"] == []
    both = prices.closes(["SPY", "BTC-USD"], FIRST, now=NOW)
    assert len(both) == sum(d.date() in set(got["BTC-USD"].index) for d in pd.DatetimeIndex(got["SPY"].index))
    d = both.index[70]
    assert both.loc[d, "BTC-USD"] == got["BTC-USD"].loc[d.date(), "Close"]


def test_one_spelling_per_name():
    assert {prices.canonical(s) for s in ("BTC-USD", "btc/usd", "BTCUSD", "BTC")} == {"BTC/USD"}
    assert prices.canonical("BRK-B") == prices.canonical("BRK.B") == "BRK.B" and prices.canonical("^vix") == "^VIX"


HULL_14_1 = [20.00, 20.10, 19.90, 20.00, 20.50, 20.25, 20.90, 20.90, 20.90, 20.75, 20.75,
             21.00, 21.10, 20.90, 20.90, 21.25, 21.40, 21.40, 21.25, 21.75, 22.00]


def test_hull_table_14_1():
    """1.216% a day, 19.3% a year, standard error 3.1%."""
    f = bars(HULL_14_1)["Close"]
    v = prices.annualise(f)
    assert round(v.daily, 5) == 0.01216 and round(v.annual, 3) == 0.193 and round(v.error, 3) == 0.031 and v.n == 20
    coin = bars(HULL_14_1, crypto=True)["Close"]
    assert prices.annualise(coin, "crypto").annual == pytest.approx(v.daily * math.sqrt(365))


def test_a_series_that_cannot_be_annualised_says_why():
    f = bars(walk(40))["Close"]
    for bad, why in [(f.iloc[:20], "20 are needed"), (f.drop(f.index[7]), "do not match the calendar"),
                     (pd.concat([f, f.iloc[-1:]]), "twice"), (f.replace(f.iloc[3], 0.0), "not positive")]:
        with pytest.raises(ValueError, match=why):
            prices.annualise(bad)
    with pytest.raises(ValueError, match="calendar"):
        prices.annualise(f, "crypto")      # a stock on a coin's calendar


# ── nobody else downloads daily prices, and nothing is invented ──────────────
def test_only_the_store_downloads_prices():
    root = Path(__file__).resolve().parents[2]
    for p in [*root.glob("agent/**/*.py"), *root.glob("api/**/*.py"), *root.glob("backtest/**/*.py")]:
        text = p.read_text()
        if p.name not in ("prices.py", "alpaca_data.py") and "/tests/" not in str(p):
            assert not re.search(r"\byf\.download|yfinance\.download", text), p
        if "backtest" in p.parts:
            assert not re.search(r"RandomState|random\.normal|linspace\(100", text), f"{p}: invented prices"


def test_models_compare_the_same_day(source, monkeypatch):
    """The vector models took the last n rows of each: a coin has 7 a week and a stock 5."""
    from api.routes import analytics
    monkeypatch.setattr(prices.clock, "now", lambda: NOW)
    start = date(2025, 7, 1)
    source.have = {"SPY": Raw(bars(walk(240), start), []), "BTC/USD": Raw(bars(walk(350, 2), start, True), [])}
    got = analytics._closes_by_date(["SPY", "BTC-USD"])
    want = prices.closes(["SPY", "BTC-USD"], date(2020, 1, 1), now=NOW)
    assert got["SPY"].tolist() == want["SPY"].tolist() and got["BTC-USD"].tolist() == want["BTC-USD"].tolist() and len(got["SPY"]) > 200


def test_a_takeover_is_no_dividend_and_no_list_is_cut_short(monkeypatch):
    """A cash takeover has a rate, no symbol and no ex-date. It broke the download of every name asked for beside it. And with a
    limit of 1,000 entries the dividends of 40 companies over 16 years ended in silence at 1,000 of 1,739."""
    from types import SimpleNamespace as N
    module = pytest.importorskip("alpaca.data.historical.corporate_actions")
    asked = []

    class Client:
        def __init__(self, **k): pass

        def get_corporate_actions(self, q):
            asked.append(q)
            return N(data={"cash_mergers": [N(acquiree_symbol="AAA", rate=54.2, corporate_action_type="cash_mergers", effective_date=date(2026, 5, 1))],
                           "cash_dividends": [N(symbol="AAA", ex_date=date(2026, 3, 2), rate=0.5, corporate_action_type="cash_dividends")],
                           "forward_splits": [N(symbol="AAA", ex_date=date(2026, 4, 1), new_rate=3, old_rate=1, corporate_action_type="forward_splits")],
                           "stock_dividends": [N(symbol="AAA", ex_date=date(2026, 4, 2), rate=0.05, corporate_action_type="stock_dividends")]})
    monkeypatch.setattr(module, "CorporateActionsClient", Client)
    got = prices._alpaca_actions(N(key_id="k", secret_key="s"), ["AAA"], date(2020, 1, 1), 1.79e9)
    assert sorted(got["AAA"]) == [(date(2026, 3, 2), "dividend", 0.5), (date(2026, 4, 1), "split", 3.0), (date(2026, 4, 2), "split", 1.05)]
    assert asked[0].limit is None and {t.value for t in asked[0].types} == {"forward_split", "reverse_split", "cash_dividend", "stock_dividend"}
