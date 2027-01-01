"""What a structure is worth under one view of its underlying (plan BR8, GR6, GOR3)."""

import math
from datetime import date, datetime, timezone

import pytest

import option_signal
from agency import config
from trading import option_edge as edges, pricing_context as pc, vol
from trading.quant import options

NOW = datetime(2026, 11, 17, 16, 0, tzinfo=timezone.utc).timestamp()
SPOT, EXPIRY = 500.0, date(2027, 1, 15)
T, R = (EXPIRY - date(2026, 11, 17)).days / 365, 0.04


def leg(right, strike, q, iv=0.2):
    price = options.view_worth(right, SPOT, strike, T, R, 0.0, iv, 0.0)
    return (f"SPY270115{right[0].upper()}{strike * 1000:08d}", q, {"bid": price - 0.02, "ask": price + 0.02, "spot": SPOT, "implied_volatility": iv, "pricing": {"rate": R, "dividends": []}})


SETS = {"long call": [leg("call", 510, 1)], "short put": [leg("put", 480, -1)], "long put": [leg("put", 490, 1)], "short call": [leg("call", 520, -1)], "straddle": [leg("call", 500, 1), leg("put", 500, 1)],
        "condor": [leg("put", 470, 1), leg("put", 480, -1), leg("call", 520, -1), leg("call", 530, 1)], "butterfly": [leg("call", 490, 1), leg("call", 500, -2), leg("call", 510, 1)]}


@pytest.fixture
def s():
    """One volatility of 20% for every strike and day."""
    ends, k = [(date(2026, 12, 18), 31), (EXPIRY, 59), (date(2027, 2, 19), 94)], [i * 0.02 for i in range(-10, 9)]
    got = vol.engine.surface([{"tau": d / 365, "forward": SPOT, "points": [(SPOT * math.exp(x * math.sqrt(d / 59)), 0.2) for x in k]} for _, d in ends])
    return {"spot": SPOT, "surface": got, "expiries": [{"expiry": e.isoformat(), "tau": d / 365} for e, d in ends]}


@pytest.mark.parametrize("name", SETS)
def test_without_a_view_and_at_the_markets_volatility_nothing_has_an_edge(name, s):
    v = edges.value(SETS[name], NOW, 0.2, 12.0, s=s)
    assert v["before_costs"] == pytest.approx(0, abs=1e-9) and v["edge"] == pytest.approx(-12) and v["why_not"] and v["contracts"] is None


def test_a_rise_gives_long_calls_and_short_puts_the_same_sign(s):
    up = {n: edges.value(SETS[n], NOW, 0.2, 0.0, opinion={"up": 0.55, "days": 5}, s=s) for n in ("long call", "short put", "long put", "short call")}
    assert up["long call"]["from_direction"] > 0 < up["short put"]["from_direction"] and up["long put"]["from_direction"] < 0 > up["short call"]["from_direction"]
    assert all(v["from_volatility"] == pytest.approx(0, abs=1e-9) for v in up.values())
    # Delta times the drift: a 5-session chance of .55 is .126 standard deviations plus what the variance takes (Hull § 15.2).
    move = SPOT * math.expm1(0.2 * math.sqrt(5 / 252) * 0.12566 + (0.02 - R) * 5 / 252)
    call = SETS["long call"][0]
    delta = (options.view_worth("call", SPOT + 0.01, 510, T, R, 0, 0.2, 0) - options.view_worth("call", SPOT - 0.01, 510, T, R, 0, 0.2, 0)) / 0.02
    assert up["long call"]["from_direction"] == pytest.approx(100 * delta * move, rel=0.05) and call[1] == 1
    assert edges.value(SETS["long call"], NOW, 0.2, 0.0, opinion={"up": 0.9, "days": 5}, s=s)["odd"]


def test_less_volatility_than_the_market_expects_pays_the_seller(s):
    assert edges.value(SETS["straddle"], NOW, 0.16, 0.0, s=s)["from_volatility"] < 0 < edges.value(SETS["condor"], NOW, 0.16, 0.0, s=s)["from_volatility"]


def test_what_two_models_disagree_about_must_be_earned_too(s):
    """GR6. On a flat surface both models agree; on a skewed one they do not, and a small edge is refused for it."""
    assert edges.value(SETS["condor"], NOW, 0.16, 0.0, s=s)["models"] < 3
    k = [i * 0.02 for i in range(-10, 9)]
    skewed = {**s, "spot": SPOT + 1, "surface": vol.engine.surface([{"tau": d / 365, "forward": SPOT, "points": [(SPOT * math.exp(x * math.sqrt(d / 59)), math.sqrt(0.04 - 0.25 * x * 0.2 + 0.6 * x * x)) for x in k]} for d in (31, 59, 94)])}
    v = edges.value(SETS["condor"], NOW, 0.16, 0.0, s=skewed)
    assert v["models"] > 0 and v["models"] == edges.value(SETS["condor"], NOW, 0.16, 0.0, s=skewed)["models"]
    tight = edges.value(SETS["condor"], NOW, 0.16, v["before_costs"] - v["models"] / 2, s=skewed)
    assert 0 < tight["edge"] < v["models"] and "two models differ" in tight["why_not"]
    assert "not known" in edges.value(SETS["condor"], NOW, 0.16, 0.0)["why_not"]                    # no surface, no trade


def test_the_size_grows_with_the_edge_and_counts_the_worst_case(s):
    """GOR3: half Kelly over the price at expiry, a total loss added once in 500."""
    at = lambda sigma: edges.value(SETS["condor"], NOW, sigma, 5.0, s=s, risk=700.0, nav=1e6)      # noqa: E731
    small, large = at(0.17), at(0.13)
    assert 0 < small["fraction"] < large["fraction"] < 0.5 and large["contracts"] == int(large["fraction"] * 1e6 / 700)
    # Two outcomes only: the stake is Kelly's p − (1 − p)/b, halved (Kelly 1956).
    got = edges.stake([(pc.parse(SETS["long call"][0][0]), 1, {"bid": 1.0, "ask": 1.0})], 400.0, 1e-9, 0.0, SPOT, 0.0, 100.0)
    assert got == 0.0          # certain to end without value


def test_only_a_proven_forecast_is_a_view(db):
    assert edges.view(db, "SPY") is None
    now = datetime.now(timezone.utc)
    with db.cursor() as cur:
        cur.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'signal_outcomes' AND is_nullable = 'NO' AND column_default IS NULL")
        need = {r[0] for r in cur.fetchall()}
        row = {"cycle_id": "c", "source": "ensemble", "ticker": "SPY", "regime": "Trending", "score": -0.4, "win_prob": 0.56, "created_at": now, "session": now.date(), "horizon_days": 5, "entry_price": 500.0, "due_at": now}
        row = {k: v for k, v in row.items() if k in need | {"score", "win_prob", "created_at"}}
        cur.execute(f"INSERT INTO signal_outcomes ({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))})", list(row.values()))
    assert edges.view(db, "SPY") == {"up": pytest.approx(0.44), "days": config.HORIZON_DAYS}


def test_a_card_says_what_it_is_worth_or_why_nobody_knows(monkeypatch):
    legs = [{"symbol": SETS["long call"][0][0], "side": "buy", "contracts": 1, "contract_type": "call", "strike": 510}]
    rows = {legs[0]["symbol"]: {**SETS["long call"][0][2], "greeks": {"delta": 0.4}}}
    seen = {"now": NOW, "sigma": None, "why": "no volatility forecast: 12 days of prices", "opinion": None, "surface": None}
    assert "12 days" in option_signal._edge("long_call", legs, rows, seen, 5.0, 900.0, 1e6)["why_not"]
    got = option_signal._edge("long_call", legs, rows, {**seen, "sigma": 0.25}, 5.0, 900.0, 1e6)
    assert got["from_volatility"] > 0 and got["implied"] == 0.2 and "not known" in got["why_not"]
