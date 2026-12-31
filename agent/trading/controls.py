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
    if not on:
        from . import backups

        if backups.comparison_missing(conn):
            raise ValueError("the database was restored from a backup: trading stays off until a comparison with "
                             "the broker is clean (POST /trading/reconcile)")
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


# ── The owner's decisions (plan 14.4) ────────────────────────────────────────


@dataclass(frozen=True)
class Setting:
    title: str
    default: Any
    from_step: int  # the step of the plan that starts to use it
    kind: type = float
    low: float = 0.0
    high: float = float("inf")


BUILT = 4  # steps of the plan in force; a later setting is stored but not used yet
SETTINGS: Dict[str, Setting] = {
    "require_evidence": Setting("No trades until a source has shown skill", True, 4, bool),
    "evidence_half_life": Setting("Sessions until old evidence counts half", 252.0, 1, float, 20, 5000),
    "uncovered_calls": Setting("Allow net short calls without the shares", False, 2, bool),
    "worst_scenario_pct": Setting("Largest loss in the worst scenario, share of equity", 0.10, 7, float, 0, 1),
    "stock_book_orders": Setting("Let the 200-stock book send orders", False, 10, bool),
    "short_vol_trade_pct": Setting("Short-volatility loss per trade, share of equity", 0.01, 11, float, 0, 1),
    "short_vol_total_pct": Setting("Short-volatility loss together, share of equity", 0.05, 11, float, 0, 1),
    "option_loss_total_pct": Setting("Largest possible loss on all options, share of equity", 0.10, 7, float, 0, 1),
    "market_exposure": Setting("Stock book: market exposure", 0.05, 9, float, 0, 1),
    "sector_exposure": Setting("Stock book: sector exposure", 0.05, 9, float, 0, 1),
    "style_exposure": Setting("Stock book: style exposure", 0.25, 9, float, 0, 1),
    "red_var_multiplier": Setting("VaR charge while the model is scored red", 1.5, 7, float, 1, 10),
    "hedge_risk_aversion": Setting("Risk aversion in hedging, divided by equity", 10.0, 11, float, 0, 1000),
    "enforce_drawdown_size_cap": Setting("Cut size to respect the drawdown limit", False, 9, bool),
}


def get_settings(conn) -> Dict[str, Dict[str, Any]]:
    """Every decision with its value and who last changed it, when and why."""
    with dict_cursor(conn) as cur:
        cur.execute("SELECT DISTINCT ON (name) name, value, reason, changed_by, changed_at FROM owner_settings "
                    "WHERE refused IS NULL ORDER BY name, id DESC")
        rows = {r["name"]: r for r in cur.fetchall()}
    return {n: {"title": s.title, "default": s.default, "value": rows[n]["value"] if n in rows else s.default,
                "in_use": s.from_step <= BUILT, "from_step": s.from_step,
                "changed_by": rows[n]["changed_by"] if n in rows else None,
                "changed_at": rows[n]["changed_at"] if n in rows else None,
                "reason": rows[n]["reason"] if n in rows else None} for n, s in SETTINGS.items()}


def setting(conn, name: str) -> Any:
    return get_settings(conn)[name]["value"]


def set_setting(conn, name: str, value: Any, who: str, reason: str) -> Optional[str]:
    """Record a decision of the owner. Returns why it was refused, or None.

    Only an admin key may change one; an attempt by an agent or without a key is
    refused and kept, so the caller must commit either way.
    """
    s = SETTINGS.get(name)
    refused = None
    if s is None:
        refused = f"unknown setting {name!r}"
    elif not str(who).startswith("admin:"):
        refused = "only the owner can change this"
    elif not str(reason or "").strip():
        refused = "a reason is required"
    elif s.kind is bool and not isinstance(value, bool):
        refused = "must be true or false"
    elif s.kind is float and (isinstance(value, bool) or not isinstance(value, (int, float))
                              or not s.low <= value <= s.high):
        refused = f"must be a number from {s.low:g} to {s.high:g}"
    elif name == "require_evidence" and value is False:
        refused = "there is no size without evidence: nothing to switch to"
    with conn.cursor() as cur:
        cur.execute("INSERT INTO owner_settings (name, value, reason, changed_by, refused) VALUES (%s,%s,%s,%s,%s)",
                    (str(name)[:100], jsonb(value if isinstance(value, (bool, int, float)) else str(value)[:200]),
                     str(reason or "")[:500], str(who)[:100], refused))
    return refused


def load_limits(conn, name: str = "default") -> "gateway.RiskLimits":
    """Engine defaults with the stored overrides applied (validated)."""
    return gateway.RiskLimits.from_dict({**get_limit_overrides(conn, name),
                                         "allow_uncovered_calls": bool(setting(conn, "uncovered_calls"))})


def save_limits(conn, overrides: Dict[str, Any], changed_by: str, name: str = "default",
                reason: Optional[str] = None) -> "gateway.RiskLimits":
    if "allow_uncovered_calls" in overrides:
        raise ValueError("allow_uncovered_calls is the owner setting uncovered_calls")
    limits = gateway.RiskLimits.from_dict(overrides)  # raises ValueError on bad input
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO risk_config (name, limits, changed_by, reason) VALUES (%s, %s, %s, %s)",
            (name, jsonb(dict(overrides)), changed_by, reason),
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
