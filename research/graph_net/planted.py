"""Can this network find what is there, and only that (plan 28.4, second table)? 52 names, 880 weeks, 6 neighbours each. An outcome is .4 of the
own input and .35 of an effect of the neighbours (each of standard deviation 1) in noise of standard deviation 1, so that the best possible
share explained is .138 without a planted effect and .220 with one.

    python -m research.graph_net.planted            about a minute
"""

from __future__ import annotations

import json
import sys
from typing import Dict, List

import numpy as np

from .net import fit, predict

NODES, WEEKS, NEAR, INPUTS, OWN, EFFECT = 52, 880, 6, 3, 0.4, 0.35
PLANTED = ("nothing", "average", "worst")
EXPECTED = {"nothing": (.137, .137, .135, .135), "average": (.123, .217, .213, .125), "worst": (.129, .167, .211, .128)}      # own, linear, network, random links


def links(rng: np.random.Generator) -> np.ndarray:
    """(weeks, nodes, nodes): six neighbours for each name, half of them new after a year."""
    a = np.zeros((WEEKS, NODES, NODES))
    near = [rng.choice([u for u in range(NODES) if u != v], NEAR, replace=False) for v in range(NODES)]
    for w in range(WEEKS):
        for v in range(NODES):
            for k in range(NEAR):
                if rng.random() < 0.013:
                    near[v][k] = rng.choice([u for u in range(NODES) if u != v and u not in near[v]])
            a[w, v, near[v]] = 1 / NEAR
    return a


def explained(y: np.ndarray, p: np.ndarray) -> float:
    return float(1 - ((y - p) ** 2).sum() / ((y - y.mean()) ** 2).sum())


def one(kind: str, seed: int = 1, learners: int = 5) -> List[float]:
    rng = np.random.default_rng([seed, PLANTED.index(kind)])
    a, other, x = links(rng), links(rng), rng.standard_normal((WEEKS, NODES, INPUTS))
    near = np.einsum("wvu,wu->wv", a, x[..., 0])
    worst = np.where(a > 0, x[:, None, :, 0], np.inf).min(-1)
    effect = {"nothing": 0 * near, "average": near * NEAR ** 0.5, "worst": (worst - worst.mean()) / worst.std()}[kind]
    y = OWN * x[..., 0] + (EFFECT * effect if kind != "nothing" else 0) + rng.standard_normal((WEEKS, NODES))
    train, check, test = range(0, 560), range(563, 640), range(643, WEEKS)       # three weeks left out in between
    def line(*cols):
        z = np.stack([np.ones_like(y), *[x[..., i] for i in range(INPUTS)], *cols], -1)
        w = np.linalg.lstsq(z[:640].reshape(-1, z.shape[-1]), y[:640].ravel(), rcond=None)[0]
        return explained(y[643:], z[643:] @ w)
    out = [line(), line(*[np.einsum("wvu,wu->wv", a, x[..., i]) for i in range(INPUTS)])]
    for g in (a, other):
        nets = [fit(x[:, None], {"near": g[:, None]}, y, train, check, s) for s in range(learners)]
        out.append(explained(y[643:], predict(nets, x[:, None], {"near": g[:, None]}, test)))
    return out


if __name__ == "__main__":
    kinds = sys.argv[1:] or PLANTED
    got: Dict[str, List[float]] = {}
    for k in kinds:
        got[k] = [round(v, 3) for v in one(k)]
        print(k, got[k], "expected", EXPECTED[k], "within .02:", all(abs(p - q) <= 0.02 for p, q in zip(got[k], EXPECTED[k])), flush=True)
    print(json.dumps(got))
