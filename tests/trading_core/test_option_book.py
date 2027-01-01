"""Selling volatility only when dear (plan SR6), its record (GR7), the skew (HR9), a floor (HR10), far strikes (TFR7), default (GR8)."""

import math
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from agent.trading import far, premium, protection, skew
from agent.trading.db import jsonb
from quant_engine import hedging, options

NOW = datetime(2026, 10, 5, 19, 50, tzinfo=timezone.utc).timestamp()
LATER = date(2026, 11, 20)
DEAR = {"says": "dear", "place": 0.9}


def test_volatility_is_sold_only_when_dear_with_a_limit_and_time_left():
    ask = lambda v=DEAR, e=LATER, loss=400.0, nav=1e5, held=0.0: premium.may_sell(v, e, loss, nav, held, 0.01, 0.05, NOW)      # noqa: E731
    assert ask() is None
    assert "no limit" in ask(loss=None)
    assert "75% are needed" in ask(v={"says": "nothing to do", "place": 0.7}) and "not dear" in ask(v={"says": "cheap", "place": 0.1})
    assert "12 days" in ask(v={"says": None, "why": "12 days of implied volatility stored"})
    assert "sessions to expiry" in ask(e=date(2026, 10, 12)) and ask(e=date(2026, 10, 13)) is None
    assert "more than 1.0%" in ask(loss=1001)
    assert "more than 5%" in ask(held=4700) and "without a limit" in ask(held=math.inf)
    assert premium.sets(400, 1e5, 0, 0.01, 0.05) == 2 and premium.sets(400, 1e5, 4500, 0.01, 0.05) == 1 and premium.sets(400, 1e5, math.inf, 0.01, 0.05) == 0


# S&P 500 and VIX at the worst point of each month against the day before it began (Cboe and S&P closing levels).
@pytest.mark.parametrize("name, start, end, before, after", [
    ("October 2008", 1166.36, 848.92, 0.3939, 0.8006), ("February 2018", 2822.43, 2581.00, 0.1354, 0.3732), ("March 2020", 2954.22, 2237.40, 0.4011, 0.8269)])
def test_a_repeat_of_a_crisis_costs_at_most_five_percent(name, start, end, before, after):
    """As many iron condors as both limits allow, one month, 10 deltas sold, marked three weeks later at the crisis' volatility."""
    start, end = start / 10, end / 10        # the fund's price, so that one set is small against the account
    nav, legs = 1e6, [(0.90, "put", -1), (0.85, "put", 1), (1.08, "call", -1), (1.13, "call", 1)]
    price = lambda s, v, t: sum(q * options.greeks([options.Contract(s, start * k, t, 0.02, r, v, american=False)])[0]["price"] for k, r, q in legs)      # noqa: E731
    got = -price(start, before, 30 / 365)
    worst = 100 * (0.05 * start - got)
    held = sets = 0
    while (n := premium.sets(worst, nav, held, 0.01, 0.05)) and premium.may_sell(DEAR, LATER, worst, nav, held, 0.01, 0.05, NOW) is None:
        sets, held = sets + n, held + n * worst
    lost = sets * 100 * (price(end, after, 9 / 365) + got)
    assert sets > 0 and -lost <= 0.05 * nav, name
    naked = sets * 100 * (options.greeks([options.Contract(end, 0.9 * start, 9 / 365, 0.02, "put", after, american=False)])[0]["price"])
    assert naked > 2 * -lost or name == "February 2018", "without the bought options the same number would have cost far more"


def test_what_is_held_for_a_credit_counts_at_its_worst(db):
    rows = [("SPY261120P00500000", "sell", 2, 8.0), ("SPY261120P00490000", "buy", 2, 5.0), ("QQQ261120C00600000", "buy", 1, 9.0)]
    with db.cursor() as cur:
        for s, d, q, p in rows:
            cur.execute("INSERT INTO positions (ticker, direction, quantity, avg_entry_price, current_price, venue, asset_class, status) VALUES (%s,%s,%s,%s,%s,'alpaca','option','open')", (s, d, q, p, p))
        assert premium.held_loss(db, NOW) == pytest.approx(2 * 100 * (10 - 3))
        cur.execute("UPDATE positions SET status = 'closed', quantity = 0 WHERE ticker LIKE '%%490000'")
        assert premium.held_loss(db, NOW) >= 2 * 100 * (500 - 8) - 1


def test_the_premium_is_scored_after_its_month_and_has_no_weight_before_proof(db, monkeypatch):
    from agent.trading import prices

    s = premium.market._sessions()
    first = date(2024, 1, 2)
    days = [s.add(first, i) for i in range(560)]
    rng = np.random.default_rng(1)
    c = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.10 / math.sqrt(252), len(days)))), index=days)
    monkeypatch.setattr(prices, "closes", lambda names, a, b, **k: pd.DataFrame({names[0]: c}))
    with db.cursor() as cur:
        for d in days[:500:10]:
            cur.execute("INSERT INTO iv_surface (underlying, day, at, spot, surface, index30, levels, quotes) VALUES ('SPY', %s, now(), 100, '{}', NULL, %s, 10)",
                        (d, jsonb({"21": {"implied": 0.15, "forecast": 0.12, "spread": 0.005}})))
    db.commit()
    now = datetime.combine(days[-1] + timedelta(days=1), datetime.min.time(), timezone.utc).timestamp() + 20 * 3600
    assert premium.evidence(db, now)["weight"] == 0
    assert premium.resolve(now) == 50 and premium.resolve(now) == 0
    with db.cursor() as cur:
        cur.execute("SELECT avg(result), avg(realised) FROM premium_results")
        result, realised = cur.fetchone()
    assert result == pytest.approx(0.15 - realised - 0.005) and realised == pytest.approx(0.10, abs=0.01)
    e = premium.evidence(db, now)
    assert e["n"] == 50 and e["weight"] == 0, "a gap of the same size every day foretells nothing about when to sell"


def _days(slope, noise, n, seed=3):
    """Stored surfaces whose at-the-money volatility moves with the price by `slope` at a fixed strike, as flat smiles."""
    rng, spot, v, out = np.random.default_rng(seed), 100.0, 0.2, []
    for _ in range(n):
        r = rng.normal(0, 0.012)
        new = float(np.clip(v + slope * r + rng.normal(0, noise), 0.05, 0.8))
        out.append({"spot": spot, "move": spot * r, "before": v, "after": new, "days": 1})
        spot, v = spot * (1 + r), 0.2 + 0.5 * (new - 0.2)
    return out


def test_the_slope_is_switched_on_only_where_hedges_were_better():
    with_skew, flat = skew.judge(_days(-0.8, 0.002, 400)), skew.judge(_days(0.0, 0.004, 400))
    assert with_skew["on"] and with_skew["ratio"] < 0.9 and -0.9 < with_skew["slope"] < -0.5
    assert not flat["on"] and not skew.judge(_days(-0.8, 0.002, 100))["on"]
    assert "60 are needed" in skew.judge([])["why"]
    assert hedging.skew_delta(0.4, 0.1, 0.0) == 0.4        # a flat smile changes nothing


def test_hull_floor():
    """Hull 16.1 with the quarter's simple rate of 3%: ten puts at 960."""
    rate = math.log(1 + 0.03) / 0.25
    got = protection.plan(500_000, 1_000_000, 1000, 0.9, 0.25, rate, 0.04)
    assert got["contracts"] == pytest.approx(10) and got["strike"] == pytest.approx(960)
    with pytest.raises(ValueError):
        protection.view(1.2, 3)


def test_a_far_put_is_valued_from_the_last_quotes_and_dearer_when_sold():
    terms = {"rate": 0.04, "dividends": [], "american": True}
    row = lambda k, p, v: {"strike_price": k, "contract_type": "put", "bid": p * 0.99, "ask": p * 1.01, "implied_volatility": v, "pricing": terms, "spot": 100.0, "problem": None}      # noqa: E731
    chain = [row(k, 1.3 * hedging.tail_ratio(100, 90, k, 2.5), 0.3) for k in (90.0, 88.0, 86.0)]
    symbol = "SPY261120P00070000"
    got = far.value(symbol, False, chain, NOW)
    assert got["alpha"] == pytest.approx(2.5, abs=1e-3) and got["price"] == pytest.approx(1.3 * hedging.tail_ratio(100, 90, 70, 2.5), rel=1e-4)
    assert far.value(symbol, True, chain, NOW)["price"] == max(got["tail"], got["model"])
    with pytest.raises(ValueError):
        far.value("SPY261120P00087000", False, chain, NOW)
    with pytest.raises(ValueError):
        far.value(symbol, False, chain[:2], NOW)


def test_a_company_that_can_fail_gives_its_puts_a_floor():
    assert far.default_floor(1.0, 50, 0.04, 1.0, None)["checked"] is False
    low = far.default_floor(0.5, 50, 0.0, 1.0, 0.03)
    assert low["floor"] == pytest.approx(50 * (1 - math.exp(-0.05))) and not low["holds"] and "wrong" in low["says"]
