"""Postgres I/O for the agency layer (tables in migrations/003_agency.sql).

Predictions are recorded when made and resolved after their horizon; skill and
calibration are recomputed from the resolved rows by the Rust engine, so the
inputs to any sizing decision can be rebuilt from the table.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from . import config
from .combiner import _quant


def _db():
    try:
        from agent.trading.db import dict_cursor
    except ModuleNotFoundError as e:
        if e.name not in ("agent", "agent.trading"):
            raise
        from trading.db import dict_cursor
    return dict_cursor


def record_predictions(
    conn,
    cycle_id: str,
    regime: str,
    now: datetime,
    raw: Iterable[Tuple[str, str, float]],
    ensemble: Iterable[Mapping[str, Any]],
    price: Callable[[str], Optional[float]],
    horizon_days: int = config.HORIZON_DAYS,
    cost: Optional[Callable[[str, float, float], Optional[float]]] = None,
) -> int:
    """Store each (source, ticker, score) and each ensemble signal as a prediction.

    Rows without a valid entry price or with a zero score are skipped: they could
    never be scored, and an unscorable prediction is not evidence. `cost(ticker,
    price, score)` gives the round-trip cost of trading the prediction (fraction
    of notional); without it the row's cost is NULL and scoring charges
    `config.LEGACY_ROUND_TRIP_COST`.
    """
    alpha = _quant().alpha
    rows = [(src, tk, float(z), None) for src, tk, z in raw]
    rows += [("ensemble", e["ticker"], float(e["score"]), e.get("win_prob")) for e in ensemble]
    due = now + timedelta(days=horizon_days)
    n = 0
    with conn.cursor() as cur:
        for src, tk, z, p in rows:
            px = price(tk)
            if not z or z != z or abs(z) > 1 or not px or px <= 0:
                continue
            c = None
            if cost is not None:
                try:
                    c = cost(tk, float(px), z)
                except Exception:
                    c = None
                if c is not None and not (c == c and 0 <= c < 1):
                    c = None
            cur.execute(
                """INSERT INTO signal_outcomes (cycle_id, source, regime, ticker, score, win_prob, score_bin,
                                                horizon_days, entry_price, created_at, due_at, cost)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (cycle_id, source, ticker) DO NOTHING""",
                (cycle_id, src, regime, tk, z, p, alpha.bin_of(z, config.CALIB_BINS),
                 horizon_days, float(px), now, due, c),
            )
            n += cur.rowcount
    return n


def resolve_due(conn, now: datetime, price: Callable[[str], Optional[float]]) -> int:
    """Score every prediction whose horizon has passed. No price → stays open.

    A horizon return that looks like an unadjusted split or a bad print (Rust
    `probable_split`: e.g. −50% for 2-for-1) is recorded but `excluded` from
    skill, calibration and promotion: it says nothing about the forecast.
    """
    gw = _quant().gateway
    with _db()(conn) as cur:
        cur.execute("SELECT id, ticker, score, entry_price FROM signal_outcomes "
                    "WHERE resolved_at IS NULL AND due_at <= %s ORDER BY id FOR UPDATE SKIP LOCKED", (now,))
        due = cur.fetchall()
    cache: Dict[str, Optional[float]] = {}
    n = 0
    with conn.cursor() as cur:
        for r in due:
            tk = r["ticker"]
            if tk not in cache:
                cache[tk] = price(tk)
            px = cache[tk]
            if not px or px <= 0:
                continue
            ret = px / float(r["entry_price"]) - 1.0
            hit = gw.probable_split([ret])
            if hit is not None:
                cur.execute(
                    "UPDATE signal_outcomes SET exit_price = %s, fwd_return = %s, won = NULL, resolved_at = %s, "
                    "excluded = %s WHERE id = %s",
                    (float(px), ret if ret == ret else None, now,
                     f"probable split or bad print: horizon return {ret:+.2%}", r["id"]),
                )
                n += 1
                continue
            cur.execute(
                "UPDATE signal_outcomes SET exit_price = %s, fwd_return = %s, won = %s, resolved_at = %s "
                "WHERE id = %s",
                (float(px), ret, (ret > 0) == (r["score"] > 0) and ret != 0, now, r["id"]),
            )
            n += 1
    return n


def skill_states(conn, sources: Iterable[str], regime: str) -> Dict[Tuple[str, str], dict]:
    """Rust skill state per (source, regime) and (source, '*') from resolved outcomes."""
    alpha = _quant().alpha
    out: Dict[Tuple[str, str], dict] = {}
    with _db()(conn) as cur:
        for src in sorted(set(sources)):
            cur.execute(
                """SELECT score, fwd_return, regime FROM (
                       SELECT score, fwd_return, regime, resolved_at, id FROM signal_outcomes
                       WHERE source = %s AND resolved_at IS NOT NULL AND excluded IS NULL
                       ORDER BY resolved_at DESC, id DESC LIMIT %s) t
                   ORDER BY resolved_at, id""",
                (src, config.HISTORY_LIMIT),
            )
            rows = cur.fetchall()
            if not rows:
                continue
            obs = [(r["score"], r["fwd_return"]) for r in rows]
            out[(src, "*")] = alpha.skill_update(None, obs, config.HALF_LIFE)
            mine = [(r["score"], r["fwd_return"]) for r in rows if r["regime"] == regime]
            if mine:
                out[(src, regime)] = alpha.skill_update(None, mine, config.HALF_LIFE)
    return out


def calibration_buckets(conn) -> List[dict]:
    """Wins and counts per |score| bin of resolved ensemble predictions."""
    buckets = [{"wins": 0.0, "n": 0.0} for _ in range(config.CALIB_BINS)]
    with _db()(conn) as cur:
        cur.execute(
            """SELECT score_bin, COUNT(*) AS n, COUNT(*) FILTER (WHERE won) AS wins
               FROM signal_outcomes WHERE source = 'ensemble' AND resolved_at IS NOT NULL
                 AND excluded IS NULL AND score_bin IS NOT NULL GROUP BY score_bin"""
        )
        for r in cur.fetchall():
            if 0 <= r["score_bin"] < len(buckets):
                buckets[r["score_bin"]] = {"wins": float(r["wins"]), "n": float(r["n"])}
    return buckets


def statuses(conn) -> Dict[str, str]:
    with _db()(conn) as cur:
        cur.execute("SELECT strategy, status FROM strategy_status")
        return {r["strategy"]: r["status"] for r in cur.fetchall()}


def track_record(conn, source: str) -> List[float]:
    """Net directional return of each resolved prediction, oldest first:
    sign(score)·fwd_return − round-trip cost. Money is measured after costs, so a
    strategy is promoted (or stopped) on what it would have earned trading.
    Skill (IC) and calibration stay gross: they measure information, and the
    sizer charges costs separately, so charging them there too would count twice.
    """
    with _db()(conn) as cur:
        cur.execute("SELECT score, fwd_return, cost FROM signal_outcomes WHERE source = %s "
                    "AND resolved_at IS NOT NULL AND excluded IS NULL ORDER BY created_at, id", (source,))
        return [(1.0 if r["score"] > 0 else -1.0) * r["fwd_return"]
                - (r["cost"] if r["cost"] is not None else config.LEGACY_ROUND_TRIP_COST)
                for r in cur.fetchall()]


def calibration_report(conn) -> dict:
    """Brier score, Murphy decomposition and reliability of the sizing probabilities."""
    with _db()(conn) as cur:
        cur.execute("SELECT win_prob, won FROM signal_outcomes WHERE source = 'ensemble' "
                    "AND resolved_at IS NOT NULL AND excluded IS NULL AND win_prob IS NOT NULL AND won IS NOT NULL")
        rows = cur.fetchall()
    if not rows:
        return {"n": 0}
    return _quant().alpha.calibration_metrics([r["win_prob"] for r in rows], [r["won"] for r in rows], 10)
