"""One bet per instrument from many signal sources.

Pure: the same inputs give the same ensemble, and every input is in the output,
so a sized order can be explained and replayed.

Per instrument:
  1. components = one (source, score, weight) per source that scored it; weight is the
     source's posterior IC in this regime (its record in the other regimes is the prior,
     itself shrunk towards no skill), and 0 until P(IC > 0) reaches MIN_SKILL_PROB or
     while the source's status is not tradable in this mode;
  2. Rust `alpha.combine` → skill-weighted score and agreement (Bates & Granger 1969);
  3. the evidence behind the bet: the weighted sources' edge per bet, drift removed.
     The sizer turns it into a confidence and a Kelly fraction net of costs
     (Rust `alpha.edge`). Without evidence there is no bet.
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


def skill_for(evidence: Optional[Mapping[str, Any]]) -> dict:
    """Skill of a source from `store.evidence` (None = no history): in the current regime, or, when the state of the
    market is a probability, the mean over the states weighted with it (plan MAR1). `states`: the skill in each."""
    alpha = _quant().alpha
    ev = evidence or {}

    def posterior(e: Optional[Mapping[str, Any]], prior_ic: float) -> dict:
        e = e or {}
        return alpha.skill_weight(e.get("estimate", 0.0), e.get("n_eff", 0.0), prior_ic,
                                  config.PRIOR_N, config.MIN_SKILL_PROB)

    def pooled(e: Mapping[str, Any]) -> dict:
        return posterior(e.get("regime"), posterior(e.get("other"), 0.0)["ic_post"])

    each = {s["name"]: (s["p"], pooled(s)) for s in ev.get("states") or []}
    total = sum(p for p, _ in each.values())
    if total > 0:
        first = next(iter(each.values()))[1]
        skill = {k: sum(p * s[k] for p, s in each.values()) / total if isinstance(v, (int, float)) and not isinstance(v, bool) else v
                 for k, v in first.items()}
    else:
        skill = pooled(ev)
    skill["states"] = {name: dict(s) for name, (_, s) in each.items()}
    tail = ev.get("tail") or {}
    if tail.get("applies") and not (tail.get("mean") or 0.0) > 0:
        # Rare large losses eat the whole average profit, or cannot be measured: no trade.
        skill["weight"] = 0.0
    return skill


def bet_evidence(components: Iterable[Mapping[str, Any]], score: float,
                 evidence: Mapping[str, Mapping[str, Any]]) -> dict:
    """What the record says about a bet in the direction of `score`.

    `z_bar` is the skill-weighted mean of the sources' edge per bet (a source that points
    the other way counts against it); `n` is the *smallest* effective sample among them,
    so a bet is never trusted more than its least-tested source.
    """
    used = [c for c in components if c["weight"] > 0]
    if not used or score == 0:
        return {"n": 0.0, "z_bar": 0.0}
    timing = [(c, evidence[c["source"]]["timing"]) for c in used]
    total = sum(c["weight"] for c in used)
    z = sum(c["weight"] * t["estimate"] * (1.0 if c["score"] * score > 0 else -1.0) for c, t in timing) / total
    return {"n": min(t["n_eff"] for _, t in timing), "z_bar": z}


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
    evidence: Mapping[str, Mapping[str, Any]],
    statuses: Mapping[str, str],
    mode: str = "paper",
    news_sentiment: Optional[Mapping[str, float]] = None,
    regime_confidence: Optional[float] = None,
    state_weights: Optional[Mapping[str, float]] = None,
    sizes: Optional[Mapping[str, float]] = None,
) -> List[Dict[str, Any]]:
    """Ensemble signals (one per ticker) ready for RiskAgent sizing.

    `state_weights`: how far each strategy takes part, the probability of the states it is made for. It moves
    weight between sources; it does not change the size of a bet. `sizes`: what the loss plan of a source leaves of
    its size (.5 when halved); a bet shrinks by the share that such sources have in it (plan TUR4)."""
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
                skills[src] = skill_for(evidence.get(src))
            status = statuses.get(src, config.DEFAULT_STATUS)
            w = skills[src]["weight"] * (state_weights or {}).get(src, 1.0) if status in allowed else 0.0
            weighted.append({"source": src, "score": z, "weight": w, "status": status,
                             "tradable": status in allowed,
                             "ic_post": skills[src]["ic_post"], "n_eff": skills[src]["n_eff"],
                             "prob_skill": skills[src]["prob_positive"]})
        comb = alpha.combine(weighted)
        score = comb["score"]
        if abs(score) < config.ENTRY_THRESHOLD:
            direction = "hold"
        else:
            direction = "buy" if score > 0 else "sell"
        ev = bet_evidence(weighted, score, evidence)
        # P(win) does not depend on cost or volatility; the sizer adds those.
        p_win = alpha.edge(ev["n"], ev["z_bar"], 1.0, 0.0, config.EDGE_SPREAD)["win_prob"]
        base = dict(template[tk])
        sig = {
            **base,
            "strategy": "ensemble",
            "score": score,
            "direction": direction,
            "win_prob": p_win,
            "agreement": comb["agreement"],
            "components": weighted,
            "evidence": ev,
            "regime": regime,
        }
        total = sum(c["weight"] for c in weighted)
        held_back = {c["source"]: sizes[c["source"]] for c in weighted if c["weight"] > 0 and c["source"] in (sizes or {})}
        if held_back:
            sig["risk_weight"] = sum(c["weight"] * held_back.get(c["source"], 1.0) for c in weighted) / total
        sig["rationale"] = rationale(tk, regime, weighted, comb, p_win, ev["n"], regime_confidence)
        if held_back:
            sig["rationale"] += f" Size {sig['risk_weight']:.0%} of the usual: the loss plan holds back {', '.join(sorted(held_back))}."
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
            trust = f"no proven skill (P {c.get('prob_skill', 0.5):.0%}, needs {config.MIN_SKILL_PROB:.0%})"
        parts.append(f"{c['source']} {c['score']:+.2f} [{trust}]")
    return (f"{regime}{rc} regime. {ticker}: " + "; ".join(parts)
            + f" → combined {comb['score']:+.2f}, agreement {comb['agreement']:.2f};"
            + f" P(win) {p_win:.3f} on {evidence:.0f} independent past bet(s).")
