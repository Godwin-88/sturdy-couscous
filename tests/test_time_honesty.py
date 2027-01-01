"""No signal knows the future, and none gives a number it cannot stand for (plan CR1; Chan ch. 3, p. 52).

Each method is computed on a day, then with every later price taken out, then with every later price changed. The three
answers are the same bit for bit: a method that reads one day ahead cannot pass."""

import inspect
import math
import re
from datetime import date, datetime, time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("quant_engine")

from agent.agency import sessions
from agent.trading.past import Past
from agent.trading._compat import agent_module
from common import clock

signal_agent, formulas = agent_module("signal_agent"), agent_module("kg_signal_generator")
DAYS = [d.date() for d in pd.bdate_range("2016-01-04", "2018-12-31") if sessions.is_session(d.date())]
EVERY = [d.date() for d in pd.date_range("2016-01-02", "2018-12-31")]
OWN = {"momentum": "SPY", "vol_zscore": "SPY", "value_mr": "XLF", "crisis_hedge": "GLD", "contagion": "XLF", "bn_macro": "SPY", "climate": "XLE", "garch_vol": "SPY"}


def market(skip: int = 0) -> Past:
    """Invented prices with a coin that trades every day; `skip` leaves out the oldest days."""
    def frame(seed, days, vol=0.01, start=100.0):
        rng = np.random.default_rng(seed)
        c = start * np.exp(np.cumsum(rng.normal(0, vol, len(days))))
        f = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": np.full(len(days), 1e6)}, index=days)
        return f.iloc[skip:]
    names = {"SPY", "QQQ", "XLF", "XLE", "GLD", *signal_agent.BANKS}
    frames = {s: frame(i, DAYS) for i, s in enumerate(sorted(names))}
    return Past.of({**frames, "^VIX": frame(77, DAYS, 0.02, 15.0), "BTC/USD": frame(78, EVERY, 0.03, 900.0), "ETH/USD": frame(79, EVERY, 0.03, 10.0)})


@pytest.fixture
def at():
    """Sets the clock to the morning of a day, before the open, with only this market to read."""
    def go(day, past):
        for name in ("alpaca_data", "agent.alpaca_data"):
            import sys
            if name in sys.modules:
                sys.modules[name].provider._cache.clear()
        clock.set_time(datetime.combine(day, time(9, 0), tzinfo=sessions.NEW_YORK).timestamp())
        clock.feed = past
    yield go
    clock.set_time(None)
    clock.feed = None


class Agent(signal_agent.SignalAgent):
    def __init__(self):
        self.db = SimpleNamespace(execute_and_fetch=lambda *a, **k: [])


def answer(kind, agent=None):
    a = agent or Agent()
    try:
        return a._compute_quant_signal({"name": "x", "signal_method": kind, "ticker": OWN[kind]}, a._fetch_prices(sorted({*signal_agent.TICKER_MAP, OWN[kind]})), {})["score"]
    except signal_agent.NoSignal as exc:
        return str(exc)


def honest(kind, day, at, agent=None):
    whole, got = market(), []
    for past in (whole, whole.cut(sessions.add(day, -1)), whole.change(sessions.add(day, -1), 3.0)):
        at(day, past)
        got.append(answer(kind, agent))
    return got[0] == got[1] == got[2], got


@pytest.mark.parametrize("kind", sorted(signal_agent.NEEDS))
@pytest.mark.parametrize("day", [date(2017, 6, 5), date(2018, 2, 20), date(2018, 7, 5)])      # a Monday, and days after a holiday
def test_a_signal_is_the_same_whatever_comes_later(kind, day, at):
    same, got = honest(kind, day, at)
    assert same, got
    assert isinstance(got[0], float) and math.isfinite(got[0])


def test_a_signal_that_reads_one_day_ahead_is_caught(at):
    day = date(2018, 7, 5)

    class Cheat(Agent):
        def _momentum_signal(self, prices, ticker, threshold):
            tomorrow = clock.feed.traded(ticker, day)               # today's close, at nine in the morning
            return {"ticker": ticker, "score": tomorrow["Close"] / 1e4 if tomorrow else 0.0}
    assert not honest("momentum", day, at, Cheat())[0]


def test_momentum_speaks_on_every_day_with_253_prices(at):
    """And on the day before it says what is missing. Every weekday of a year, holidays and coins' weekends included."""
    past, n = market(), 0
    for day in DAYS[240:520]:
        at(day, past)
        have, got = DAYS.index(day), answer("momentum")
        if have >= 253:
            closes = [past.traded("SPY", d)["Close"] for d in DAYS[:have]]
            assert got == pytest.approx(max(-1, min(1, 5 * (closes[-1] / closes[-253] - closes[-1] / closes[-22]))), abs=1e-12)
            n += 1
        else:
            assert got == "SPY: too few prices"
    assert n > 250


def test_the_declared_need_is_what_the_method_reads(at):
    """With as many days as declared it gives a number; `run` leaves it out before that and says why."""
    for kind, (need, others) in signal_agent.NEEDS.items():
        if not need:
            continue
        day = DAYS[600]
        whole = market()
        most = max([need, *others.values()])
        names = {k: v for k, v in whole.names.items()}
        short = Past.of({s: pd.DataFrame(n.raw[max(0, len([d for d in n.days if d < day]) - most):], columns=["Open", "High", "Low", "Close", "Volume"],
                                         index=n.days[max(0, len([d for d in n.days if d < day]) - most):]) for s, n in names.items()})
        at(day, short)
        assert isinstance(answer(kind), float), (kind, answer(kind))


def test_every_method_declares_what_it_needs():
    """A method without an entry in NEEDS would be silent for ever without anybody noticing: it fails here."""
    methods = {n for n, _ in inspect.getmembers(signal_agent.SignalAgent, inspect.isfunction) if re.fullmatch(r"_\w+_signal", n)} - {"_compute_quant_signal"}
    source = inspect.getsource(signal_agent.SignalAgent._compute_quant_signal)
    used = dict(re.findall(r'"(\w+)": self\.(_\w+_signal)', source))
    assert set(used.values()) == methods and set(used) | {"garch_vol"} == set(signal_agent.NEEDS) == set(OWN)


def test_the_graphs_formulas_read_finished_days_only(at):
    day, whole, got = date(2018, 7, 5), market(), []
    for past in (whole, whole.cut(sessions.add(day, -1)), whole.change(sessions.add(day, -1), 3.0)):
        at(day, past)
        from agent.alpaca_data import provider
        frame = provider.get_ohlcv("SPY", days=504)
        got.append(formulas._compute_features(*(frame[k].to_numpy() for k in ("Close", "High", "Low"))))
    assert got[0] == got[1] == got[2] and got[0]["P_t"] == whole.traded("SPY", sessions.add(day, -1))["Close"]
    assert got[0]["P_t"] != whole.traded("SPY", day)["Close"]           # the bar that is still running is never a close


def test_a_number_that_is_none_stops_the_signal(at):
    import asyncio
    at(date(2018, 7, 5), market())

    class Broken(Agent):
        def _momentum_signal(self, prices, ticker, threshold):
            return {"ticker": ticker, "score": float("nan")}
    a = Broken()
    assert asyncio.run(a.run("Trending", [{"name": "m", "signal_method": "momentum", "ticker": "SPY"}])) == [] and a.failed == {"m": "ValueError"}


def test_a_method_without_enough_days_is_silent_with_the_reason(at):
    import asyncio
    at(date(2016, 9, 6), market())
    a = Agent()
    assert asyncio.run(a.run("Trending", [{"name": "m", "signal_method": "momentum", "ticker": "SPY"}])) == [] and not a.failed
    assert "253 are needed" in a.silent["m"]


def test_a_fund_and_a_coin_are_compared_on_the_same_days():
    """Lists of the last 60 returns are not joined by date when one of them has weekends: a perfect hedge looked like none."""
    risk = agent_module("risk_agent")
    rng = np.random.default_rng(1)
    every = pd.date_range("2018-01-01", periods=120)
    coin = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.02, 120))), index=every)
    fund = coin[coin.index.dayofweek < 5]                          # the same thing, without weekends
    a = risk.RiskAgent.__new__(risk.RiskAgent)
    held = {"c": {"ticker": "BTC/USD", "direction": "buy", "notional": 1000.0}}
    with_date = a._marginal_var("FUND", 1000.0, 1e4, {"BTC/USD": coin, "FUND": fund}, held, "sell")
    assert with_date == 0.0                                        # selling its twin lowers the risk of the book
    assert a._marginal_var("FUND", 1000.0, 1e4, {"BTC/USD": coin, "FUND": fund}, held, "buy") == pytest.approx(a._marginal_var("FUND", 1000.0, 1e4, {"FUND": fund}, {}, "buy"), rel=0.02)
