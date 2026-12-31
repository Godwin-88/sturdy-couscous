"""Import roots for the whole suite: the API runs from `api/` (`routes`,
`creditgraph`) and the agent from `agent/`, as in their Dockerfiles.

`api/creditgraph` is a regular package, so it wins over the top-level
`creditgraph/` directory (services, docs: a namespace package) on import.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "api", ROOT / "agent", ROOT):
    if str(p) not in sys.path:
        sys.path.append(str(p))

# Saved connectors come from Postgres: only the tests that bring a database switch this on.
os.environ.setdefault("CONNECTORS_STORE", "off")
