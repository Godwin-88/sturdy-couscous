"""Breadth: 200 stocks forecast against their market and sector, every session, without an order (plan QMR1, SR7).

Five funds give about 90 separate results a year, and a weak signal needs thousands: what is left of 200 stocks once market
and sector are out moves on its own, so the same year teaches twenty times as much. Nothing here trades. A source is judged
by what it would have earned, both legs paid, and only its proof opens the question of trading it.

  review    once a quarter: the 200 stocks with the largest median dollars traded over 60 days, above $10, with two years of
            prices. The rule was fixed in advance, and past members keep their dates.
  forecast  after each close: slopes, scores and costs of every member. Made once, before the next close, or not at all.
  resolve   five sessions after the next close: the return less market and sector.

The numbers are the engine's (`alpha.behaviour`, `portfolio.relative`).
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

import pandas as pd
from loguru import logger
from psycopg2.extras import RealDictCursor, execute_values

from common import clock
from common.db import connect

from . import costs, market, prices, register
from ._compat import agent_module
from .db import jsonb

UNIVERSE = "Breadth"
RULE = {"names": 200, "median_days": 60, "least_price": 10.0, "years": 2, "every": "quarter"}
CANDIDATES = 320                        # the largest by the register's own 20-day figure; the rule is applied to these
SOURCES = {"reversal": "reversal_5d", "momentum": "momentum_12_1", "jump": "jump_drift"}
HORIZON, WINDOW = 5, 252
LOAD_DAYS = 800                         # calendar days: a year for the slopes, a year before it for the volatility forecast
BATCH = 40
MIN_MEMBERS = 50


def _utc(now: float) -> datetime:
    return datetime.fromtimestamp(now, tz=timezone.utc)


def _sessions():
    return agent_module("agency.sessions")


def _engine():
    from .quant import alpha
    return alpha


def _portfolio():
    from .quant import portfolio
    return portfolio


# ── who is in ────────────────────────────────────────────────────────────────
def choose(frames: Mapping[str, pd.DataFrame], day: date, rule: Mapping[str, Any] = RULE) -> tuple[Dict[str, float], Dict[str, str]]:
    """(the chosen with their median dollars a day, the refused with the reason). Pure: prices up to `day` only."""
    worth, refused = {}, {}
    for s, f in frames.items():
        f = f[[d <= day for d in f.index]]
        if len(f) < rule["median_days"] or _sessions().number(day) - _sessions().number(f.index[-1]) > 3:
            refused[s] = "no recent prices"
        elif f.index[0] > day - timedelta(days=365 * rule["years"] - 7):
            refused[s] = f"first price on {f.index[0]}; {rule['years']} years are needed"
        elif float(f["Close"].iloc[-1]) <= rule["least_price"]:
            refused[s] = f"costs ${rule['least_price']:g} or less"
        else:
            worth[s] = float((f["Close"] * f["Volume"]).tail(rule["median_days"]).median())
    top = sorted(worth, key=lambda s: (-worth[s], s))[:rule["names"]]
    return {s: worth[s] for s in top}, refused


def _quarter(d: date) -> tuple[int, int]:
    return d.year, (d.month - 1) // 3


def _loaded(names: Sequence[str], start: date, now: float) -> Dict[str, pd.DataFrame]:
    out: Dict[str, pd.DataFrame] = {}
    for i in range(0, len(names), BATCH):
        out.update(prices.load(names[i:i + BATCH], start, now=now))
    return out


def review(now: Optional[float] = None) -> Optional[Dict[str, float]]:
    """The members of the new quarter; None when this quarter's review was made."""
    now = clock.now() if now is None else now
    day = prices.last_final(market.MARKET, now)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(day) FROM universe_reviews WHERE universe = %s", (UNIVERSE,))
        last = cur.fetchone()[0]
        if last and _quarter(last) == _quarter(day):
            return None
        cur.execute("""SELECT symbol FROM assets WHERE class = 'stock' AND currency = 'USD' AND tradable IS NOT FALSE AND dollar_volume IS NOT NULL
                       ORDER BY dollar_volume DESC, symbol LIMIT %s""", (CANDIDATES,))
        names = [r[0] for r in cur.fetchall()]
    frames = _loaded(names, day - timedelta(days=LOAD_DAYS), now)
    chosen, refused = choose(frames, day)
    refused.update({s: "no prices at all" for s in names if s not in frames})
    if len(chosen) < MIN_MEMBERS:
        logger.warning(f"breadth: {len(chosen)} stocks meet the rule; {MIN_MEMBERS} are needed")
        return None
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM universes WHERE name = %s", (UNIVERSE,))
            if cur.fetchone() is None:
                register.create(conn, UNIVERSE)
        have = set(register.members(conn, UNIVERSE))
        for s in sorted(have ^ set(chosen)):
            register.set_member(conn, UNIVERSE, s, s in chosen, "rule", day)
        with conn.cursor() as cur:
            cur.execute("INSERT INTO universe_reviews (universe, day, rule, chosen, refused) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                        (UNIVERSE, day, jsonb(RULE), jsonb(chosen), jsonb(refused)))
    logger.info(f"breadth: {len(chosen)} stocks from {day}, {len(have - set(chosen))} left, {len(set(chosen) - have)} are new")
    return chosen


# ── forecasts ────────────────────────────────────────────────────────────────
def table(frames: Mapping[str, pd.DataFrame], names: Sequence[str], sectors: Mapping[str, Optional[str]], with_vols: bool = True) -> Dict[str, Any]:
    """What `alpha.behaviour` needs, joined on the market's own days. A day that a name lacks is None, never filled in."""
    m = frames[market.MARKET]["Close"]
    days = list(m.index[1:])
    funds: List[str] = []
    for s in names:
        f = market.SECTOR_FUND.get(sectors.get(s) or "")
        if f and f in frames and f not in funds and frames[f]["Close"].reindex(m.index).notna().all():
            funds.append(f)
    ret = lambda s: frames[s]["Close"].reindex(m.index).pct_change(fill_method=None).iloc[1:]
    clean = lambda v: [None if not math.isfinite(x) else float(x) for x in v]
    of = [market.SECTOR_FUND.get(sectors.get(s) or "") for s in names]
    vols = []
    for s in names if with_vols else ():
        vols.append(_daily_vols(frames[s], days))
    return {"days": days, "names": list(names), "funds": funds, "fund_of": [f if f in funds else None for f in of],
            "ask": {"returns": [clean(ret(s)) for s in names], "market": clean(ret(market.MARKET)), "funds": [clean(ret(f)) for f in funds],
                    "sector": [funds.index(f) if f in funds else None for f in of], "vols": vols}}


def _daily_vols(f: pd.DataFrame, days: Sequence[date]) -> List[Optional[float]]:
    """The volatility forecast made at each close for the next day (SR1); None where the name has too few prices."""
    from .quant import vol as engine
    try:
        out = engine.forecast(f[["Open", "High", "Low", "Close"]].to_numpy().tolist(), 1, history=True)
    except ValueError:
        return [None] * len(days)
    by = {f.index[h["day"]]: h["corrected"] / math.sqrt(252) for h in out.get("history") or []}
    return [by.get(d) for d in days]


def round_trip(symbol: str, f: pd.DataFrame, notional: float) -> float:
    """Cost there and back of a position held over the horizon, as a share of it, from the instrument's own volume and volatility."""
    px = float(f["Close"].iloc[-1])
    vol, adv = costs.inputs(f["Close"], f["Volume"])
    return costs.trade(symbol, px, notional / px, "sell", adv=adv, vol=vol, holding_days=HORIZON, opens_short=True).round_trip


def both_legs(own: float, market_cost: float, fund_cost: float, row: Mapping[str, Any]) -> float:
    """What the name costs with the market and sector positions beside it, as a share of the name's position."""
    g = row["gamma"] or 0.0
    return own + market_cost * abs(row["beta"] - g * (row["beta_sector"] or 0.0)) + fund_cost * abs(g)


def forecast(now: Optional[float] = None) -> int:
    """Slopes, scores and costs of every member after the last finished session. 0 when they are there or come too late."""
    now = clock.now() if now is None else now
    ss, day = _sessions(), prices.last_final(market.MARKET, now)
    entry = ss.add(day, 1)
    if _utc(now) >= datetime.combine(entry, ss.CLOSE, tzinfo=ss.NEW_YORK):
        return 0                        # its first price has passed: made now it would be no forecast
    with connect() as conn:
        names = register.members(conn, UNIVERSE)
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM relative_days WHERE session = %s LIMIT 1", (day,))
            if cur.fetchone() or len(names) < MIN_MEMBERS:
                return 0
    sectors = register.sectors(names)
    funds = sorted({f for s in names if (f := market.SECTOR_FUND.get(sectors.get(s) or ""))})
    frames = _loaded([market.MARKET, *funds, *names], day - timedelta(days=LOAD_DAYS), now)
    if market.MARKET not in frames or frames[market.MARKET].index[-1] != day:
        raise prices.NoPrices(f"{market.MARKET} has no price for {day}")
    names = [s for s in names if s in frames]
    t = table(frames, names, sectors)
    got = _engine().behaviour(**t["ask"], start=len(t["days"]) - 1, horizon=HORIZON)
    rows = got[-1]["rows"] if got else []
    if len(rows) < MIN_MEMBERS:
        raise prices.NoPrices(f"{len(rows)} of {len(names)} stocks have a whole year of prices")
    notional = agent_module("agency.config").COST_REF_NOTIONAL
    due, body, scores = ss.add(entry, HORIZON), [], []
    beside = {f: round_trip(f, frames[f], notional) for f in [market.MARKET, *t["funds"]]}
    for r in rows:
        s, fund = names[r["name"]], t["fund_of"][r["name"]]
        body.append((day, s, fund, r["beta"], r["gamma"], r["beta_sector"], r["sigma"], r["left"],
                     both_legs(round_trip(s, frames[s], notional), beside[market.MARKET], beside.get(fund, 0.0), r), HORIZON, _utc(now), entry, due))
        scores += [(source, day, s, r[key]) for key, source in SOURCES.items() if r[key]]
    with connect(30) as conn, conn.cursor() as cur:
        execute_values(cur, """INSERT INTO relative_days (session, symbol, fund, beta, gamma, beta_sector, sigma_h, residual, cost, horizon_days, made_at, entry_session, due_session)
                               VALUES %s ON CONFLICT DO NOTHING""", body)
        execute_values(cur, "INSERT INTO relative_scores (source, session, symbol, score) VALUES %s ON CONFLICT DO NOTHING", scores)
    logger.info(f"breadth: {len(rows)} stocks forecast after {day}, {len(names) - len(rows)} without a whole year of prices")
    return len(rows)


def resolve(now: Optional[float] = None) -> int:
    """Return less market and sector of every forecast that is over, from one series each. A missing price waits; after 20
    sessions it is given up, with the reason."""
    now = clock.now() if now is None else now
    day = prices.last_final(market.MARKET, now)
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT session, symbol, fund, beta, gamma, beta_sector, entry_session, due_session FROM relative_days WHERE resolved_at IS NULL AND due_session <= %s", (day,))
        due = cur.fetchall()
    if not due:
        return 0
    start = min(r["entry_session"] for r in due)
    names = sorted({r["symbol"] for r in due} | {r["fund"] for r in due if r["fund"]} | {market.MARKET})
    frames = _loaded(names, min(start, day - timedelta(days=LOAD_DAYS)), now)
    gw, pf, ss, rows = agent_module("trading.quant").gateway, _portfolio(), _sessions(), []

    def moved(s: str, r: Mapping[str, Any]) -> Optional[float]:
        c = frames[s]["Close"] if s in frames else {}
        a, b = c.get(r["entry_session"]), c.get(r["due_session"])
        return None if a is None or b is None else float(b) / float(a) - 1.0

    for r in due:
        own, spy, fund = moved(r["symbol"], r), moved(market.MARKET, r), moved(r["fund"], r) if r["fund"] else None
        if own is None or spy is None or (r["fund"] and fund is None):
            if ss.number(day) - ss.number(r["due_session"]) > 20:
                rows.append((r["session"], r["symbol"], None, "no price at the start or the end"))
            continue
        out = pf.relative(own, spy, r["beta"], fund, r["gamma"], r["beta_sector"])
        bad = gw.probable_split([own]) is not None
        rows.append((r["session"], r["symbol"], out, f"probable split or bad print: {own:+.2%}" if bad else None))
    with connect(30) as conn, conn.cursor() as cur:
        execute_values(cur, """UPDATE relative_days d SET outcome = v.outcome, excluded = v.excluded, resolved_at = v.at FROM (VALUES %s) AS v (session, symbol, outcome, excluded, at)
                               WHERE d.session = v.session AND d.symbol = v.symbol AND d.resolved_at IS NULL""",
                       [(a, b, c, e, _utc(now)) for a, b, c, e in rows], template="(%s::date, %s, %s::float8, %s, %s::timestamptz)")
    return len(rows)


# ── what the days say together ───────────────────────────────────────────────
def correlation(conn, sessions: int = 250) -> Optional[Dict[str, Any]]:
    """Mean correlation of what is left of the names, over the last sessions that they share; None under 60."""
    with conn.cursor() as cur:
        cur.execute("""SELECT session, symbol, residual FROM relative_days WHERE session IN (SELECT DISTINCT session FROM relative_days ORDER BY session DESC LIMIT %s)""", (sessions,))
        f = pd.DataFrame(cur.fetchall(), columns=["session", "symbol", "left"])
    if f.empty:
        return None
    wide = f.pivot(index="session", columns="symbol", values="left").sort_index()
    wide = wide.loc[:, wide.notna().mean() > 0.9].dropna()
    if len(wide) < 60 or wide.shape[1] < 2:
        return None
    return {"rho": _engine().mean_correlation(wide.to_numpy().T.tolist()), "names": wide.shape[1], "sessions": len(wide), "until": wide.index[-1].isoformat()}


def history(conn, source: str, since: Optional[date] = None) -> List[Dict[str, Any]]:
    """Every scored forecast of a source, with what explains it: oldest first."""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT d.session, d.entry_session, d.symbol, s.score, d.outcome, d.sigma_h, d.cost, d.beta, d.gamma, d.residual,
                              (SELECT m.score FROM relative_scores m WHERE m.source = %s AND m.session = d.session AND m.symbol = d.symbol) AS momentum,
                              (SELECT m.score FROM relative_scores m WHERE m.source = %s AND m.session = d.session AND m.symbol = d.symbol) AS reversal
                       FROM relative_scores s JOIN relative_days d USING (session, symbol)
                       WHERE s.source = %s AND d.outcome IS NOT NULL AND d.excluded IS NULL AND (%s::date IS NULL OR d.session >= %s) ORDER BY d.session, d.symbol""",
                    (SOURCES["momentum"], SOURCES["reversal"], source, since, since))
        return [dict(r) for r in cur.fetchall()]


def book(conn) -> Optional[Dict[str, Any]]:
    """What the newest forecasts would hold, and how much market and sector is left in it beside its two kinds of hedge: shown,
    not traded. Every source counts alike, because none has a proven skill."""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT d.symbol, d.fund, d.beta, d.gamma, d.beta_sector, d.session, avg(s.score) AS score FROM relative_days d JOIN relative_scores s USING (session, symbol)
                       WHERE d.session = (SELECT max(session) FROM relative_days) GROUP BY d.symbol, d.fund, d.beta, d.gamma, d.beta_sector, d.session ORDER BY d.symbol""")
        rows = cur.fetchall()
    gross = sum(abs(r["score"]) for r in rows)
    if not gross:
        return None
    w = [r["score"] / gross for r in rows]
    funds = sorted({r["fund"] for r in rows if r["fund"]})
    bs = [next(r["beta_sector"] for r in rows if r["fund"] == f) for f in funds]
    spy, hedge = _portfolio().offsets(w, [r["beta"] for r in rows], [funds.index(r["fund"]) if r["fund"] else None for r in rows], [r["gamma"] for r in rows], bs)
    each = {f: sum(x * r["gamma"] for x, r in zip(w, rows) if r["fund"] == f) for f in funds}      # sector held through the names
    left = [each[f] + h for f, h in zip(funds, hedge)]
    beta = sum(x * (r["beta"] - (r["gamma"] or 0.0) * (r["beta_sector"] or 0.0)) for x, r in zip(w, rows)) + sum(each[f] * b for f, b in zip(funds, bs)) + spy + sum(h * b for h, b in zip(hedge, bs))
    top = sorted(({"symbol": r["symbol"], "weight": x} for x, r in zip(w, rows)), key=lambda e: -abs(e["weight"]))
    return {"session": rows[0]["session"].isoformat(), "names": len(rows), "net": sum(w), "market": spy, "funds": dict(zip(funds, hedge)),
            "left_market": beta, "left_sector": max((abs(v) for v in left), default=0.0), "largest": top[:10]}


def refresh(now: Optional[float] = None) -> None:
    """Everything that is due, beside the cycles. A part that fails leaves the others alone, and is asked again in an hour."""
    from . import causes, proof
    for part in (review, forecast, resolve, proof.refresh, causes.refresh):
        try:
            part(now)
        except Exception as exc:
            logger.warning(f"{part.__module__.rsplit('.', 1)[-1]}, {part.__name__}: {type(exc).__name__}: {str(exc)[:200]}")
