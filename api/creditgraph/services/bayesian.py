"""Bayesian inference for CreditGraph default risk (E5-US2).

Implements Beta-binomial conjugate updating for probability of default,
with evidence-driven posterior revision and feature-conditional blending.
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone

from scipy.stats import beta as beta_dist

MODEL_ID = "m_bayesian_pd"
MODEL_NAME = "Bayesian Probability of Default"
MODEL_VERSION = "2.0.0"  # 1.x counted evidence in the wrong direction

PRIOR_ALPHA = 2.0
PRIOR_BETA = 18.0
PRIOR_STRENGTH = PRIOR_ALPHA + PRIOR_BETA

REGIME_LOGODDS_ADJ: dict[str, float] = {
    "neutral": 0.0,
    "trending": 0.0,
    "mean_reverting": 0.0,
    "low_volatility": 0.0,
    "recovery": 0.0,
    "high_volatility": 0.20,
    "crisis": 0.45,
    "systemic_stress": 0.65,
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _provenance(parameters: dict, inputs: dict, outputs: dict) -> dict:
    return {
        "model_id": MODEL_ID,
        "model_name": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "parameters": parameters,
        "inputs": inputs,
        "outputs": outputs,
        "timestamp": utcnow().isoformat(),
    }


def _pd_to_beta(pd: float, n: float = PRIOR_STRENGTH) -> tuple[float, float]:
    alpha = n * pd
    beta = n * (1.0 - pd)
    return alpha, beta


def update_with_evidence(prior_pd: float, evidence: list[dict]) -> dict:
    """Update posterior PD given new evidence items using Beta-binomial conjugacy.

    α counts evidence for default and β evidence against it: liabilities and exposure
    raise the PD, collateral and attestations lower it. A Beta(2, 18) prior (10%) with
    ten full-strength liabilities gives 12/30 = 40%, with ten of collateral 2/30.

    Args:
        prior_pd: Prior probability of default (0.0-1.0).
        evidence: List of evidence dicts with keys:
            - type: one of {attestation, liability, exposure, collateral}
            - strength: float in [0.0, 1.0]

    Returns:
        Provenance dict with prior/posterior Beta parameters and PD.
    """
    if not 0.0 < prior_pd < 1.0:
        raise ValueError("prior_pd must be strictly between 0 and 1")

    prior_alpha, prior_beta = _pd_to_beta(prior_pd)
    alpha, beta = prior_alpha, prior_beta
    for_default = 0.0
    against_default = 0.0

    for item in evidence:
        etype = item.get("type", "").lower()
        strength = float(item.get("strength", 0.0))
        if not 0.0 <= strength <= 1.0:
            raise ValueError(f"evidence strength must be between 0 and 1, got {strength}")

        if etype in ("liability", "exposure"):
            alpha += strength
            for_default += strength
        elif etype in ("attestation", "collateral"):
            beta += strength
            against_default += strength
        else:
            raise ValueError(f"unknown evidence type {etype!r}")

    posterior_pd = alpha / (alpha + beta)

    return _provenance(
        parameters={
            "prior_alpha": round(prior_alpha, 6),
            "prior_beta": round(prior_beta, 6),
            "prior_pd": round(prior_pd, 6),
            "evidence_total_strength": round(for_default + against_default, 6),
            "evidence_for_default": round(for_default, 6),
            "evidence_against_default": round(against_default, 6),
        },
        inputs={
            "prior_pd": round(prior_pd, 6),
            "evidence_count": len(evidence),
            "evidence": evidence,
        },
        outputs={
            "posterior_pd": round(posterior_pd, 6),
            "posterior_alpha": round(alpha, 6),
            "posterior_beta": round(beta, 6),
            "confidence_interval_95": {
                "lower": round(float(beta_dist.ppf(0.025, alpha, beta)), 6),
                "upper": round(float(beta_dist.ppf(0.975, alpha, beta)), 6),
            },
        },
    )


def _compute_base_pd(fico_score: float, leverage: float, regime: str) -> float:
    """Compute base PD from FICO, leverage, and regime using logistic mapping."""
    log_odds = (690.0 - fico_score) / 60.0
    log_odds += 0.35 * leverage
    log_odds += REGIME_LOGODDS_ADJ.get(regime, 0.0)
    pd = 1.0 / (1.0 + math.exp(-log_odds))
    return max(0.001, min(0.999, pd))


def compute_posterior_pd(
    fico_score: float,
    leverage: float,
    regime: str,
    evidence_posterior: float,
) -> dict:
    """Full posterior PD combining FICO, leverage, regime, and evidence updates.

    Args:
        fico_score: Borrower FICO score (300-850).
        leverage: Debt-to-collateral ratio (0.0+).
        regime: Market regime string.
        evidence_posterior: Posterior PD from evidence update (0.0-1.0).

    Returns:
        Provenance dict with combined posterior PD and component breakdown.
    """
    evidence_posterior = max(0.001, min(0.999, evidence_posterior))
    base_pd = _compute_base_pd(fico_score, leverage, regime)

    base_log_odds = math.log(base_pd / (1.0 - base_pd))
    evidence_log_odds = math.log(evidence_posterior / (1.0 - evidence_posterior))

    combined_log_odds = 0.4 * base_log_odds + 0.6 * evidence_log_odds
    posterior_pd = 1.0 / (1.0 + math.exp(-combined_log_odds))

    return _provenance(
        parameters={
            "fico_scaling": 60.0,
            "leverage_weight": 0.35,
            "evidence_weight": 0.6,
            "base_weight": 0.4,
            "regime_adjustments": REGIME_LOGODDS_ADJ,
        },
        inputs={
            "fico_score": fico_score,
            "leverage": round(leverage, 6),
            "regime": regime,
            "evidence_posterior": round(evidence_posterior, 6),
        },
        outputs={
            "base_pd": round(base_pd, 6),
            "posterior_pd": round(posterior_pd, 6),
        },
    )
