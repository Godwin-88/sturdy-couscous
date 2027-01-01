"""Event contracts on record: one forecast for each market, the proof, the stake, and the gate's limits (plan step 12)."""
import time

import pytest
from agent.trading import digitals, events, gate
from agent.trading.quant import gateway

NOW = 1_790_000_040.0
MIN = 60.0


def rated(i, fair=0.7, side="up", paid=0.5, ends=None, asset="BTC", **kw):
    ends = NOW - 3600 * (i + 2) if ends is None else ends
    return {"market_id": f"m{asset}{i}", "asset": asset, "window": f"{asset} {i}", "strike": 100.0, "closes": ends, "left": 0.9, "status": 1, "spot": 100.0, "sigma": 0.5, "sigma_error": 0.05,
            "fair": fair, "up_ask": 0.49, "down_ask": 0.49, "side": side, "paid": paid, "edge": fair - paid if side == "up" else 1 - fair - paid, "deviations": 0.3, "depth": 1e6, **kw}


def resolved(conn, n, won, **kw):
    for i in range(n):
        r = rated(i, **kw)
        digitals.note(conn, [r], r["closes"] - 250)
        with conn.cursor() as cur:
            cur.execute("INSERT INTO event_results VALUES (%s, %s, %s, 'test', now())", (r["market_id"], 101.0 if won(i) else 99.0, won(i)))
    conn.commit()


def test_a_market_is_forecast_once_and_never_late(db):
    a = rated(0, ends=NOW + 250)
    assert digitals.note(db, [a, rated(1, ends=NOW + 50, left=0.19), rated(2, ends=NOW + 250, status=2)], NOW) == 1
    assert digitals.note(db, [{**a, "fair": 0.1}], NOW + 5) == 0
    with db.cursor() as cur:
        cur.execute("SELECT fair, bought FROM event_forecasts")
        assert cur.fetchall() == [(0.7, "up")]


def test_scored_with_the_minute_of_its_end(db, monkeypatch):
    end = NOW // 60 * 60 - 600
    digitals.note(db, [rated(0, ends=end), rated(1, ends=end + 300), rated(2, ends=NOW + 600)], end - 200)
    db.commit()
    digitals._minutes.clear()
    monkeypatch.setattr(digitals, "_download", lambda asset: [(end - 120, 99.0), (end - 60, 100.5), (end, 98.0)])
    assert digitals.resolve(NOW) == 1 and digitals.resolve(NOW) == 0          # the second has no minute, the third has not ended
    with db.cursor() as cur:
        cur.execute("SELECT market_id, price, up FROM event_results")
        assert cur.fetchall() == [("mBTC0", 100.5, True)]


def test_without_proof_nothing_is_taken_and_with_it_little(db):
    offer = rated(99, fair=0.75, paid=0.5, ends=NOW + 250)
    assert digitals.offers(db, [offer], 100_000, NOW)[0]["reason"].startswith("no bet yet: 0 separate windows")
    resolved(db, 60, lambda i: i % 10 < 7)
    got = digitals.evidence(db, NOW)
    assert got["on"] and got["bets"] == 60 and got["wins"] == 42 and got["luck"] < 0.01
    o = digitals.offers(db, [offer], 100_000, NOW)[0]
    assert o["contracts"] == 500 and o["stake"] == 250                        # 0.25% of the account
    assert digitals.offers(db, [{**offer, "fair": 0.6}], 100_000, NOW)[0]["reason"] == "the edge is smaller than the error of our prices"
    assert digitals.offers(db, [{**offer, "depth": 7}], 100_000, NOW)[0]["contracts"] == 7
    assert digitals.offers(db, [offer], None, NOW)[0]["contracts"] == 0
    assert digitals.evidence(db, NOW + 40 * 86_400)["on"] is False              # a quiet month switches it off


def test_wins_that_the_price_expected_are_no_proof(db):
    resolved(db, 40, lambda i: True, fair=0.99, paid=0.97)
    got = digitals.evidence(db, NOW)
    assert not got["on"] and "luck" in got["why"]


def test_the_gate_keeps_each_contract_and_window_small(db, monkeypatch):
    """Also for a person's own orders; an unknown window takes none."""
    digitals._known.clear()
    digitals._minutes.clear()
    closes = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW + 250))
    rows = [{"marketId": f"m{k}", "asset": "BTC", "strike": 100.0, "intervalSec": 300, "closesAt": closes, "status": 1, "up": {"bid": 0.49, "ask": 0.50}, "down": {"bid": 0.49, "ask": 0.50}} for k in range(6)]
    last = NOW // 60 * 60
    monkeypatch.setattr(digitals, "_download", lambda a: [(last - MIN * i, 100.0 * (1 + 0.001 * (i // 5 % 2))) for i in reversed(range(400))])
    sym = [events.symbol_for(r["marketId"], "up") for r in rows]
    quotes = events.event_quotes(sym, rows, now=NOW)

    def ask(s, qty):
        order = gateway.OrderProposal(gateway.event_contract(s), "buy", qty)
        d = gate.check(db, order, quotes, client_order_id=f"t:{s}:{qty}", now=NOW)
        return [c.name for c in d.checks if not c.passed and c.name.startswith("event")]

    worth = gate.snapshot(db, NOW).equity
    assert ask(sym[0], int(0.0025 * worth / 0.5)) == [] and ask(sym[0], int(0.0025 * worth / 0.5) + 2) == ["event_stake"]
    digitals._known.clear()
    assert ask(sym[0], 1) == ["event_window"]
