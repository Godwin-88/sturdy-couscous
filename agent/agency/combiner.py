"""One bet per instrument from many signal sources.

Pure: the same inputs give the same ensemble, and every input is in the output,
so a sized order can be explained and replayed.

Per instrument:
  1. components = one (source, score, weight) per source that scored it; weight is the
     source's measured skill in this regime (posterior IC, partially pooled toward its
     all-regime skill, which is shrunk toward the prior IC; Gelman & Hill ch. 12),
     forced to 0 when the source's status is not tradable in this mode;
  2. Rust `alpha.combine` → skill-weighted score and agreement (Bates & Granger 1969);
  3. Rust `alpha.calibrate` → P(win) for that score from resolved ensemble outcomes
     (Think Bayes ch. 4); the sizer uses it instead of a fixed score map.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from . import config


def _quant():
    try:
        from agent.trading import quant
    except ModuleNotFoundError as e:
        if e.name not in ("agent", "agent.trading"):
            raise
        from trading import quant
    return quant


def skill_for(source: str, regime: str, states: Mapping[Tuple[str, str], dict]) -> dict:
    """Posterior skill of `source` in `regime`.

    `states[(source, "*")]` is the source's all-regime skill state and
    `states[(source, regime)]` its state in this regime (missing = no history).
    """
    alpha = _quant().alpha
    pooled = alpha.skill_posterior(states.get((source, "*")), config.prior_ic(source), config.PRIOR_N)
    return alpha.skill_posterior(states.get((source, regime)), pooled["ic_post"], config.PRIOR_N)


def components_by_ticker(
    signals: Iterable[Mapping[str, Any]], news_sentiment: Optional[Mapping[str, float]] = None
) -> Dict[str, List[Tuple[str, float]]]:
    """(source, score) per ticker; zero and non-finite scores carry no information."""
    out: Dict[str, Dict[str, float]] = defaultdict(dict)
    for s in signals:
        tk, src = s.get("ticker"), s.get("strategy")
        try:
            z = float(s.get("score") or 0.0)
        except (TypeError, ValueError):
            continue
        if not tk or not src or z != z or z == 0.0:
            continue
        out[tk][src] = max(-1.0, min(1.0, z))  # one score per source and ticker
    for tk, z in (news_sentiment or {}).items():
        try:
            z = float(z)
        except (TypeError, ValueError):
            continue
        if tk in out and z == z and z != 0.0:  # sentiment only modifies instruments a strategy scored
            out[tk]["news_sentiment"] = max(-1.0, min(1.0, z))
    return {tk: sorted(v.items()) for tk, v in out.items()}


def build_ensemble(
    signals: List[Mapping[str, Any]],
    regime: str,
    *,
    skill_states: Mapping[Tuple[str, str], dict],
    calibration_buckets: List[dict],
    statuses: Mapping[str, str],
    mode: str = "paper",
    news_sentiment: Optional[Mapping[str, float]] = None,
    regime_confidence: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Ensemble signals (one per ticker) ready for RiskAgent sizing."""
    alpha = _quant().alpha
    allowed = config.allowed_statuses(mode)
    template = {s["ticker"]: s for s in signals if s.get("ticker")}
    comps = components_by_ticker(signals, news_sentiment)
    skills: Dict[str, dict] = {}
    out: List[Dict[str, Any]] = []
    for tk, pairs in sorted(comps.items()):
        weighted = []
        for src, z in pairs:
            if src not in skills:
                skills[src] = skill_for(src, regime, skill_states)
            status = statuses.get(src, config.DEFAULT_STATUS)
            w = skills[src]["weight"] if status in allowed else 0.0
            weighted.append({"source": src, "score": z, "weight": w, "status": status,
                             "tradable": status in allowed,
                             "ic_post": skills[src]["ic_post"], "n_eff": skills[src]["n_eff"]})
        comb = alpha.combine(weighted)
        score = comb["score"]
        if abs(score) < config.ENTRY_THRESHOLD:
            direction = "hold"
        else:
            direction = "buy" if score > 0 else "sell"
        cal = alpha.calibrate(calibration_buckets, scores=[score], **config.calib_params())
        p_win = cal["win_probs"][0]
        base = dict(template[tk])
        sig = {
            **base,
            "strategy": "ensemble",
            "score": score,
            "direction": direction,
            "win_prob": p_win,
            "agreement": comb["agreement"],
            "components": weighted,
            "calibration_evidence": cal["curve"]["evidence"],
            "regime": regime,
        }
        sig["rationale"] = rationale(tk, regime, weighted, comb, p_win, cal["curve"]["evidence"], regime_confidence)
        out.append(sig)
    return out


def rationale(ticker: str, regime: str, comps: List[dict], comb: dict, p_win: float,
              evidence: float, regime_confidence: Optional[float] = None) -> str:
    """Why this bet: regime, each source's view and trust, the combination, the confidence."""
    rc = f" ({regime_confidence:.0%})" if isinstance(regime_confidence, (int, float)) else ""
    parts = []
    for c in comps:
        if c["weight"] > 0:
            trust = f"IC {c['ic_post']:+.3f}, n_eff {c['n_eff']:.0f}"
        elif not c.get("tradable", True):
            trust = f"status {c['status']}, not tradable in this mode"
        else:
            trust = f"no proven skill (IC {c['ic_post']:+.3f})"
        parts.append(f"{c['source']} {c['score']:+.2f} [{trust}]")
    return (f"{regime}{rc} regime. {ticker}: " + "; ".join(parts)
            + f" → combined {comb['score']:+.2f}, agreement {comb['agreement']:.2f};"
            + f" P(win) {p_win:.3f} calibrated on {evidence:.0f} resolved outcome(s).")
