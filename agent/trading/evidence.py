"""Durable store for the EvidenceChain: Postgres, one JSON value per key.

EvidenceChain wants a dict-like store (`get(key, default)`, `store[key] = v`).
Appends run under a transaction-scoped advisory lock, so two processes can
never fork the chain.
"""

from __future__ import annotations

import zlib
from typing import Any, Dict, List

from .db import connect, jsonb


class PostgresStore:
    def __init__(self, conn):
        self.conn = conn

    def get(self, key: str, default: Any = None) -> Any:
        with self.conn.cursor() as cur:
            cur.execute("SELECT value FROM evidence_store WHERE key = %s", (key,))
            row = cur.fetchone()
        return row[0] if row else default

    def __setitem__(self, key: str, value: Any) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """INSERT INTO evidence_store (key, value, updated_at) VALUES (%s, %s, NOW())
                   ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()""",
                (key, jsonb(value)),
            )


def append(namespace: str, cycle_id: str, regime: str, decisions: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Append to a chain atomically; returns the new entry plus root and verification."""
    from ._compat import agent_module

    EvidenceChain = agent_module("evidence_chain").EvidenceChain
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (zlib.crc32(namespace.encode()),))
        chain = EvidenceChain(PostgresStore(conn), namespace=namespace)
        entry = chain.append(cycle_id, regime, decisions)
        return {"entry": entry, "root": chain.root(), "merkle_root": chain.merkle_root(),
                "verify_ok": chain.verify_chain()}
