"""
Financial Engineer chat — per-screen grounded assistant.

GET  /chat/context/{screen}   → live screen data + Hybrid GraphRAG context bundle
POST /chat/ask                → grounded financial-engineer answer (LLM via
                                agent.financial_engineer.synthesize)
GET  /chat/history/{screen}   → persisted conversation for a screen
DELETE /chat/history/{screen} → clear history
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime

import httpx
import redis
from common.db import reports
from fastapi import APIRouter, HTTPException
from loguru import logger
from pydantic import BaseModel

from agent import runs, theory
from agent.fe_tools import call_tool
from agent.financial_engineer import graphrag_retrieve, run_agentic, synthesize

router = APIRouter(prefix="/chat", tags=["chat"])

# Screens in the app; used to seed retrieval queries per screen.
SCREEN_HINTS: dict[str, str] = {
    "dashboard":     "portfolio P&L positions risk regime",
    "graph":         "knowledge graph concepts relationships strategies",
    "signals":       "algorithmic trading signals momentum mean reversion entry exit",
    "options":       "options greeks delta theta gamma vega implied volatility premium hedging",
    "risk":          "value at risk kelly criterion drawdown concentration portfolio risk",
    "backtest":      "backtesting walk-forward analysis strategy performance metrics",
    "intelligence":  "market regime forecast news sentiment macro",
    "analytics":     "time series stationarity cointegration regression machine learning",
    "hypothesis":    "hypothesis testing statistical significance backtest evidence",
    "dreamdex":      "event contract binary prediction market probability edge kelly strike settlement claim resolution alpha",
    "credit":        "lending collateral attested nav credit decision loan to value probability of default liquidation cross-chain execution attestation",
    "defi":          "defi liquidity yield lending AMM impermanent loss oracle value at risk",
}


def _redis():
    return redis.Redis(host=os.getenv("REDIS_HOST", "redis"),
                       port=int(os.getenv("REDIS_PORT", 6379)),
                       decode_responses=True)


_conn = reports


def _live_screen_data(screen: str, params: dict | None = None) -> dict:
    """Assemble a compact, numeric snapshot of whatever the screen shows.

    Best-effort; each call is guarded and degrades to empty rather than raising.
    ``params`` carries page-session context (e.g. the currently-viewed option
    underlying/expiry/type) so options data is anchored on what the user sees.
    """
    base_url = f"http://localhost:{os.getenv('API_PORT', '8000')}"
    out: dict = {}
    params = dict(params or {})
    # normalize nested page-context (frontend may nest regime under extra)
    extra = params.get("extra")
    if isinstance(extra, dict) and extra.get("regime") and not params.get("regime"):
        params["regime"] = extra["regime"]

    def _get(path: str, key: str) -> None:
        try:
            resp = httpx.get(f"{base_url}{path}", timeout=25.0)
            if resp.status_code == 200:
                out[key] = resp.json()
            else:
                out[key] = None
                logger.debug(f"chat context {path}: http {resp.status_code}")
        except Exception as err:
            out[key] = None
            logger.debug(f"chat context {path}: {err}")

    _get("/agent/status", "agent_status")
    _get("/agent/risk", "risk_metrics")
    _get("/graph/eligible-strategies?regime=Neutral", "eligible_strategies")
    _get("/positions", "positions")
    _get("/positions/portfolio", "portfolio")
    _get("/signals?limit=12", "signals")

    if screen in ("options", "dashboard", "risk"):
        _get("/alpaca/account", "alpaca_account")
        _get("/alpaca/positions", "alpaca_positions")
        # Per-underlying hedge state (matches the page's selected underlying).
        hedge_underlying = (params.get("underlying") or "SPY").upper()
        _get(f"/options/hedge/state?underlying={hedge_underlying}", "hedge_state")

        if screen == "options":
            # Anchor the suggestions on the page's actual underlying/expiry/type.
            opt_underlying = (params.get("underlying") or "SPY").upper()
            opt_exp = params.get("expiration") or ""
            opt_type = params.get("contract_type") or "call"
            opt_regime = params.get("regime")
            sugg_path = f"/options/suggestions?underlying={opt_underlying}&contract_type={opt_type}"
            if opt_exp:
                sugg_path += f"&expiration={opt_exp}"
            if opt_regime:
                sugg_path += f"&regime={opt_regime}"
            _get(sugg_path, "options_suggestions")

    if screen == "crypto":
        _get("/alpaca/account", "alpaca_account")
        _get("/alpaca/positions", "alpaca_positions")
        pair = (params.get("pair") or params.get("underlying") or "BTC/USD").upper()
        lens = params.get("lens") or "defensive"
        regime = params.get("regime")
        _get(f"/crypto/tape?pair={pair}&days=90", "crypto_tape")
        sugg_path = f"/crypto/suggestions?pair={pair}&lens={lens}"
        if regime:
            sugg_path += f"&regime={regime}"
        _get(sugg_path, "crypto_suggestions")

    if screen == "intelligence":
        _get("/agent/regime-forecast", "regime_forecast")

    if screen == "backtest":
        _get("/backtest/runs?limit=5", "backtest_runs")

    if screen == "graph":
        _get("/graph/nodes?node_type=Strategy&limit=30", "strategy_nodes")

    if screen == "dreamdex":
        # DreamDEX is a first-class screen: bundle live relay state so the
        # financial engineer can reason over real Event-Contract books.
        _get("/dreamdex/markets", "dreamdex_markets")
        _get("/dreamdex/candidates", "dreamdex_candidates")
        _get("/dreamdex/positions", "dreamdex_positions")
        _get("/dreamdex/fills", "dreamdex_fills")
        _get("/dreamdex/status", "dreamdex_status")

    if screen == "credit":
        # Fund financing (RWA) screen: bundle the attested-NAV loop + CC3
        # executor state + the live Alpaca book so the financial engineer can
        # reason over the real borrower (collateral = attested strategy NAV).
        _get("/fund/status", "fund_status")
        _get("/fund/attestation-report", "fund_attestation_report")
        _get("/alpaca/portfolio", "alpaca_portfolio")
        # H6-9 DeFi vertical: lending pool on the claim (utilization, rates,
        # LTV, liquidation health, borrowable capacity, last events).
        _get("/api/v1/risk/lending/pool", "lending_pool")
        _get("/api/v1/risk/lending/liquidation-monitor", "lending_liquidation")

    if screen == "defi":
        _get("/defi/status", "defi_status")
        _get("/defi/candidates", "defi_candidates")
        _get("/defi/evidence", "defi_evidence")

    # Authoritative screen regime for options/crypto = its OWN tape-derived
    # regime (or user override), NOT the global SPY label. The LLM is
    # instructed (REGIME AUTHORITY RULE) to use this for these screens.
    if screen in ("options", "crypto"):
        src_key = "crypto_suggestions" if screen == "crypto" else "options_suggestions"
        src = out.get(src_key) or {}
        as_ = out.get("agent_status") or {}
        out["screen_regime"] = {
            "screen": screen,
            "regime": src.get("regime") or as_.get("regime") or "Neutral",
            "regime_confidence": src.get("regime_confidence") or as_.get("regime_confidence") or 0.0,
            "regime_source": src.get("regime_source") or "underlying_tape",
            "note": (f"{screen} uses its own tape-derived regime, not the global SPY label"),
        }

    return out


class AskRequest(BaseModel):
    screen: str = "dashboard"
    question: str = ""
    history: list[dict] = []
    page_context: dict = {}
    mode: str = "auto"          # auto | analyze | trade
    lens: str = "defensive"     # ranking lens for trade drafts
    nav: float | None = None
    run_id: str | None = None   # chosen by the page, so that it can stop the run


@router.get("/context/{screen}")
def chat_context(screen: str, underlying: str | None = None,
                 expiration: str | None = None, contract_type: str | None = None,
                 contract_symbol: str | None = None, strike: float | None = None,
                 pair: str | None = None, lens: str | None = None):
    """Return the full context bundle for a screen (live data + GraphRAG)."""
    screen = screen.lower().strip("/")
    params = {k: v for k, v in {
        "underlying": underlying, "expiration": expiration,
        "contract_type": contract_type, "contract_symbol": contract_symbol,
        "strike": strike, "pair": pair, "lens": lens,
    }.items() if v is not None}
    hint = SCREEN_HINTS.get(screen, "trading strategy risk analysis")
    cache_key = f"chat:context:{screen}:" + ",".join(f"{k}={v}" for k, v in sorted(params.items()))

    r = _redis()
    cached = r.get(cache_key)
    if cached:
        return json.loads(cached)

    try:
        retrieval = graphrag_retrieve(hint, top_n=8, hops=2)
    except Exception as err:
        logger.error(f"graphrag_retrieve failed: {err}")
        retrieval = {"concepts": [], "sections": [], "formulas": [],
                     "strategies": [], "sources": []}

    live = _live_screen_data(screen, params)

    bundle = {
        "screen": screen,
        "hint": hint,
        "live": live,
        "retrieval": retrieval,
        "generated_at": datetime.utcnow().isoformat(),
    }
    try:
        r.setex(cache_key, int(os.getenv("CHAT_CONTEXT_TTL", "60")), json.dumps(bundle))
    except Exception:
        pass
    return bundle
@router.post("/ask")
def chat_ask(req: AskRequest):
    """Ask the financial engineer a question grounded in the screen + books."""
    screen = req.screen.lower().strip("/")
    page_ctx = req.page_context or {}
    hint = SCREEN_HINTS.get(screen, "trading strategy risk analysis")

    # Anchor the retrieval + prompt on what the user is currently viewing.
    anchor = " ".join(str(v) for v in [
        page_ctx.get("underlying"), page_ctx.get("contract_type"),
        page_ctx.get("contract_symbol"),
    ] if v)
    query = f"{hint} {anchor} {req.question}" if (req.question or anchor) else hint

    def explain(chat=None) -> dict:
        """The screen in words, from its own data and the pages of theory that fit."""
        try:
            retrieval = graphrag_retrieve(query, top_n=8)
        except Exception as err:
            logger.error(f"theory not searched: {type(err).__name__}")
            retrieval = {"concepts": [], "sections": [], "formulas": [], "strategies": [], "sources": []}
        context = {"screen": screen, "screen_data": _live_screen_data(screen, page_ctx), "retrieval": retrieval, "history": req.history, "page_context": page_ctx}
        out = {**synthesize(context, question=req.question, chat=chat), "agentic": False, "steps": [], "news": [], "order_drafts": []}
        # The right page is found too seldom to prove anything (AIR2): shown as further reading, not as a source.
        return out if theory.may_cite() else {**out, "sources": [], "pages": retrieval.get("pages") or []}

    try:
        if req.run_id:
            uuid.UUID(req.run_id)
    except ValueError as exc:
        raise HTTPException(422, "run_id must be a UUID") from exc
    if runs.ready():
        # A question is for the agent with its tools; opening the chat asks for the screen in words.
        result = runs.answer(req.question or f"Explain the {screen} screen", screen=screen, page_context=page_ctx, history=req.history, call_tool=call_tool,
                             run_id=req.run_id, instead=None if req.question else lambda run: run.wait(lambda: explain(run.chat)))
    else:
        result = run_agentic(req.question, page_ctx, screen, req.history) if req.question else {"agentic": False}
        if not result.get("agentic"):
            result = explain()

    # Persist conversation
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM chat_sessions WHERE screen=%s ORDER BY created_at DESC LIMIT 1",
                (screen,))
            row = cur.fetchone()
            if row:
                session_id = row[0]
            else:
                cur.execute(
                    "INSERT INTO chat_sessions (screen) VALUES (%s) RETURNING id", (screen,))
                session_id = cur.fetchone()[0]
            if req.question:
                cur.execute(
                    "INSERT INTO chat_messages (session_id, screen, role, content) "
                    "VALUES (%s,%s,'user',%s)",
                    (session_id, screen, req.question))
            cur.execute(
                "INSERT INTO chat_messages (session_id, screen, role, content, sources) "
                "VALUES (%s,%s,'assistant',%s,%s)",
                (session_id, screen, result["answer"],
                 json.dumps(result.get("sources", []))))
            conn.commit()
    except Exception as err:
        logger.warning(f"chat history persist failed: {err}")

    return result
@router.post("/stop/{run_id}")
def chat_stop(run_id: uuid.UUID) -> dict:
    """End a running question at once."""
    return {"stopped": runs.stop(str(run_id))}


@router.get("/history/{screen}")
def chat_history(screen: str):
    """Return persisted messages for a screen (newest-last)."""
    screen = screen.lower().strip("/")
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT role, content, sources FROM chat_messages WHERE screen=%s ORDER BY created_at",
                (screen,))
            return [{"role": r[0], "content": r[1], "sources": r[2]} for r in cur.fetchall()]
    except Exception as err:
        logger.warning(f"chat history read failed: {err}")
        return []


@router.delete("/history/{screen}")
def chat_history_clear(screen: str):
    """Clear persisted history for a screen."""
    screen = screen.lower().strip("/")
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM chat_sessions WHERE screen=%s", (screen,))
            conn.commit()
        return {"deleted": True, "screen": screen}
    except Exception as err:
        logger.warning(f"chat history clear failed: {err}")
        return {"deleted": False, "error": str(err)}