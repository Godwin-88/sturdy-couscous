"""Plan PAR1, the part of the agent: replay restored decisions, raise alarms, and no trading
after a restore before a clean comparison with the broker."""

import json

import pytest
from db_roles import as_admin
from test_ledger_safety import Desk, one

from trading import backups, controls, reconcile


@pytest.fixture(autouse=True)
def clean(db, monkeypatch):
    monkeypatch.delenv("ALPACA_API_KEY_ID", raising=False)
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE backup_runs RESTART IDENTITY")
    db.commit()


def _run(db, kind, ok=True, age_h=0, detail=None, sample=None):
    with db.cursor() as cur:
        cur.execute("INSERT INTO backup_runs (kind, started_at, finished_at, ok, detail, sample) "
                    "VALUES (%s, NOW(), NOW() - %s * INTERVAL '1 hour', %s, %s, %s)",
                    (kind, age_h, ok, json.dumps(detail or {}), sample))
    db.commit()


def test_restored_decisions_are_replayed_and_a_difference_fails_the_test(db):
    Desk().order("AAPL", "buy", 10)
    sample = one(db, "SELECT jsonb_agg(jsonb_build_object('id', id, 'request', request, 'decision', decision)) "
                     "FROM risk_decisions")
    _run(db, "restore_test", sample=json.dumps(sample))
    assert backups.replay_samples(db) == 1
    assert one(db, "SELECT ok, replayed FROM backup_runs") == (True, {"n": 1, "different": []})
    sample[0]["request"]["portfolio"]["equity"] = 100.0
    _run(db, "restore_test", sample=json.dumps(sample))
    backups.replay_samples(db)
    s = backups.status(db)
    assert any("replay differently" in a for a in s["alarms"])


def test_alarms_name_what_is_wrong(db):
    assert "no base yet" in backups.status(db)["alarms"]
    _run(db, "base", age_h=31), _run(db, "dump"), _run(db, "restore_test", ok=False, detail={"error": "a hole"})
    text = " | ".join(backups.status(db)["alarms"])
    assert "base is 31 hours old" in text and "a hole" in text and "dump" not in text
    assert "not archived" in text  # the test server has no archive


def test_after_a_restore_trading_waits_for_a_clean_comparison(db, monkeypatch):
    controls.set_kill_switch(db, True, "restored from a backup", "restore")
    _run(db, "restore", age_h=1)
    monkeypatch.setenv("ALPACA_API_KEY_ID", "k")
    with pytest.raises(ValueError, match="comparison"):
        controls.set_kill_switch(db, False, None, "admin")
    # One fill was made after the backup: the broker holds shares that the ledger lost.
    out = reconcile.run(db, [{"symbol": "AAPL", "qty": 5}])
    assert [b["symbol"] for b in out["breaks"]] == ["AAPL"]
    db.commit()
    with pytest.raises(ValueError):
        controls.set_kill_switch(db, False, None, "admin")
    assert Desk().order("SPY", "buy", 1).state == "risk_rejected"
    assert reconcile.run(db, [])["ok"]
    db.commit()
    assert not controls.set_kill_switch(db, False, None, "admin").on


def test_without_a_broker_account_there_is_nothing_to_compare(db):
    controls.set_kill_switch(db, True, "restored from a backup", "restore")
    _run(db, "restore")
    assert not controls.set_kill_switch(db, False, None, "admin").on
