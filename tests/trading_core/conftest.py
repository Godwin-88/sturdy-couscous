"""Fixtures for the trading-core tests.

Database tests need Postgres: set TEST_DATABASE_URL to a server URL with
rights to create databases (CI uses a postgres:16 service). Each session
creates a fresh database from infra/postgres/init.sql (via psql) and drops
it afterwards. Without TEST_DATABASE_URL those tests skip, unless
REQUIRE_POSTGRES_TESTS=1 (set in CI), which makes them fail instead.
"""

import importlib
import os
import subprocess
import sys
import types
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))
sys.path.insert(1, str(ROOT))
sys.path.insert(2, str(ROOT / "api"))
sys.path.insert(3, str(Path(__file__).resolve().parent))

psycopg2 = pytest.importorskip("psycopg2")
from psycopg2.extensions import make_dsn, parse_dsn  # noqa: E402


def _admin_url():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        if os.getenv("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("TEST_DATABASE_URL is required (REQUIRE_POSTGRES_TESTS=1)")
        pytest.skip("TEST_DATABASE_URL not set: Postgres tests skipped")
    return url


@pytest.fixture(scope="session")
def database_url():
    admin = _admin_url()
    name = f"ga_test_{uuid.uuid4().hex[:10]}"
    conn = psycopg2.connect(admin)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(f'CREATE DATABASE "{name}"')
    params = parse_dsn(admin)
    params["dbname"] = name
    url = make_dsn(**params)
    init = ROOT / "infra" / "postgres" / "init.sql"
    subprocess.run(
        ["psql", url, "-v", "ON_ERROR_STOP=1", "-q", "-f", str(init)],
        check=True, cwd=init.parent, capture_output=True, text=True,
    )
    yield url
    with conn.cursor() as cur:
        cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    conn.close()


@pytest.fixture(autouse=True)
def market(monkeypatch):
    """The gate loads its own market data; tests get deterministic prices, never the network.
    The package is importable under two names, so both are covered."""
    from market_data import Market

    m = Market()
    for name in ("trading.market", "agent.trading.market"):
        mod = importlib.import_module(name)
        mod._bars.clear()
        mod._interest.clear()
        mod._down.clear()
        monkeypatch.setattr(mod, "fetch_bars", m.bars)
        monkeypatch.setattr(mod, "fetch_open_interest", m.interest)
        # Every ordinary name is known; the register's own rules are tested in test_assets.py.
        monkeypatch.setattr(mod, "register", types.SimpleNamespace(problems=lambda names, now, fetch=True: {}, sectors=lambda names: {}, funds=lambda names: set()))
    # Options: a flat 4% curve and no dividends. The curve and the dividend record have their own tests.
    for name in ("trading.pricing_context", "agent.trading.pricing_context"):
        mod = importlib.import_module(name)
        monkeypatch.setattr(mod, "curve", lambda now=None: (None, [(0.08, 4.0), (30.0, 4.0)]))
        monkeypatch.setattr(mod, "dividends", lambda symbols, until, now: {s: [] for s in symbols})
        monkeypatch.setattr(mod, "neighbours", lambda o: [])
    return m


@pytest.fixture
def compared(monkeypatch):
    """For tests of something else: every broker's holdings agreed with the ledger just now.
    The rule itself is tested in test_comparison.py."""
    for name in ("trading.comparison", "agent.trading.comparison"):
        mod = importlib.import_module(name)
        monkeypatch.setattr(mod, "last", lambda conn, venue, now, _m=mod: {
            "venue": venue, "now": now, "max_age": _m.MAX_AGE, "known": "ok", "known_at": now, "tried_at": now, "reason": None})


TABLES = [
    "fills", "order_approvals", "order_events", "risk_decisions", "orders", "reconciliation_runs",
    "trading_control_log", "evidence_store", "evidence_entries", "evidence_checks", "risk_config", "owner_settings", "agent_config", "positions", "portfolio_state",
    "position_marks", "cash_entries", "pending_fills", "backup_runs",
    "connector_settings", "connector_choices", "connector_log", "users", "news_items", "news_feeds", "graph_edges", "graph_edge_runs",
    "agent_cycle_audit", "risk_results", "risk_forecasts", "risk_cases", "regime_models", "regime_states", "iv_surface", "calendar_events", "calendar_loads",
    "backtest_runs", "backtest_days", "backtest_orders", "trial_log", "locked_looks", "loss_plans", "replay_days", "decision_steps", "decision_results",
    "relative_scores", "relative_days", "universe_reviews", "evidence_reports", "signal_studies", "model_cards", "signal_outcomes", "formula_days", "factor_fits", "theory_vectors", "agent_runs", "agent_tests",
    "book_days", "day_states", "day_results", "day_notes", "trade_journal", "journal_results", "edge_checks", "premium_results", "event_results", "event_forecasts", "overrides", "order_estimates", "consents", "obligations", "clearances",
    "rule_days", "rule_gates", "learned_rules", "research_proposals", "team_tests", "ideas", "idea_steps",
]


@pytest.fixture
def db(database_url, monkeypatch):
    """Clean trading state: $1M cash, kill switch off, default limits, manual=L3, orchestrator=L1.

    The platform and this connection have the rights of ga_app, as in production (plan PAR2). A test that
    needs more, to damage a table or to apply a migration, says so with `db_roles.as_admin`."""
    monkeypatch.setenv("DATABASE_URL", make_dsn(database_url, options="-c role=ga_app"))
    conn = psycopg2.connect(database_url)
    with conn.cursor() as cur:
        cur.execute("TRUNCATE price_bars, corporate_actions, price_loads, price_issues, price_confirmations, " + ", ".join(TABLES) + " RESTART IDENTITY CASCADE")
        cur.execute("DELETE FROM assets WHERE source = 'test'")       # the register of an earlier test (past_world)
        cur.execute("UPDATE trading_controls SET kill_switch = FALSE, kill_switch_reason = NULL")
        cur.execute("INSERT INTO portfolio_state (cash_balance, nav) VALUES (1000000, 1000000)")
        cur.execute("INSERT INTO cash_entries (amount, reason) VALUES (1000000, 'opening')")
        cur.execute("INSERT INTO risk_config (name, limits, changed_by) VALUES ('default', '{}', 'test')")
        cur.execute("INSERT INTO agent_config (agent_name, autonomy_level) VALUES ('manual', 3), ('orchestrator', 1)")
        cur.execute("SET ROLE ga_app")
    conn.commit()
    yield conn
    conn.rollback()
    conn.close()
