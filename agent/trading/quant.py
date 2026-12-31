"""The one place GraphAlpha imports the quant engine.

`quant_engine` is the Rust pricing and risk library built from
psychic-invention. There is no silent fallback: without it the agents
cannot size or gate orders, so importing this module fails loudly.
"""

from __future__ import annotations

import math
from typing import Mapping, Optional, Sequence

try:
    from quant_engine import pricing as _pricing
    from quant_engine import alpha  # noqa: F401  (re-exported: forecast combination, skill, calibration)
    from quant_engine.risk import gateway
    from quant_engine.vol import ImpliedVolError, implied_vol_bs as _implied_vol
except ImportError as exc:  # pragma: no cover - exercised only when missing
    raise ImportError(
        "GraphAlpha needs the quant_engine library (Rust pricing and risk engine). "
        "Build it from Godwin-88/psychic-invention at QUANT_ENGINE_REF (see CLAUDE.md): maturin build --release, then pip install the wheel"
    ) from exc

ZERO_GREEKS = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0, "rho": 0.0}


def _valid(*xs: float) -> bool:
    return all(isinstance(x, (int, float)) and math.isfinite(x) and x > 0 for x in xs)


def bsm_greeks(
    S: float,
    K: float,
    T: float,
    sigma: float,
    r: float,
    q: float = 0.0,
    right: str = "C",
) -> dict:
    """Black-Scholes-Merton Greeks with dividend yield `q`.

    Units: delta per $1, gamma per $1², theta per calendar day, vega per vol
    point, rho per 1% rate move. Invalid inputs give zeros, never an error.
    """
    if not _valid(S, K, T, sigma) or not math.isfinite(r) or not math.isfinite(q):
        return dict(ZERO_GREEKS)
    fn = _pricing.calculate_bs_put_greeks if str(right).upper().startswith("P") else _pricing.calculate_bs_call_greeks
    try:
        g = fn(float(S), float(K), float(T), float(r), float(sigma), float(q))
    except (ValueError, RuntimeError):
        return dict(ZERO_GREEKS)
    return {"delta": g.delta, "gamma": g.gamma, "theta": g.theta, "vega": g.vega, "rho": g.rho}


def american(
    S: float, K: float, T: float, sigma: float, r: float, q: float = 0.0, right: str = "P", steps: int = 501
) -> dict:
    """American option price, delta, gamma and early-exercise premium (Rust binomial lattice).

    Invalid inputs give zeros, never an error.
    """
    out = {"price": 0.0, "delta": 0.0, "gamma": 0.0, "early_exercise_premium": 0.0}
    if not _valid(S, K, T, sigma) or not math.isfinite(r) or not math.isfinite(q):
        return out
    is_call = not str(right).upper().startswith("P")
    try:
        price, delta, gamma, premium = _pricing.price_american(
            float(S), float(K), float(T), float(r), float(sigma), float(q), is_call, steps
        )
    except (ValueError, RuntimeError):
        return out
    return {"price": price, "delta": delta, "gamma": gamma, "early_exercise_premium": premium}


def implied_forward(calls: Mapping[float, float], puts: Mapping[float, float], spot: float, r: float, T: float) -> Optional[float]:
    """Forward price from put-call parity, F = K + e^(rT)(C - P) (Hull ch. 11, 18): dividends need no guess.

    The median over strikes within 5% of the spot, so one stale quote cannot move it. American quotes
    near the money carry little early-exercise value; None with fewer than three pairs.
    """
    if not _valid(spot, T) or not math.isfinite(r):
        return None
    fs = sorted(k + math.exp(r * T) * (calls[k] - puts[k]) for k in calls.keys() & puts.keys() if abs(k / spot - 1) <= 0.05)
    if len(fs) < 3:
        return None
    m = len(fs) // 2
    return fs[m] if len(fs) % 2 else (fs[m - 1] + fs[m]) / 2


def implied_vol(price: float, forward: float, K: float, T: float, r: float, right: str = "C") -> Optional[float]:
    """Yearly volatility that gives this price on this forward (engine root search); None if no volatility does."""
    if not _valid(price, forward, K, T) or not math.isfinite(r):
        return None
    try:
        return _implied_vol(price, forward * math.exp(-r * T), K, r, T, "put" if str(right).upper().startswith("P") else "call")
    except (ImpliedVolError, ValueError, RuntimeError):
        return None


def size_position(score: float, nav: float, price: float, risk_weight: Optional[float] = None, **params):
    """Fractional-Kelly size for a signal score (Rust)."""
    return gateway.size_position(score, nav, price, risk_weight, **params)


def portfolio_var(
    exposures: Mapping[str, float],
    returns: Optional[Mapping[str, Sequence[float]]] = None,
    fallback_daily_vol: float = 0.03,
    confidence: float = 0.99,
) -> float:
    """1-day delta-normal VaR of $ exposures, covariance from daily returns (Rust)."""
    return gateway.portfolio_var(exposures, returns, fallback_daily_vol, confidence)


def incremental_var(
    exposures: Mapping[str, float],
    trade: Mapping[str, float],
    returns: Optional[Mapping[str, Sequence[float]]] = None,
    fallback_daily_vol: float = 0.03,
    confidence: float = 0.99,
) -> float:
    """VaR(book + trade) − VaR(book) (Rust)."""
    return gateway.incremental_var(exposures, trade, returns, fallback_daily_vol, confidence)


def engine_version() -> str:
    import quant_engine

    return getattr(quant_engine, "__version__", "unknown")


def engine_build() -> str:
    """The commit the engine of this container was built from (written by the Dockerfile)."""
    try:
        with open("/etc/quant_engine_ref") as f:
            return f.read().strip()[:12]
    except OSError:
        return "unknown"


__all__ = [
    "american",
    "bsm_greeks",
    "engine_build",
    "engine_version",
    "gateway",
    "incremental_var",
    "portfolio_var",
    "size_position",
]
