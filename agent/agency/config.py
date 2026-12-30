"""Agency settings. Every value is overridable by environment variable."""

from __future__ import annotations

import os

STATUSES = ("shadow", "paper", "live")

# Sources with no demonstrated value start at IC 0: zero weight until outcomes
# show skill (an LLM's opinion is not evidence until it is scored).
UNPROVEN_SOURCES = frozenset(
    s.strip() for s in os.getenv("AGENCY_UNPROVEN_SOURCES", "news_sentiment,llm_sentiment").split(",") if s.strip()
)
PRIOR_IC = float(os.getenv("AGENCY_PRIOR_IC", "0.03"))        # quant / KG strategies
PRIOR_N = float(os.getenv("AGENCY_PRIOR_N", "50"))            # prior strength, pseudo-observations
HALF_LIFE = float(os.getenv("AGENCY_SKILL_HALF_LIFE", "60"))  # observations
HORIZON_DAYS = int(os.getenv("SIGNAL_HORIZON_DAYS", "5"))
ENTRY_THRESHOLD = float(os.getenv("FUSION_THRESHOLD", os.getenv("SELL_THRESHOLD", "0.2")))
DEFAULT_STATUS = os.getenv("STRATEGY_DEFAULT_STATUS", "paper")
HISTORY_LIMIT = int(os.getenv("AGENCY_HISTORY_LIMIT", "5000"))
# Calibration (must match the sizing odds so P(win) and Kelly agree).
PAYOFF_ODDS = float(os.getenv("AGENCY_PAYOFF_ODDS", "1.5"))
MAX_WIN_PROB = float(os.getenv("AGENCY_MAX_WIN_PROB", "0.75"))
CALIB_PRIOR_N = float(os.getenv("AGENCY_CALIB_PRIOR_N", "20"))
CALIB_BINS = int(os.getenv("AGENCY_CALIB_BINS", "5"))
# Costs. A prediction is scored as if traded at COST_REF_NOTIONAL (USD) and held
# its horizon: round-trip half-spread + square-root impact + fees (+ borrow for a
# short), from the Rust cost model. Rows recorded before costs were kept are
# charged LEGACY_ROUND_TRIP_COST so old track records are not flattered.
COST_REF_NOTIONAL = float(os.getenv("AGENCY_COST_REF_NOTIONAL", "10000"))
LEGACY_ROUND_TRIP_COST = float(os.getenv("AGENCY_LEGACY_ROUND_TRIP_COST", "0.002"))
# Knowledge-graph deactivation: enough evidence that a strategy loses money in a regime.
KG_MIN_N_EFF = float(os.getenv("AGENCY_KG_MIN_N_EFF", "30"))

if DEFAULT_STATUS not in STATUSES:
    raise ValueError(f"STRATEGY_DEFAULT_STATUS must be one of {STATUSES}")


def prior_ic(source: str) -> float:
    return 0.0 if source in UNPROVEN_SOURCES else PRIOR_IC


def allowed_statuses(mode: str) -> frozenset:
    """Live trading uses only live strategies; paper trading uses paper and live."""
    return frozenset({"live"}) if mode == "live" else frozenset({"paper", "live"})


def calib_params() -> dict:
    return {"payoff_odds": PAYOFF_ODDS, "max_win_prob": MAX_WIN_PROB, "prior_n": CALIB_PRIOR_N,
            "n_bins": CALIB_BINS, "p_cap": 0.95}
