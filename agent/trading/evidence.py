"""The EvidenceChain in Postgres: one row for each entry, added and never changed (plan PAR4).

An append reads only the last row, so it costs the same at any length. The whole chain is
recomputed every night and after a restore (`check_due`); `verify` names the first wrong entry.
Appends to one chain run one after the other, so two processes can never fork it.
"""

from __future__ import annotations

import time
import zlib
from typing import Any, Dict, List, Optional

from loguru import logger

from ._compat import agent_module
from .db import connect, dict_cursor, jsonb

CHECK_EVERY = 24 * 3600.0


def _chain():
    return agent_module("evidence_chain")


def append(chain: str, cycle_id: str, regime: str, decisions: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Add one entry; returns it with its place in the chain."""
    ec = _chain()
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (zlib.crc32(chain.encode()),))
        cur.execute("SELECT seq, hash FROM evidence_entries WHERE chain = %s ORDER BY seq DESC LIMIT 1", (chain,))
        seq, prev = cur.fetchone() or (0, ec.GENESIS)
        entry = ec.link(prev, cycle_id, regime, [ec.hash_decision(d) for d in decisions], time.time())
        payload = {k: v for k, v in entry.items() if k not in ("prev_root", "root")}
        cur.execute("INSERT INTO evidence_entries (chain, seq, prev_hash, hash, payload) VALUES (%s,%s,%s,%s,%s)",
                    (chain, seq + 1, prev, entry["root"], jsonb(payload)))
    return {"entry": entry, "seq": seq + 1, "root": entry["root"]}


def verify(conn, chain: str) -> Dict[str, Any]:
    """Recompute the whole chain. `broken_at` is the first entry that does not fit, or is missing."""
    ec = _chain()
    prev, n = ec.GENESIS, 0
    with conn.cursor(name="evidence_verify") as cur:  # read in portions, whatever the length
        cur.itersize = 5000
        cur.execute("SELECT seq, prev_hash, hash, payload FROM evidence_entries WHERE chain = %s ORDER BY seq", (chain,))
        for seq, prev_hash, hash_, p in cur:
            n += 1
            again = ec.link(prev, str(p.get("cycle_id")), str(p.get("regime")), list(p.get("decision_hashes") or []), 0.0)["root"]
            if seq != n or prev_hash != prev or hash_ != again:
                return {"chain": chain, "ok": False, "entries": n, "broken_at": min(seq, n), "root": prev}
            prev = hash_
    return {"chain": chain, "ok": True, "entries": n, "broken_at": None, "root": prev}


def merkle_root(conn, chain: str) -> str:
    """One hash over all entries, for an anchor outside. Reads the whole chain: not for every cycle."""
    with conn.cursor() as cur:
        cur.execute("SELECT hash FROM evidence_entries WHERE chain = %s ORDER BY seq", (chain,))
        return _chain().merkle_root([r[0] for r in cur.fetchall()])


def check_due(conn) -> List[Dict[str, Any]]:
    """Check each chain that was not checked for a day, or not since the last restore."""
    with conn.cursor() as cur:
        cur.execute(
            """SELECT c.chain FROM (SELECT DISTINCT chain FROM evidence_entries) c
               WHERE NOT EXISTS (SELECT 1 FROM evidence_checks k WHERE k.chain = c.chain
                                   AND k.created_at > NOW() - make_interval(secs => %s)
                                   AND k.created_at > COALESCE((SELECT MAX(finished_at) FROM backup_runs WHERE kind = 'restore'), '-infinity'))
               ORDER BY 1""", (CHECK_EVERY,))
        due = [r[0] for r in cur.fetchall()]
    out = []
    for chain in due:
        r = verify(conn, chain)
        with conn.cursor() as cur:
            cur.execute("INSERT INTO evidence_checks (chain, ok, entries, broken_at, root) VALUES (%s,%s,%s,%s,%s)",
                        (chain, r["ok"], r["entries"], r["broken_at"], r["root"]))
        if not r["ok"]:
            logger.critical(f"evidence chain {chain} was changed: entry {r['broken_at']} does not fit")
        out.append(r)
    return out


def status(conn, chain: Optional[str] = None) -> List[Dict[str, Any]]:
    """Length, newest entry and last full check of each chain."""
    with dict_cursor(conn) as cur:
        cur.execute(
            """SELECT e.chain, e.seq AS entries, e.hash AS root, e.payload, e.created_at AS last_entry_at,
                      k.ok AS verified, k.broken_at, k.entries AS verified_entries, k.created_at AS verified_at
               FROM (SELECT DISTINCT ON (chain) * FROM evidence_entries ORDER BY chain, seq DESC) e
               LEFT JOIN LATERAL (SELECT * FROM evidence_checks k WHERE k.chain = e.chain ORDER BY id DESC LIMIT 1) k ON TRUE
               WHERE %s::text IS NULL OR e.chain = %s ORDER BY e.chain""", (chain, chain))
        return [dict(r) for r in cur.fetchall()]
