"""What our own book earned, with the error of every figure, against the luck of the same trades (plan SR10, TDR10, TFR6, NR7).

One point for each session: the last net worth that was written on it. Money put in or taken out is left out of the return
(time-weighted). Under 60 days there is no ratio, only the count; a book that held options, or whose worst day is more than
five average gains, is read by its skew and its worst day, and needs 250 days before anything is said of skill."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Dict, List, Mapping, Optional, Sequence

from quant_engine import alpha
from quant_engine.risk import scenarios

from . import market, prices, pricing_context, thesis
from ._compat import agent_module
from .db import dict_cursor

LEAST, LEAST_RARE, YEAR, TAIL_DAYS = 60, 250, 252, 2600


class Refused(ValueError):
    """The figure may not leave the house. `missing` lists why."""

    def __init__(self, missing: Sequence[str]):
        super().__init__("; ".join(missing))
        self.missing = list(missing)


def days(conn, until: Optional[date] = None) -> List[Dict[str, Any]]:
    """{day, worth, flow, return} for each session from the first money on. Days without a cycle are not invented: the change
    since the last known worth falls on the next one. A session after `until` has not been held and is left out."""
    sessions = agent_module("agency.sessions")
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT (updated_at AT TIME ZONE 'America/New_York')::date AS day, (array_agg(nav ORDER BY id))[1]::float8 AS first,
                              (array_agg(nav ORDER BY id DESC))[1]::float8 AS worth, sum(flow)::float8 AS flow
                       FROM portfolio_state GROUP BY 1 ORDER BY 1""")
        rows = [dict(r) for r in cur.fetchall()]
    out: List[Dict[str, Any]] = []
    for r in rows:
        d = r["day"]
        while not sessions.is_session(d):       # a coin moves on Saturday; its change belongs to Monday
            d += timedelta(days=1)
        if until and d > until:
            continue
        if out and out[-1]["day"] == d:
            out[-1].update(worth=r["worth"], flow=out[-1]["flow"] + r["flow"])
        else:
            out.append({"day": d, "worth": r["worth"], "flow": r["flow"] if out else 0.0, "first": r["first"]})
    before = None
    for p in out:
        p["return"] = None if before is None or before <= 0 else (p["worth"] - p["flow"]) / before - 1
        before = p["worth"]
    return out


def held(conn, asked: Sequence[date]) -> Dict[str, List[float]]:
    """Signed quantity of each share and coin at the end of each day, from the fills."""
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT o.symbol, (f.filled_at AT TIME ZONE 'America/New_York')::date AS day, sum(CASE WHEN o.side = 'buy' THEN f.quantity ELSE -f.quantity END)::float8 AS q
                       FROM fills f JOIN orders o USING (client_order_id) WHERE o.asset_class IN ('equity', 'crypto') GROUP BY 1, 2 ORDER BY 1, 2""")
        rows = cur.fetchall()
    out: Dict[str, List[float]] = {}
    for s in {r["symbol"] for r in rows}:
        moves = [(r["day"], r["q"]) for r in rows if r["symbol"] == s]
        out[s] = [math.fsum(q for d, q in moves if d <= day) for day in asked]
    return out


def _luck(conn, points: Sequence[Mapping[str, Any]], seed: int) -> Optional[Dict[str, Any]]:
    """The 5-95% range of 1,000 histories with the same holdings on shuffled days, so without skill (QMR3)."""
    asked = [p["day"] for p in points]
    q = held(conn, asked)
    if not q:
        return None
    close = prices.load(list(q), asked[0] - timedelta(days=10), fetch=False)
    weights, moves = [], []
    for s, n in q.items():
        if s not in close:
            return None
        c = close[s]["Close"].reindex(sorted({*close[s].index, *asked})).ffill()
        r = [c.get(b) / c.get(a) - 1 for a, b in zip(asked, asked[1:])]
        if any(not math.isfinite(x) for x in r):
            return None
        moves.append(r)
        weights.append([n[i] * float(c.get(a)) / points[i]["worth"] for i, a in enumerate(asked[:-1])])
    return scenarios.luck([p["return"] for p in points[1:]], YEAR, weights=weights, assets=moves, paths=1000, seed=seed)


def rare(options: bool, r: Optional[Mapping[str, Any]]) -> bool:
    """Is this a record whose ratio hides its risk? (Taleb, Dynamic Hedging; Sinclair ch. 10)"""
    return options or ((r or {}).get("worst_over_average_win") or 0) > 5


def report(conn, now: float, seed: int = 0) -> Dict[str, Any]:
    points = days(conn, market.today(now))
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FILTER (WHERE o.asset_class = 'option'), count(*) FILTER (WHERE o.mode = 'live'), count(*), coalesce(sum(f.fee), 0)::float8 FROM fills f JOIN orders o USING (client_order_id)")
        options, live, trades, fees = cur.fetchone()
    r = [p["return"] for p in points[1:] if p["return"] is not None]
    record = alpha.record(r, YEAR) if r else None
    if record:
        rate, before = pricing_context.bill_rate(now), points[0]["day"]
        over = []
        for p in points[1:]:
            over.append(round(p["return"] - math.expm1(rate * (p["day"] - before).days / 365), 12))
            before = p["day"]
        above = alpha.record(over, YEAR)
        record.update(sharpe=above["sharpe"], sharpe_error=above["sharpe_error"])
        fall = record["drawdown"]
        for k in ("peak", "trough", "recovered"):
            fall[k] = None if fall[k] is None else str(points[min(fall[k], len(points) - 1)]["day"])
    is_rare = rare(bool(options), record)
    enough = len(r) >= (LEAST_RARE if is_rare else LEAST)
    chance = _luck(conn, points, seed) if enough and not options else None
    out = {"label": "real money" if live else "paper money", "days": [{k: p[k] for k in ("day", "worth", "flow", "return")} for p in points], "n": len(r), "least": LEAST_RARE if is_rare else LEAST,
           "enough": enough, "rare": is_rare, "options": bool(options), "record": record, "luck": chance, "tails": scenarios.tails(r) if len(r) >= LEAST else None, "trades": trades, "fees": fees, "kinds": thesis.results(conn)}
    try:
        out["claim"], out["withheld"] = claim(out["label"], record, points[0]["day"] if points else None, points[-1]["day"] if points else None, out["least"]), []
    except Refused as exc:
        out["claim"], out["withheld"] = None, exc.missing
    return out


def claim(label: Optional[str], record: Optional[Mapping[str, Any]], first: Optional[date], last: Optional[date], least: int = LEAST, *, net: bool = True, why_not: Optional[str] = None) -> Dict[str, Any]:
    """A figure as it may be shown to others: after costs, with its error, its period and what money it was. Anything less is
    refused with what is missing (NR7). A result of fitting the past is called that, and never what to expect."""
    missing = []
    if why_not:
        missing.append(why_not)
    if not net:
        missing.append("it is before costs")
    if not label:
        missing.append("it does not say whether the money was real")
    if not first or not last:
        missing.append("it has no period")
    n = (record or {}).get("n") or 0
    if n < least:
        missing.append(f"it has {n} of at least {least} days")
    elif record.get("sharpe") is None or record.get("sharpe_error") is None:
        missing.append("it has no error band")
    if missing:
        raise Refused(missing)
    years = n / YEAR
    # The mean's own error: σ/√T. A growth rate without it is the most common way to mislead with a true figure.
    band = 1.96 * record["annual_vol"] / math.sqrt(years)
    return {"basis": label, "first": str(first), "last": str(last), "days": n, "net_of_costs": True, "return_a_year": record["annual_return"] if record["annual_return"] is not None else None,
            "return_a_year_95": [record["total_return"] / years - band, record["total_return"] / years + band], "total_return": record["total_return"], "sharpe": record["sharpe"], "sharpe_error": record["sharpe_error"],
            "worst_fall": record["drawdown"]["depth"], "worst_day": record["worst"], "skew": record["skew"],
            "note": "Past results do not say what will come." + (" A test over the past, chosen after looking at it: no expectation for real trading." if "test" in label else "")}


def tails(conn, now: float) -> Dict[str, Any]:
    """How heavy the tails of each holding and of the present book are, from up to ten years of days (TFR6)."""
    with dict_cursor(conn) as cur:
        cur.execute("SELECT ticker, sum(quantity * CASE WHEN direction = 'buy' THEN 1 ELSE -1 END)::float8 AS q, max(current_price)::float8 AS p FROM positions WHERE status = 'open' AND asset_class IN ('equity', 'crypto') GROUP BY 1")
        open_ = {r["ticker"]: r["q"] * r["p"] for r in cur.fetchall() if r["p"]}
        cur.execute("SELECT count(*) AS n FROM positions WHERE status = 'open' AND asset_class = 'option'")
        options = cur.fetchone()["n"]
    got = prices.load(list(open_), market.today(now) - timedelta(days=int(TAIL_DAYS * 1.46)), now=now, fetch=False) if open_ else {}
    rows = []
    for s in sorted(got, key=lambda x: -abs(open_[x])):
        r = got[s]["Close"].pct_change().dropna()
        if len(r) >= LEAST:
            rows.append({"name": s, "value": open_[s], **scenarios.tails([float(x) for x in r])})
    book = None
    if got and len(got) == len(open_):
        import pandas as pd
        f = pd.concat({s: got[s]["Close"] for s in got}, axis=1).dropna().pct_change().dropna()
        gross = sum(abs(v) for v in open_.values())
        if len(f) >= LEAST and gross > 0:
            book = {"name": "All of them together", "value": sum(open_.values()), **scenarios.tails([float(sum(open_[s] * x[s] for s in got) / gross) for _, x in f.iterrows()])}
    return {"rows": rows, "book": book, "options": options, "lost": sorted(set(open_) - {r["name"] for r in rows})}


__all__ = ["LEAST", "LEAST_RARE", "Refused", "claim", "days", "rare", "report", "tails"]
