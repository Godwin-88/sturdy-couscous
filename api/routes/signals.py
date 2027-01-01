import json
import time
import uuid
from datetime import date, datetime, timedelta
from common.db import reports
from fastapi import APIRouter, HTTPException, Query
from typing import Literal

from pydantic import BaseModel
import os
import redis
from loguru import logger

router = APIRouter(prefix="/signals", tags=["signals"])


def _is_crypto_ticker(ticker: str) -> bool:
    """Crypto on Alpaca = slash-pair ("BTC/USD") or a known alias ("BTC")."""
    t = (ticker or "").strip().upper()
    if "/" in t:
        return True
    try:
        from agent.alpaca_data import CRYPTO_MAP
        return t in CRYPTO_MAP
    except Exception:
        return False


def _price(ticker: str) -> dict | None:
    """The market's price now, from the gate's own source; the last close where there is no quote; None when nobody knows."""
    from agent.trading import quotes

    kind = "crypto" if _is_crypto_ticker(ticker) else "equity"
    symbol = ticker.strip().upper()
    q = quotes.alpaca_quotes({symbol: kind}).get(symbol)
    if not (q and q.bid > 0 and q.ask >= q.bid):
        q = quotes.close_proxy_quotes([symbol]).get(symbol)
    return {"price": q.mid, "bid": q.bid, "ask": q.ask, "at": q.ts if q.source != "close_proxy" else None} if q and q.mid > 0 else None


def _traded(ticker: str) -> tuple:
    """(daily volatility, mean volume) from our own prices; None for what is not stored, and the cost model assumes the worst."""
    from agent.trading import costs, market

    symbol = ticker.strip().upper()
    f = market.bars({symbol: "crypto" if _is_crypto_ticker(ticker) else "equity"}, datetime.now().timestamp()).get(symbol)
    return costs.inputs(f["Close"], f.get("Volume")) if f is not None else (None, None)


_conn = reports


import re as _re
from datetime import datetime as _dt

_OPT_RE = _re.compile(r"^[A-Z]{1,5}\d{6}[CP]\d{8}$")


def _option_meta(symbol: str) -> dict | None:
    """Best-effort display metadata for an OCC option row.

    envelope of strike / expiry / DTE / mid premium / delta / IV populated from
    the OCC symbol + a cached live snapshot. Never raises — missing data stays null.
    """
    try:
        from agent.option_utils import parse_contract_symbol
        root, expiry, right, strike = parse_contract_symbol(symbol)
        dte = max(0, (expiry - _dt.utcnow().date()).days)
        meta = {
            "contract_type": "call" if right == "C" else "put",
            "strike": round(float(strike), 2),
            "expiry": str(expiry),
            "dte": int(dte),
            "delta": None,
            "premium": None,
            "iv": None,
        }
        try:
            from agent.options_market import options_provider as _oprov
            snap = _oprov.get_snapshot(symbol)
            if not isinstance(snap, dict):
                return meta
            g = snap.get("greeks") or {}
            if isinstance(g, dict) and g.get("delta") is not None:
                meta["delta"] = round(float(g["delta"]), 3)
            v = snap.get("implied_volatility")
            if v is not None:
                meta["iv"] = round(float(v), 4)
            b = snap.get("bid")
            a = snap.get("ask")
            if b is not None and a is not None and float(b) > 0 and float(a) > 0:
                meta["premium"] = round((float(b) + float(a)) / 2.0, 2)
        except Exception:
            pass
        return meta
    except Exception:
        return None


def _live_mark(symbol: str):
    """Best-effort current mark/ref price for an order row.

    Options → last traded / mid premium from the live snapshot;
    everything else (crypto, equity) → last close from the data provider.
    Never raises; returns None when unavailable.
    """
    try:
        if _OPT_RE.match(symbol):
            from agent.options_market import options_provider as _oprov
            snap = _oprov.get_snapshot(symbol)
            if isinstance(snap, dict):
                b = snap.get("bid")
                a = snap.get("ask")
                last = snap.get("last")
                if b is not None and a is not None and float(b) > 0 and float(a) > 0:
                    return round((float(b) + float(a)) / 2.0, 2)
                if last:
                    return round(float(last), 2)
        from agent.alpaca_data import provider as _dprov
        df = _dprov.get_ohlcv(symbol, days=2, today=True)
        if df is not None and not getattr(df, "empty", True) and "Close" in df.columns:
            return round(float(df["Close"].iloc[-1]), 2)
    except Exception:
        pass
    return None


class PlaceOrderRequest(BaseModel):
    ticker: str
    direction: str  # "buy" or "sell"
    quantity: float
    order_type: str = "market"  # "market" or "limit"
    limit_price: float | None = None
    venue: str = "alpaca"
    thesis: Literal["bet", "exit", "hedge", "arbitrage"] = "bet"         # what kind of trade this is; its claim is tested
    reason: str | None = None  # why this person orders it: needed to send, kept with the order
    signal_id: str | None = None  # optional link back to a suggested signal

    # ── Two-phase commit (WebMCP agent surface) ─────────────────────────────
    preview: bool = False  # when True, do NOT execute — return a proposal_token
    proposal_token: str | None = None  # required to confirm a previewed order


@router.get("")
def get_signals(limit: int = 50):
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT order_id, strategy, ticker, direction, quantity,
                       fill_price, mode, signal_score, created_at
                FROM order_audit
                ORDER BY created_at DESC LIMIT %s
            """, (limit,))
            cols = ["order_id","strategy","ticker","direction","quantity",
                    "fill_price","mode","signal_score","created_at"]
            rows = cur.fetchall()
    out = []
    for r in (dict(zip(cols, row)) for row in rows):
        sym = str(r.get("ticker") or "")
        if _OPT_RE.match(sym):
            r["option"] = _option_meta(sym)
            r["asset_class"] = "option"
        else:
            r["option"] = None
            r["asset_class"] = "crypto" if "/" in sym.upper() else "equity"
        r["mark"] = _live_mark(sym)
        out.append(r)
    return out


@router.get("/suggested")
def get_suggested_signals(limit: int = 100, ticker: str | None = None):
    """All signals suggested by the agent, durably stored in signal_archive.

    `signal_id` is the schema-v1 signal UUID from the live agent cycle, and
    `order_id` is populated once the signal has been used to place an order
    (so the UI can link a suggestion to its execution).
    """
    sql = """
        SELECT signal_id, cycle_id, timestamp, strategy, ticker, venue,
               venue_symbol, asset_class, regime, direction, score,
               quant_score, sentiment_score, news_overlay, macro_overlay,
               kg_formula_contribution, contradiction_blocked, graph_path,
               kelly_fraction, var_contribution_pct, order_id,
               fill_price, fill_timestamp, slippage_bps, created_at
        FROM signal_archive
        WHERE (%(ticker)s IS NULL OR ticker = %(ticker)s)
        ORDER BY timestamp DESC NULLS LAST
        LIMIT %(limit)s
    """
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, {"limit": limit, "ticker": ticker})
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    out = []
    for r in rows:
        sym = str(r.get("venue_symbol") or r.get("ticker") or "")
        r["option"] = _option_meta(sym) if _OPT_RE.match(sym) else None
        out.append(r)
    return out


@router.get("/live")
def get_live_signals():
    """Latest signals cached in Redis by the agent worker."""
    import redis
    r = redis.Redis(
        host=os.getenv("REDIS_HOST", "redis"),
        port=int(os.getenv("REDIS_PORT", 6379)),
        decode_responses=True,
    )
    raw = r.get("graphalpha:latest_signals")
    return json.loads(raw) if raw else []


@router.post("/place")
def place_order(req: PlaceOrderRequest):
    """
    Place a manual order. Fails closed: a broker or gate error is returned as an
    HTTP error, never turned into a simulated fill.

    - venue "alpaca": through the trading gate to Alpaca (paper or live).
    - Alpaca not configured (dev, tests): a simulated fill at the latest market
      price, labelled mode "simulated"; refused if no price is available.
    - venues without a UI execution path (kraken, ibkr): 501, nothing is recorded.
    """
    mode = os.getenv("KRAKEN_TRADING_MODE", "paper")
    order_id = str(uuid.uuid4())
    now = datetime.utcnow()
    status = "submitted"
    venue = req.venue
    fill_price: float | None = None      # set only by a fill, never by a guess
    simulated, filled_qty, coid = False, 0.0, None

    # ── Two-phase commit: proposal token authority (Redis-backed) ────────────
    _r = redis.Redis(
        host=os.getenv("REDIS_HOST", "redis"),
        port=int(os.getenv("REDIS_PORT", 6379)),
        decode_responses=True,
    )

    def _proposal_key(token: str) -> str:
        return f"graphalpha:proposals:{token}"

    if req.preview:
        # Generate a proposal token, persist intent (10 min TTL), do NOT execute.
        token = str(uuid.uuid4())
        proposal = {
            "ticker": req.ticker.upper(),
            "direction": req.direction,
            "quantity": req.quantity,
            "order_type": req.order_type,
            "limit_price": req.limit_price,
            "venue": req.venue,
            "signal_id": req.signal_id,
            "created_at": now.isoformat(),
            "expires_at": (datetime.utcnow().replace(microsecond=0) + timedelta(minutes=10)).isoformat(),
        }
        _r.setex(_proposal_key(token), 600, json.dumps(proposal))
        got = _price(req.ticker)
        ref_price = req.limit_price or (got and got["price"])
        if not ref_price:
            raise HTTPException(503, f"no market price for {req.ticker.upper()}, so the order cannot be weighed")
        from agent.trading import costs
        half = (got["ask"] - got["bid"]) / (got["ask"] + got["bid"]) * 1e4 if got and got["ask"] > got["bid"] > 0 else None
        vol, adv = _traded(req.ticker)
        cost = costs.trade(req.ticker, ref_price, req.quantity, req.direction, asset_class="crypto" if _is_crypto_ticker(req.ticker) else "equity", vol=vol, adv=adv, half_spread_bps=half)
        return {
            "preview": True,
            "proposal_token": token,
            "order": {
                "ticker": proposal["ticker"],
                "direction": proposal["direction"],
                "quantity": proposal["quantity"],
                "order_type": proposal["order_type"],
                "limit_price": proposal["limit_price"],
                "venue": proposal["venue"],
                "signal_id": proposal["signal_id"],
            },
            "risk_preview": {
                "ref_price": round(ref_price, 6),
                "market_price": got and got["price"],
                "price_at": got and got["at"],
                "estimated_notional_usd": round(abs(proposal["quantity"]) * ref_price, 2),
                "estimated_fee_usd": round(abs(proposal["quantity"]) * ref_price * cost.per_side, 2),   # spread, impact and fee
                "note": "Preview only — no execution. Echo proposal_token back to confirm.",
            },
            "expires_at": proposal["expires_at"],
            "created_at": now.isoformat(),
        }

    if venue == "alpaca":
        from agent.trading import overrides
        try:
            overrides.given(req.reason)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    if req.proposal_token:
        raw = _r.get(_proposal_key(req.proposal_token))
        if not raw:
            raise HTTPException(status_code=410, detail="Proposal token expired or already used")
        try:
            prop = json.loads(raw)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid proposal payload")
        expected = {
            "ticker": req.ticker.upper(),
            "direction": req.direction,
            "quantity": req.quantity,
            "order_type": req.order_type,
            "venue": req.venue,
        }
        actual = {
            "ticker": prop.get("ticker"),
            "direction": prop.get("direction"),
            "quantity": prop.get("quantity"),
            "order_type": prop.get("order_type"),
            "venue": prop.get("venue"),
        }
        if actual != expected:
            raise HTTPException(status_code=409, detail="Order intent does not match the proposal token")
        # One-time use: consume the token before executing.
        _r.delete(_proposal_key(req.proposal_token))
        if prop.get("limit_price"):
            req.limit_price = float(prop["limit_price"])
        if prop.get("signal_id"):
            req.signal_id = str(prop["signal_id"])

    if venue != "alpaca":
        raise HTTPException(
            status_code=501,
            detail=f"venue '{venue}' has no execution path from the UI yet; use alpaca",
        )

    # Alpaca: real orders through the gate when configured, labelled simulation otherwise
    if venue == "alpaca":
        try:
            from agent.alpaca_client import alpaca
        except ImportError:
            try:
                from alpaca_client import alpaca
            except ImportError:
                alpaca = None
        if alpaca is not None and alpaca.is_configured():
            try:
                # Sync route (threadpool, no running loop): run the gated coroutine here.
                import asyncio
                if _is_crypto_ticker(req.ticker):
                    result = asyncio.run(alpaca.place_crypto_order(req.ticker, req.direction, req.quantity,
                                                                   req.order_type, req.limit_price, thesis=req.thesis))
                else:
                    result = asyncio.run(alpaca.place_order(req.ticker.upper(), req.direction, req.quantity,
                                                            req.order_type, req.limit_price, thesis=req.thesis))
                if result.status == "error":
                    raise HTTPException(status_code=getattr(result, "http_status", 502) or 502,
                                        detail=str(result.raw.get("error", "order failed")))
                order_id = result.order_id or order_id
                status = result.status or status
                fill_price = float(result.filled_avg_price or 0) or None
                filled_qty = float(result.filled_qty or 0)
                coid = (result.raw or {}).get("client_order_id")
                mode = "paper" if getattr(alpaca, "paper", True) else "live"
                venue = "alpaca"
            except HTTPException:
                raise  # a gate rejection must not fall back to a simulated fill
            except Exception as e:
                # Fail closed: the order's state at the broker is unknown, so never
                # report a fill. The OMS keeps the order; sync and reconciliation
                # resolve it.
                logger.exception(f"Alpaca place_order failed: {e}")
                raise HTTPException(status_code=502, detail=f"broker error, order not confirmed: {e}")
        else:
            logger.info("Alpaca not configured — simulated fill (no broker)")
            mode, status, simulated = "simulated", "simulated_fill", True

    # Simulation: a limit price or a real market price, never invented.
    if simulated:
        fill_price = float(req.limit_price) if req.order_type == "limit" and req.limit_price else (_price(req.ticker) or {}).get("price")
        if not fill_price:
            raise HTTPException(status_code=503, detail=f"no market price for {req.ticker}; order not filled")
        filled_qty = req.quantity
    fee_usd = None
    if fill_price:
        from agent.trading import costs
        fee_usd = round(abs(filled_qty * fill_price) * costs.SCHEDULE[costs.kind(req.ticker)]["fee_bps"] / 1e4, 4)
        fill_price = round(fill_price, 6)
    signal_score = 0.0  # manual order, no signal score

    # Write to order_audit
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO order_audit
                    (order_id, strategy, ticker, direction, quantity,
                     fill_price, fee_usd, mode, signal_score, venue, created_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (
                order_id, "manual", req.ticker.upper(), req.direction,
                req.quantity, fill_price, fee_usd,
                mode, signal_score, venue, now,
            ))
            # Link this order back to the suggested signal (if it came from one)
            if req.signal_id:
                cur.execute("""
                    UPDATE signal_archive
                    SET order_id = %s, fill_price = %s, fill_timestamp = %s
                    WHERE signal_id = %s
                """, (order_id, fill_price, now if fill_price else None, req.signal_id))
            conn.commit()

    return {
        "order_id": order_id,
        "status": status,
        "mode": mode,
        "venue": venue,
        "ticker": req.ticker.upper(),
        "direction": req.direction,
        "quantity": req.quantity,
        "filled_qty": filled_qty,
        "fill_price": fill_price,
        "fee_usd": fee_usd,
        "client_order_id": coid,
        "signal_id": req.signal_id,
        "created_at": now.isoformat(),
    }


@router.get("/vol-premium/{ticker}")
def vol_premium(ticker: str):
    """Past, expected and implied volatility at 10, 21, 42 and 63 sessions, and whether options are dear (plan SR2)."""
    from agent.trading import agenda, register, vol

    name = ticker.strip().upper()
    if why := register.problems([name], time.time()).get(name):
        raise HTTPException(status_code=404, detail=f"{name}: {why}")
    agenda.refresh([name])
    try:
        return vol.premium(name)
    except vol.NoVolatility as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/market-state")
def market_state(days: int = Query(504, ge=21, le=2520)):
    """The probabilities of calm, nervous and crisis: now, on each stored day, and the model behind them (plan MAR1)."""
    from agent.trading import regimes

    now, why = None, None
    try:
        now = regimes.current()
    except regimes.NoRegime as exc:
        why = str(exc)
    return {"now": now, "why": why, **regimes.history(date.today() - timedelta(days=int(days * 365 / 252)))}
