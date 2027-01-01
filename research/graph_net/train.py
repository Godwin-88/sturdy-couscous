"""Does a graph network forecast better than simpler ways (plan GDR6)? Two targets: the log variance of the next 21 days, and the return of
the next 5 days less market and sector, in units of its own volatility. Each rung must beat the one below it by one standard error on
years that come after those it learned from, with 21 days left out in between:

    own past -> with the market -> with the neighbours, linear -> the network -> the network with a memory

and the network must beat itself on links drawn at random and on the links of the first year kept for ever. Then the engine writes the card
(`promotion.admit`) and decides. Every trial counts. Refused is the expected answer while links come from prices alone: dated links of other
kinds (`graph_edges`) exist only since this platform collects them, and a past without them is not invented.

    python -m research.graph_net.train [--keep] [--names 50] [--first 2010-01-04]        in the research image, reading the price store
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date, timedelta
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import numpy as np

from .net import WEEKS, agrees, export, fingerprint, fit, predict

SOURCES = {"variance": "model:graph_net_variance", "return": "model:graph_net_return"}
HORIZON = {"variance": 21, "return": 5}
STEP, GAP, FOLDS, SEEDS = 5, 21, 3, 5
RUNGS = ("own", "market", "linear", "net", "memory")


def rows(t: Mapping[str, Any], sigma: np.ndarray, left: np.ndarray) -> Dict[str, Any]:
    """Weekly pictures from `breadth.table`: inputs and targets of each name, and the links of that week. `left`: (days, names) returns
    less market and sector, `sigma` their volatility over 5 days; both NaN where unknown."""
    r = np.array([[np.nan if x is None else x for x in v] for v in t["ask"]["returns"]], float).T
    m = np.array([np.nan if x is None else x for x in t["ask"]["market"]], float)
    from agent.trading import edges
    from quant_engine import portfolio
    n, year = r.shape[1], 252
    lv = lambda x, k: np.log(np.maximum(np.nanmean(x[-k:] ** 2, axis=0), 1e-8))
    at = [d for d in range(year, len(r) - GAP - 1, STEP) if np.isfinite(r[d - year + 1:d + GAP + 1]).all() and np.isfinite(m[d - year + 1:d + GAP + 1]).all()]
    x = {"variance": np.zeros((len(at), n, 6)), "return": np.zeros((len(at), n, 3))}
    y = {k: np.zeros((len(at), n)) for k in x}
    links, other, frozen = (np.zeros((len(at), n, n)) for _ in range(3))

    def matrix(pairs: Sequence[tuple]) -> np.ndarray:
        a = np.zeros((n, n))
        for v, u, w in pairs:
            a[v, u] = w
        return a / np.maximum(a.sum(1, keepdims=True), 1e-12)
    first = None
    for i, d in enumerate(at):
        own = [lv(r[:d + 1], k) for k in (5, 22, 66)]
        mkt = [np.full(n, lv(m[:d + 1, None], k)[0]) for k in (5, 22, 66)]
        x["variance"][i] = np.stack(own + mkt, -1)
        z = left[d - year + 1:d + 1] / sigma[d]
        x["return"][i] = np.nan_to_num(np.stack([np.nansum(z[-k:], axis=0) / math.sqrt(k) for k in (5, 22, 231)], -1))
        y["variance"][i] = np.log(np.maximum((r[d + 1:d + 1 + GAP] ** 2).mean(0), 1e-8))
        y["return"][i] = np.clip(np.nan_to_num(np.nansum(left[d + 1:d + 6], axis=0) / sigma[d]), -6, 6)
        pairs = [(int(e.a), int(e.b), e.weight) for e in edges.moves_with({str(j): r[d - year + 1:d + 1, j].tolist() for j in range(n)}, m[d - year + 1:d + 1].tolist())]
        pairs += [(b, a, w) for a, b, w in pairs]
        links[i] = matrix(pairs)
        other[i] = matrix(portfolio.random_links(n, pairs, i))
        first = links[i] if first is None else first
        frozen[i] = first
    return {"at": at, "x": x, "y": y, "links": {"links": links, "random": other, "frozen": frozen}}


def ladder(d: Mapping[str, Any], target: str, seeds: int = SEEDS, folds: int = FOLDS, epochs: int = 40) -> Dict[str, Any]:
    """Loss of every rung on the same unseen weeks, each step up with its error, and what the card needs."""
    x, y, at = d["x"][target], d["y"][target], d["at"]
    weeks = len(at)
    parts = np.linspace(weeks * 2 // 5, weeks, folds + 1).astype(int)
    skip = math.ceil(max(GAP, HORIZON[target]) / STEP) + 1
    near = np.einsum("wvu,wuk->wvk", d["links"]["links"], x[..., :3])          # the market is the same for every neighbour
    own = x[..., :3]
    lines = {"own": own, "market": x, "linear": np.concatenate([x, near], -1)}
    past = np.stack([np.stack([x[max(0, w - WEEKS + 1 + k)] for k in range(WEEKS)]) for w in range(weeks)])
    far = lambda a: np.stack([np.stack([a[max(0, w - WEEKS + 1 + k)] for k in range(WEEKS)]) for w in range(weeks)])
    guess: Dict[str, np.ndarray] = {k: np.full_like(y, np.nan) for k in (*RUNGS, "random", "frozen")}
    made, cards = [], []
    for a, b in zip(parts[:-1], parts[1:]):
        train = np.arange(0, a - skip)
        cut = len(train) * 17 // 20
        learn, check, test = train[:cut - skip], train[cut:], np.arange(a, b)
        for k, v in lines.items():
            z = np.concatenate([np.ones((*y.shape, 1)), v], -1)
            w = np.linalg.lstsq(z[train].reshape(-1, z.shape[-1]), y[train].ravel(), rcond=None)[0]
            guess[k][test] = z[test] @ w
        inside = None
        for k in ("net", "random", "frozen", "memory"):
            seen = d["links"][k if k in ("random", "frozen") else "links"]
            X, L = (past, {"near": far(seen)}) if k == "memory" else (x[:, None], {"near": seen[:, None]})
            nets = [fit(X, L, y, learn, check, s, memory=k == "memory", epochs=epochs) for s in range(seeds)]
            guess[k][test] = predict(nets, X, L, test)
            print(f"{target}: weeks {a} to {b}, {k} done", file=sys.stderr, flush=True)
            if k == "memory":
                made = [(n, agrees(n, X, L, int(test[-1]))) for n in nets]
                inside = predict(nets, X, L, train)
        cards.append({"train": train, "test": test, "inside": inside})
    seen = np.isfinite(guess["memory"]).all(1)
    # QLIKE for a variance (Patton 2011), squared error for a return; each week one figure.
    loss = lambda p: (np.exp(y[seen] - p[seen]) - (y[seen] - p[seen]) - 1).mean(1) if target == "variance" else ((y[seen] - p[seen]) ** 2).mean(1)
    each = {k: loss(v) for k, v in guess.items()}
    overlap = math.ceil(HORIZON[target] / STEP)

    def step(a: str, b: str) -> Dict[str, Any]:
        """How much lower the loss of b is than that of a, with an error that allows for outcomes that overlap (Newey and West 1987)."""
        g = each[a] - each[b]
        c = g - g.mean()
        v = (c @ c + 2 * sum((1 - k / (overlap + 1)) * (c[k:] @ c[:-k]) for k in range(1, overlap + 1))) / len(g) ** 2
        e = float(math.sqrt(max(v, 0.0)))
        return {"over": a, "of": b, "gain": float(g.mean()), "error": e, "passed": bool(g.mean() > e)}
    rungs = [k for k in RUNGS if k != "market" or x.shape[-1] > 3]          # market and sector are already out of a return
    steps = [step(a, b) for a, b in [*zip(rungs[:-1], rungs[1:]), ("random", "memory"), ("frozen", "memory")]]
    top = {"target": target, "loss": {k: float(v.mean()) for k, v in each.items()}, "steps": steps, "weeks": int(seen.sum()), "names": y.shape[1], "passed": all(s["passed"] for s in steps)}
    n, width = y.shape[1], lines["linear"].shape[-1]
    span = lambda w: (int(w[0]) * n, (int(w[-1]) + 1) * n)
    request = {"inputs": lines["linear"].reshape(-1, width).tolist(), "outcome": y.ravel().tolist(), "session": np.repeat(at, n).tolist(), "horizon": HORIZON[target],
               "folds": [{"train": span(c["train"]), "test": span(c["test"]), "inside": c["inside"].ravel().tolist(), "outside": guess["memory"][c["test"]].ravel().tolist()} for c in cards]}
    nets = [export(n) for n, _ in made]
    return {"ladder": top, "request": request, "nets": nets, "fingerprint": fingerprint(nets), "differs": max(x for _, x in made)}


def load(names: int, first: date) -> Tuple[Dict[str, Any], List[str]]:
    """Real prices of today's largest names that existed at the start. That flatters every rung alike; it can rule a model out, never in."""
    from agent.trading import breadth, market, register
    from agent.trading.quant import alpha
    from common import clock
    from common.db import connect
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT symbol FROM assets WHERE class = 'stock' AND currency = 'USD' AND tradable IS NOT FALSE AND dollar_volume IS NOT NULL ORDER BY dollar_volume DESC, symbol LIMIT %s", (names * 2,))
        asked = [r[0] for r in cur.fetchall()]
    sectors = register.sectors(asked)
    funds = sorted({f for s in asked if (f := market.SECTOR_FUND.get(sectors.get(s) or ""))})
    frames = breadth._loaded([market.MARKET, *funds, *asked], first - timedelta(days=800), clock.now())
    old = [s for s in asked if s in frames and frames[s].index[0] <= first - timedelta(days=380)][:names]
    t = breadth.table(frames, old, sectors)
    left, sigma = (np.full((len(t["days"]), len(old)), np.nan) for _ in range(2))
    for d in alpha.behaviour(**t["ask"], start=breadth.WINDOW - 1, horizon=breadth.HORIZON):
        for r in d["rows"]:
            left[d["day"], r["name"]], sigma[d["day"], r["name"]] = r["left"], r["sigma"]
    sigma[~np.isfinite(sigma) | (sigma <= 0)] = np.nan
    sigma = np.where(np.isfinite(sigma), sigma, np.nanmedian(sigma))
    return rows(t, sigma, left), old


def keep(got: Mapping[str, Any], names: Sequence[str], first: date) -> Dict[str, Any]:
    """Count the trial and let the engine judge. A model that lost on the ladder is refused whatever its card says."""
    from agent.agency import promotion
    from common import clock
    from common.db import connect
    source = SOURCES[got["ladder"]["target"]]
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO trial_log (family, params, first_day, last_day, days) VALUES (%s, %s, %s, %s, %s)",
                        (source, json.dumps({"names": len(names), "seeds": SEEDS, "fingerprint": got["fingerprint"]}), first, clock.utc().date(), got["ladder"]["weeks"] * STEP))
        return promotion.admit(conn, source, got["request"], ladder=got["ladder"], weights={"nets": got["nets"], "fingerprint": got["fingerprint"], "names": list(names)})


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--keep", action="store_true")
    p.add_argument("--names", type=int, default=50)
    p.add_argument("--first", type=date.fromisoformat, default=date(2010, 1, 4))
    q = p.parse_args()
    d, names = load(q.names, q.first)
    for target in SOURCES:
        got = ladder(d, target)
        print(json.dumps({**got["ladder"], "engine_differs": got["differs"], "fingerprint": got["fingerprint"][:12]}), flush=True)
        if q.keep:
            c = keep(got, names, q.first)
            print("admitted" if c["admitted"] else "refused: " + "; ".join(c["why"]), flush=True)


if __name__ == "__main__":
    main()
