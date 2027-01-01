"""A practice world for agents that learn, with the interface `reset` / `step` (plan SBR2, T183).

One sold call is hedged with its share, once a day, to expiry. The world is made to be honest in four ways. It varies:
volatility 10-60%, daily moves with tails of 3 to 10 degrees of freedom, jumps, costs of half to three times ours, orders
that come a day late or are filled in part. Its randomness is drawn at `reset`, so the same seed is the same path whatever
the agent does. For the simple world the exact optimum is known (`learning.hedge_yardstick`) and stands beside every score.
And it closes when real fills no longer cost what it charges (`open_for_training`).

Reward of a step: change of net value after cost less (γ/2)·change² (SBR1). All prices, deltas and bands are the engine's.
Real prices may be used in place of drawn ones, but never those of the last two years: those are for the examination."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from quant_engine import learning, pricing

DAY = 1 / 252
UNSEEN_YEARS = 2
CALM = 1e-9


class Closed(RuntimeError):
    """Training may not go on. The text says why."""


@dataclass(frozen=True)
class World:
    spot: float = 100.0
    strike: float = 100.0
    vol: float = 0.20                       # of the market, a year; the option is valued at it
    believed: Optional[float] = None        # by the rules, the market's own if left out
    cost: float = 0.001                     # one way, of the value traded
    risk_aversion: float = 0.1              # γ for one option on one share; 10/equity of a book of $100
    steps: int = 21
    freedom: Optional[float] = None         # of Student's t; None: normal
    jumps: float = 0.0                      # a year, on average
    jump_size: float = 0.0                  # standard deviation of one, in log price
    late: float = 0.0                       # chance that an order is filled a day later
    partial: float = 1.0                    # the least share of an order that is filled

    def simple(self) -> bool:
        return self.freedom is None and not self.jumps and not self.late and self.partial == 1.0


def draw(rng: np.random.Generator, base: World = World()) -> World:
    """One world of the many."""
    vol = float(rng.uniform(0.10, 0.60))
    return replace(base, vol=vol, believed=float(vol * rng.uniform(0.8, 1.25)), freedom=float(rng.uniform(3.0, 10.0)), cost=float(base.cost * math.exp(rng.uniform(math.log(0.5), math.log(3.0)))),
                   jumps=float(rng.uniform(0.0, 6.0)), jump_size=float(rng.uniform(0.0, 0.08)), late=float(rng.uniform(0.0, 0.2)), partial=float(rng.uniform(0.5, 1.0)))


def value(w: World, spot: np.ndarray, left: int, vol: Optional[float] = None) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(price, delta, gamma) of the call at many spots. The engine prices many strikes at one spot, and a call is homogeneous
    of degree one: C(S, K) = (S/S₀)·C(S₀, K·S₀/S) (Merton 1973, theorem 9), so the answer is exact."""
    if left <= 0:
        return np.maximum(spot - w.strike, 0.0), (spot > w.strike).astype(float), np.zeros_like(spot)
    k, v, t = list(w.strike * w.spot / spot), float(vol or w.vol), left * DAY
    c = np.asarray(pricing.price_calls_batch(w.spot, k, t, 0.0, v), float) * spot / w.spot
    g = pricing.calculate_bs_call_greeks_batch(w.spot, k, t, 0.0, v)
    return c, np.array([x.delta for x in g]), np.array([x.gamma for x in g]) * w.spot / spot


class Env:
    """`reset(seed)` gives the first state, `step(target)` the next one, the rewards and whether it is over. `paths` worlds of
    the same kind run side by side; every entry of a state is an array with one number for each."""

    def __init__(self, world: World = World(), vary: bool = False, returns: Optional[Sequence[float]] = None):
        self.base, self.vary, self.real = world, vary, None if returns is None else np.asarray(returns, float)
        if self.real is not None and len(self.real) < world.steps:
            raise ValueError("too few real days for one episode")
        self.done = True

    def reset(self, seed: int, paths: int = 1) -> Dict[str, Any]:
        prices, fills = (np.random.default_rng([seed, i]) for i in (1, 2))      # the two never disturb each other
        self.world = w = draw(np.random.default_rng([seed, 0]), self.base) if self.vary else self.base
        shape = (w.steps, paths)
        if self.real is not None:
            at = prices.integers(0, len(self.real) - w.steps + 1, paths)
            self.moves = np.stack([self.real[a:a + w.steps] for a in at], axis=1)
        else:
            sd = w.vol * math.sqrt(DAY)
            z = prices.standard_normal(shape) if w.freedom is None else prices.standard_t(w.freedom, shape) * math.sqrt((w.freedom - 2) / w.freedom)
            self.moves = np.minimum(np.maximum(sd * z, -0.7), 0.7) - 0.5 * sd * sd
            if w.jumps:
                hit = prices.random(shape) < 1 - math.exp(-w.jumps * DAY)
                self.moves += hit * prices.normal(0.0, w.jump_size, shape)
        self.is_late = fills.random(shape) < w.late
        self.share = fills.uniform(w.partial, 1.0, shape)
        self.n, self.spot, self.held, self.waiting, self.done = 0, np.full(paths, w.spot), np.zeros(paths), np.zeros(paths), False
        self.value = value(w, self.spot, w.steps)[0]
        return self.state()

    def state(self) -> Dict[str, Any]:
        w = self.world
        _, delta, gamma = value(w, self.spot, w.steps - self.n, w.believed)
        return {"left": w.steps - self.n, "spot": self.spot.copy(), "held": self.held.copy(), "delta": delta, "gamma": gamma, "cost": w.cost}

    def step(self, target) -> Tuple[Dict[str, Any], np.ndarray, bool, Dict[str, Any]]:
        if self.done:
            raise RuntimeError("the episode is over: call reset")
        w, i = self.world, self.n
        want = np.minimum(np.maximum(np.broadcast_to(np.asarray(target, float), self.held.shape), 0.0), 1.0) - self.held
        if not np.isfinite(want).all():
            raise ValueError("a target must be a number from 0 to 1")
        traded = self.waiting + np.where(self.is_late[i], 0.0, want * self.share[i])
        self.waiting = np.where(self.is_late[i], want * self.share[i], 0.0)
        cost = w.cost * self.spot * np.abs(traded)
        self.held = self.held + traded
        before, self.spot, self.n = self.spot, self.spot * np.exp(self.moves[i]), i + 1
        now = value(w, self.spot, w.steps - self.n)[0]
        change = self.held * (self.spot - before) - (now - self.value) - cost
        self.value, self.done = now, self.n == w.steps
        reward = change - 0.5 * w.risk_aversion * change * change
        return self.state(), reward, self.done, {"traded": traded, "cost": cost, "change": change}


# ── the rules that a learner must beat ───────────────────────────────────────
def no_hedge(s: Dict[str, Any], w: World) -> np.ndarray:
    return np.zeros_like(s["spot"])


def full_delta(s: Dict[str, Any], w: World) -> np.ndarray:
    return s["delta"]


def band(s: Dict[str, Any], w: World) -> np.ndarray:
    """Nothing inside the band around the delta, and only to its edge outside (Whalley & Wilmott 1997)."""
    b = np.array([learning.hedge_band(float(x), float(g), w.cost, w.risk_aversion) if g > CALM else 0.0 for x, g in zip(s["spot"], s["gamma"])])
    return np.minimum(np.maximum(s["held"], np.maximum(s["delta"] - b, 0.0)), np.minimum(s["delta"] + b, 1.0))


def score(env: Env, policy, seed: int, paths: int = 2000) -> Dict[str, Any]:
    """Mean reward of an episode, its standard error, and the exact optimum where there is one."""
    s, total, done = env.reset(seed, paths), np.zeros(paths), False
    while not done:
        s, r, done, _ = env.step(policy(s, env.world))
        total += r
    w = env.world
    exact = learning.hedge_yardstick({k: v for k, v in asdict(w).items() if k in ("spot", "strike", "vol", "believed", "cost", "risk_aversion", "steps") and v is not None}) if w.simple() and env.real is None else None
    return {"mean": float(total.mean()), "error": float(total.std(ddof=1) / math.sqrt(paths)) if paths > 1 else None, "exact": exact}


# ── real prices and real fills ───────────────────────────────────────────────
def last_training_day(today: date) -> date:
    return today - timedelta(days=int(365.25 * UNSEEN_YEARS) + 1)


def history(name: str, today: date) -> List[float]:
    """Daily log returns of a name that may be trained on: none of the last two years."""
    from agent.trading import prices, vol
    f = prices.load([name], vol.START, last_training_day(today), fetch=False).get(name)
    if f is None or len(f) < 252:
        raise Closed(f"{name} has under a year of prices before {last_training_day(today)}")
    return [float(x) for x in np.diff(np.log(f["Close"].to_numpy(float)))]


def open_for_training() -> str:
    """Raises `Closed` when the fills of the last twenty sessions do not cost what the model says (CR3)."""
    from common.db import connect

    from .replay_day import fills_agree
    with connect() as conn:
        ok, says = fills_agree(conn)
    if not ok:
        raise Closed(f"training stops until the cost model is right again: {says}")
    return says


__all__ = ["Closed", "Env", "World", "band", "draw", "full_delta", "history", "last_training_day", "no_hedge", "open_for_training", "score"]
