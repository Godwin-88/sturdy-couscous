"""Once a quarter, without being asked: the graph network is tried again, and the corrections to theory are learned anew (plan GDR6, SBR3).
Each trial is counted. Looks once an hour whether the quarter has had its trial; PyTorch is loaded only for the trial itself.

    python -m research.quarterly [--once]
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import date

from loguru import logger

from common import clock
from common.db import connect


def due(last: date | None, today: date) -> bool:
    quarter = lambda d: (d.year, (d.month - 1) // 3)
    return last is None or quarter(last) < quarter(today)


def last(family: str) -> date | None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(at)::date FROM trial_log WHERE family LIKE %s", (family + "%",))
        return cur.fetchone()[0]


def learn(use: str) -> None:
    """Training only while real fills cost what the practice market charges (`open_for_training`)."""
    from agent.trading import learned
    from backtest.environment import open_for_training
    open_for_training()
    out = subprocess.run([sys.executable, "-m", "research.rl.train", use], check=True, capture_output=True, text=True).stdout
    with connect() as conn:
        r = learned.register(conn, json.loads(out), "the quarterly trial")
    logger.info(f"{use}: {r['stage']}")


def once() -> None:
    today = clock.utc().date()
    for family, work in (("model:graph_net", lambda: subprocess.run([sys.executable, "-m", "research.graph_net.train", "--keep"], check=True)),
                         ("rule:hedge_band", lambda: learn("hedge_band")), ("rule:option_order", lambda: learn("option_order"))):
        try:
            if due(last(family), today):
                work()
        except Exception as exc:          # the next hour tries again; nothing that trades waits for this
            logger.warning(f"{family}: {type(exc).__name__}: {str(exc)[:300]}")


if __name__ == "__main__":
    while True:
        once()
        if "--once" in sys.argv:
            break
        time.sleep(3600)
