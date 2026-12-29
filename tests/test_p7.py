"""P7 — Kraken Live Trading + Live-Mode Parity Validation tests."""
import json
import uuid
from pathlib import Path

import pytest


# Repo root, works on host AND inside the API container (/app).
REPO_ROOT = Path(__file__).resolve().parents[1]

VALID_KRAKEN_LIVE_SIGNAL = {
   "schema_version": 1,
   "cycle_id": str(uuid.uuid4()),
   "timestamp": "2023-01-15T00:00:00Z",
   "regime": "Trending",
   "strategy": "MomentumOverlay",
   "ticker": "BTC",
   "venue": "kraken",
   "venue_symbol": "XBTUSD",
   "asset_class": "crypto",
   "direction": "buy",
   "score": 0.6,
   "quant_score": 0.6,
   "sentiment_score": 0.0,
   "news_overlay": 0.0,
   "macro_overlay": 0.0,
   "kg_formula_contribution": 0.0,
   "contradiction_blocked": False
}














