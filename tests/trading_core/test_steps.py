"""Decisions one can learn from (plan SBR1): every choice with its probability, and rewards that are the ledger's profit."""

import asyncio

import pytest
from agent.trading import marks, oms, option_orders, steps
from agent.trading.db import connect
from db_roles import as_admin
from quant_engine import learning

CALL = "SPY261204C00510000"


@pytest.fixture(autouse=True)
def clean(db):
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE decision_steps, decision_results, orders, positions, cash_entries, portfolio_state CASCADE")
        cur.execute("INSERT INTO portfolio_state (cash_balance, nav, reason) VALUES (100000, 100000, 'flow')")
        cur.execute("INSERT INTO cash_entries (amount, reason) VALUES (100000, 'opening')")
    db.commit()


def rows(db):
    with db.cursor() as cur:
        cur.execute("""SELECT s.decision, s.step, s.action, s.allowed, s.probability, r.reward, (r.parts->>'change')::float8, (r.parts->>'cost')::float8, (r.parts->>'equity')::float8
                       FROM decision_steps s LEFT JOIN decision_results r ON r.step_id = s.id ORDER BY s.id""")
        return cur.fetchall()


def order(db, coid, symbol, side, qty, price, asset="equity", fee=0.0):
    oms.create_order(db, oms.NewOrder(coid, "manual", symbol, side, qty, asset, "limit", price, "alpaca", "paper", None, {}))
    oms.transition(db, coid, "accepted")
    oms.transition(db, coid, "submitted")
    if price:
        oms.record_cumulative_fill(db, coid, qty, price)
    db.commit()


@pytest.mark.parametrize("side", ["buy", "sell"])
def test_the_rewards_of_an_order_are_its_profit_in_the_ledger_less_the_penalty(db, side):
    """Two contracts at the first price, none at the second, three at the third; valued at the midpoint it began from."""
    prices = [1.04, 1.05, 1.08] if side == "buy" else [1.04, 1.03, 1.00]
    fills, sent, coid = [2, 0, 3], {}, f"opt:{side}"
    oms.create_order(db, oms.NewOrder(coid, "manual", CALL, side, 5, "option", "limit", prices[0], "alpaca", "paper", None, {}))
    oms.transition(db, coid, "accepted")
    oms.transition(db, coid, "submitted")
    db.commit()

    class Desk:
        async def get_order_by_client_id(self, cid): return sent.get(cid)
        async def cancel_by_client_id(self, cid): sent[cid]["status"] = "canceled"

    async def send(cid, price, qty):
        f = min(fills[len(sent)], qty)
        sent[cid] = {"status": "filled" if f == qty else "new", "filled_qty": f, "filled_avg_price": price, "legs": []}

    async def go():
        await send(coid, prices[0], 5)
        return await option_orders.work(connect, Desk(), coid, lambda c: [oms.get_order(c, coid)], prices, 5, send,
                                        lambda c, i: oms.record_cumulative_fill(c, coid, i["filled_qty"], i["filled_avg_price"]), lambda *_: None, step_seconds=0)
    assert asyncio.run(go()) == "filled"
    got = rows(db)
    assert [r[2] for r in got] == [f"{p:g}" for p in prices] and all(r[4] == 1.0 and r[2] in r[3] and "stop" in r[3] for r in got)
    net = sum(r[6] - r[7] for r in got)
    with db.cursor() as cur:
        cur.execute("SELECT sum(quantity * price * 100)::float8, sum(fee)::float8 FROM fills WHERE client_order_id = %s", (coid,))
        cash, fee = cur.fetchone()
    profit = (1 if side == "buy" else -1) * (5 * 1.04 * 100 - cash) - fee
    assert net == pytest.approx(profit, abs=0.005) and net < 0
    penalty = sum(5 / r[8] * (r[6] - r[7]) ** 2 for r in got)           # (γ/2)·change², γ = 10/equity
    assert sum(r[5] for r in got) == pytest.approx(profit - penalty, abs=0.005)


def test_hedge_or_wait_adds_up_to_the_profit_of_the_name(db):
    order(db, "o1", CALL, "sell", 2, 10.0, "option")
    state = lambda trade: {"regime": "Trending", "band_shares": 5.0, "hedges": [{"symbol": "SPY", "net_delta": -104.0, "trade": trade, "gamma": -1.2, "spot": 500.0, "reason": "x"},
                                                                                {"symbol": "QQQ", "net_delta": 3.0, "trade": 0}]}

    def at(option, share):
        with as_admin(db), db.cursor() as cur:
            cur.execute("UPDATE positions SET current_price = CASE WHEN asset_class = 'option' THEN %s ELSE %s END", (option, share))
        db.commit()

    def keep(trade):
        with connect() as conn:
            return steps.hedges(conn, state(trade))
    at(10.0, 500.0)
    with connect() as conn:
        begin = steps.book(conn, [CALL, "SPY"])
    assert keep(104) == 1                                   # the option on SPY; nothing of QQQ is in the book
    order(db, "h1", "SPY", "buy", 104, 500.0)
    at(11.2, 502.0)
    keep(0)
    at(9.0, 498.5)
    keep(0)
    got = rows(db)
    assert [(r[1], r[2]) for r in got] == [(1, "hedge"), (2, "wait"), (3, "wait")] and got[2][5] is None       # the last one is not decided yet
    with connect() as conn:
        end = steps.book(conn, [CALL, "SPY"])
        nav = marks.portfolio(conn)["nav"]
    net = sum(r[6] - r[7] for r in got[:2])
    assert net == pytest.approx((end["worth"] - end["fees"]) - (begin["worth"] - begin["fees"]), abs=0.005) == pytest.approx(200 + 104 * -1.5, abs=0.005)
    assert net == pytest.approx(nav - 100_000, abs=0.005)
    for r in got[:2]:
        assert r[5] == pytest.approx(learning.rewards([r[6]], [r[7]], r[8])["rewards"][0])


@pytest.mark.parametrize("p,action,text", [(None, "wait", "probability"), (0.0, "wait", "probability"), (1.2, "wait", "probability"), (float("nan"), "wait", "probability"), (1.0, "sell it all", "among the choices")])
def test_a_choice_without_a_probability_is_refused(db, p, action, text):
    with pytest.raises(steps.Refused, match=text):
        steps.choose(db, "d", policy="x", version="1", state={}, allowed=["wait", "hedge"], action=action, probability=p)
