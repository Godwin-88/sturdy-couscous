"""Postgres I/O for the agency layer (tables in migrations/003_agency.sql).

Every prediction is recorded, but only the first per source, ticker and trading
session made in market hours is evidence (`scored`): the agent repeats itself every
few minutes, and repeats say nothing new. An outcome is the return from the close
of that session to the close H sessions later, read from one adjusted price series,
so it does not depend on when the agent happens to run. Skill and edge are
recomputed from the resolved rows by the Rust engine (`alpha.evidence`).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from . import config, sessions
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
    rows = [(src, tk, float(z), None) for src, tk, z in raw]
    rows += [("ensemble", e["ticker"], float(e["score"]), e.get("win_prob")) for e in ensemble]
    from . import promotion
    allowed = promotion.may_record(conn, {r[0] for r in rows})      # a model without an admitted card says nothing (QMR4)
    rows = [r for r in rows if r[0] in allowed]
    session, market_open = sessions.place(now)
    due_session = sessions.add(session, horizon_days)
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
                """INSERT INTO signal_outcomes (cycle_id, source, regime, ticker, score, win_prob, horizon_days,
                                                entry_price, created_at, due_at, cost, session, due_session, scored)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                           %s AND NOT EXISTS (SELECT 1 FROM signal_outcomes
                                              WHERE source = %s AND ticker = %s AND session = %s AND scored))
                   ON CONFLICT (cycle_id, source, ticker) DO NOTHING""",
                (cycle_id, src, regime, tk, z, p, horizon_days, float(px), now, sessions.settled_at(due_session),
                 c, session, due_session, market_open, src, tk, session),
            )
            n += cur.rowcount
    return n


def adopt_legacy(conn) -> int:
    """Place rows recorded before sessions were kept, once.

    The first row in market hours per source, ticker and session becomes the scored
    one. An outcome already filled in for such a row used the price at whatever time
    the agent ran, so it is cleared and measured again at the right close.
    """
    with _db()(conn) as cur:
        cur.execute("SELECT id, source, ticker, created_at, horizon_days FROM signal_outcomes "
                    "WHERE session IS NULL ORDER BY created_at, id")
        rows = cur.fetchall()
        if not rows:
            return 0
        cur.execute("SELECT source, ticker, session FROM signal_outcomes WHERE scored")
        taken = {(r["source"], r["ticker"], r["session"]) for r in cur.fetchall()}
    with conn.cursor() as cur:
        for r in rows:
            session, market_open = sessions.place(r["created_at"])
            due = sessions.add(session, r["horizon_days"])
            key = (r["source"], r["ticker"], session)
            scored = market_open and key not in taken
            if scored:
                taken.add(key)
            cur.execute(
                """UPDATE signal_outcomes SET session = %s, due_session = %s, due_at = %s, scored = %s,
                          exit_price = NULL, fwd_return = NULL, won = NULL, resolved_at = NULL, excluded = NULL
                   WHERE id = %s""",
                (session, due, sessions.settled_at(due), scored, r["id"]),
            )
    return len(rows)


def _by_date(series) -> Dict[Any, float]:
    if series is None:
        return {}
    return {ts.date(): float(v) for ts, v in series.dropna().items() if v > 0}


def _horizon_vol(closes: Mapping[Any, float], session, horizon: int) -> Optional[float]:
    """σ over the horizon known at the forecast's session: √H times the daily volatility of
    the last 60 returns up to its close. None with fewer than 20."""
    xs = [closes[d] for d in sorted(closes) if d <= session][-61:]
    rets = [b / a - 1.0 for a, b in zip(xs, xs[1:])]
    if len(rets) < 20:
        return None
    m = sum(rets) / len(rets)
    s = (sum((r - m) ** 2 for r in rets) / (len(rets) - 1) * horizon) ** 0.5
    return s if s > 0 else None


def resolve_due(conn, now: datetime, closes: Callable[[str], Any]) -> int:
    """Score every evidence row whose due session has settled.

    `closes(ticker)` is its daily adjusted close series, indexed by date. The return runs
    from the close of the forecast's session to the close of its due session, both
    from that one series, so dividends and splits are handled alike and a late run
    gives the same answer. If either close is missing the row stays pending.
    A return that still looks like an unadjusted split or a bad print (Rust
    `probable_split`) is recorded but `excluded`: it says nothing about the forecast.
    """
    gw = _quant().gateway
    with _db()(conn) as cur:
        cur.execute("SELECT id, ticker, score, session, due_session, horizon_days FROM signal_outcomes "
                    "WHERE scored AND resolved_at IS NULL AND due_at <= %s ORDER BY id FOR UPDATE SKIP LOCKED",
                    (now,))
        due = cur.fetchall()
    cache: Dict[str, Dict[Any, float]] = {}
    n = 0
    with conn.cursor() as cur:
        for r in due:
            tk = r["ticker"]
            if tk not in cache:
                cache[tk] = _by_date(closes(tk))
            entry, exit_ = cache[tk].get(r["session"]), cache[tk].get(r["due_session"])
            if entry is None or exit_ is None:
                continue
            ret = exit_ / entry - 1.0
            bad = gw.probable_split([ret]) is not None
            cur.execute(
                "UPDATE signal_outcomes SET exit_price = %s, fwd_return = %s, won = %s, sigma_h = %s, "
                "resolved_at = %s, excluded = %s WHERE id = %s",
                (exit_, ret, None if bad else (ret > 0) == (r["score"] > 0) and ret != 0,
                 _horizon_vol(cache[tk], r["session"], r["horizon_days"]), now,
                 f"probable split or bad print: horizon return {ret:+.2%}" if bad else None, r["id"]),
            )
            n += 1
    return n


NO_EVIDENCE = {"estimate": 0.0, "n_eff": 0.0, "n_obs": 0, "n_sessions": 0, "rho": 1.0}


def _half_life(conn) -> float:
    """The owner's setting if one was made, else the configured default."""
    with _db()(conn) as cur:
        cur.execute("SELECT value FROM owner_settings WHERE name = 'evidence_half_life' AND refused IS NULL "
                    "ORDER BY id DESC LIMIT 1")
        row = cur.fetchone()
    return float(row["value"]) if row else config.HALF_LIFE


def evidence(conn, sources: Iterable[str], regime: str, now: datetime,
             horizon_days: int = config.HORIZON_DAYS, states: Optional[Mapping[str, float]] = None) -> Dict[str, dict]:
    """What each source's resolved forecasts are worth (Rust `alpha.evidence`).

    Per source: `regime` and `other`, its information coefficient in this regime and in
    all the others (kept apart, so no outcome is counted twice), `all`, over every
    regime, and `timing`, its edge per bet with each instrument's drift removed. With `states`
    (regime → its probability now) the first two are also given for each of them. `tail`
    says whether rare large losses are possible and the mean profit with them fitted.
    """
    alpha = _quant().alpha
    as_of = sessions.number(sessions.place(now)[0])
    half_life = _half_life(conn)
    out: Dict[str, dict] = {}
    with _db()(conn) as cur:
        for src in sorted(set(sources)):
            cur.execute(
                """SELECT session, ticker, score, fwd_return, sigma_h, regime FROM signal_outcomes
                   WHERE source = %s AND scored AND resolved_at IS NOT NULL AND excluded IS NULL
                   ORDER BY session DESC, ticker LIMIT %s""",
                (src, config.HISTORY_LIMIT),
            )
            rows = cur.fetchall()
            obs = [{"session": sessions.number(r["session"]), "ticker": r["ticker"], "x": r["score"],
                    "y": r["fwd_return"], "sigma": r["sigma_h"]} for r in rows]

            def worth(keep) -> dict:
                sel = [o for o, r in zip(obs, rows) if keep(r["regime"])]
                if not sel:
                    return {"information": dict(NO_EVIDENCE), "timing": dict(NO_EVIDENCE)}
                return alpha.evidence(sel, as_of, half_life, horizon_days)

            everything = worth(lambda _: True)
            out[src] = {"regime": worth(lambda g: g == regime)["information"],
                        "other": worth(lambda g: g != regime)["information"],
                        "all": everything["information"], "timing": everything["timing"],
                        "states": [{"name": s, "p": p, "regime": worth(lambda g: g == s)["information"],
                                    "other": worth(lambda g: g != s)["information"]} for s, p in sorted((states or {}).items())]}
    for src, e in out.items():
        rare = alpha.rare_loss(track_record(conn, src))
        e["tail"] = {"applies": rare["applies"] or src in config.OPTION_SELLERS, "mean": rare["plug_in_mean"]}
    return out


def correlations(conn, sources: Iterable[str]) -> Dict[str, Any]:
    """How alike the forecasts of each pair of sources were: the correlation of their scores where both spoke of the same
    name on the same session, and the number of sessions. Under 20 sessions a pair is unknown."""
    names = sorted(set(sources))
    if len(names) < 2:
        return {"pairs": []}
    with _db()(conn) as cur:
        cur.execute("""SELECT a.source AS a, b.source AS b, corr(a.score, b.score)::float8 AS rho, count(DISTINCT a.session) AS days
                       FROM signal_outcomes a JOIN signal_outcomes b ON b.ticker = a.ticker AND b.session = a.session AND b.scored AND b.source > a.source
                       WHERE a.scored AND a.source = ANY(%s) AND b.source = ANY(%s) GROUP BY 1, 2""", (names, names))
        return {"pairs": [dict(r) for r in cur.fetchall() if r["rho"] is not None and r["days"] >= 20]}


def statuses(conn) -> Dict[str, str]:
    with _db()(conn) as cur:
        cur.execute("SELECT strategy, status FROM strategy_status")
        return {r["strategy"]: r["status"] for r in cur.fetchall()}


def _apart(rows: Iterable[Mapping[str, Any]]) -> List[List[Mapping[str, Any]]]:
    """The forecasts of each session that do not overlap with the ones taken before it."""
    by_session: Dict[Any, List[Mapping[str, Any]]] = {}
    for r in rows:
        by_session.setdefault(r["session"], []).append(r)
    out, free_from = [], None
    for session, group in sorted(by_session.items()):
        k = sessions.number(session)
        if free_from is None or k >= free_from:
            free_from = k + max(r["horizon_days"] for r in group)
            out.append(group)
    return out


def track_record(conn, source: str, since=None) -> List[float]:
    """Net returns of independent bets, oldest first: sign(score)·return − round-trip cost.

    One figure per holding period: the mean over instruments of the forecasts made in
    a session, taking the first session and then each next one at least a full horizon
    later. Overlapping outcomes are not separate bets, and the tests that read this
    (Sharpe, promotion, strategy breaker) assume separate bets.
    Money is measured after costs; skill (IC) stays gross, because the sizer charges
    costs separately and charging them there too would count twice.
    `since`: only forecasts made from that time on.
    """
    with _db()(conn) as cur:
        cur.execute("SELECT session, horizon_days, score, fwd_return, cost FROM signal_outcomes WHERE source = %s "
                    "AND scored AND resolved_at IS NOT NULL AND excluded IS NULL AND (%s::timestamptz IS NULL OR created_at >= %s) ORDER BY session, ticker",
                    (source, since, since))
        rows = cur.fetchall()
    out: List[float] = []
    for group in _apart(rows):
        nets = [(1.0 if r["score"] > 0 else -1.0) * r["fwd_return"]
                - (r["cost"] if r["cost"] is not None else config.LEGACY_ROUND_TRIP_COST) for r in group]
        out.append(sum(nets) / len(nets))
    return out


def standard_record(conn, source: str) -> List[float]:
    """The bets of `track_record` in units of the volatility that was known when each was made: net return over σ of its horizon,
    the mean over the instruments of a session. Their mean varies by at most 1, however alike they are, so a test that takes
    1 is never too quick. A forecast without that volatility says nothing here."""
    with _db()(conn) as cur:
        cur.execute("SELECT session, horizon_days, score, fwd_return, cost, sigma_h FROM signal_outcomes WHERE source = %s AND scored AND resolved_at IS NOT NULL "
                    "AND excluded IS NULL AND sigma_h > 0 ORDER BY session, ticker", (source,))
        rows = cur.fetchall()
    return [sum(((1.0 if r["score"] > 0 else -1.0) * r["fwd_return"] - (r["cost"] if r["cost"] is not None else config.LEGACY_ROUND_TRIP_COST)) / r["sigma_h"] for r in g) / len(g)
            for g in _apart(rows)]


def calibration_report(conn) -> dict:
    """Brier score, Murphy decomposition and reliability of the ensemble's P(win).

    P(win) is the chance of beating the instrument's drift; the drift itself is not a
    forecast, so on a rising market observed long wins run a little above it.
    """
    with _db()(conn) as cur:
        cur.execute("SELECT win_prob, won FROM signal_outcomes WHERE source = 'ensemble' AND scored "
                    "AND resolved_at IS NOT NULL AND excluded IS NULL AND win_prob IS NOT NULL AND won IS NOT NULL")
        rows = cur.fetchall()
    if not rows:
        return {"n": 0}
    return _quant().alpha.calibration_metrics([r["win_prob"] for r in rows], [r["won"] for r in rows], 10)
