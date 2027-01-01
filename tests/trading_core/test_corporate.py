"""Splits, dividends and interest in our own books, and the self-financing identity on Hull's example (plan BR6)."""

import importlib
import math
import types
from datetime import date, datetime, timezone

import pytest
from agent.trading import corporate, marks, oms, prices, pricing_context
from agent.trading.db import connect
from db_roles import as_admin

# Hull, Options, Futures and Other Derivatives (8th ed.), Tables 18.2 and 18.3: a call on 100,000 shares sold, hedged weekly.
# S0 = 49, K = 50, r = 5%, σ = 20%, 20 weeks. Deltas as printed, to three places.
IN_THE_MONEY = ([49.00, 48.12, 47.37, 50.25, 51.75, 53.12, 53.00, 51.87, 51.38, 53.00, 49.88, 48.50, 49.88, 50.37, 52.13, 51.88, 52.87, 54.87, 54.62, 55.87, 57.25],
                [.522, .458, .400, .596, .693, .774, .771, .706, .674, .787, .550, .413, .542, .591, .768, .759, .865, .978, .990, 1.0, 1.0], 263_300, 5_000_000)
OUT = ([49.00, 49.75, 52.00, 50.00, 48.38, 48.25, 48.75, 49.63, 48.25, 48.25, 51.12, 51.50, 49.88, 49.88, 48.75, 47.50, 48.00, 46.25, 48.13, 46.63, 48.12],
       [.522, .568, .705, .579, .459, .443, .475, .540, .420, .410, .658, .692, .542, .538, .400, .236, .261, .062, .183, .007, 0.0], 256_600, 0)
DAY = 86400.0


@pytest.fixture
def book(db):
    """A book with no money, so that all shares are bought with borrowed money, as in the tables."""
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE orders, positions, cash_entries, portfolio_state CASCADE")
        cur.execute("INSERT INTO portfolio_state (cash_balance, nav, reason) VALUES (0, 0, 'flow')")
        cur.execute("INSERT INTO cash_entries (amount, reason, created_at) VALUES (0, 'opening', '2026-01-02T15:00:00Z')")
    db.commit()
    return db


def trade(db, n, side, qty, price):
    coid = f"t{n}"
    oms.create_order(db, oms.NewOrder(coid, "manual", "XYZ", side, qty, "equity", "limit", price, "alpaca", "paper", None, {}))
    oms.transition(db, coid, "accepted")
    oms.transition(db, coid, "submitted")
    oms.record_cumulative_fill(db, coid, qty, price)


@pytest.mark.parametrize("spot,delta,cost,paid", [IN_THE_MONEY, OUT])
def test_the_cost_of_hedging_in_hulls_tables(book, monkeypatch, spot, delta, cost, paid):
    """The ledger with its weekly interest gives the printed cost of hedging. Hull rounds two sums a week to $100: one standard
    deviation of the total is √40·$29 ≈ $180, and three of them are allowed, rounded up."""
    monkeypatch.setattr(corporate, "BORROW_SPREAD", 0.0)
    rate = 52 * math.log(1 + 0.05 / 52)             # Hull charges 5%/52 of the sum owed for each week
    held = 0.0
    for i, (s, d) in enumerate(zip(spot, delta)):
        if i:
            corporate.interest(book, rate, 365 / 52, f"interest:week{i}")
        change = 100_000 * d - held
        if abs(change) > 0.5:
            trade(book, f"{cost}-{i}", "buy" if change > 0 else "sell", abs(change), s)
        held = 100_000 * d
    owed = -marks.cash(book)
    assert owed - paid == pytest.approx(cost, abs=600)
    # The same cost from the identity ΔV = Σ φ ΔS + r B Δt, without the ledger (Baxter & Rennie ch. 3: self-financing).
    debt = 0.0
    for i, (s, d) in enumerate(zip(spot, delta)):
        debt = debt * (1 + 0.05 / 52) + 100_000 * (d - (delta[i - 1] if i else 0.0)) * s
    assert owed == pytest.approx(debt, abs=0.05)


def test_the_cycle_books_everything_since_the_last_time_once(book, monkeypatch):
    """A 2:1 split, a dividend and the interest of three days off, by the agent's own step; a second cycle adds nothing."""
    import orchestrator

    corp = importlib.import_module("trading.corporate")
    with as_admin(book), book.cursor() as cur:
        cur.execute("INSERT INTO cash_entries (amount, reason, created_at) VALUES (10000, 'flow', '2026-01-02T15:00:00Z')")
        cur.execute("INSERT INTO portfolio_state (cash_balance, nav, reason) VALUES (10000, 10000, 'flow')")
    book.commit()
    trade(book, "c", "buy", 50, 100.0)
    with as_admin(book), book.cursor() as cur:
        cur.execute("UPDATE positions SET opened_at = '2026-01-02T15:00:00Z'")
    book.commit()
    now = datetime(2026, 1, 6, 15, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(importlib.import_module("trading.prices"), "actions", lambda names, after, until: {n: [(date(2026, 1, 5), "split", 2.0), (date(2026, 1, 6), "dividend", 0.4)] for n in names})
    monkeypatch.setattr(importlib.import_module("trading.pricing_context"), "bill_rate", lambda *_: 0.04)
    monkeypatch.setattr(corp.clock, "now", lambda: now)
    me = orchestrator.Orchestrator.__new__(orchestrator.Orchestrator)
    me.execution_agent = types.SimpleNamespace(venue="alpaca", executor=types.SimpleNamespace(real_brokers=lambda venue: [], connect=connect))
    did = me._book_simulated()
    assert did["cash"] == pytest.approx(100 * 0.4) and did["days"] == 4
    assert did["interest"] == pytest.approx(5040 * math.expm1(0.04 * 4 / 365), abs=0.01)
    with book.cursor() as cur:
        cur.execute("SELECT quantity::float8, avg_entry_price::float8 FROM positions WHERE status = 'open'")
        assert cur.fetchone() == (100.0, 50.0)
    assert me._book_simulated() == {"cash": 0.0, "interest": 0.0, "days": 0}
    me.execution_agent.executor.real_brokers = lambda venue: ["alpaca"]
    assert me._book_simulated() is None             # an outside account books its own
    me.execution_agent.executor = None
    assert "error" in me._book_simulated()          # said, and the cycle goes on
