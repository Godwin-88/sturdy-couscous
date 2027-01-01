"""The graph network in PyTorch, and its export (plan GDR6). The engine (`src/graph/net.rs`) calculates the exported weights; both agree
to 1e-5, which `agrees` checks before anything leaves this folder.

    h_v' = ReLU(W1 h_v + sum over link types of W_type * sum over u of a_uv h_u + b), two layers; then, with a memory, a GRU over 12 weekly
    pictures (Cho et al. 2014); then a line. At most 16 hidden units and 5,000 weights."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np
import torch
from torch import nn

HIDDEN, WEIGHTS, WEEKS, AGREE = 16, 5000, 12, 1e-5


class Net(nn.Module):
    """`x`: (pictures, weeks, nodes, inputs); `links`: {type: (pictures, weeks, nodes, nodes)}, row v holds the weights into v and adds up to 1 or 0."""

    def __init__(self, inputs: int, types: Sequence[str], hidden: int = HIDDEN, memory: bool = False):
        super().__init__()
        if hidden > HIDDEN:
            raise ValueError(f"at most {HIDDEN} hidden units")
        self.types, self.memory = list(types), memory
        self.own = nn.ModuleList([nn.Linear(inputs if i == 0 else hidden, hidden) for i in range(2)])
        self.near = nn.ModuleList([nn.ModuleDict({t: nn.Linear(inputs if i == 0 else hidden, hidden, bias=False) for t in self.types}) for i in range(2)])
        self.gru = nn.GRU(hidden, hidden, batch_first=True) if memory else None
        self.out = nn.Linear(hidden, 1)
        self.register_buffer("mean", torch.zeros(inputs))
        self.register_buffer("sd", torch.ones(inputs))
        n = sum(p.numel() for p in self.parameters())
        if n > WEIGHTS:
            raise ValueError(f"{n} weights; at most {WEIGHTS} are allowed")

    def forward(self, x: torch.Tensor, links: Dict[str, torch.Tensor]) -> torch.Tensor:
        if not self.memory:
            x, links = x[:, -1:], {t: a[:, -1:] for t, a in links.items()}
        h = (x - self.mean) / self.sd
        for own, near in zip(self.own, self.near):
            h = torch.relu(own(h) + sum(near[t](links[t] @ h) for t in self.types))
        b, w, n, k = h.shape
        last = self.gru(h.transpose(1, 2).reshape(b * n, w, k))[0][:, -1].reshape(b, n, k) if self.gru is not None else h[:, -1]
        return self.out(last).squeeze(-1)


def fit(x: np.ndarray, links: Dict[str, np.ndarray], y: np.ndarray, train: Sequence[int], check: Sequence[int], seed: int, memory: bool = False,
        loss: Optional[Callable] = None, epochs: int = 60, batch: int = 32, rate: float = 3e-3, hidden: int = HIDDEN) -> Net:
    """Pictures `train` are learned from, in random order; the weights with the least loss on `check` (later days) are kept. `x`: (pictures, weeks, nodes, inputs)."""
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    loss = loss or (lambda p, t: ((p - t) ** 2).mean())
    net = Net(x.shape[-1], list(links), hidden, memory)
    flat = x[np.asarray(train)][:, -1].reshape(-1, x.shape[-1])
    net.mean.copy_(torch.tensor(flat.mean(0), dtype=torch.float32))
    net.sd.copy_(torch.tensor(np.maximum(flat.std(0), 1e-9), dtype=torch.float32))
    with torch.no_grad():
        net.out.bias.fill_(float(y[np.asarray(train)].mean()))
    X, Y, L = torch.tensor(x, dtype=torch.float32), torch.tensor(y, dtype=torch.float32), {t: torch.tensor(a, dtype=torch.float32) for t, a in links.items()}
    opt = torch.optim.Adam(net.parameters(), lr=rate, weight_decay=1e-5)
    of = lambda i: net(X[i], {t: a[i] for t, a in L.items()})
    best, kept, since = float("inf"), None, 0
    at = torch.as_tensor(np.asarray(check))
    for _ in range(epochs):
        net.train()
        for part in np.array_split(rng.permutation(train), max(1, len(train) // batch)):
            i = torch.as_tensor(part)
            opt.zero_grad()
            loss(of(i), Y[i]).backward()
            nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
        net.eval()
        with torch.no_grad():
            now = float(loss(of(at), Y[at]))
        if now < best - 1e-6:
            best, kept, since = now, {k: v.clone() for k, v in net.state_dict().items()}, 0
        else:
            since += 1
            if since >= 8:
                break
    if kept is None:
        raise RuntimeError("the network learned nothing that is a number")
    net.load_state_dict(kept)
    return net.eval()


def predict(nets: Sequence[Net], x: np.ndarray, links: Dict[str, np.ndarray], which: Sequence[int]) -> np.ndarray:
    """Mean of the learners."""
    i = np.asarray(which)
    with torch.no_grad():
        X, L = torch.tensor(x[i], dtype=torch.float32), {t: torch.tensor(a[i], dtype=torch.float32) for t, a in links.items()}
        return np.mean([n(X, L).numpy() for n in nets], axis=0)


# ── what leaves ──────────────────────────────────────────────────────────────
def export(net: Net) -> Dict[str, Any]:
    """The weights as the engine reads them."""
    m = lambda t: t.detach().double().tolist()
    return {"mean": m(net.mean), "sd": m(net.sd),
            "layers": [{"own": m(o.weight), "links": {t: m(near[t].weight) for t in net.types}, "bias": m(o.bias)} for o, near in zip(net.own, net.near)],
            "memory": None if net.gru is None else {"input": m(net.gru.weight_ih_l0), "state": m(net.gru.weight_hh_l0), "input_bias": m(net.gru.bias_ih_l0), "state_bias": m(net.gru.bias_hh_l0)},
            "out": m(net.out.weight[0]), "out_bias": float(net.out.bias.detach().double()[0])}


def fingerprint(nets: Any) -> str:
    return hashlib.sha256(json.dumps(nets, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def pictures(x: np.ndarray, links: Dict[str, np.ndarray]) -> List[Dict[str, Any]]:
    """One example (weeks, nodes, inputs) as the engine reads it."""
    return [{"inputs": x[w].astype(np.float32).astype(float).tolist(),
             "links": {t: [(int(v), int(u), float(np.float32(a[w, v, u]))) for v, u in zip(*np.nonzero(a[w]))] for t, a in links.items()}} for w in range(len(x))]


def agrees(net: Net, x: np.ndarray, links: Dict[str, np.ndarray], which: int = 0) -> float:
    """Largest difference between PyTorch and the engine on one example; raises above 1e-5."""
    from quant_engine import portfolio
    mine = predict([net], x, links, [which])[0]
    theirs = np.array(portfolio.net_forecast(export(net), pictures(x[which], {t: a[which] for t, a in links.items()})))
    worst = float(np.abs(mine - theirs).max())
    if worst > AGREE:
        raise RuntimeError(f"PyTorch and the engine differ by {worst:.1e}; the weights may not leave")
    return worst
