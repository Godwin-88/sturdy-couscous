"""A set of option contracts before it is ordered (plan HR2, SR4): costs, profit lines, limits, assignment."""

from datetime import date, datetime, timezone

import pytest
from fastapi import HTTPException

import option_signal
from trading import costs, option_view as view, pricing_context as pc

NOW = datetime(2026, 11, 17, 16, 0, tzinfo=timezone.utc).timestamp()
SPOT = 500.0


def sym(right, strike, day="270115"):
    return f"SPY{day}{right}{strike * 1000:08d}"


@pytest.fixture
def rows(db, monkeypatch):
    monkeypatch.setattr(pc, "dividends", lambda s, u, n: {x: [] for x in s})
    return chain()


def chain(day="270115", vol=0.2, width=0.10):
    from trading.quant import options
    out = []
    for right in "CP":
        for k in range(440, 565, 5):
            o = pc.parse(sym(right, k, day))
            c = options.Contract(SPOT, o.strike, pc.years(o.expiry, NOW), pc.rate(o.expiry, NOW), o.right, vol)
            p = options.greeks([c])[0]["price"]
            out.append(pc.Row(o.symbol, p - width / 2, p + width / 2))
    got = pc.check("SPY", SPOT - 0.01, SPOT + 0.01, out, NOW, divs=[])
    return {r.symbol: {"symbol": r.symbol, "bid": r.bid, "ask": r.ask, "strike_price": pc.parse(r.symbol).strike,
                       "contract_type": pc.parse(r.symbol).right, "open_interest": 5000, "spread_pct": 0.01,
                       "implied_volatility": got[r.symbol]["iv"], "greeks": got[r.symbol]["greeks"], "problem": got[r.symbol]["problem"],
                       "pricing": got[r.symbol]["pricing"], "spot": got[r.symbol]["spot"]} for r in out}


def payoff(p, s):
    return sum(100 * l["quantity"] * max((s - l["strike"]) if l["right"] == "call" else (l["strike"] - s), 0) for l in p["legs"]) + p["cash_now"]


SETS = {"long call": [("C", 500, 1)], "put spread": [("P", 490, -2), ("P", 480, 2)], "condor": [("P", 470, 1), ("P", 480, -1), ("C", 520, -1), ("C", 530, 1)],
        "butterfly": [("C", 490, 1), ("C", 500, -2), ("C", 510, 1)], "short straddle": [("C", 500, -1), ("P", 500, -1)]}


@pytest.mark.parametrize("name", SETS)
def test_the_last_line_is_the_payoff_and_the_first_is_worth_the_way_in(rows, name):
    p = view.position([{"symbol": sym(r, k), "quantity": q} for r, k, q in SETS[name]], rows, NOW)
    spots, last, first = p["chart"]["spots"], p["chart"]["lines"][-1]["profit"], p["chart"]["lines"][0]["profit"]
    assert last == pytest.approx([payoff(p, s) for s in spots], abs=1e-6)                     # Hull ch. 11
    # Bought and valued at the midpoint at once: exactly half the round trip is lost (the solver's own tolerance is 1e-8 of spot).
    assert first[spots.index(SPOT)] == pytest.approx(-p["round_trip"] / 2, abs=0.02)
    if p["max_loss"] is None:
        assert payoff(p, 5000) < -1e5 and p["stress_loss"] == pytest.approx(-payoff(p, 2 * SPOT), abs=0.01)
    else:
        assert min(last) == pytest.approx(-p["max_loss"], abs=0.01)
    for b in p["break_evens"]:
        assert payoff(p, b) == pytest.approx(0, abs=0.01)


def test_the_cost_is_the_spread_and_two_fees(rows):
    p = view.position([{"symbol": sym("P", 490), "quantity": -2}, {"symbol": sym("P", 480), "quantity": 2}], rows, NOW)
    assert p["round_trip"] == pytest.approx(4 * (0.10 * 100 + 2 * costs.OPTION_FEE), abs=1e-6)
    assert p["value"] + p["cash_now"] == pytest.approx(-p["round_trip"] / 2, abs=1e-6)


def test_greeks_add_up_and_a_straddle_is_short_gamma(rows):
    p = view.position([{"symbol": sym("C", 500), "quantity": -1}, {"symbol": sym("P", 500), "quantity": -1}], rows, NOW)
    want = -100 * sum(rows[sym(r, 500)]["greeks"]["gamma"] for r in "CP")
    assert p["greeks"]["gamma"] == pytest.approx(want) and p["greeks"]["gamma"] < 0 < p["greeks"]["theta"]
    here = p["chart"]["spots"].index(SPOT)
    for g in ("delta", "gamma", "theta", "vega"):
        assert p["chart"]["greeks"][g][here] == pytest.approx(p["greeks"][g], abs=1e-3)


def test_two_expiries_have_no_single_result_and_a_drawing_up_to_the_first(rows):
    rows.update(chain("270219"))
    p = view.position([{"symbol": sym("C", 500), "quantity": -1}, {"symbol": sym("C", 500, "270219"), "quantity": 1}], rows, NOW)
    assert p["note"] and p["max_loss"] is None and p["chart"]["lines"][-1]["days"] == (date(2027, 1, 15) - date(2026, 11, 17)).days


@pytest.mark.parametrize("change, why", [({"problem": "it has no bid"}, "no bid"), ({"implied_volatility": None}, "no usable quote")])
def test_a_quote_that_failed_its_tests_is_not_weighed(rows, change, why):
    rows[sym("C", 500)].update(change)
    with pytest.raises(ValueError, match=why):
        view.position([{"symbol": sym("C", 500), "quantity": 1}], rows, NOW)
    with pytest.raises(ValueError, match="not in the chain"):
        view.position([{"symbol": sym("C", 777), "quantity": 1}], rows, NOW)


def test_a_sold_call_before_a_large_dividend_carries_a_warning(rows, monkeypatch):
    monkeypatch.setattr(pc, "dividends", lambda s, u, n: {x: [pc.Dividend(date(2026, 12, 18), 9.0, True)] for x in s})
    p = view.position([{"symbol": sym("C", 490), "quantity": -1}], rows, NOW)
    assert "2026-12-18" in p["warnings"][0]
    assert not view.position([{"symbol": sym("C", 490), "quantity": 1}], rows, NOW)["warnings"]


# ── ideas ────────────────────────────────────────────────────────────────────
STRAT = {"name": "Put spread", "method": "put_credit_spread", "weight": 1.0, "budget_pct": 0.05, "delta_lo": 0.25, "delta_hi": 0.35, "concepts": []}


def ideas(rows, strat=STRAT):
    from agent import option_signal
    c, p = [[r for r in rows.values() if r["contract_type"] == t] for t in ("call", "put")]
    return option_signal._build_cards(c, p, [strat], "SPY", "2027-01-15", "put", "Neutral", 0.5, 59, 1e6, 10.0, "average")


def test_volatility_is_not_sold_when_the_calendar_is_unknown(rows):
    """Nobody knows this name's results in the test database: every card that sells volatility is refused with the reason."""
    cards, rejected = ideas(rows)
    assert not cards and "not in the asset list" in rejected[0]["reason"]


def test_an_idea_is_charged_and_dropped_when_the_costs_eat_it(rows, monkeypatch):
    from agent import option_signal
    monkeypatch.setattr(option_signal.agenda, "sells_event", lambda *a, **k: None)      # no results before the expiry
    cards, rejected = ideas(rows)
    assert not cards and "not dear" in rejected[0]["reason"]           # plan SR6: nothing shows that it is
    # Said to be dear, and with a forecast far below what is paid, it is an idea within 1% of the account.
    monkeypatch.setattr(option_signal, "_selling", lambda *a: {"verdict": {"says": "dear", "place": 0.9}, "held": 0.0, "trade": 0.01, "total": 0.05})
    monkeypatch.setattr(option_signal, "_valued", lambda *a: {"now": NOW, "sigma": None, "why": "none", "opinion": None, "surface": None})      # the day of the chain, not of the test
    monkeypatch.setattr(option_signal, "_edge", lambda *a: {"edge": 50.0, "why_not": None, "contracts": 99})
    cards, rejected = ideas(rows)
    assert cards, rejected
    c = cards[0]
    assert c["worth_it"] and c["value"]["contracts"] == int(0.01 * 1e6 / c["max_loss"]) < 99
    best = sum(100 * l["mid"] * (-1 if l["side"].startswith("buy") else 1) for l in c["legs"])
    assert c["round_trip"] == pytest.approx(2 * (10 + 2 * costs.OPTION_FEE), abs=0.01)
    assert c["max_profit_low"] == pytest.approx(best - c["round_trip"] / 2, abs=0.02)
    dear = {s: {**r, "bid": r["bid"] * 0.6, "ask": r["ask"] * 1.4} for s, r in rows.items()}
    cards, rejected = ideas(dear)
    assert not cards and "getting in and out costs" in rejected[0]["reason"]


# ── the order ────────────────────────────────────────────────────────────────
def test_a_spread_is_counted_in_sets_whatever_way_it_is_written():
    from routes.options import _sets
    leg = lambda *n: [{"symbol": str(i), "qty": q} for i, q in enumerate(n)]
    n = lambda r: (r[0], [l["qty"] for l in r[1]])
    assert n(_sets(3, leg(1, 1))) == (3, [1, 1]) and n(_sets(1, leg(3, 3))) == (3, [1, 1])
    assert n(_sets(3, leg(3, 3))) == (3, [1, 1]) and n(_sets(2, leg(1, 2, 1))) == (2, [1, 2, 1])
    assert _sets(4, None) == (4, None)
    with pytest.raises(HTTPException):
        _sets(1, leg(1, 0))
