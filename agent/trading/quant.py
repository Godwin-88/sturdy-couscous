"""The one place GraphAlpha imports the quant engine.

`quant_engine` is the Rust pricing and risk library built from
psychic-invention. There is no silent fallback: without it the agents
cannot size or gate orders, so importing this module fails loudly.
"""

from __future__ import annotations

import math
from typing import Mapping, Optional, Sequence

try:
    from quant_engine import alpha  # noqa: F401  (re-exported: forecast combination, skill, calibration)
    from quant_engine import options  # noqa: F401  (one contract: Greeks, implied volatility, quote tests, costs)
    from quant_engine import portfolio  # noqa: F401  (covariance, causes, groups, turning back)
    from quant_engine import vol  # noqa: F401  (forecast, surface, implied variance, cone)
    from quant_engine.risk import gateway, regime  # noqa: F401  (regime: the state of the market)
except ImportError as exc:  # pragma: no cover - exercised only when missing
    raise ImportError(
        "GraphAlpha needs the quant_engine library (Rust pricing and risk engine). "
        "Build it from Godwin-88/psychic-invention at QUANT_ENGINE_REF (see CLAUDE.md): maturin build --release, then pip install the wheel"
    ) from exc


def _valid(*xs: float) -> bool:
    return all(isinstance(x, (int, float)) and math.isfinite(x) and x > 0 for x in xs)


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
    """Yearly volatility that gives an American option this price on this forward; None if none does.

    The forward carries the dividends: the tree starts at F·e^(−rT)."""
    if not _valid(price, forward, K, T) or not math.isfinite(r):
        return None
    try:
        return options.implied_vol(options.Contract(forward * math.exp(-r * T), K, T, r, "put" if str(right).upper().startswith("P") else "call"), price)
    except ValueError:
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
    "engine_build",
    "engine_version",
    "gateway",
    "implied_forward",
    "implied_vol",
    "incremental_var",
    "options",
    "portfolio_var",
    "regime",
    "size_position",
    "vol",
]
