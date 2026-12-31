"""Every structure the option page builds, against a brute-force payoff at expiry (Hull 8e ch. 11; plan BR2)."""

import math

import pytest

import option_signal as o

SPOT, EXP = 100.0, "2027-03-19"
ND = lambda x: 0.5 * math.erfc(-x / math.sqrt(2))


def chain(kind):
    """Black-Scholes prices at 20% volatility over a quarter, no interest: strikes 80 to 120."""
    rows = []
    for k in range(80, 121, 2):
        sd = 0.2 * 0.5
        d1 = math.log(SPOT / k) / sd + sd / 2
        call = SPOT * ND(d1) - k * ND(d1 - sd)
        price, delta = (call, ND(d1)) if kind == "call" else (call - SPOT + k, ND(d1) - 1)
        rows.append({"symbol": f"X270319{kind[0].upper()}{k * 1000:08d}", "strike_price": float(k),
                     "contract_type": kind, "bid": price * 0.99, "ask": price * 1.01, "greeks": {"delta": delta},
                     "open_interest": 5000, "implied_volatility": 0.2, "spread_pct": 2.0})
    return rows


METHODS = ["covered_call", "cash_secured_put", "put_credit_spread", "call_debit_spread", "put_debit_spread",
           "iron_condor", "butterfly", "short_butterfly", "strip", "strap", "short_strangle", "call_credit_spread",
           "protective_put", "put_spread_hedge", "long_straddle", "short_straddle", "collar"]


@pytest.mark.parametrize("method", METHODS)
def test_bounds_match_the_payoff_at_every_price(method):
    strat = {"method": method, "delta_lo": 0.25, "delta_hi": 0.35}
    legs = o._build_legs(strat, chain("call"), chain("put"), "X")
    assert legs, method
    shares = 100 if method in ("covered_call", "protective_put", "collar") else 0

    def pnl(s):
        total = shares * (s - SPOT)
        for l in legs:
            q = l["contracts"] * (1 if l["side"].startswith("buy") else -1)
            value = max(s - l["strike"], 0) if l["contract_type"] == "call" else max(l["strike"] - s, 0)
            total += 100 * q * (value - l["mid"])
        return total

    # Payoffs are straight between strikes, so whole-dollar prices contain every kink.
    grid = [pnl(s) for s in range(0, 1001)]
    slope = pnl(1001) - pnl(1000)
    b = o.payoff(method, legs, SPOT, EXP)
    if slope > 0:
        assert b.get("max_profit") is None
    else:
        assert b["max_profit"] == pytest.approx(max(grid), abs=0.01)
    if slope < 0:
        assert b.get("max_loss") is None
    else:
        assert b["max_loss"] == pytest.approx(-min(grid), abs=0.01)
    assert b["stress_loss"] == pytest.approx(max(-pnl(0), -pnl(2 * SPOT), 0), abs=0.01) or b.get("max_loss") is not None
    for s in b["break_evens"]:
        assert pnl(s) == pytest.approx(0, abs=0.05)
    signs = [x > 0 for x in grid if abs(x) > 1e-9]
    assert len(b["break_evens"]) == sum(a != c for a, c in zip(signs, signs[1:]))


def test_a_short_butterfly_earns_a_credit():
    """Regression: the sign was reversed, so only quotes that broke convexity were ever offered."""
    legs = o._build_legs({"method": "short_butterfly", "delta_lo": 0.4, "delta_hi": 0.6}, chain("call"), chain("put"), "X")
    assert legs[0]["net_credit"] > 0
