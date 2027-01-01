"""Risk by cause, one bet, and movements that keep their identity (plan FPR3, GDR4, PCR1)."""

import importlib
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

causes = importlib.import_module("agent.trading.causes")
prices = importlib.import_module("agent.trading.prices")
register = importlib.import_module("agent.trading.register")


def world(n=300, seed=1):
    g = np.random.default_rng(seed)
    m = g.normal(0, 0.01, n)
    tech = 1.2 * m + g.normal(0, 0.006, n)
    r = {"SPY": m, "XLK": tech}
    for i in range(4):
        r[f"T{i}"] = m + 0.9 * (tech - 1.2 * m) + g.normal(0, 0.008, n)
    r["GOLD"] = g.normal(0, 0.009, n)
    return pd.DataFrame(r, index=pd.bdate_range("2025-01-01", periods=n))


def test_shares_add_up_and_a_hedge_takes_the_market_out():
    r = world()
    long = causes.by_cause({"T0": 5e4, "T1": 5e4}, {"T0": "Technology", "T1": "Technology"}, r)
    assert sum(c["share"] for c in long["causes"]) == pytest.approx(1, abs=1e-10) == sum(long["names"].values())          # plan FPR3
    at = {c["cause"]: c["share"] for c in long["causes"]}
    assert at["The market"] > 0.5 and long["one_cause"] == "The market" and at["Technology"] > 0.05
    hedged = causes.by_cause({"T0": 5e4, "T1": 5e4, "SPY": -1e5}, {"T0": "Technology", "T1": "Technology"}, r)
    assert abs({c["cause"]: c["share"] for c in hedged["causes"]}["The market"]) < 0.1 and abs(hedged["beta"]) < 0.1 and hedged["volatility"] < long["volatility"] / 2
    spread = causes.by_cause({f"T{i}": 1e4 for i in range(4)} | {"GOLD": 4e4}, {}, r)
    assert 1 < spread["bets"] < 5 and spread["bets"] > long["bets"]


def edge(a, b, w=1.0, kind="MOVES_WITH"):
    return {"from_symbol": a, "to_symbol": b, "weight": w, "type": kind}


def test_linked_names_are_one_bet_and_a_shock_passes_along_the_links():
    links = [edge("A", "B"), edge("B", "C"), edge("A", "C"), edge("C", "X", 0.1), edge("X", "Y"), edge("Y", "Z"), edge("X", "Z"), edge("Z", "D", 1.0, "SUPPLIES")]
    got = causes.one_bet({"A": 0.3, "B": 0.3, "C": 0.25, "D": 0.15}, {"A": 0.3, "B": 0.25, "C": 0.25, "D": 0.2}, links)
    assert got["names"] == ["A", "B", "C"] and got["one"] and got["share"] == pytest.approx(0.85) and got["groups"] == 2 and got["of"] == 4
    s = got["shock"]
    assert s["name"] == "A" and s["alone"] == pytest.approx(-0.06) and s["with_others"] < s["alone"] and {o["symbol"] for o in s["others"]} >= {"B", "C"}
    assert all(causes.SHOCK < o["fall"] < 0 for o in s["others"])
    assert causes.one_bet({"A": 1.0}, {"A": 1.0}, [edge("X", "Y")]) is None                        # nothing known is not "independent"
    assert not causes.one_bet({"A": 0.9, "D": 0.1}, {"A": 0.9, "D": 0.1}, links)["one"]            # one name is not a group


def fit(frame):
    from agent.trading.quant import portfolio
    return portfolio.components(((frame - frame.mean()) / frame.std()).to_numpy().T.tolist())


def test_a_movement_keeps_its_sign_and_number_from_day_to_day():
    r = world(400).drop(columns=["SPY", "XLK"])
    names, last, said = list(r), None, []
    for k in range(100):
        got = fit(r.iloc[k:k + 252])
        if k % 3 == 1:                                                                             # a solver is free to turn any of them round
            got["loadings"][0] = [-v for v in got["loadings"][0]]
        last = {"names": names, **causes.follow(last, names, got, f"d{k}")}
        said.append((last["factors"][0]["number"], np.sign(last["loadings"][0][0])))
    assert set(said) == {(1, 1.0)} and last["factors"][0]["since"] == "d0"
    other = causes.follow(last, names, fit(r.iloc[:252].assign(T0=r["GOLD"].iloc[:252] * 3 + 0.001 * r["T0"].iloc[:252], T1=-r["GOLD"].iloc[:252], T2=r["GOLD"].iloc[:252] + 0.001 * r["T2"].iloc[:252])), "new")
    assert other["factors"][0]["changed"] and other["factors"][0]["number"] > max(f["number"] for f in last["factors"]) - 1 and other["factors"][0]["since"] == "new"
    again = causes.follow({"names": ["other"], **{k: last[k] for k in ("loadings", "factors")}}, names, fit(r.iloc[:252]), "n")
    assert [f["since"] for f in again["factors"]] == ["n"] * len(again["factors"])                 # other names: nothing can be compared


def test_noise_has_no_shared_movement():
    """95% of pure noise reports none: 0 to 4 false ones in 30 (binomial, chance of more under 2%)."""
    from agent.trading.quant import portfolio
    g, false = np.random.default_rng(2), 0
    for _ in range(30):
        x = g.normal(size=(150, 12))
        x = (x - x.mean(0)) / x.std(0, ddof=1)
        false += causes.more_than_chance(x, portfolio.components(x.T.tolist())["variances"]) > 0
    assert false <= 4
    common = g.normal(size=(150, 1)) + g.normal(size=(150, 12))
    common = (common - common.mean(0)) / common.std(0, ddof=1)
    assert causes.more_than_chance(common, portfolio.components(common.T.tolist())["variances"]) == 1


def test_the_fit_is_made_once_a_session_and_the_page_gets_it(db, monkeypatch):
    r = world()
    close = 100 * (1 + r).cumprod()
    days = [d.date() for d in close.index]
    monkeypatch.setattr(prices, "load", lambda names, start, end=None, now=None, **k: {n: pd.DataFrame({"Close": close[n].to_numpy()}, index=days) for n in names if n in close})
    monkeypatch.setattr(prices, "last_final", lambda s, now: days[-1])
    monkeypatch.setattr(register, "agent_names", lambda: ["T0", "T1", "T2", "T3", "GOLD"])
    monkeypatch.setattr(causes.market, "last_session", lambda now: days[-1] + timedelta(days=1))
    assert causes.refresh(1.8e9) and not causes.refresh(1.8e9)
    got = causes.unnamed(db)
    assert got["session"] == days[-1].isoformat() and got["names"] == 5 and got["factors"][0]["number"] == 1 and got["factors"][0]["share"] > 0.4
    assert {n["symbol"] for n in got["factors"][0]["names"]} == {"T0", "T1", "T2", "T3"}
    from agent.trading import book_view
    monkeypatch.setattr(book_view, "view", lambda now=None: {"moves": {"T0": 1e4, "T1": 2e4}, "unknown": [], "positions": [1, 2], "worth": 1e5})
    monkeypatch.setattr(register, "sectors", lambda names: {n: "Technology" for n in names})
    v = causes.view(1.8e9)
    assert v["risk"]["gross"] == 3e4 and v["one_bet"] is None and "once a week" in v["no_links"] and v["why"] is None
    monkeypatch.setattr(book_view, "view", lambda now=None: {"moves": {"T0": 1e4}, "unknown": ["X: no quote"], "positions": [1], "worth": 1e5})
    assert causes.view(1.8e9)["risk"] is None and "no quote" in causes.view(1.8e9)["why"]
