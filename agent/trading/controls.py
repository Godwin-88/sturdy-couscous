"""Persisted trading controls: kill switch, risk limits, agent autonomy."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from .db import dict_cursor, jsonb
from .quant import gateway

AUTONOMY_LEVELS = {
    0: "L0 advisory: orders are recorded, never sent",
    1: "L1 every order needs a person's approval",
    2: "L2 automatic up to max_auto_notional, approval above",
    3: "L3 automatic within the risk gateway",
}


@dataclass(frozen=True)
class KillSwitch:
    on: bool
    reason: Optional[str]
    changed_by: str
    changed_at: Any


def get_kill_switch(conn) -> KillSwitch:
    with dict_cursor(conn) as cur:
        cur.execute("SELECT kill_switch, kill_switch_reason, changed_by, changed_at FROM trading_controls WHERE id = 1")
        row = cur.fetchone()
    if row is None:  # table exists but the seed row is gone: fail closed
        return KillSwitch(True, "trading_controls row missing", "system", None)
    return KillSwitch(row["kill_switch"], row["kill_switch_reason"], row["changed_by"], row["changed_at"])


def set_kill_switch(conn, on: bool, reason: Optional[str], changed_by: str) -> KillSwitch:
    if on and not (reason or "").strip():
        raise ValueError("a reason is required to turn the kill switch on")
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO trading_controls (id, kill_switch, kill_switch_reason, changed_by, changed_at)
               VALUES (1, %s, %s, %s, NOW())
               ON CONFLICT (id) DO UPDATE SET kill_switch = EXCLUDED.kill_switch,
                 kill_switch_reason = EXCLUDED.kill_switch_reason,
                 changed_by = EXCLUDED.changed_by, changed_at = NOW()""",
            (on, reason if on else None, changed_by),
        )
        cur.execute(
            "INSERT INTO trading_control_log (kill_switch, reason, changed_by) VALUES (%s, %s, %s)",
            (on, reason, changed_by),
        )
    return get_kill_switch(conn)


def trip_kill_switch(conn, reason: str, changed_by: str = "system") -> KillSwitch:
    """Turn the kill switch on unless it already is (keeps the first reason)."""
    ks = get_kill_switch(conn)
    if ks.on:
        return ks
    return set_kill_switch(conn, True, reason, changed_by)


def get_limit_overrides(conn, name: str = "default") -> Dict[str, Any]:
    with dict_cursor(conn) as cur:
        cur.execute("SELECT limits FROM risk_config WHERE name = %s ORDER BY id DESC LIMIT 1", (name,))
        row = cur.fetchone()
    return dict(row["limits"]) if row else {}


def load_limits(conn, name: str = "default") -> "gateway.RiskLimits":
    """Engine defaults with the stored overrides applied (validated)."""
    return gateway.RiskLimits.from_dict(get_limit_overrides(conn, name))


def save_limits(conn, overrides: Dict[str, Any], changed_by: str, name: str = "default") -> "gateway.RiskLimits":
    limits = gateway.RiskLimits.from_dict(overrides)  # raises ValueError on bad input
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO risk_config (name, limits, changed_by) VALUES (%s, %s, %s)",
            (name, jsonb(dict(overrides)), changed_by),
        )
    return limits


@dataclass(frozen=True)
class Autonomy:
    agent_name: str
    level: int
    max_auto_notional: Optional[float]
    configured: bool


def get_autonomy(conn, agent_name: str) -> Autonomy:
    """Autonomy of an agent. Unknown or disabled agents are L0 (advisory)."""
    with dict_cursor(conn) as cur:
        cur.execute(
            "SELECT autonomy_level, max_auto_notional, enabled FROM agent_config WHERE agent_name = %s",
            (agent_name,),
        )
        row = cur.fetchone()
    if row is None or not row["enabled"]:
        return Autonomy(agent_name, 0, None, row is not None)
    man = row["max_auto_notional"]
    return Autonomy(agent_name, int(row["autonomy_level"]), float(man) if man is not None else None, True)


def set_autonomy(
    conn,
    agent_name: str,
    level: int,
    changed_by: str,
    max_auto_notional: Optional[float] = None,
    enabled: bool = True,
) -> Autonomy:
    if level not in AUTONOMY_LEVELS:
        raise ValueError("autonomy level must be 0, 1, 2 or 3")
    if level == 2 and not (max_auto_notional and max_auto_notional > 0):
        raise ValueError("L2 needs a positive max_auto_notional")
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO agent_config (agent_name, autonomy_level, max_auto_notional, enabled, changed_by, changed_at)
               VALUES (%s, %s, %s, %s, %s, NOW())
               ON CONFLICT (agent_name) DO UPDATE SET autonomy_level = EXCLUDED.autonomy_level,
                 max_auto_notional = EXCLUDED.max_auto_notional, enabled = EXCLUDED.enabled,
                 changed_by = EXCLUDED.changed_by, changed_at = NOW()""",
            (agent_name, level, max_auto_notional, enabled, changed_by),
        )
    return get_autonomy(conn, agent_name)


def list_autonomy(conn) -> list:
    with dict_cursor(conn) as cur:
        cur.execute("SELECT * FROM agent_config ORDER BY agent_name")
        return [dict(r) for r in cur.fetchall()]
