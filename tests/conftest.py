"""Import roots for the whole suite: the API runs from `api/` (`routes`,
`creditgraph`) and the agent from `agent/`, as in their Dockerfiles.

`api/creditgraph` is a regular package, so it wins over the top-level
`creditgraph/` directory (services, docs: a namespace package) on import.
"""

import pytest
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "api", ROOT / "agent", ROOT):
    if str(p) not in sys.path:
        sys.path.append(str(p))

# Saved connectors come from Postgres: only the tests that bring a database switch this on.
os.environ.setdefault("CONNECTORS_STORE", "off")


@pytest.fixture
def stored_prices(monkeypatch):
    """The price store with a declared random walk for every name, on its own calendar: no database, no network."""
    import zlib
    from datetime import date, timedelta

    import numpy as np
    import pandas as pd
    from agent.trading import prices

    def load(symbols, start, end=None, **kw):
        out = {}
        for s in symbols:
            days = prices.expected(s, start, end or date.today() - timedelta(days=1))
            c = 100 * np.exp(np.cumsum(np.random.default_rng(zlib.crc32(s.encode())).normal(0.0003, 0.01, len(days))))
            out[s] = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e6}, index=days)
            out[s].attrs = {"source": "test", "held": {}, "missing": []}
        return out
    monkeypatch.setattr(prices, "load", load)
