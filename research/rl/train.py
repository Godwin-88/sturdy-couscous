"""Learning a correction to theory, never a strategy (plan SBR3). Two uses:

  hedge_band    width (x.5 to x3) and centre (at most .3 of theory's half width) of the hedging band
  option_order  first price, number of moves and waiting time of an option order, within the limits of `option_orders.py`

Each learner meets markets drawn at random: volatility 10-60%, what we believe of it off by up to a quarter, tails of 3 to 10 degrees of
freedom, nervous spells, costs of half to three times ours, positions of a tenth to twice the account. In each market a score is divided by
the average size of theory's own, so that no market speaks louder than another. A learner tries the allowed corrections
on its own months (the same path for each) and keeps the one that did best; its worth is measured on markets that no learner has met. Twelve
learners; the rule that leaves is the median of what they found, and it is admitted only through the first gate of the engine
(`learning.gate`): the worst learner better than theory, and the mean by one standard error.

    python -m research.rl.train hedge_band            in the research image; writes the rule as JSON to standard output
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np

from quant_engine import learning

LEARNERS, UNSEEN = 12, 1_000_000                     # seeds from UNSEEN on are for the valuation only
THEORY = {"hedge_band": {"width": 1.0, "centre": 0.0}, "option_order": {"first": 0.0, "moves": 4.0, "wait": 30.0}}
GRID: Dict[str, List[Dict[str, float]]] = {
    "hedge_band": [{"width": w, "centre": c} for w in (0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.15, 1.3, 1.6, 2.0, 3.0) for c in (-0.3, -0.15, 0.0, 0.15, 0.3)],
    "option_order": [{"first": f, "moves": float(m), "wait": float(w)} for f in (0.0, 0.1, 0.2, 0.3, 0.4, 0.5) for m in (2, 3, 4) for w in (10, 15, 20, 30)],
}
# What the rule must be told when it acts, and the range it was trained in. Outside it the engine answers with theory.
RANGE = {"hedge_band": {"volatility": [0.10, 0.60], "cost": [0.0005, 0.003], "exposure": [0.1, 2.0], "years": [0.0, 31 / 365], "sold": [1.0, 1.0]},
         "option_order": {"half_spread": [0.005, 5.0], "contracts": [1.0, 50.0]}}


def market(use: str, rng: np.random.Generator) -> Dict[str, float]:
    log = lambda a, b: float(math.exp(rng.uniform(math.log(a), math.log(b))))
    if use == "option_order":
        return {"rate": log(0.003, 0.1), "fade": float(rng.uniform(0.5, 4.0)), "drift": float(rng.uniform(0.0, 0.6)), "wander": log(0.1, 1.5)}
    believed = float(rng.uniform(0.10, 0.60))
    return {"vol": believed, "nervous": float(rng.uniform(0.8, 1.25) * rng.uniform(1.0, 1.8)), "enter": float(rng.uniform(0.005, 0.1)), "leave": float(rng.uniform(0.03, 0.2)),
            "freedom": float(rng.uniform(3.0, 10.0)), "cost": log(0.0005, 0.003), "risk_aversion": 0.1 * log(0.1, 2.0)}


def scores(use: str, seed: int, markets: int, months: int, actions: Sequence[Dict[str, float]]) -> np.ndarray:
    """(markets, actions): mean score over the months of each market, in units of the average size of theory's. Action 0 must be theory."""
    out, ask = [], learning.hedge_scores if use == "hedge_band" else learning.order_scores
    for m in range(markets):
        v = np.array(ask(market(use, np.random.default_rng([seed, m])), list(actions), (seed * 1_000 + m) * 1_000_000, months))
        out.append(v.mean(0) / np.abs(v[:, 0]).mean())
    return np.array(out)


def learn(use: str, seed: int, markets: int, months: int) -> Dict[str, float]:
    acts = [THEORY[use], *GRID[use]]
    return acts[int(scores(use, seed, markets, months, acts).mean(0).argmax())]


def examine(use: str, found: Sequence[Dict[str, float]], markets: int, months: int, seed: int = UNSEEN) -> Tuple[np.ndarray, np.ndarray]:
    """Score of each learner and of theory, each on unseen markets of its own."""
    got = [scores(use, seed + i, markets, months, [THEORY[use], f]).mean(0) for i, f in enumerate(found)]
    return np.array([g[1] for g in got]), np.array([g[0] for g in got])


def middle(use: str, found: Sequence[Dict[str, float]]) -> Dict[str, float]:
    """The median learner in every number; a whole number of moves."""
    m = {k: float(np.median([f[k] for f in found])) for k in THEORY[use]}
    return {**m, "moves": float(math.ceil(m["moves"]))} if "moves" in m else m


def train(use: str, markets: int = 200, months: int = 250, unseen: int = 200, tell=lambda s: None) -> Dict[str, Any]:
    """The rule with its card. `markets` x `months` simulated months for each learner, at least 5,000."""
    found = []
    for s in range(LEARNERS):
        found.append(learn(use, s + 1, markets, months))
        tell(f"learner {s + 1}: {found[-1]}")
    own, theory = examine(use, found, unseen, months)
    gate = learning.gate({"gate": "simulator", "scores": own.tolist(), "theory": theory.tolist(), "months": markets * months})
    rule = {"use": use, "correction": middle(use, found), "range": RANGE[use]}
    learning.act(rule, {})                                                       # raises if the rule goes beyond what it may do
    return {"rule": rule, "fingerprint": hashlib.sha256(json.dumps(rule, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
            "card": {"learners": found, "scores": own.tolist(), "theory": theory.tolist(), "months": markets * months, "gate": gate}}


if __name__ == "__main__":
    import sys
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("use", choices=sorted(GRID))
    p.add_argument("--markets", type=int, default=200)
    p.add_argument("--months", type=int, default=250)
    a = p.parse_args()
    print(json.dumps(train(a.use, a.markets, a.months, tell=lambda s: print(s, file=sys.stderr, flush=True))))
