"""Charts for the Workspace page: what can be drawn, the data of one chart, and saved layouts.

These prices are for looking at. Orders, sizes and risk use the gate's own data (agent/trading/market.py).
A chart that cannot be drawn answers `status: "unavailable"` with the reason; nothing is filled in or made up.
"""
from __future__ import annotations

import json
import math
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from loguru import logger
from pydantic import BaseModel, Field, field_validator

import chart_feeds as feeds
import option_history
from agent.trading import pricing_context, quant
from agent.trading.db import connect
from chart_feeds import DAYS, EVERY, FINE, RANGES, SPOKEN, NoData, Yahoo, cached, iso, many, when
from common import chart_shapes as cs
from common.chart_shapes import NotEnough

router = APIRouter(prefix="/charts", tags=["charts"])

MAX_PANELS = 6
MAX_WORKSPACES = 50
ALL, FINE_R = RANGES, list(FINE)
PRICES = ["auto", "yahoo", "kraken", "alpaca"]     # sources a price chart can use
ANY = PRICES + ["treasury", "fred", "ledger", "option"]

DOW = ("AAPL AMGN AMZN AXP BA CAT CRM CSCO CVX DIS GS HD HON IBM JNJ JPM KO MCD MMM MRK MSFT NKE NVDA PG SHW TRV "
       "UNH V VZ WMT").split()

# id, code to type, name, group, symbols (min, max), sources, what it answers, periods, option
CATALOG: List[Dict[str, Any]] = [
    dict(id="line", code="GP", name="Line", group="Price", min=1, max=1, sources=ANY, hint="The closing price over time", ranges=ALL),
    dict(id="area", code="GPA", name="Area", group="Price", min=1, max=1, sources=ANY, hint="The closing price, filled", ranges=ALL),
    dict(id="bars", code="GPO", name="Open-high-low-close bars", group="Price", min=1, max=1, sources=PRICES, hint="The range of each period", ranges=ALL),
    dict(id="candles", code="GPC", name="Candles", group="Price", min=1, max=1, sources=PRICES, hint="The range of each period, with volume", ranges=ALL),
    dict(id="spread", code="HS", name="Spread", group="Price", min=2, max=2, sources=ANY, hint="First price minus second", ranges=ALL),
    dict(id="ratio", code="HSR", name="Ratio", group="Price", min=2, max=2, sources=ANY, hint="First price divided by second", ranges=ALL),
    dict(id="compare", code="COMP", name="Compare", group="Price", min=2, max=6, views=["auto", "growth", "actual", "scaled"], sources=ANY, hint="Up to six lines on the same dates", ranges=ALL),
    dict(id="drawdown", code="DD", name="Fall from the top", group="Price", min=1, max=1, sources=PRICES, hint="How far below its best level so far", ranges=ALL),
    dict(id="months", code="SEAS", name="Month by month", group="Price", min=1, max=1, sources=PRICES, hint="Return of each calendar month", ranges=["1Y", "5Y", "MAX"]),
    dict(id="renko", code="RENKO", name="Renko", group="Price without time", min=1, max=1, sources=PRICES, hint="A brick each time price moves one size", ranges=ALL, size="Brick size"),
    dict(id="range-bars", code="RBAR", name="Range bars", group="Price without time", min=1, max=1, sources=PRICES, hint="A bar each time price covers one size", ranges=FINE_R, size="Bar height"),
    dict(id="kase", code="KBAR", name="Kase bars", group="Price without time", min=1, max=1, sources=PRICES, hint="A bar each time price covers a share of its usual daily range", ranges=FINE_R, size="Share of daily range, %"),
    dict(id="pnf", code="PNF", name="Point and figure", group="Price without time", min=1, max=1, sources=PRICES, hint="Columns of rises and falls, three boxes to turn", ranges=ALL, size="Box size"),
    dict(id="ticks", code="TICK", name="Tick bars", group="Price without time", min=1, max=1, sources=["kraken"], hint="A bar for every so many trades", ranges=[], size="Trades per bar"),
    dict(id="market-profile", code="MP", name="Market profile", group="Trading activity", min=1, max=1, sources=PRICES, hint="Which prices the last session spent its time at", ranges=[]),
    dict(id="volume-profile", code="VP", name="Volume profile", group="Trading activity", min=1, max=1, sources=PRICES, hint="Which prices traded the most", ranges=["1D", "5D", "1M", "3M", "6M", "1Y"]),
    dict(id="footprint", code="FP", name="Footprint", group="Trading activity", min=1, max=1, sources=["kraken"], hint="Buyers against sellers at each price", ranges=[]),
    dict(id="depth", code="DOM", name="Order book", group="Trading activity", min=1, max=1, sources=["kraken"], hint="Orders waiting on both sides", ranges=[]),
    dict(id="curve", code="GC", name="Yield curve", group="Curves and relations", min=0, max=0, sources=["treasury"], hint="US government borrowing cost by term", ranges=[]),
    dict(id="slope", code="CRV", name="Curve slope", group="Curves and relations", min=0, max=0, sources=["treasury"], hint="Ten-year minus two-year yield", ranges=["3M", "6M", "1Y"]),
    dict(id="skew", code="SKEW", name="Volatility skew", group="Curves and relations", min=1, max=1, sources=["yahoo"], hint="Expected movement by strike, three expiries", ranges=[]),
    dict(id="vol-surface", code="OVME", name="Volatility surface", group="Curves and relations", min=1, max=1, sources=["yahoo"], hint="Expected movement by strike and expiry", ranges=[]),
    dict(id="greeks-strike", code="GKS", name="Greeks by strike", group="Curves and relations", min=1, max=1, views=["delta", "gamma", "theta", "vega"], sources=["yahoo"], hint="Delta, gamma, theta or vega of calls by strike, three expiries", ranges=[]),
    dict(id="rotation", code="RRG", name="Relative rotation", group="Curves and relations", min=2, max=7, sources=["yahoo"], hint="Who leads and who lags the first symbol", ranges=[]),
    dict(id="correlation", code="CORR", name="Correlation", group="Curves and relations", min=2, max=8, sources=PRICES, hint="Which prices move together", ranges=["3M", "6M", "1Y", "5Y"]),
    dict(id="breadth", code="ADL", name="Advance and decline", group="Curves and relations", min=0, max=0, sources=["yahoo"], hint="How many of the Dow 30 rise or fall", ranges=["3M", "6M", "1Y"]),
    dict(id="scatter", code="RVR", name="Risk against return", group="Risk and results", min=2, max=8, sources=PRICES, hint="Yearly movement against yearly return", ranges=["6M", "1Y", "5Y"]),
    dict(id="holdings-map", code="HMAP", name="Holdings map", group="Risk and results", min=0, max=0, sources=["ledger"], hint="What you hold, by size and result", ranges=[]),
    dict(id="net-worth", code="NAV", name="Net worth", group="Risk and results", min=0, max=0, sources=["ledger"], hint="Your practice account over time", ranges=["1M", "3M", "6M", "1Y", "MAX"]),
    dict(id="bridge", code="WTR", name="What changed", group="Risk and results", min=0, max=0, sources=["ledger"], hint="From the first value to the last, step by step", ranges=["1M", "3M", "6M", "1Y", "MAX"]),
    dict(id="limits", code="LIM", name="Limits used", group="Risk and results", min=0, max=0, sources=["ledger"], hint="How much of each loss limit is used", ranges=[]),
    dict(id="mix", code="MIX", name="Mix over time", group="Risk and results", min=0, max=0, sources=["ledger"], hint="Share of each holding, day by day", ranges=[],
         missing="This needs a record of every holding at the end of each day. The platform starts keeping it in step 11 of the plan."),
]
BY_ID = {c["id"]: c for c in CATALOG}


# ── Sources ──────────────────────────────────────────────────────────────────

def sources() -> List[Dict[str, Any]]:
    """What the source list on the page offers, and why a source is not ready."""
    fields = [{"id": "", "name": "Close"}] + [{"id": k, "name": v} for k, v in feeds.FIELDS.items()]
    named = lambda d: [{"id": k, "name": v[0]} for k, v in d.items()]
    return [
        {"id": "auto", "name": "Best available", "why_not": None, "fields": fields, "about": "Yahoo Finance for prices; Kraken where every trade is needed"},
        *({"id": c.id, "name": c.name, "why_not": c.why_not(), "fields": fields,
           "about": {"yahoo": "Shares, funds, indices, currencies, crypto; about 15 minutes late for some markets",
                     "kraken": "Crypto, live", "alpaca": "US shares on one exchange, live; a small part of all volume"}[c.id]}
          for c in feeds.PRICE_SOURCES.values()),
        {"id": "treasury", "name": "US Treasury", "why_not": None, "codes": [{"id": k, "name": f"US {k} yield"} for k in feeds.TERMS],
         "about": "Government yields, once a day"},
        {"id": "fred", "name": "FRED", "why_not": None if feeds.env("FRED_API_KEY") else "Connect FRED under Settings, Connections. The key is free.",
         "codes": named(feeds.FRED), "about": "Economic figures"},
        {"id": "ledger", "name": "Your account", "why_not": None, "codes": named(feeds.LEDGER), "about": "What the platform recorded"},
        {"id": "option", "name": "Option contract", "why_not": option_history.why_not(), "fields": [{"id": "" if k == "price" else k, "name": v} for k, v in option_history.FIELDS.items()],
         "about": "Price, implied volatility and Greeks of one contract, once a day"},
    ]


def trades(symbol: str) -> List[Dict]:
    out = [{"t": iso(float(x[2])), "p": float(x[0]), "q": float(x[1]), "side": "buy" if x[3] == "b" else "sell"}
           for x in every_trade("Trades", symbol, 1000)]
    if len(out) < 2:
        raise NoData(f"There are no recent trades in {symbol}.")
    return out


def every_trade(method: str, symbol: str, count: int):
    if not feeds.PAIR.fullmatch(symbol):
        raise NoData(f"This chart needs every trade or the full order book. For shares that takes a paid data feed, which is not "
                     f"connected. It works for crypto, for example BTC-USD; {symbol} is not a crypto pair.")
    return feeds.kraken(method, symbol, count=count)


def option_chain(symbol: str, expiries: int) -> Dict[str, Any]:
    """Out-of-the-money options with a bid, a few expiries spread over the listed ones."""
    def load():
        import yfinance as yf

        try:
            t = yf.Ticker(symbol)
            today = datetime.now(timezone.utc).date()
            days = [(e, (datetime.strptime(e, "%Y-%m-%d").date() - today).days) for e in t.options]
        except Exception as e:
            logger.warning(f"chart options for {symbol}: {type(e).__name__}")
            raise NoData(f"Yahoo Finance did not answer for options on {symbol}.")
        picked: List[tuple] = []
        for want in (30, 90, 180, 14, 60, 270)[:expiries]:       # closest listed expiry to each term
            left = [d for d in days if d[1] >= 7 and d not in picked]
            if left:
                picked.append(min(left, key=lambda d: abs(d[1] - want)))
        if not picked:
            raise NoData(f"There are no listed options on {symbol}.")

        def one(e):
            c = yf.Ticker(symbol).option_chain(e[0])
            return e, c

        try:
            got = many(sorted(picked, key=lambda d: d[1]), one)
        except Exception as e:
            logger.warning(f"chart options for {symbol}: {type(e).__name__}")
            raise NoData(f"Yahoo Finance did not answer for options on {symbol}.")
        return got
    got = cached(f"o:{symbol}:{expiries}", 300, load)
    last = Yahoo.bars(symbol, "5D", "15m")[0][-1]
    spot, out = last["c"], []
    for (day, dte), chain in got:
        years = (datetime.fromisoformat(day + "T21:00:00+00:00") - when(last["t"])).total_seconds() / (365 * 86400)
        try:
            rate = pricing_context.rate(date.fromisoformat(day), time.time())
        except LookupError:
            raise NoData("The Treasury's interest rates are not known, so no volatility can be worked out.")
        mids = []
        for frame in (chain.calls, chain.puts):
            side = {}
            for k, bid, ask in zip(frame["strike"], frame["bid"], frame["ask"]):
                k, bid, ask = float(k), float(bid or 0), float(ask or 0)
                if 0 < bid < ask and ask - bid <= max(0.10, 0.25 * (bid + ask) / 2):      # a wide quote says little
                    side[k] = (bid + ask) / 2
            mids.append(side)
        fwd = quant.implied_forward(mids[0], mids[1], spot, rate, years) if years > 0 else None
        if not fwd:
            continue
        pts = []
        for k in sorted(mids[0].keys() | mids[1].keys()):
            right = "C" if k >= fwd else "P"                       # the out-of-the-money side trades and holds little else
            mid = mids[0 if right == "C" else 1].get(k)
            iv = quant.implied_vol(mid, fwd, k, years, rate, right) if mid and abs(k / spot - 1) <= 0.2 else None
            if iv:
                pts.append((100 * k / spot, 100 * iv))
        if len(pts) >= 5:
            out.append({"expiry": day, "days": dte, "points": cs.in_line(pts), "years": years, "rate": rate, "base": fwd * math.exp(-rate * years)})
    if not out:
        raise NoData(f"There are no options on {symbol} with a usable price on both sides right now. Outside market hours this is normal.")
    return {"spot": spot, "expiries": out, "t": last["t"]}


# ── The book ─────────────────────────────────────────────────────────────────

def net_worth(rng: str) -> Dict:
    rows = feeds.book_rows(rng)
    if sum(r["nav"] is not None for r in rows) < 2:
        raise NoData("There are fewer than two known values of the account in this period, so there is nothing to draw yet.")
    step = max(1, math.ceil(len(rows) / 600))
    keep = [r for i, r in enumerate(rows) if i % step == 0 or i == len(rows) - 1 or r["nav"] is None]
    return {"kind": "time", "t": [r["t"] for r in keep],
            "panes": [{"title": "Net worth", "unit": "USD", "base": None, "series": [{"name": "Net worth", "i": 0, "y": [r["nav"] for r in keep]}]}],
            "as_of": keep[-1]["t"], "source": "Your ledger",
            "note": "Gaps are times when a price was missing, so the value was not known."}


def bridge(rng: str) -> Dict:
    rows = feeds.book_rows(rng)
    known = [i for i, r in enumerate(rows) if r["nav"] is not None]
    if len(known) < 2:
        raise NoData("There are fewer than two known values of the account in this period, so there is no change to explain yet.")
    a, z = known[0], known[-1]
    flow = sum(r["flow"] for r in rows[a + 1:z + 1])
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT COALESCE(SUM(fee), 0) FROM fills WHERE filled_at > %s AND filled_at <= %s", (rows[a]["t"], rows[z]["t"]))
        fees = float(cur.fetchone()[0])
    start, end = rows[a]["nav"], rows[z]["nav"]
    return {"kind": "bridge", "as_of": rows[z]["t"], "source": "Your ledger", "steps": [
        {"name": "Start", "v": start, "total": True}, {"name": "In or out", "v": flow},
        {"name": "Trading", "v": end - start - flow + fees}, {"name": "Fees", "v": -fees},
        {"name": "Now", "v": end, "total": True}],
            "note": "Trading is the result before fees. In or out is money you put in or took out."}


def holdings_map() -> Dict:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT ticker, direction, quantity, avg_entry_price, current_price, marked_at,
                              CASE WHEN asset_class = 'option' THEN 100 ELSE 1 END FROM positions WHERE status = 'open'""")
        rows = cur.fetchall()
    if not rows:
        raise NoData("You hold nothing at the moment. The map fills when the first order is bought.")
    out, unknown, ages = [], [], []
    for t, d, q, entry, px, at, mult in rows:
        if px is None or at is None:
            unknown.append(t)
            continue
        sign = 1 if d == "buy" else -1
        ages.append(at)
        out.append({"name": t, "v": abs(float(q) * float(px) * mult), "r": sign * (float(px) / float(entry) - 1) if entry else None, "short": sign < 0})
    if not out:
        raise NoData("None of your holdings has a known price at the moment.")
    return {"kind": "treemap", "items": sorted(out, key=lambda x: -x["v"]), "as_of": min(ages).isoformat(), "source": "Your ledger",
            "note": ("No known price, so not drawn: " + ", ".join(unknown) + ".") if unknown else None}


def limits_used() -> Dict:
    from routes.agent import agent_risk

    try:
        r = agent_risk()
    except HTTPException as e:
        raise NoData(f"The risk figures are not available: {e.detail}")
    items = []
    for name, used, limit in (("Fall from the top", "drawdown_current", "drawdown_limit"), ("Loss today", "daily_loss", "daily_loss_limit")):
        u, m = r.get(used), r.get(limit)
        items.append({"name": name, "used": u if m else None, "limit": m})
    return {"kind": "limits", "items": items, "as_of": iso(time.time()), "source": "The risk checks",
            "note": "At 100% the platform stops taking new risk."}


# ── One chart ────────────────────────────────────────────────────────────────

def closes(tokens: List[feeds.Token], source: str, rng: str) -> tuple:
    """Closing prices of several symbols on their shared times, in one currency."""
    t, ys, lines, _ = feeds.together(many(tokens, lambda x: feeds.line(feeds.Token(x.source, x.code), source, rng)), rng)
    return {"t": t, "c": {x.code: y for x, y in zip(tokens, ys)}}, next(ln.every for ln in lines)


def compare(tokens: List[feeds.Token], source: str, rng: str, view: str) -> Dict[str, Any]:
    """Each kind of figure on its own scale, one above the other, never two scales on one chart."""
    lines = many(tokens, lambda t: feeds.line(t, source, rng, feeds.step(tokens, rng)))
    t, ys, lines, notes = feeds.together(lines, rng)
    prices = [i for i, ln in enumerate(lines) if ln.cls in ("price", "level")]
    panes: List[Dict[str, Any]] = []

    def pane(idx: List[int], title: str, unit: str, base=None, f=lambda y: y):
        if idx:
            panes.append({"title": title, "unit": unit, "base": base, "series": [{"name": lines[i].name, "i": i, "y": f(ys[i])} for i in idx]})

    if view == "scaled":
        py = feeds.per_year([{"t": x} for x in t])
        pane(prices, "Growth, each scaled to 10% yearly movement", "", 100, lambda y: cs.scaled(y, py))
        notes.append("Scaled with the movement of the whole period: a picture, not a result you could have had.")
    elif view == "growth" or (view == "auto" and len(prices) > 1):
        pane(prices, "Growth, start = 100", "", 100, cs.rebase)
    else:
        for c in ("price", "level"):
            idx = [i for i in prices if lines[i].cls == c]
            for cur in dict.fromkeys(lines[i].cur for i in idx):
                pane([i for i in idx if lines[i].cur == cur], f"Price, {cur}" if cur else "Level", cur or "")
    for c, title, unit in (("yield", "Rate", "%"), ("volatility", "Volatility per year", "%"), ("change", "Change", "%"), ("volume", "Volume", ""), *((g, option_history.FIELDS[g], "") for g in option_history.GREEKS), ("money", "Account, USD", "USD")):
        pane([i for i, ln in enumerate(lines) if ln.cls == c], title, unit)
    return {"kind": "time", "t": t, "panes": panes, "as_of": t[-1], "source": ", ".join(dict.fromkeys(ln.source for ln in lines)),
            "note": " ".join(notes) or None}


UNIT = {"yield": "%", "volatility": "%", "change": "%"}


def build(kind: str, tokens: List[feeds.Token], rng: str, size: Optional[float], source: str = "auto", view: str = "auto") -> Dict[str, Any]:
    s = tokens[0].code if tokens else ""
    sy = [t.code for t in tokens]
    feed = {t.code: feeds.pick(t.source or source, t.code) for t in tokens} if BY_ID[kind]["sources"] is PRICES else {}

    def src(every: str, what: str = "prices") -> str:
        names = ", ".join(dict.fromkeys(f.name for f in feed.values())) or "Yahoo Finance"
        return f"{names}, {SPOKEN[every]} {what}"

    if kind in ("line", "area"):
        ln = feeds.line(tokens[0], source, rng)
        step = max(1, math.ceil(len(ln.rows) / 1500))
        rows = [r for i, r in enumerate(ln.rows) if i % step == 0 or i == len(ln.rows) - 1 or r["c"] is None]
        return {"kind": "time", "t": [r["t"] for r in rows], "area": kind == "area", "as_of": rows[-1]["t"],
                "source": ln.source + (f", {SPOKEN[ln.every]} figures" if ln.every else ""), "note": " ".join(ln.notes) or None,
                "panes": [{"title": ln.name, "unit": UNIT.get(ln.cls, ln.cur or ""), "base": 0 if ln.cls == "change" else None,
                           "series": [{"name": ln.name, "i": 0, "y": [r["c"] for r in rows]}]}]}
    if kind == "compare":
        return compare(tokens, source, rng, view)
    if kind in ("spread", "ratio"):
        t, (p, q), lines, notes = feeds.together(many(tokens, lambda x: feeds.line(x, source, rng, feeds.step(tokens, rng))), rng)
        if lines[0].cls != lines[1].cls:
            raise NotEnough(f"{lines[0].name} and {lines[1].name} are different kinds of figure, so one cannot be taken from the other. Use Compare.")
        if kind == "ratio" and min(q) <= 0:
            raise NotEnough(f"{lines[1].name} is not above zero all the time, so there is no ratio.")
        name = f"{lines[0].name} {'−' if kind == 'spread' else '÷'} {lines[1].name}"
        unit = "" if kind == "ratio" else "points" if lines[0].cls in UNIT else lines[0].cur or ""
        return {"kind": "time", "t": t, "as_of": t[-1], "source": ", ".join(dict.fromkeys(ln.source for ln in lines)), "note": " ".join(notes) or None,
                "panes": [{"title": name, "unit": unit, "base": 0 if kind == "spread" else None,
                           "series": [{"name": name, "i": 0, "y": [a - b if kind == "spread" else a / b for a, b in zip(p, q)]}]}]}

    if feed and kind not in ("correlation", "scatter", "months", "range-bars", "kase", "market-profile", "volume-profile"):
        b, _, got = feed[s].bars(s, rng, EVERY[rng])
        if kind == "drawdown":
            return {"kind": "time", "t": [x["t"] for x in b], "area": True, "as_of": b[-1]["t"], "source": src(got),
                    "panes": [{"title": s, "unit": "%", "base": 0, "series": [{"name": s, "i": 0, "y": [100 * y for y in cs.drawdown([x["c"] for x in b])]}]}]}
        if kind in ("bars", "candles"):
            return {"kind": "ohlc", "style": kind, "bars": b, "as_of": b[-1]["t"], "source": src(got)}
        z = size or cs.nice_step(cs.atr(b) * (1 if kind == "renko" else .5))
        d = {"bricks": cs.renko(b, z)} if kind == "renko" else {"columns": cs.point_and_figure(b, z, 3)}
        if not next(iter(d.values())):
            raise NotEnough(f"{s} has not moved a full {z:g} in this period. Choose a smaller size.")
        return {"kind": kind, "size": z, **d, "as_of": b[-1]["t"], "source": src(got, "closing prices")}
    if kind == "months":
        b, _, got = feed[s].bars(s, rng, "1d" if rng != "MAX" else "1mo")
        rows = cs.monthly_returns(b)
        rows = [r for r in rows if r["y"] > rows[-1]["y"] - 15]
        return {"kind": "months", "rows": rows, "as_of": b[-1]["t"], "source": src(got), "note": "The current month is not finished."}
    if kind in ("range-bars", "kase"):
        b, _, got = feed[s].bars(s, rng, FINE[rng])
        day = cs.atr(feed[s].bars(s, "3M", "1d")[0])
        z = day * (size or 50) / 100 if kind == "kase" else size or cs.nice_step(day / 2)
        note = f"A new bar after a move of {size or 50:g}% of the usual daily range, {z:.4g}." if kind == "kase" else f"A new bar after each {z:g} between high and low."
        out = cs.range_bars(b, z)
        if len(out) > cs.MAX_SHAPES:
            raise NotEnough("The size is too small for this period. Choose a larger size.")
        return {"kind": "ohlc", "style": "candles", "bars": out, "uneven": True, "size": size or (50 if kind == "kase" else z), "as_of": b[-1]["t"],
                "source": src(got), "note": note + f" Built from {SPOKEN[got]} prices, so a bar can go a little over."}
    if kind == "ticks":
        t = trades(s)
        n = int(size or 20)
        return {"kind": "ohlc", "style": "candles", "bars": cs.tick_bars(t, n), "uneven": True, "size": n, "as_of": t[-1]["t"],
                "source": "Kraken, live trades", "note": f"The last {len(t)} trades, {n} in each bar."}

    if kind == "market-profile":
        b, _, got = feed[s].bars(s, "1D", "5m")
        day = b[-1]["t"][:10]
        b = [x for x in b if x["t"][:10] == day]
        # A 24-hour market has 288 five-minute bars; letters stay 30 minutes long.
        return {"kind": "tpo", **cs.market_profile(b, 6), "session": day, "last": b[-1]["c"], "as_of": b[-1]["t"],
                "source": src(got), "note": f"Session of {day}. Each letter is half an hour."}
    if kind == "volume-profile":
        b, _, got = feed[s].bars(s, rng, FINE[rng])
        return {"kind": "profile", **cs.volume_profile(b), "last": b[-1]["c"], "as_of": b[-1]["t"],
                "source": src(got),
                "note": "Estimate: each bar's volume is spread evenly over the prices it covered."}
    if kind == "footprint":
        t = trades(s)
        return {"kind": "footprint", **cs.footprint(t), "as_of": t[-1]["t"], "source": "Kraken, live trades",
                "note": f"The last {len(t)} trades. Left number: sold into the bid. Right number: bought at the ask."}
    if kind == "depth":
        d = every_trade("Depth", s, 100)
        side = lambda xs: [{"p": float(p), "q": float(q)} for p, q, _ in xs]
        bids, asks = side(d["bids"]), side(d["asks"])
        if not bids or not asks:
            raise NoData(f"The order book of {s} is empty on one side.")
        return {"kind": "depth", "bids": bids, "asks": asks, "as_of": iso(max(x[2] for x in d["bids"] + d["asks"])), "source": "Kraken, live order book",
                "note": "The 100 best prices on each side, on Kraken only."}

    if kind == "curve":
        rows = feeds.treasury()
        last = rows[-1]
        at = datetime.strptime(last["t"], "%Y-%m-%d")
        lines = []
        for name, back in (("Latest", 0), ("A month before", 30), ("A year before", 365)):
            want = (at - timedelta(days=back)).strftime("%Y-%m-%d")
            r = next((r for r in reversed(rows) if r["t"] <= want), None)
            if r:
                lines.append({"name": name, "date": r["t"], "points": [[feeds.TERMS[k][1], v] for k, v in r["y"].items()]})
        return {"kind": "curve", "x": "term", "unit": "%", "lines": lines, "as_of": last["t"], "source": "US Treasury, par yields"}
    if kind == "slope":
        rows = [r for r in feeds.treasury(rng) if "10Y" in r["y"] and "2Y" in r["y"]]
        start = (datetime.strptime(rows[-1]["t"], "%Y-%m-%d") - timedelta(days=DAYS[rng])).strftime("%Y-%m-%d")
        rows = [r for r in rows if r["t"] >= start]
        return {"kind": "time", "t": [r["t"] for r in rows], "as_of": rows[-1]["t"], "source": "US Treasury, par yields",
                "panes": [{"title": "10-year minus 2-year", "unit": "points", "base": 0,
                           "series": [{"name": "10-year minus 2-year", "i": 0, "y": [round(r["y"]["10Y"] - r["y"]["2Y"], 4) for r in rows]}]}],
                "note": "Below zero, short borrowing costs more than long."}
    if kind == "skew":
        o = option_chain(s, 3)
        return {"kind": "curve", "x": "strike", "unit": "%", "as_of": o["t"], "source": "Yahoo Finance, option quotes",
                "lines": [{"name": f"{e['days']} days", "date": e["expiry"], "points": e["points"]} for e in o["expiries"]],
                "note": "Volatility from the middle of each quote, by the engine. Left out: early exercise, and quotes out of line with their neighbours."}
    if kind == "greeks-strike":
        o, which = option_chain(s, 3), view if view in option_history.GREEKS else "delta"
        lines = cached(f"gk:{s}:{which}", 300, lambda: [{"name": f"{e['days']} days", "date": e["expiry"], "points": option_history.by_strike(e["points"], o["spot"], e["base"], e["years"], e["rate"], which)} for e in o["expiries"]])
        return {"kind": "curve", "x": "strike", "unit": "", "what": which, "as_of": o["t"], "source": "Yahoo Finance quotes, worked out by our engine", "lines": [x for x in lines if x["points"]],
                "note": "Calls, for one share, at the volatility of each strike. A put has the same gamma and vega, and the delta of the call minus one."}
    if kind == "vol-surface":
        o = option_chain(s, 6)
        edges = [80 + 4 * i for i in range(11)]
        rows = []
        for e in o["expiries"]:
            cells = []
            for lo in edges[:-1]:
                v = [iv for k, iv in e["points"] if lo <= k < lo + 4]
                cells.append(sum(v) / len(v) if v else None)
            rows.append({"name": f"{e['days']} d", "date": e["expiry"], "cells": cells})
        return {"kind": "matrix", "scale": "sequential", "columns": [f"{lo + 2}%" for lo in edges[:-1]], "rows": rows, "unit": "%",
                "as_of": o["t"], "source": "Yahoo Finance, option quotes", "note": "Strike as a share of the price. Empty: no usable quote there. Early exercise is left out."}
    if kind == "rotation":
        a = cs.align(dict(zip(sy, many(sy, lambda x: Yahoo.bars(x, "2y", "1wk")[0]))), key=feeds.time_key("1wk"))
        base = a["c"][sy[0]]
        return {"kind": "rotation", "benchmark": sy[0], "as_of": a["t"][-1], "source": "Yahoo Finance, weekly prices",
                "tails": [{"name": x, "points": cs.rotation([p / q for p, q in zip(a["c"][x], base)])} for x in sy[1:]],
                "note": "Last eight weeks. An open approximation: the original formula is not public."}
    if kind == "correlation":
        a, got = closes(tokens, source, rng)
        m = cs.correlations(a["c"])
        return {"kind": "matrix", "scale": "diverging", "columns": sy, "rows": [{"name": x, "cells": r} for x, r in zip(sy, m)],
                "as_of": a["t"][-1], "source": src(got), "note": f"From {len(a['t']) - 1} returns. Correlations rise in a crisis."}
    if kind == "breadth":
        b = cs.breadth(dict(zip(DOW, many(DOW, lambda x: Yahoo.bars(x, rng, EVERY[rng])[0]))))
        return {"kind": "breadth", **b, "as_of": b["t"][-1], "source": src(EVERY[rng]),
                "note": "Today's 30 Dow members, also for the past, so past weakness can look smaller than it was."}
    if kind == "scatter":
        a, got = closes(tokens, source, rng)
        per_year = feeds.per_year([{"t": x} for x in a["t"]])
        return {"kind": "scatter", "points": [{"name": x, **cs.risk_return(a["c"][x], per_year)} for x in sy], "as_of": a["t"][-1], "source": src(got),
                "note": "Past figures. A past return says little about the next one."}
    if kind == "holdings-map":
        return holdings_map()
    if kind == "net-worth":
        return net_worth(rng)
    if kind == "bridge":
        return bridge(rng)
    if kind == "limits":
        return limits_used()
    raise HTTPException(404, "There is no such chart.")


def clean_symbols(entry: Dict[str, Any], raw: List[str]) -> List[feeds.Token]:
    out: List[feeds.Token] = []
    for x in raw:
        if x.strip() and (t := feeds.parse(x)) not in out:
            out.append(t)
    if not entry["min"] <= len(out) <= entry["max"]:
        need = str(entry["min"]) if entry["min"] == entry["max"] else f"{entry['min']} to {entry['max']}"
        raise ValueError(f"{entry['name']} takes {need} symbol{'' if need == '1' else 's'}." if entry["max"] else f"{entry['name']} takes no symbol.")
    for t in out:
        if t.source and t.source not in entry["sources"]:
            raise ValueError(f"{entry['name']} cannot use that source for {t.code}.")
        if t.field and entry["sources"] is not ANY:
            raise ValueError(f"{entry['name']} uses whole prices, not one series.")
    if entry["id"] in ("correlation", "scatter", "rotation") and len({t.code for t in out}) < len(out):
        raise ValueError("The same symbol is there twice.")
    return out


def _finite(x: Any) -> Any:
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_finite(v) for v in x]
    return x


Range = Literal["1D", "5D", "1M", "3M", "6M", "1Y", "5Y", "MAX"]
Source = Literal["auto", "yahoo", "kraken", "alpaca"]
View = Literal["auto", "growth", "actual", "scaled", "delta", "gamma", "theta", "vega"]


@router.get("/catalog")
def catalog():
    return {"max_panels": MAX_PANELS, "types": CATALOG, "sources": sources(), "ranges": RANGES}


@router.get("/data")
def data(type: str, symbols: str = Query("", max_length=240), range: Range = "1Y", source: Source = "auto", view: View = "auto",
         size: Optional[float] = Query(None, gt=0, allow_inf_nan=False)):
    entry = BY_ID.get(type)
    if not entry:
        raise HTTPException(404, "There is no such chart.")
    try:
        tokens = clean_symbols(entry, symbols.split(","))
    except ValueError as e:
        raise HTTPException(422, str(e))
    if entry["ranges"] and range not in entry["ranges"]:
        raise HTTPException(422, f"{entry['name']} can show {', '.join(entry['ranges'])}.")
    head = {"type": type, "symbols": [t.text for t in tokens], "range": range if entry["ranges"] else None}
    if entry.get("missing"):
        return {**head, "status": "unavailable", "reason": entry["missing"]}
    try:
        return _finite({**head, "status": "ok", **build(type, tokens, range, size, source, view)})
    except NotEnough as e:
        return {**head, "status": "unavailable", "reason": str(e)}


# ── Saved layouts ────────────────────────────────────────────────────────────

class Panel(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9]{1,12}$")
    type: str
    symbols: List[str] = Field(default_factory=list, max_length=8)
    linked: bool = True                  # follows the page: first symbol, period and source
    range: Range = "1Y"
    source: Source = "auto"
    view: View = "auto"
    size: Optional[float] = Field(None, gt=0, allow_inf_nan=False)

    @field_validator("type")
    @classmethod
    def known(cls, v):
        if v not in BY_ID:
            raise ValueError("There is no such chart.")
        return v


class Context(BaseModel):
    """What linked charts follow."""
    symbol: str = Field("SPY", max_length=40)
    range: Range = "1Y"
    source: Source = "auto"

    @field_validator("symbol")
    @classmethod
    def plain(cls, v):
        t = feeds.parse(v)
        if t.source or t.field:
            raise ValueError("The page symbol is a plain symbol, for example SPY.")
        return t.code


class Layout(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    context: Context = Field(default_factory=Context)
    panels: List[Panel] = Field(default_factory=list, max_length=MAX_PANELS)

    @field_validator("name")
    @classmethod
    def tidy(cls, v):
        v = " ".join(v.split())
        if not v:
            raise ValueError("Give the workspace a name.")
        return v

    def rows(self) -> str:
        if len({p.id for p in self.panels}) != len(self.panels):
            raise HTTPException(422, "Two charts have the same id.")
        out = []
        for p in self.panels:
            entry = BY_ID[p.type]
            try:
                p.symbols = [t.text for t in clean_symbols(entry, p.symbols)]
            except ValueError as e:
                raise HTTPException(422, str(e))
            if entry["ranges"] and p.range not in entry["ranges"]:
                raise HTTPException(422, f"{entry['name']} can show {', '.join(entry['ranges'])}.")
            out.append(p.model_dump(exclude_none=True))
        return json.dumps(out)


def _panels(rows: List[Dict]) -> List[Dict]:
    """Stored layouts with today's defaults filled in; a chart type that no longer exists is left out."""
    return [Panel(**p).model_dump(exclude_none=True) for p in rows if p.get("type") in BY_ID]


def _row(r) -> Dict[str, Any]:
    return {"id": r[0], "name": r[1], "panels": _panels(r[2]), "context": r[3], "updated_at": r[4].isoformat()}


@router.get("/workspaces")
def list_workspaces():
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, name, panels, context, updated_at FROM chart_workspaces ORDER BY created_at, id")
        return [_row(r) for r in cur.fetchall()]


@router.post("/workspaces", status_code=201)
def create_workspace(req: Layout):
    panels = req.rows()
    base = re.sub(r"[^a-z0-9]+", "-", req.name.lower()).strip("-")[:32].strip("-") or "workspace"
    with connect() as conn, conn.cursor() as cur:
        cur.execute("LOCK TABLE chart_workspaces IN SHARE ROW EXCLUSIVE MODE")
        cur.execute("SELECT id FROM chart_workspaces")
        taken = {r[0] for r in cur.fetchall()}
        if len(taken) >= MAX_WORKSPACES:
            raise HTTPException(409, f"There are already {MAX_WORKSPACES} workspaces. Delete one first.")
        wid = next(x for x in [base, *(f"{base}-{i}" for i in range(2, MAX_WORKSPACES + 3))] if x not in taken)
        cur.execute("INSERT INTO chart_workspaces (id, name, panels, context) VALUES (%s, %s, %s, %s) RETURNING id, name, panels, context, updated_at",
                    (wid, req.name, panels, req.context.model_dump_json()))
        return _row(cur.fetchone())


@router.put("/workspaces/{wid}")
def save_workspace(wid: str, req: Layout):
    panels = req.rows()
    with connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE chart_workspaces SET name = %s, panels = %s, context = %s, updated_at = NOW() WHERE id = %s RETURNING id, name, panels, context, updated_at",
                    (req.name, panels, req.context.model_dump_json(), wid))
        row = cur.fetchone()
    if not row:
        raise HTTPException(404, "This workspace does not exist.")
    return _row(row)


@router.delete("/workspaces/{wid}")
def delete_workspace(wid: str):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM chart_workspaces WHERE id = %s", (wid,))
        if not cur.rowcount:
            raise HTTPException(404, "This workspace does not exist.")
    return {"deleted": wid}
