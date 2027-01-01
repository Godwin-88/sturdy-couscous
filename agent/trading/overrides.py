"""Guards against our own biases (plan SR11; Sinclair, *Volatility Trading* ch. 8 and 9).

  estimate    before an agent's bet is approved, the person writes down their own chance that it pays. Until then the platform's
              figures stay closed: whoever has seen a number first stays near it (anchoring).
  reason      every decision against the platform has one, written before its result is known.
  score       own bet      what it brought; the platform would not have made it
              own sale     what was sold, over the same sessions, had it been kept: a gain when the price went against it
              declined     the other way round of what the declined bet would have brought
  run         how often a row of wins or losses this long comes by luck alone (engine `alpha.run_chance`)
  raise       no risk limit is loosened within 24 hours of a loss above 2% of net worth; tighter is always allowed."""

from __future__ import annotations

import contextvars
from typing import Any, Dict, List, Mapping, Optional

from common import clock

from .db import dict_cursor, jsonb

LOSS, HOURS = 0.02, 24
because: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("because", default=None)      # the reason a person gave with this order
LOWER_IS_LOOSER = {"min_history", "min_sessions_short_option", "var_confidence", "default_option_iv", "fallback_daily_vol", "red_var_multiplier", "restricted_symbols"}
NEUTRAL = {"risk_free_rate", "goal_gain", "goal_years", "evidence_half_life", "hedge_risk_aversion", "chat_runs_a_day", "chat_usd_a_day", "chat_usd_per_million_in", "chat_usd_per_million_out"}
TRUE_IS_TIGHTER = {"require_evidence", "enforce_drawdown_size_cap"}


def reason(text: Any) -> str:
    """The reason of a person's decision, or ValueError."""
    text = str(text or "").strip()
    if len(text) < 3:
        raise ValueError("write down why: a decision of your own needs its reason before its result is known")
    return text[:500]


def given(text: Any) -> None:
    """The person's reason for the order that this request is about to make."""
    because.set(reason(text))


def record(conn, kind: str, who: str, why: str, *, order: Optional[str] = None, detail: Optional[Mapping[str, Any]] = None) -> None:
    with conn.cursor() as cur:
        cur.execute("INSERT INTO overrides (kind, client_order_id, detail, who, reason, made_at) VALUES (%s, %s, %s, %s, %s, to_timestamp(%s)) ON CONFLICT (client_order_id) DO NOTHING",
                    (kind, order, jsonb(dict(detail or {})), str(who)[:100], why, clock.now()))


def own_order(conn, order: Mapping[str, Any], thesis: Optional[str]) -> None:
    """A person's own bet or sale, in the transaction that creates the order."""
    if order["agent_name"] == "manual" and thesis in ("bet", "exit"):
        record(conn, "own_bet" if thesis == "bet" else "own_exit", "you", because.get() or "No reason was given.", order=order["client_order_id"])


# ── The own estimate comes first ─────────────────────────────────────────────


def sealed(conn, rows: List[Mapping[str, Any]]) -> set:
    """Orders that wait for a person who has not said yet what they think of them."""
    wait = [r["client_order_id"] for r in rows if r["state"] == "pending_approval" and (r.get("payload") or {}).get("thesis", "bet") == "bet"]
    if not wait:
        return set()
    with conn.cursor() as cur:
        cur.execute("SELECT client_order_id FROM order_estimates WHERE client_order_id = ANY(%s)", (wait,))
        return set(wait) - {r[0] for r in cur.fetchall()}


def close(conn, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The same orders, without what the platform thinks of those whose estimate is missing."""
    shut = sealed(conn, rows)
    return [{**r, "payload": {"thesis": "bet"}, "sealed": True} if r["client_order_id"] in shut else r for r in rows]


def estimate(conn, order: str, chance: float, who: str) -> None:
    if not 0 <= chance <= 1:
        raise ValueError("a chance is between 0 and 100%")
    with conn.cursor() as cur:
        cur.execute("SELECT state FROM orders WHERE client_order_id = %s FOR UPDATE", (order,))
        row = cur.fetchone()
        if row is None or row[0] != "pending_approval":
            raise LookupError("this order does not wait for a decision")
        cur.execute("INSERT INTO order_estimates (client_order_id, chance, who, made_at) VALUES (%s, %s, %s, to_timestamp(%s)) ON CONFLICT DO NOTHING", (order, chance, str(who)[:100], clock.now()))
        if not cur.rowcount:
            raise LookupError("your estimate of this order is already on record")


# ── No limit is raised on a bad day ──────────────────────────────────────────


def loosened(old: Mapping[str, Any], new: Mapping[str, Any]) -> List[str]:
    """Names whose new value allows more risk. A name whose direction is not known here counts as looser when it changes."""
    out = []
    for k, v in new.items():
        was = old.get(k)
        if v == was or k in NEUTRAL:
            continue
        if isinstance(v, bool) or isinstance(was, bool):
            looser = bool(was) if k in TRUE_IS_TIGHTER else bool(v)
        elif isinstance(v, (list, tuple, set)) or isinstance(was, (list, tuple, set)):
            a, b = set(was or ()), set(v or ())
            looser = bool(a - b) if k in LOWER_IS_LOOSER else bool(b - a)
        elif v is None or was is None:
            looser = v is None               # no limit at all
        else:
            looser = float(v) < float(was) if k in LOWER_IS_LOOSER else float(v) > float(was)
        if looser:
            out.append(k)
    return out


def recent_loss(conn, now: float) -> float:
    """The deepest fall of net worth inside the last 24 hours, as a share of the highest value in them. The last value before
    them belongs to them: it is what the book was worth when they began. A value with a missing price is not used. Money put in or taken out is no gain and no loss."""
    with conn.cursor() as cur:
        cur.execute("""WITH a AS (SELECT to_timestamp(%(t)s) - interval '24 hours' AS since),
                            b AS (SELECT COALESCE((SELECT MAX(id) FROM portfolio_state, a WHERE updated_at <= since AND nav IS NOT NULL), 0) AS first),
                            s AS (SELECT id, reason, nav, nav - SUM(flow) OVER (ORDER BY id) AS own FROM portfolio_state, b WHERE id >= first AND updated_at <= to_timestamp(%(t)s) AND nav IS NOT NULL),
                            w AS (SELECT nav, own, MAX(own) OVER (ORDER BY id) AS top FROM s WHERE reason IS DISTINCT FROM 'unknown')
                       SELECT COALESCE(MAX((top - own) / NULLIF(nav + top - own, 0)), 0)::float8 FROM w""", {"t": now})
        return float(cur.fetchone()[0])


def refused(conn, old: Mapping[str, Any], new: Mapping[str, Any], now: Optional[float] = None) -> Optional[str]:
    """Why this change of limits has to wait, or None."""
    names = loosened(old, new)
    if not names:
        return None
    loss = recent_loss(conn, clock.now() if now is None else now)
    if loss <= LOSS:
        return None
    return (f"the book lost {loss:.1%} within the last {HOURS} hours: {', '.join(n.replace('_', ' ') for n in names)} can be loosened again "
            f"{HOURS} hours after the loss. Tighter is always allowed.")


# ── The report ───────────────────────────────────────────────────────────────


def run_now(won: List[bool]) -> Optional[Dict[str, Any]]:
    """The run that is going on in results in order of time, and the chance of one this long somewhere in as many independent
    results. The chance of a win is (wins + 1) / (results + 2), so that a record of wins only does not call itself certain."""
    from quant_engine import alpha

    if len(won) < 2:
        return None
    k = next((i for i, x in enumerate(reversed(won)) if x != won[-1]), len(won))
    p = (sum(won) + 1) / (len(won) + 2)
    return {"wins": won[-1], "length": k, "of": len(won), "rate": p, "chance": alpha.run_chance(len(won), k, p if won[-1] else 1 - p)}


def report(conn, limit: int = 300) -> Dict[str, Any]:
    """Every decision against the platform with its reason and what it changed, each month, and how good both forecasts were."""
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT v.id, v.kind, v.client_order_id, v.detail, v.who, v.reason, v.made_at, to_char(v.made_at AT TIME ZONE 'America/New_York', 'YYYY-MM') AS month, o.symbol, o.side, o.state, o.agent_name,
                              o.filled_qty::float8 AS filled, j.horizon_days, r.until, r.notional, CASE v.kind WHEN 'declined' THEN -r.result ELSE r.result END AS effect
                       FROM overrides v LEFT JOIN orders o USING (client_order_id) LEFT JOIN trade_journal j USING (client_order_id) LEFT JOIN journal_results r ON r.client_order_id = v.client_order_id AND r.taken = (v.kind <> 'declined')
                       ORDER BY v.id DESC""")
        rows = [dict(r) for r in cur.fetchall()]
        cur.execute("""SELECT o.agent_name = 'manual' AS own, r.result > 0 AS won FROM journal_results r JOIN trade_journal j USING (client_order_id) JOIN orders o USING (client_order_id)
                       WHERE r.taken AND j.thesis = 'bet' ORDER BY r.until, o.created_at, r.client_order_id""")
        results = cur.fetchall()
        cur.execute("""SELECT count(*) AS n, avg((e.chance - (r.result > 0)::int) ^ 2) AS yours, avg((j.win_prob - (r.result > 0)::int) ^ 2) AS platform, avg(e.chance) AS said, avg(j.win_prob) AS platform_said, avg((r.result > 0)::int)::float8 AS won
                       FROM order_estimates e JOIN trade_journal j USING (client_order_id) JOIN journal_results r USING (client_order_id) WHERE j.win_prob IS NOT NULL""")
        guess = dict(cur.fetchone())
        cur.execute("""SELECT * FROM (SELECT 'limits' AS kind, changed_at AS at, reason FROM risk_config WHERE changed_by LIKE 'admin:%%'
                       UNION ALL SELECT 'setting', changed_at, name || ': ' || reason FROM owner_settings WHERE refused IS NULL
                       UNION ALL SELECT CASE WHEN kill_switch THEN 'stop' ELSE 'start' END, changed_at, reason FROM trading_control_log WHERE changed_by LIKE 'admin:%%') x ORDER BY at DESC LIMIT 50""")
        other = [{**r, "at": r["at"].isoformat()} for r in cur.fetchall()]
    months: Dict[tuple, Dict[str, Any]] = {}
    for r in rows:
        if r["kind"] == "agent" or (r["kind"] != "declined" and not r["filled"]):
            continue                         # nothing was done, or the risk check said no
        m = months.setdefault((r["month"], r["kind"]), {"month": r["month"], "kind": r["kind"], "made": 0, "scored": 0, "better": 0, "effect": 0.0})
        m["made"] += 1
        if r["effect"] is not None:
            m["scored"], m["better"], m["effect"] = m["scored"] + 1, m["better"] + (r["effect"] > 0), m["effect"] + r["effect"]
    per = [r["effect"] / r["notional"] for r in rows if r["effect"] is not None and r["notional"]]
    mean = sum(per) / len(per) if per else None
    error = (sum((x - mean) ** 2 for x in per) / (len(per) - 1) / len(per)) ** 0.5 if len(per) > 1 else None
    return {"rows": [{**r, "made_at": r["made_at"].isoformat(), "until": r["until"].isoformat() if r["until"] else None} for r in rows[:limit]], "months": list(months.values()),
            "total": {"scored": len(per), "effect": sum(r["effect"] for r in rows if r["effect"] is not None), "mean": mean, "error": error},
            "runs": {"yours": run_now([r["won"] for r in results if r["own"]]), "platform": run_now([r["won"] for r in results if not r["own"]])},
            "estimates": guess if guess["n"] else None, "other": other, "loss": recent_loss(conn, clock.now()), "loss_limit": LOSS, "hours": HOURS}


__all__ = ["because", "close", "estimate", "given", "loosened", "own_order", "reason", "recent_loss", "record", "refused", "report", "run_now", "sealed"]
