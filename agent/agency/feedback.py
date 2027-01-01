"""Write learned skill back onto the knowledge graph.

The regime → strategy link (`(:Strategy)-[:ACTIVATED_BY]->(:Regime)`) carries
the strategy's measured information coefficient in that regime, so the graph the
agents and the chat reason over reflects what has worked, and the regime agent
stops activating a strategy once there is enough evidence that it loses in that
regime (`skill_n_eff ≥ AGENCY_KG_MIN_N_EFF` and `skill_ic < 0`).

Postgres stays the source of truth; a failed graph write is logged, never fatal.
"""

from __future__ import annotations

from typing import Mapping

from loguru import logger

UPDATE = """
MATCH (s:Strategy {name: $strategy})-[e:ACTIVATED_BY]->(r:Regime {name: $regime})
SET e.skill_ic = $ic, e.skill_n_eff = $n_eff, e.skill_se = $se, e.skill_updated = $at
"""


def write_skills(db, regime: str, skills: Mapping[str, dict], at: str) -> int:
    n = 0
    for strategy, sk in skills.items():
        if strategy in ("ensemble", "news_sentiment", "llm_sentiment"):
            continue
        for state, s in (sk.get("states") or {regime: sk}).items():     # each state's own skill, never their mean
            try:
                db.execute(UPDATE, {"strategy": strategy, "regime": state, "ic": float(s["ic_post"]),
                                    "n_eff": float(s["n_eff"]), "se": float(min(s["se"], 1e9)), "at": at})
                n += 1
            except Exception as e:  # graph is a mirror; Postgres holds the record
                logger.warning(f"KG skill write failed for {strategy}/{state}: {e}")
    return n
