"""Agency settings. Every value is overridable by environment variable."""

from __future__ import annotations

import os

STATUSES = ("shadow", "paper", "live")

# Every source starts at no skill. The prior's strength follows from how much real
# information coefficients vary, 1/σ_IC² (σ_IC = 0.04: an IC of 0.05 is good, Grinold
# & Kahn ch. 6), and a source has weight 0 until P(IC > 0) reaches MIN_SKILL_PROB.
PRIOR_N = 1.0 / float(os.getenv("AGENCY_IC_SPREAD", "0.04")) ** 2
MIN_SKILL_PROB = float(os.getenv("AGENCY_MIN_SKILL_PROB", "0.95"))
HALF_LIFE = float(os.getenv("AGENCY_HALF_LIFE_SESSIONS", "252"))  # evidence halves in a year of sessions
HORIZON_DAYS = int(os.getenv("SIGNAL_HORIZON_DAYS", "5"))         # trading sessions
# Spread of true edges per bet, in units of the bet's volatility: annual Sharpe
# ratios of real strategies vary by about 0.5, over 252/H bets a year.
EDGE_SPREAD = float(os.getenv("AGENCY_SHARPE_SPREAD", "0.5")) / (252.0 / HORIZON_DAYS) ** 0.5
# Sources that sell options: judged by the tail, not by the average (plan TFR4). Any other
# source whose worst loss is over 5 times its average gain is treated the same way.
OPTION_SELLERS = frozenset(s.strip() for s in os.getenv("AGENCY_OPTION_SELLERS", "").split(",") if s.strip())
KELLY_MULTIPLIER = float(os.getenv("AGENT_KELLY_FRACTION", "0.5"))
ENTRY_THRESHOLD = float(os.getenv("FUSION_THRESHOLD", os.getenv("SELL_THRESHOLD", "0.2")))
DEFAULT_STATUS = os.getenv("STRATEGY_DEFAULT_STATUS", "paper")
HISTORY_LIMIT = int(os.getenv("AGENCY_HISTORY_LIMIT", "5000"))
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


def allowed_statuses(mode: str) -> frozenset:
    """Live trading uses only live strategies; paper trading uses paper and live."""
    return frozenset({"live"}) if mode == "live" else frozenset({"paper", "live"})
