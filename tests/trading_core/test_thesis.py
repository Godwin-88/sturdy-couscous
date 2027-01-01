"""Every order says what it is, and the claim is tested (plan BR7)."""

import asyncio
import itertools
import math

import pytest
from test_gate_sees_risk import CALL, NOW, PRICES, PUT, executor, hold, quotes

from trading import packages, thesis
from trading.executor import OrderIntent

pytestmark = pytest.mark.usefixtures("compared")
_n = itertools.count()


def send(symbol, side, qty, kind, agent="manual", **kw):
    ac = "option" if len(symbol) > 8 else "equity"
    return asyncio.run(executor().submit(OrderIntent(agent, symbol, side, qty, ac, cycle_id="th", client_order_id=f"th:{next(_n)}", thesis=kind, **kw)))


def option(kind, strike, q, price):
    return {"strike": strike, "is_call": kind == "c", "quantity": q, "multiplier": 1, "price": price, "expiry": "2027-06-18"}


def test_an_order_without_a_kind_is_refused_and_an_agents_bet_needs_evidence(db):
    for kind in (None, "speculation"):
        r = send("SPY", "buy", 1, kind)
        assert r.state == "invalid" and "says what it is" in r.reason
    assert "needs its evidence" in send("SPY", "buy", 1, "bet", agent="momentum").reason
    assert send("SPY", "buy", 1, "bet").state == "filled"           # a person's own judgement
    with db.cursor() as cur:
        cur.execute("SELECT payload->>'thesis' FROM orders")
        assert [r[0] for r in cur.fetchall()] == ["bet"]


def test_an_exit_must_be_less_of_what_is_held(db):
    hold(db, "SPY", 10, price=PRICES["SPY"] if not isinstance(PRICES["SPY"], tuple) else PRICES["SPY"][0])
    assert "not less of what is held" in send("SPY", "buy", 1, "exit").reason
    assert send("SPY", "sell", 4, "exit").state == "filled"
    assert send("SPY", "sell", 400, "exit").state == "risk_rejected"


def test_a_hedge_must_lower_the_risk(db):
    hold(db, "SPY", 100, price=100.0)
    r = send("SPY", "buy", 10, "hedge")
    assert r.state == "risk_rejected" and "neither the VaR" in r.reason
    assert send(PUT, "buy", 1, "hedge").state == "filled"            # a put under 100 shares: less delta, less loss


def test_hull_page_223_two_wrong_puts():
    """Stock 31, strike 30, 10%, three months, call at 3. A put at 2.25 or at 1.00 pays 1.02 or .27 at expiry without risk."""
    grow = math.exp(0.1 * 0.25)
    dear = thesis.riskless([option("c", 30, 1, 3.0), option("p", 30, -1, 2.25)], 31, 0.1, 0.25, shares=-1, american=False)
    cheap = thesis.riskless([option("c", 30, -1, 3.0), option("p", 30, 1, 1.0)], 31, 0.1, 0.25, shares=1, american=False)
    assert dear["profit"] * grow == pytest.approx(1.02, abs=0.005) and cheap["profit"] * grow == pytest.approx(0.27, abs=0.005)
    assert thesis.riskless([option("c", 30, -1, 3.0), option("p", 30, 1, 1.0)], 31, 0.1, 0.25, 0.3, shares=1, american=False)["profit"] < 0      # after costs


def test_hull_page_244_the_american_box_that_looked_like_an_arbitrage():
    """Strikes 55 and 60, sold for 5.10 when 5 e^(−rT) is less: right for European options. The real ones could be exercised
    early and the box was worth 5.26."""
    sold = [option("c", 55, -1, 0), option("c", 60, 1, 0), option("p", 60, -1, 5.10), option("p", 55, 1, 0)]
    assert thesis.riskless(sold, 58, 0.02, 0.25, american=False)["profit"] == pytest.approx(5.10 - 5 * math.exp(-0.005), abs=1e-9)
    got = thesis.riskless(sold, 58, 0.02, 0.25)
    assert got["profit"] is None and "exercised early" in got["problem"]
    # The box bought below its value is riskless even so: what is exercised against us is paid for by our own option.
    bought = [{**x, "quantity": -x["quantity"], "price": x["price"] and 4.80} for x in sold]
    assert thesis.riskless(bought, 58, 0.02, 0.25)["profit"] == pytest.approx(5 * math.exp(-0.005) - 4.80, abs=1e-9)
    assert thesis.riskless([option("c", 55, -1, 9)], 58, 0.02, 0.25)["problem"]          # a naked call is none


def test_a_package_that_can_lose_is_no_arbitrage(db):
    legs = [{"symbol": CALL, "side": "buy", "qty": 1}, {"symbol": PUT, "side": "buy", "qty": 1}]
    out = asyncio.run(packages.place(executor(), None, agent_name="manual", pkg="arb", symbol=CALL, side="buy", qty=1, order_type="market", limit_price=None,
                                     position_intent=None, order_class="mleg", legs=legs, thesis="arbitrage"))
    assert out["state"] == "risk_rejected" and ("not an arbitrage" in out["reason"] or "one day" in out["reason"]), out
    assert "all its option legs" in send("SPY", "buy", 1, "arbitrage").reason


def test_the_kinds_add_up_to_the_result_of_the_book(db):
    """Every fill from its price to the last price. A split and a dividend in between belong to the shares that were held."""
    with db.cursor() as cur:
        for i, (kind, side, q, p, day) in enumerate([("bet", "buy", 10, 100.0, 1), ("exit", "sell", 8, 55.0, 20), ("hedge", "sell", 2, 52.0, 25)]):
            cur.execute("""INSERT INTO orders (client_order_id, agent_name, symbol, side, quantity, asset_class, order_type, venue, mode, state, payload)
                           VALUES (%s, 'manual', 'XYZ', %s, %s, 'equity', 'market', 'alpaca', 'paper', 'filled', jsonb_build_object('thesis', %s::text))""", (f"k{i}", side, q, kind))
            cur.execute("INSERT INTO fills (client_order_id, fill_id, quantity, price, fee, filled_at) VALUES (%s, %s, %s, %s, 1, %s)", (f"k{i}", f"f{i}", q, p, f"2026-06-{day:02d}T15:00:00Z"))
        cur.execute("INSERT INTO corporate_actions (symbol, ex_date, source, kind, value, known_at) VALUES ('XYZ', '2026-06-10', 't', 'split', 2, NOW()), ('XYZ', '2026-06-12', 't', 'dividend', 0.5, NOW())")
        cur.execute("INSERT INTO position_marks (position_id, symbol, status, price, marked_at) VALUES (1, 'XYZ', 'fresh', 54, '2026-06-26T15:00:00Z')")
    by = {r["thesis"]: r["result"] for r in thesis.results(db)}
    assert by == {"bet": pytest.approx(10 * (2 * 54 + 2 * 0.5 - 100) - 1), "exit": pytest.approx(8 * (55 - 54) - 1), "hedge": pytest.approx(2 * (52 - 54) - 1)}
