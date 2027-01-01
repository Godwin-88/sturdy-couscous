"""Guards against our own biases (plan SR11), and what must be true before others use the platform (NR8, NR9)."""
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import psycopg2
import pytest
from agent.trading import controls, journal, oms, overrides, prices
from common import others
from fastapi import HTTPException
from routes import trading

NOW = datetime(2026, 10, 20, 21, 0, tzinfo=timezone.utc).timestamp()
DAY = datetime(2026, 10, 5, 15, 0, tzinfo=timezone.utc)
ME = "admin:x"


def order(db, coid, agent="manual", side="buy", qty=10, price=100.0, thesis="bet", state="filled", win_prob=None):
    tok = overrides.because.set("it looked cheap")
    try:
        oms.create_order(db, oms.NewOrder(coid, agent, "MSFT", side, qty, "equity", "limit", price, "alpaca", "paper", None,
                                          {"thesis": thesis, "rationale": "its view", "win_prob": win_prob, "expected_edge": 0.01}))
    finally:
        overrides.because.reset(tok)
    with db.cursor() as cur:
        cur.execute("UPDATE orders SET created_at = %s WHERE client_order_id = %s", (DAY, coid))
    if state == "filled":
        for s in ("accepted", "submitted"):
            oms.transition(db, coid, s)
        oms.record_fill(db, coid, "f1", qty, price, 0)
    else:
        oms.transition(db, coid, "pending_approval", {})
        with db.cursor() as cur:
            cur.execute("INSERT INTO order_approvals (client_order_id, status) VALUES (%s, 'pending')", (coid,))
    db.commit()


@pytest.fixture
def ends_at_90(monkeypatch):
    monkeypatch.setattr(prices, "closes", lambda names, a, b, **k: {n: pd.Series([90.0], index=[b]) for n in names})
    monkeypatch.setattr(prices, "actions", lambda *a, **k: {})


def test_each_kind_is_scored_against_the_other_choice(db, ends_at_90, monkeypatch):
    """The price falls from 100 to 90: the own purchase loses 100, the own sale saves 100, and declining the agent's purchase saves 100."""
    order(db, "mine")
    order(db, "sold", side="sell", thesis="exit")
    order(db, "theirs", agent="momentum", state="wait", win_prob=0.6)
    with db.cursor() as cur:
        cur.execute("INSERT INTO risk_decisions (client_order_id, approved, reason, engine_version, request, decision) VALUES ('theirs', true, 'passed', '0', '{\"quotes\": {\"MSFT\": {\"bid\": 99.9, \"ask\": 100}}}', '{}')")
    db.commit()
    trading.own_estimate("theirs", trading.EstimateReq(chance=0.3), ME)
    with pytest.raises(HTTPException) as e:
        trading.decline("theirs", trading.DecisionReq(note=" "), ME)
    assert e.value.status_code == 400
    trading.decline("theirs", trading.DecisionReq(note="earnings tomorrow"), ME)
    assert journal.resolve(NOW) == 3
    r = trading.own_decisions()
    got = {x["kind"]: x for x in r["rows"]}
    assert got["own_bet"]["effect"] == pytest.approx(-100) and got["own_bet"]["reason"] == "it looked cheap"
    assert got["own_exit"]["effect"] == pytest.approx(100) and got["declined"]["effect"] == pytest.approx(100)
    assert r["total"]["scored"] == 3 and r["total"]["effect"] == pytest.approx(100) and sum(m["better"] for m in r["months"]) == 2
    assert r["estimates"]["yours"] == pytest.approx(0.09) and r["estimates"]["platform"] == pytest.approx(0.36)
    groups = trading.trade_journal()["groups"]                   # the journal of bets does not count the sale
    assert groups["taken"]["n"] == 1 and groups["not_taken"]["n"] == 1
    with pytest.raises(psycopg2.errors.InsufficientPrivilege), db.cursor() as cur:
        cur.execute("UPDATE overrides SET reason = 'I knew it'")
    db.rollback()


def test_the_own_estimate_comes_before_the_platform_s(db):
    import asyncio
    order(db, "w", agent="momentum", state="wait", win_prob=0.6)
    for got in (trading.approvals()[0], trading.order("w")["order"], trading.orders()[0]):
        assert got["sealed"] and got["payload"] == {"thesis": "bet"} and got["quantity"] == 10
    with pytest.raises(HTTPException) as e:
        asyncio.run(trading.approve("w", trading.DecisionReq(), ME))
    assert e.value.status_code == 409 and "your own estimate" in e.value.detail
    trading.own_estimate("w", trading.EstimateReq(chance=0.5), ME)
    assert trading.approvals()[0]["payload"]["win_prob"] == 0.6
    with pytest.raises(HTTPException) as e:                      # now that the other number is known, it is too late to change
        trading.own_estimate("w", trading.EstimateReq(chance=0.6), ME)
    assert e.value.status_code == 409


def worth(db, *rows):
    with db.cursor() as cur:
        for hours, nav, flow in rows:
            cur.execute("INSERT INTO portfolio_state (cash_balance, nav, reason, flow, updated_at) VALUES (%s, %s, NULL, %s, to_timestamp(%s))", (nav, nav, flow, NOW - hours * 3600))
    db.commit()


def test_a_loss_is_measured_without_money_moved(db):
    with db.cursor() as cur:
        cur.execute("DELETE FROM portfolio_state")
    worth(db, (40, 100_000, 0), (30, 101_000, 0), (20, 98_000, 0), (10, 148_000, 50_000), (5, 98_000, -50_000))
    assert overrides.recent_loss(db, NOW) == pytest.approx(3_000 / 101_000)
    assert overrides.recent_loss(db, NOW + 5 * 3600) == 0        # 25 hours after the fall


def test_no_limit_is_raised_on_a_bad_day(db, monkeypatch):
    with db.cursor() as cur:
        cur.execute("DELETE FROM portfolio_state")
    worth(db, (10, 100_000, 0), (2, 97_500, 0))
    monkeypatch.setattr(overrides.clock, "now", lambda: NOW)
    with pytest.raises(ValueError, match="lost 2.5% within the last 24 hours: var limit pct can be loosened again"):
        controls.save_limits(db, {"var_limit_pct": 0.5}, ME, reason="to win it back")
    assert controls.save_limits(db, {"var_limit_pct": 0.001}, ME, reason="careful").var_limit_pct == 0.001
    with pytest.raises(ValueError):                              # taking a stricter value off the list is a raise too
        controls.save_limits(db, {}, ME, reason="back to normal")
    assert "lost 2.5%" in controls.set_setting(db, "worst_scenario_pct", 0.2, ME, "to win it back")
    assert controls.set_setting(db, "worst_scenario_pct", 0.05, ME, "careful") is None
    monkeypatch.setattr(overrides.clock, "now", lambda: NOW + 23 * 3600)
    assert controls.save_limits(db, {"var_limit_pct": 0.04}, ME, reason="a day later").var_limit_pct == 0.04


@pytest.mark.parametrize("old,new,looser", [
    ({"max_sector_pct": 0.3}, {"max_sector_pct": None}, True), ({"max_sector_pct": None}, {"max_sector_pct": 0.3}, False),
    ({"var_confidence": 0.99}, {"var_confidence": 0.95}, True), ({"min_history": 60}, {"min_history": 20}, True), ({"allow_short": False}, {"allow_short": True}, True),
    ({"allowed_asset_classes": ["equity"]}, {"allowed_asset_classes": ["equity", "crypto"]}, True), ({"restricted_symbols": ["X"]}, {"restricted_symbols": []}, True),
    ({"restricted_symbols": []}, {"restricted_symbols": ["X"]}, False), ({"enforce_drawdown_size_cap": True}, {"enforce_drawdown_size_cap": False}, True), ({"risk_free_rate": 0.04}, {"risk_free_rate": 0.05}, False),
    ({"something_new": 1}, {"something_new": 2}, True)])
def test_what_counts_as_looser(old, new, looser):
    assert bool(overrides.loosened(old, new)) is looser


def test_every_limit_of_the_engine_has_a_direction():
    """A new limit whose name says neither largest nor smallest is looked at by a person before it is trusted here."""
    from agent.trading.quant import gateway
    known = overrides.LOWER_IS_LOOSER | overrides.NEUTRAL | {"price_collar_bps", "allow_short", "allow_uncovered_calls", "allowed_asset_classes", "exit_participation", "var_limit_pct", "scenario_limit_pct"}
    assert not {k for k in gateway.RiskLimits().to_dict() if not k.startswith("max_")} - known


def test_a_run_of_wins_is_compared_with_luck():
    """Sinclair: in 100 bets that win 55% of the time, 8 wins in a row come by luck alone in 31% of records."""
    from quant_engine import alpha
    assert alpha.run_chance(100, 8, 0.55) == pytest.approx(0.31, abs=0.01)
    r = overrides.run_now([False, True, False] + [True] * 4)
    assert (r["length"], r["wins"], r["of"]) == (4, True, 7) and r["rate"] == pytest.approx(6 / 9) and 0.3 < r["chance"] < 0.8
    assert overrides.run_now([True]) is None and overrides.run_now([True] * 5)["chance"] < 1
    assert overrides.run_now([True, False, False])["wins"] is False


# ── Before others use it ─────────────────────────────────────────────────────


def test_no_second_account_without_a_clearance(db):
    def account(name):
        with db.cursor() as cur:
            cur.execute("INSERT INTO users (username, passphrase_hash) VALUES (%s, 'x')", (name,))

    today, year = date.today(), timedelta(days=365)
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM users")
        if not cur.fetchone()[0]:
            account("owner-of-the-test")
    cur = db.cursor()

    def refused():
        cur.execute("SAVEPOINT s")
        try:
            account("a-client")
            return False
        except psycopg2.errors.CheckViolation as e:
            assert "legal clearance" in str(e)
            return True
        finally:
            cur.execute("ROLLBACK TO SAVEPOINT s")

    assert refused() and others.missing(db, "KE", "accounts", today) == ["no signed clearance is on record"]
    others.add_clearance(db, "ke", "signals", True, "A. Lawyer", today, today + year, "safe 1", ME)
    assert refused()                                             # cleared for something else
    others.add_clearance(db, "ke", "accounts", True, "A. Lawyer", today, today + year, "safe 1", ME)
    assert not refused() and others.missing(db, "KE", "accounts", today) == []
    others.add_duty(db, "KE", "accounts", "Register as a fund manager", "Owner", today + year, False, "", ME)
    assert refused() and others.missing(db, "KE", "accounts", today) == ["not done: Register as a fund manager (Owner)"]
    others.add_duty(db, "KE", "accounts", "Register as a fund manager", "Owner", today - timedelta(days=1), True, "", ME)
    assert refused() and "to be looked at again" in others.missing(db, "KE", "accounts", today)[0]
    others.add_duty(db, "KE", "accounts", "Register as a fund manager", "Owner", today + year, True, "", ME)
    assert not refused()
    others.add_clearance(db, "KE", "accounts", False, "A. Lawyer", today, today + year, "safe 1", ME)
    assert refused()                                             # taken back
    with pytest.raises(ValueError):
        others.add_duty(db, "Kenya", "accounts", "x", "y", today, True, "", ME)
    with pytest.raises(ValueError):
        others.add_duty(db, "KE", "accounts", "x", " ", today, True, "", ME)
    db.rollback()


def test_consent_is_off_until_said_and_ends_at_once(db):
    assert not others.consent(db, "ann", "marketing")
    others.say(db, "ann", "marketing", True, "May we write to you?", ME)
    assert others.consent(db, "ann", "marketing") and not others.consent(db, "ann", "share") and not others.consent(db, "bob", "marketing")
    others.say(db, "ann", "marketing", False, "Stop writing to me.", ME)
    assert not others.consent(db, "ann", "marketing")
    db.commit()
    v = trading.before_others()
    assert v["consents"] == [{"purpose": "marketing", "given": 0, "taken_back": 1}] and "ann" not in str(v)
