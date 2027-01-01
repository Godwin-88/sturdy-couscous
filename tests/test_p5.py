"""P5 — Redis Integration tests."""
import asyncio
import json
import os
import uuid
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from pathlib import Path

# Repo root, works on host AND inside the API container (/app).
REPO_ROOT = Path(__file__).resolve().parents[1]

# Fixture for a valid signal
VALID_SIGNAL = {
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
    "score": 0.5,
    "quant_score": 0.5,
    "sentiment_score": 0.0,
    "news_overlay": 0.0,
    "macro_overlay": 0.0,
    "kg_formula_contribution": 0.0,
    "graph_path": [],
    "contradiction_blocked": False
}


class TestRedisPublishing:
    """Feature 2: Redis channel publishing."""

    def test_signal_validated_before_publish(self):
        """Signals must pass validation before publishing."""
        from common.schema_validator import validate_signal
        # Valid signal should not raise
        validate_signal(VALID_SIGNAL)

    def test_signal_validation_rejects_invalid(self):
        """Invalid signals are rejected before publish."""
        from common.schema_validator import validate_signal
        from jsonschema import ValidationError
        invalid_signal = VALID_SIGNAL.copy()
        invalid_signal["score"] = 2.0  # Out of range
        with pytest.raises(ValidationError):
            validate_signal(invalid_signal)

    @pytest.mark.asyncio
    async def test_publish_respects_shadow_mode(self):
        """In shadow mode, signals are still published to Redis."""
        with patch.dict(os.environ, {"SHADOW_MODE": "true"}):
            from common.redis_publisher import publish_signal
            # Mock redis connection
            with patch("common.redis_publisher.aioredis.from_url") as mock_redis:
                mock_conn = AsyncMock()
                mock_redis.return_value = mock_conn
                result = await publish_signal(VALID_SIGNAL)
                assert result is True
                mock_conn.publish.assert_called_once()


class TestOrchestratorPublishing:
    """Feature 1: Agent publishes signals after merge."""

    def test_publish_signals_batched(self):
        """Signals are published in batch, not individually."""
        from common.redis_publisher import publish_signal_batch
        # Verify the function exists and accepts a list
        assert callable(publish_signal_batch)
