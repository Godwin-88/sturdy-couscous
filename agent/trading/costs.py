"""What one trade costs. The only schedule: sizing, scored forecasts, paper fills and backtests all ask here (plan SR4).

    shares, crypto   half the spread + k·σ_d·√(Q/ADV) + fee, each side (Rust `risk::costs`)
    event contracts  buy at the ask, and a fixed amount per contract; they are held to their end
    options          buy at the ask, sell at the bid, and a fee per contract; no two-sided quote, no trade

Rates are in basis points of the value, each side. Half-spreads are used only when no quote is at hand.
Fee for shares: Alpaca takes no commission; 0.5 bp stands for the regulatory fees. For crypto: the taker fee of
the lowest tier, from the exchange's own page (see `where.FEES`, read 2026-12-31).
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional, Tuple

import numpy as np
import pandas as pd

from .quant import gateway, options

SCHEDULE: Dict[str, Dict[str, float]] = {
    "equity": {"fee_bps": float(os.getenv("COST_SHARES_FEE_BPS", "0.5")), "default_half_spread_bps": float(os.getenv("COST_SHARES_HALF_SPREAD_BPS", "5"))},
    "crypto": {"fee_bps": float(os.getenv("COST_CRYPTO_FEE_BPS", "25")), "default_half_spread_bps": float(os.getenv("COST_CRYPTO_HALF_SPREAD_BPS", "10"))},
}
EVENT_FEE = float(os.getenv("COST_EVENT_FEE", "0.01"))        # $ per event contract: stands for fee and slippage, the venue states none
OPTION_FEE = float(os.getenv("COST_OPTION_FEE", "0.65"))      # $ per contract and side; set your broker's own


def kind(symbol: str, asset_class: Optional[str] = None) -> str:
    s = str(symbol or "").upper()
    return "crypto" if (asset_class or "").startswith("crypto") or s in ("BTC", "ETH") or s.endswith(("-USD", "/USD", "USDT")) else "equity"


def inputs(close: Optional[pd.Series], volume: Optional[pd.Series] = None) -> Tuple[Optional[float], Optional[float]]:
    """(daily volatility of the last 60 returns, mean volume of the last 20 days); None where there is too little."""
    r = close.pct_change().replace([np.inf, -np.inf], np.nan).dropna().tail(60) if close is not None else pd.Series(dtype=float)
    v = volume.dropna().tail(20) if volume is not None else pd.Series(dtype=float)
    adv = float(v.mean()) if len(v) >= 5 else 0.0
    return (float(r.std(ddof=1)) if len(r) >= 20 else None), (adv if adv > 0 else None)


def trade(symbol: str, price: float, quantity: float, side: str, *, asset_class: Optional[str] = None,
          vol: Optional[float] = None, adv: Optional[float] = None, fee_bps: Optional[float] = None, half_spread_bps: Optional[float] = None,
          **kw: Any) -> "gateway.TransactionCost":
    """Cost of a trade in shares or crypto as fractions of its value. `fee_bps` and `half_spread_bps` are for a what-if."""
    p = dict(SCHEDULE[kind(symbol, asset_class)])
    if fee_bps is not None:
        p["fee_bps"] = float(fee_bps)
    if half_spread_bps is not None:
        p["default_half_spread_bps"] = float(half_spread_bps)
    return gateway.transaction_cost(price, abs(quantity), side=side, daily_vol=vol, adv=adv, **p, **kw)


def fill(reference: float, side: str, cost: "gateway.TransactionCost") -> float:
    """The price after half the spread and the impact; the fee is booked apart."""
    return reference * (1 + (1 if side == "buy" else -1) * (cost.half_spread + cost.impact))


def option(bid: float, ask: float, greeks: Dict[str, float], iv: float, sold: bool, hedge_every: float = 0.0) -> Dict[str, float]:
    """One contract, there and back, in dollars and in points of volatility. ValueError when it cannot be traded.
    Hedged positions also pay for trading the stock each `hedge_every` years."""
    p = SCHEDULE["equity"]
    return options.cost(bid, ask, greeks["vega"], iv, sold, hedge_cost=(p["fee_bps"] + p["default_half_spread_bps"]) / 1e4,
                        hedge_every=hedge_every, fee=OPTION_FEE)


__all__ = ["EVENT_FEE", "OPTION_FEE", "SCHEDULE", "fill", "inputs", "kind", "option", "trade"]
