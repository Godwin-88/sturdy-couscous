"""Are there backups, and can they be restored? (plan PAR1, PGR4)

`infra/postgres/backup/backup.sh` makes them and restores the newest one every week beside the
live database. That program has no risk engine, so it leaves 20 restored decisions in
`backup_runs.sample`; here they are replayed, which proves that the restored ledger still
explains its orders.
"""

from __future__ import annotations

from typing import Any, Dict, List

from common.connectors import env
from loguru import logger

from . import evidence
from .db import dict_cursor, jsonb
from .quant import gateway

HOUR = 3600.0
MAX_AGE = {"base": 30 * HOUR, "dump": 30 * HOUR, "restore_test": 8 * 24 * HOUR}
ARCHIVE_LATE = 15 * 60.0  # one finished log file at least every 5 minutes (archive_timeout)


def replay_samples(conn) -> int:
    """Replay restored decisions that wait for it. Returns how many tests were judged."""
    with dict_cursor(conn) as cur:
        cur.execute("SELECT id, sample FROM backup_runs WHERE sample IS NOT NULL AND replayed IS NULL ORDER BY id")
        rows = cur.fetchall()
        for r in rows:
            bad = [d["id"] for d in r["sample"]
                   if gateway.evaluate_request(d["request"]).to_dict() != d["decision"]]
            cur.execute("UPDATE backup_runs SET replayed = %s, sample = NULL, ok = ok AND %s WHERE id = %s",
                        (jsonb({"n": len(r["sample"]), "different": bad}), not bad, r["id"]))
    return len(rows)


def status(conn) -> Dict[str, Any]:
    """Last runs and what is wrong, in words. An empty `alarms` is the only good answer."""
    alarms: List[str] = []
    with dict_cursor(conn) as cur:
        cur.execute(
            """SELECT DISTINCT ON (kind) kind, finished_at, ok, detail, replayed,
                      (SELECT MAX(g.finished_at) FROM backup_runs g WHERE g.kind = b.kind AND g.ok) AS last_good,
                      EXTRACT(EPOCH FROM NOW() - (SELECT MAX(g.finished_at) FROM backup_runs g
                                                  WHERE g.kind = b.kind AND g.ok))::float8 AS age
               FROM backup_runs b ORDER BY kind, id DESC""")
        runs = {r["kind"]: dict(r) for r in cur.fetchall()}
        cur.execute(
            """SELECT current_setting('archive_mode') AS mode, last_archived_wal, last_archived_time, last_failed_wal,
                      last_failed_time, failed_count,
                      COALESCE(last_failed_time > COALESCE(last_archived_time, '-infinity'), FALSE) AS failing,
                      (SELECT EXTRACT(EPOCH FROM NOW() - MIN(modification))::float8
                       FROM pg_ls_archive_statusdir() WHERE name LIKE '%.ready') AS waiting_s
               FROM pg_stat_archiver""")
        archive = dict(cur.fetchone())
    for kind, limit in MAX_AGE.items():
        r = runs.get(kind)
        name = kind.replace("_", " ")
        if r is None:
            alarms.append(f"no {name} yet")
        elif not r["ok"]:
            different = (r["replayed"] or {}).get("different")
            alarms.append(f"the last {name} failed: " + (f"restored decisions {different} replay differently"
                                                         if different else str(r["detail"].get("error", "?"))))
        elif r["age"] > limit:
            alarms.append(f"the last good {name} is {r['age'] / 3600:.0f} hours old")
    if archive["mode"] == "off":
        alarms.append("the change log is not archived: everything since the last backup would be lost")
    elif archive["failing"]:
        alarms.append(f"archiving {archive['last_failed_wal']} fails: the disk fills until the database stops")
    elif (archive["waiting_s"] or 0) > ARCHIVE_LATE:
        alarms.append(f"the change log waits {archive['waiting_s'] / 60:.0f} minutes for its archive")
    chains = evidence.status(conn)
    alarms += [f"the evidence chain {c['chain']} was changed at entry {c['broken_at']}" for c in chains if c["verified"] is False]
    return {"alarms": alarms, "runs": runs, "archive": archive, "evidence": chains,
            "copies": "one place only: a lost disk loses the backups too"}


def check(conn) -> Dict[str, Any]:
    """Once a cycle: judge restore tests, check the evidence when due, and say loudly what is wrong."""
    replay_samples(conn)
    evidence.check_due(conn)
    s = status(conn)
    for a in s["alarms"]:
        logger.critical(f"backups: {a}")
    return {"alarms": s["alarms"]}


def comparison_missing(conn) -> bool:
    """After a restore, fills made after the backup are missing from the ledger: until a clean
    comparison with the broker nobody may trade. Without a broker account there is nothing to compare."""
    with conn.cursor() as cur:
        cur.execute(
            """SELECT EXISTS (SELECT 1 FROM backup_runs b WHERE b.kind = 'restore' AND NOT EXISTS (
                        SELECT 1 FROM reconciliation_runs r WHERE r.ok AND r.created_at > b.finished_at)),
                      EXISTS (SELECT 1 FROM reconciliation_runs)""")
        missing, compared_before = cur.fetchone()
    return missing and (compared_before or bool(env("ALPACA_API_KEY_ID")))
