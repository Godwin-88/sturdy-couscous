"""P6 — Interactive Brokers Integration tests."""
import json
import uuid
from pathlib import Path

import pytest

from pathlib import Path

# Repo root, works on host AND inside the API container (/app).
REPO_ROOT = Path(__file__).resolve().parents[1]


VALID_IBKR_SIGNAL = {
    "schema_version": 1,
    "cycle_id": str(uuid.uuid4()),
    "timestamp": "2023-01-15T00:00:00Z",
    "regime": "Trending",
    "strategy": "MomentumOverlay",
    "ticker": "SPY",
    "venue": "ibkr",
    "venue_symbol": "SPY",
    "asset_class": "equity_xstock",
    "direction": "buy",
    "score": 0.6,
    "quant_score": 0.6,
    "sentiment_score": 0.0,
    "news_overlay": 0.0,
    "macro_overlay": 0.0,
    "kg_formula_contribution": 0.0,
    "contradiction_blocked": False
}








class TestOrchestratorVenueAssignment:
    """Feature 5: Orchestrator assigns correct venue."""

    def test_spy_routes_to_alpaca(self):
        """SPY signal routes to Alpaca by default."""
        from backtest.universe import lookup
        entry = lookup("SPY")
        assert entry.venue == "alpaca"
        assert entry.venue_symbol == "SPY"

    def test_btc_usd_routes_to_alpaca(self):
        """BTC-USD signal routes to Alpaca when in universe."""
        from backtest.universe import lookup
        entry = lookup("BTC-USD")
        assert entry.venue == "alpaca"
        assert entry.venue_symbol == "BTC/USD"

    def test_qqq_routes_to_alpaca(self):
        """QQQ signal routes to Alpaca by default."""
        from backtest.universe import lookup
        entry = lookup("QQQ")
        assert entry.venue == "alpaca"


