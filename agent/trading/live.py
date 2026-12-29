"""Live trading needs two explicit opt-ins.

`ALPACA_LIVE=true` says the credentials point at a live account;
`TRADING_ALLOW_LIVE=true` says this deployment may send live orders. Either
alone is not enough, so a copied .env or a mistyped base URL cannot place a
real-money order.
"""

from __future__ import annotations

import os

_TRUE = {"1", "true", "yes", "on"}


class LiveTradingNotAllowed(RuntimeError):
    pass


def _flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in _TRUE


def live_allowed() -> bool:
    return _flag("ALPACA_LIVE") and _flag("TRADING_ALLOW_LIVE")


def require_live_allowed(what: str = "live order") -> None:
    if not live_allowed():
        raise LiveTradingNotAllowed(
            f"{what} refused: live trading needs both ALPACA_LIVE=true and TRADING_ALLOW_LIVE=true"
        )


def trading_mode() -> str:
    """'live' only with both opt-ins and TRADING_MODE=live; otherwise 'paper'."""
    wants_live = os.getenv("TRADING_MODE", os.getenv("KRAKEN_TRADING_MODE", "paper")).lower() == "live"
    return "live" if wants_live and live_allowed() else "paper"
