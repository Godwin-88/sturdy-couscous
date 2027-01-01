"""What time it is, for everything that decides (plan HMR1).

The platform asks here and gets the real time. A test over the past (`backtest/loop.py`) sets the time and the
price source, in its own process, and the same code then lives in that day: nothing else of it is replaced.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Optional

_at: Optional[float] = None
feed: Any = None          # prices of the past (`agent/trading/past.py`), asked by `prices.load` in place of the store


def now() -> float:
    return time.time() if _at is None else _at


def utc() -> datetime:
    return datetime.fromtimestamp(now(), tz=timezone.utc)


def set_time(at: Optional[float]) -> None:
    """Only for a test over the past; None gives the real time back."""
    global _at
    _at = at


def replaced() -> bool:
    return _at is not None
