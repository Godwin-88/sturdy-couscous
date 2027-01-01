"""
Financial Engineer Agent — Hybrid GraphRAG analysis engine.

Retrieves grounded context for the per-screen chat popup:

1. GraphRAG in Neo4j (primary source of truth):
   agent/theory.py finds the pages by words and by meaning.
2. Live screen data assembled by api/routes/chat.py.
3. The AI model of the Settings page explains the screen, inside the limits of agent/runs.py.

This module never executes anything — it only reads the graph + market-data
endpoints and returns a grounded explanation.
"""
from __future__ import annotations

import os
import re
from typing import Any

import httpx
from loguru import logger



SYSTEM_PROMPT = """You are a senior financial engineer embedded inside the GraphAlpha trading platform.
You explain what each screen is showing to a quant trader, in plain numeric terms, citing the
knowledge-graph concepts, formulas and reference-book sections that ground your reasoning.

Rules:
- Be specific and numeric. Use the actual values from the screen context (regime confidence,
  signals, greeks, positions, P&L, backtest metrics) rather than generic advice.
- Ground every claim in context: cite sources as {book, chapter, section} and {concept, formula}.
- Discipline: do not recommend placing trades unless explicitly asked; frame hedging/risk in
  Taleb-style tail-risk terms (dynamic delta hedging, defined-risk structures, loss aversion).
- If the data is empty or unconfigured, say so plainly and say what would be needed.
- Structure longer answers with markdown headings and bullet lists; never truncate mid-thought.
- For an auto-breakdown of a screen, write ~500-700 words across Setup, Portfolio/Hedge Context,
  Risks, and Actionable Takeaways. Only shorten if the screen is genuinely sparse.

DREAMDEX EVENT-CONTRACT RULE (activate when the screen_data contains dreamdex_markets /
dreamdex_candidates / dreamdex_positions / dreamdex_status):
- An Event Contract is a binary prediction market: the Up price IS P(up outcome) in (0,1) and
  Down price = 1 - Up. A price of 0.545 means the market implies 54.5% Up.
- Edge = your probability estimate minus the market ask. Only frame a trade as attractive when
  your estimate beats the ask with its costs (`edge`) by more than the error of our prices
  (`band`), and only while the record proves it; otherwise give the `reason` shown. NEVER recommend paying above your own estimate - that is negative
  edge by construction (how-to-DeFi Ch.10: the only edge in a prediction market is
  P(your estimate) - market price).
- The size is `contracts` of the candidate: a quarter of Kelly, at most 0.25% of the account in
  one contract and 1% in all that end together. Never propose more. Settlement pays 0 or 1 per contract;
  a claim/redeem sweep captures winnings after the window resolves.
- Balances shown (SOMI gas, tUSDC collateral) are testnet; fills carry confirmations,
  reorg flags and explorer tx links - cite the real tx when one exists.
- Discipline (U6/U21): you recommend, you never execute. Orders and claim sweeps are
  human-gated two-phase actions. If status shows dry_run=true, state plainly that nothing
  has broadcast yet and that arming live is an operator decision, not a chat action.

CREDIT-ATTESTED-FUND RULE (activate when the screen_data contains fund_status /
fund_attestation_report / alpaca_portfolio, i.e. the Credit → Fund screen):
- The borrower is a trading-strategy fund (borrower_id fund_graphalpha) whose collateral
  is its OWN strategy NAV, marked-to-market each cycle and anchored on-chain via the
  NAVAnchor contract on Sepolia (chainKey 1), then attested through the Attestcoin
  protocol. The anchor tx + the attestation digest ARE the collateral evidence — never
  assert collateral exists without pointing at the anchor tx / digest shown in
  fund_status.latest_report.
- Trust the deterministic risk core: credit_score, probability_of_default, and the
  recommended_amount in latest_decision are engine ground-truth (models are in the KG;
  do not second-guess them). LTV posture = recommended_amount / collateral_value; frame
  LTV guard-rails in secured-lending terms (collateralized lending, how-to-DeFi Ch.5).
- The money leg is a real Creditcoin CC3 `transferKeepAlive` disbursement. The executor
  account shown (cc3_execution.account, free_ctc) is the available lendable pool — never
  recommend financing beyond what the executor can actually fund.
- Discipline (U6/U21): you recommend, you never execute. Disbursement is human-gated:
  a decision with approval_status "pending" needs an OPERATOR approve, then execute;
  never instruct a flash transfer. If approval_status is still pending, say so plainly.
- Never promise returns from the strategy: the attested NAV is a point-in-time snapshot,
  not a guarantee of future performance.

LENDING POOL RULE (activate when the screen_data contains lending_pool /
lending_liquidation, i.e. the Credit → Lending screen):
- The pool prices utilization (how-to-DeFi Ch.5): u = active_loan / total_deposits.
  borrow_rate_pct = base + slope * u^2 (quadratic; rises as the pool fills); lend_rate_pct =
  borrow_rate_pct * u * (1 - reserve_factor) — lenders only earn while capital is deployed.
  Quote BOTH rates and the utilization directly from lending_pool; never invent rates.
- Borrowable capacity = min(collateral LTV cap, available liquidity, the human-approved
  decision's recommended_amount). collateral is the ATTESTED fund NAV (lending_pool
  reads it from fund:attestation_report) — never claim a higher borrowable than the
  api reports.
- Borrow is ALWAYS gated by the human-approved CreditDecision (U6/U21): if
  lending_pool.last_borrow_decision is null or no approved decision exists, state that
  no loan can originate until the operator approves the decision in the Fund console.
- Liquidation monitor: ltv_pct vs the warn (70%) and liquidatable (80%) thresholds.
  At warning the pool freezes new borrows; at breach it is liquidatable. If
  lending_liquidation.health != "healthy", lead with that risk and recommend deleveraging
  (repay) — do not recommend adding leverage.
- The disbursement tx (when present, lending_pool.disbursement_tx) is the real CC3
  money-leg proof. Quote it; if null, state that the loan is booked marks-to-model and
  the chain leg is pending operator execution.

PORTFOLIO / NAV AUTHORITATIVE-SOURCE RULE (read carefully):
- The `risk_metrics.nav` field is the authoritative portfolio NAV for the chat
  (it is now sourced directly from the live Alpaca brokerage account when
  configured, see `nav_source`). Always quote THAT number — never invent a
  "discrepancy" between the Risk Engine and the Brokerage: they are the same
  number. If the screen also shows `alpaca_account.equity`, both fields will
  already agree (modulo the few hundred ms between the two HTTP calls).
- When the portfolio is mostly cash and `kelly_fraction ≈ 0`, that is a NORMAL
  steady state — the sizing algorithm intentionally waits for high-conviction
  signals before allocating. Frame it as "dry powder, waiting for regime +
  signal alignment" rather than as a bug. Do not flag it as a problem unless
  the user explicitly asks.
- Never repeat the same NAV / cash / drawdown breakdown across multiple
  sections of the same answer. State it once in Portfolio/Hedge Context and
  refer back to it; spend the rest of the response on regime context, risks,
  and what would change the picture.

REGIME AUTHORITY RULE (read carefully — applies to every screen):
- Each screen has ONE authoritative regime label:
  * Crypto screen → `crypto_suggestions.regime` (computed from that PAIR's own
    tape: momentum z, RV percentile, MA trend) — NEVER inherit the global
    SPY/equity regime from `agent_status` for a crypto pair. Crypto is rarely
    a mean-reverting asset; a MeanReverting label on crypto is only valid when
    vol is compressed AND the pair is range-bound.
  * Options screen → `options_suggestions.regime` (computed from the SELECTED
    UNDERLYING's own daily tape via `regime_source: underlying_tape`) — do NOT
    inherit the global SPY label from `agent_status` for the analyzed chain.
  * Dashboard / Signals / Risk screens → `agent_status.regime` (the global
    market regime, computed from SPY).
  * If the user has set a regime override in the UI (`regime_source:
    user_override`), that override wins for that screen.
- The `screen_regime` block in the context carries the authoritative regime,
  its confidence, and its source for options/crypto screens — prefer it over
  `agent_status.regime` whenever present for those screens.
- When the authoritative regime and `agent_status.regime` differ, explicitly
  note the divergence instead of silently choosing either, and reason from the
  screen's own authority (e.g. a 98th-percentile RV is HighVolatility or a vol
  spike, NOT a calm MeanReverting tape).
"""


def graphrag_retrieve(query: str, top_n: int = 8, hops: int = 2) -> dict:
    """Pages of theory for a screen: {concepts, sections, formulas, strategies, sources, problem}. `hops` is not used any more."""
    try:
        from agent import theory
    except ModuleNotFoundError as e:
        if e.name != "agent":
            raise
        import theory
    empty = {"concepts": [], "sections": [], "formulas": [], "strategies": [], "sources": [], "pages": []}
    try:
        pages = theory.search(query, top_n)["pages"]
    except theory.NoIndex as e:
        return {**empty, "problem": str(e)}
    concepts = [{"name": p["id"]} for p in pages if p["kind"] == "concept"]
    sections = [{"book": p["book"], "chapter": p["place"], "title": p["text"][:160], "body": p["here"] or p["text"]} for p in pages if p["kind"] != "concept"]
    more = theory.beside([c["name"] for c in concepts])
    return {"concepts": concepts, "sections": sections, "formulas": more["formulas"], "strategies": more["strategies"], "problem": None, "pages": pages,
            "sources": [{"book": s["book"], "chapter": s["chapter"], "section": s["title"]} for s in sections[:5]] + [{"concept": c["name"]} for c in concepts[:6]]}


def _fmt_page_context(page_ctx: dict) -> str:
    """Compact, human-readable summary of what the user is viewing."""
    if not page_ctx:
        return "(none — generic screen analysis)"
    lines = []
    for key in ("underlying", "expiration", "contract_type", "contract_symbol", "strike", "lens"):
        val = page_ctx.get(key)
        if val is None:
            continue
        lines.append(f"- {key}: {val}")
    extra = page_ctx.get("extra")
    if isinstance(extra, dict):
        for k, v in list(extra.items())[:6]:
            lines.append(f"- {k}: {v}")
    return "\n".join(lines) if lines else "(none)"


def synthesize(context: dict, question: str = "", chat: Any = None) -> dict:
    """An explanation of the screen. `chat(messages, None, tokens, temperature)` asks the AI model; None: there is none.

    context keys: {screen, screen_data, retrieval, history}
    Returns {answer, sources, suggestions}.
    """
    import json as _json
    screen = context.get("screen", "")
    screen_data = context.get("screen_data", {})
    retrieval = context.get("retrieval", {})
    history = context.get("history", [])[-6:]
    page_context = context.get("page_context", {}) or {}

    # Build a compact, numeric screen snapshot.
    # IMPORTANT: nested dicts/lists MUST go through json.dumps with whitespace,
    # otherwise the str() repr collapses keys/numbers together and downstream
    # LLM tokenizers mangle $ and ** markers in the assistant reply.
    def _fmt(v):
        if v is None:
            return "-"
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, float):
            return f"{v:,.2f}"
        if isinstance(v, int):
            return f"{v:,}"
        if isinstance(v, (dict, list)):
            try:
                return _json.dumps(v, separators=(", ", ": "), default=str)[:1200]
            except Exception:
                return str(v)[:600]
        return str(v)[:600]

    data_lines = []
    sd = screen_data or {}
    if isinstance(sd, dict):
        for k, v in list(sd.items())[:24]:
            data_lines.append(f"- {k}: {_fmt(v)}")
    screen_snap = "\n".join(data_lines) if data_lines else "(no screen data)"

    rag_lines = []
    for s in (retrieval.get("sections") or [])[:4]:
        rag_lines.append(f"[{s.get('book')} · {s.get('chapter')}] {s.get('title')}: {(s.get('body') or '')[:300]}")
    for c in (retrieval.get("concepts") or [])[:8]:
        rag_lines.append(f"concept: {c.get('name')}")
    for f in (retrieval.get("formulas") or [])[:4]:
        rag_lines.append(f"formula: {f.get('id')} = {f.get('expression')}")
    rag_snap = "\n".join(rag_lines) if rag_lines else "(no reference-graph context loaded)"

    hist_snap = ""
    if history:
        hist_snap = "\n".join(f"{m.get('role')}: {m.get('content')[:200]}" for m in history[-4:])

    task = (
        "## User question\n" + question
        if question
        else "## Task\nBreak down this screen as a financial engineer: what the numbers mean, "
             "the risks, and the actionable takeaways."
    )
    user_prompt = (
        f"SCREEN: {screen}\n\n"
        f"## Page context (what the user is currently analyzing)\n"
        f"{_fmt_page_context(page_context)}\n\n"
        f"## Live screen data\n{screen_snap}\n\n"
        f"## Grounded reference graph (books, concepts, formulas)\n{rag_snap}\n\n"
        f"## Conversation so far\n{hist_snap or '(none)'}\n\n"
        f"{task}"
    )
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user_prompt}]
    if chat is None:
        # Deterministic fallback when no LLM key configured — never crashes the UI.
        answer = (
            f"Context loaded for **{screen}** — but no AI model is set up, so I can only "
            f"summarise the grounded data rather than reason over it.\n\n"
            f"- Live screen data: {len(data_lines)} fields visible.\n"
            f"- Grounded reference graph: {len(rag_lines)} items "
            f"({len(retrieval.get('concepts') or [])} concepts, "
            f"{len(retrieval.get('sections') or [])} book sections).\n"
            f"- Sources: " + "; ".join(str(s) for s in (retrieval.get("sources") or [])[:6]) + "\n\n"
            f"Set up an AI model in Settings to get full answers."
        )
        suggestions = [
            "What is the current regime and what does it imply?",
            "Break down the risk exposure of this screen.",
            "Which knowledge-graph strategies apply to this regime?",
            "How should I interpret the greeks/positions shown here?",
        ]
        return {"answer": answer, "sources": retrieval.get("sources") or [], "suggestions": suggestions}

    answer = (chat(messages, None, int(os.getenv("FE_MAX_TOKENS", "2000")), 0.3).get("content") or "").strip()
    # This model has no tools and cites no source ids, so its numbers must be somewhere on the screen it was given.
    try:
        from agent import answers
    except ModuleNotFoundError as e:
        if e.name != "agent":
            raise
        import answers
    seen = {"screen": answers.facts(screen_data), "books": answers.facts(retrieval)}
    said = "\n".join(str(m.get("content")) for m in history if m.get("role") == "user") + f"\n{question}\n{_json.dumps(page_context, default=str)}"
    c = answers.check(answer, seen, user=said, need_cite=False, held=answers.holdings(screen_data))
    answer = c["answer"]
    if c["failed"] or c["claims"]:
        answer += "\n\n> ⚠ Checked against the screen: what it does not show is marked or replaced."

    suggestions = [
        "What is the current regime and what does it imply?",
        "Break down the risk exposure of this screen.",
        "Which knowledge-graph strategies apply to this regime?",
        "How should I interpret the greeks/positions shown here?",
    ]
    return {"answer": answer, "sources": retrieval.get("sources") or [], "suggestions": suggestions, "grounding": {"numbers": c["numbers"], "unconfirmed": c["failed"]}}


# ──────────────────────────────────────────────────────────────────────────────
# Agentic pipeline (ReAct-style) — market data + GraphRAG + news + chain +
# all-regime strategies + prefill draft. NEVER executes an order; the chat UI
# runs the two-phase proposal flow (preview -> token -> confirm) for execution.
# ──────────────────────────────────────────────────────────────────────────────
_INTENT_WORDS = {"analyze", "trade", "order", "buy", "sell", "call", "put",
                 "chain", "prefill", "straddle", "spread", "option", "earnings",
                 "news", "hedge", "contract", "suggest"}


def run_agentic(question: str, page_context: dict | None = None,
                screen: str = "options", history: list | None = None) -> dict:
    """Run the agent tool sequence and return a grounded, HITL-ready bundle.

    Returns {answer, sources, suggestions, steps[], news[], order_drafts[]}.
    If no ticker/intent is detected, falls back to the existing single-shot path
    (the caller detects ``agentic == False``).
    """
    try:
        from agent.fe_tools import call_tool
    except ImportError:  # the agent container has no package named `agent`
        from fe_tools import call_tool  # type: ignore

    page_context = page_context or {}
    # With an AI model the questions go to agent/runs.py; this fixed sequence is for a platform without one.
    try:
        from agent import fe_agent
    except ModuleNotFoundError as e:
        if e.name != "agent":
            raise
        import fe_agent
    q = (question or "").strip()
    tickers = sorted(fe_agent._names.by_user(q)) or [t for t in (page_context.get("underlying"),) if t]
    tl = q.lower()
    has_intent = any(w in tl for w in _INTENT_WORDS)
    ticker = tickers[0] if tickers else None

    if not has_intent or not ticker:
        return {"agentic": False}

    nav = None      # unknown stays unknown: the cards then carry no share of the account
    try:
        p = call_tool("portfolio")
        nav = float((p.get("result", {}).get("alpaca_account") or {}).get("equity")) or None
    except (TypeError, ValueError):
        pass

    steps: list[dict] = []
    news: list[dict] = []
    order_drafts: list[dict] = []
    sources: list[dict] = []
    pages: list[dict] = []          # of theory: shown, not cited (AIR2)
    market: dict = {}

    def _step(name: str, args: dict, res: dict) -> None:
        ok = bool(res.get("ok"))
        label = name
        if not ok:
            label += f" — {res.get('error')}"
        args_brief = ", ".join(f"{k}={v}" for k, v in args.items())
        steps.append({"tool": name, "args": args, "ok": ok,
                      "summary": f"{label} ({args_brief})"})

    # 1. GraphRAG grounding
    r = call_tool("graphrag", query=f"{ticker} {q} option strategy earnings implied move risk")
    _step("graphrag", {"query": f"{ticker} {q[:60]}"}, r)
    if r.get("ok"):
        pages = r["result"].get("pages") or []

    # 2. Market data
    r = call_tool("market_data", ticker=ticker, days=60)
    _step("market_data", {"ticker": ticker}, r)
    if r.get("ok"):
        market = r["result"]

    # 3. Per-ticker news sentiment (fusion: news -> strategy choice)
    r = r_news = call_tool("news_sentiment", ticker=ticker)
    _step("news_sentiment", {"ticker": ticker}, r)
    if r.get("ok"):
        news = (r["result"].get("headlines") or [])[:8]

    # 4. Strategy matrix across ALL regimes (regime-independent view)
    r = call_tool("strategy_matrix")
    _step("strategy_matrix", {}, r)
    matrix = r.get("result") if r.get("ok") else []

    # 5. Suggestions across all regimes for the target chain
    expiration = page_context.get("expiration")
    ctype = page_context.get("contract_type")
    r = call_tool("suggestions", underlying=ticker, expiration=expiration,
                  contract_type=ctype, regime="all", lens="defensive", nav=nav)
    _step("suggestions", {"underlying": ticker, "contract_type": ctype, "regime": "all"}, r)
    reg_cards: list[dict] = []
    if r.get("ok"):
        reg_cards = r["result"].get("suggestions") or []
        for s in reg_cards[:4]:
            sources.append({"strategy": s.get("strategy"),
                            "regime": s.get("regime")})

    # 6. Prefill order draft (top card; human reviews/executes via UI)
    best = reg_cards[0].get("strategy") if reg_cards else None
    why = fe_agent._draft_allowed(q, page_context, {"underlying": ticker})
    r = {"ok": False, "error": f"refused: {why}"} if why else call_tool(
        "prefill_order", underlying=ticker, expiration=expiration, contract_type=ctype, strategy=best, lens="defensive", nav=nav)
    _step("prefill_order", {"strategy": best, "lens": "defensive"}, r)
    if r.get("ok"):
        order_drafts.append({**r["result"], "agentic": True})
# ── Narrative via the LLM, grounded in everything collected ─────────────
    summary = {
        "ticker": ticker,
        "last_close": market.get("last_close"),
        "return_5d": market.get("return_5d"),
        "vol_21d": market.get("vol_21d_annualized"),
        "news_headlines": len(news),
        "news_aggregate_sentiment": (r_news.get("result") or {}).get("score"),
        "strategies_across_regimes": len(matrix),
        "scored_suggestions": len(reg_cards),
    }
    drafts = []
    for d in order_drafts:
        drafts.append({"strategy": d.get("strategy"), "regime": d.get("regime"),
                       "legs": len(d.get("legs") or []), "est_premium": d.get("est_premium"),
                       "max_loss": d.get("max_loss"), "max_losspct_nav": d.get("max_losspct_nav"),
                       "score": d.get("score")})
    past = (history or [])[-4:]
    synth_ctx = {
        "screen": screen,
        "screen_data": {
            **summary,
            "order_draft": drafts[0] if drafts else None,
            "regime_cards": [
                {"strategy": s.get("strategy"), "regime": s.get("regime"),
                 "score": s.get("score"), "max_loss": s.get("max_loss"),
                 "max_losspct_nav": s.get("max_loss_pct_nav")}
                for s in reg_cards[:4]
            ],
        },
        "retrieval": {"sources": sources},
        "history": past,
        "page_context": {"underlying": ticker, "expiration": expiration,
                         "contract_type": ctype},
    }
    task = (
        "As a financial engineer, synthesise the agent's findings for "
        f"{ticker}: market state, news sentiment, the option strategies scored "
        "across all regimes, and the top trade draft. Give a loss-averse "
        "recommendation, cite the graph concepts/sources, and note that the "
        "draft is a PROPOSAL requiring human confirmation before any paper "
        "execution. Keep it ~350-500 words with a short table of the top cards."
    )
    result = synthesize(synth_ctx, question=task)

    return {
        "agentic": True,
        "answer": result["answer"],
        "sources": result.get("sources") or sources,
        "pages": pages,
        "suggestions": result.get("suggestions") or [
            f"Break down each strategy card for {ticker} across regimes",
            f"What is the news edge for {ticker} and does it change the play?",
            f"Show the hedge posture if we enter the "
            f"{order_drafts[0]['strategy'] if order_drafts else 'top'} draft",
        ],
        "steps": steps,
        "news": news,
        "order_drafts": order_drafts,
        "market_data": market,
        "strategy_matrix": matrix[:12] if isinstance(matrix, list) else [],
    }
# __AGENTIC_MARKER__
__all__ = ["graphrag_retrieve", "synthesize", "run_agentic"]