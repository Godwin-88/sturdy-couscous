"""
Financial Engineer Agent — Hybrid GraphRAG analysis engine.

Retrieves grounded context for the per-screen chat popup:

1. GraphRAG in Neo4j (primary source of truth):
   - fulltext search over reference-book :Section + :Concept nodes
     (ref_section_fulltext / ref_concept_fulltext)
   - graph expansion 1-2 hops along COVERS / PREREQ_OF / HAS_FORMULA /
     BELONGS_TO / ACTIVATED_BY / DERIVED_FROM
   - optional vector search when section/concept embeddings exist
     (ref_*_vector) — fused with fulltext via RRF rank averaging.
2. Live screen data assembled by api/routes/chat.py.
3. LLM synthesis (Groq OpenAI-compatible) with book citations.

This module never executes anything — it only reads the graph + market-data
endpoints and returns a grounded explanation.
"""
from __future__ import annotations

import os
from typing import Any

import httpx
from loguru import logger

from common.graph import bounded_int, get_db

LLM_URL = os.getenv("GROQ_BASE_URL", os.getenv("FEATHERLESS_BASE_URL", "https://api.groq.com/openai/v1"))
LLM_KEY = os.getenv("GROQ_API_KEY", os.getenv("FEATHERLESS_API_KEY", ""))
LLM_MODEL = os.getenv("GROQ_MODEL", os.getenv("FEATHERLESS_MODEL", "llama-3.3-70b-versatile"))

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
  your estimate beats the ask by a margin that clears the gate shown on the candidate cards
  (edge_pct / net_edge_pct). NEVER recommend paying above your own estimate - that is negative
  edge by construction (how-to-DeFi Ch.10: the only edge in a prediction market is
  P(your estimate) - market price).
- Size by binary Kelly: f* = max(0, (p - ask) / (1 - ask)), capped by the size_usd /
  qty_contracts already shown on the candidate card. Settlement pays 0 or 1 per contract;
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


def _rrf(rank_lists: list[list[Any]], k: int = 60) -> list[Any]:
    """Reciprocal-rank fusion of several ranked id lists."""
    scores: dict[Any, float] = {}
    for ranked in rank_lists:
        for rank, node in enumerate(ranked):
            scores[node] = scores.get(node, 0.0) + 1.0 / (k + rank + 1)
    return [x for x, _ in sorted(scores.items(), key=lambda kv: kv[1], reverse=True)]


def _fulltext_index_for(label: str) -> str:
    return "ref_concept_fulltext" if label == "Concept" else "ref_section_fulltext"
def graphrag_retrieve(query: str, top_n: int = 8, hops: int = 2) -> dict:
    """Hybrid GraphRAG retrieval from the reference graph.

    Returns {concepts, sections, formulas, strategies, sources}.
    """
    db = get_db()
    concepts: list = []
    sections: list = []
    formulas: list = []
    strategies: list = []
    sources: list = []

    # ── 1. Fulltext over concepts + sections ────────────────────────────────
    # Each fulltext row becomes a (label, node) candidate; we keep the Neo4j
    # internal integer id (`_id`) for downstream graph expansion.
    fulltext_ids: list[str] = []
    seed_labels: dict[str, str] = {}
    for label in ("Concept", "Section"):
        try:
            cypher = (
                "CALL db.index.fulltext.queryNodes($index, $q) "
                "YIELD node, score RETURN node, score ORDER BY score DESC LIMIT $n"
            )
            rows = list(db.execute_and_fetch(cypher, {"index": _fulltext_index_for(label), "q": query, "n": top_n}))
            for r in rows:
                node = r["node"]
                # gqlalchemy nodes expose _id (Neo4j internal id); element_id is absent.
                nid = str(getattr(node, "_id", None))
                fulltext_ids.append(nid)
                seed_labels[nid] = label
                if label == "Concept":
                    concepts.append({"name": getattr(node, "name", "")})
                else:
                    sections.append({"book": getattr(node, "book", ""),
                                     "chapter": getattr(node, "chapter", ""),
                                     "title": getattr(node, "title", ""),
                                     "body": (getattr(node, "body", "") or "")[:600]})
        except Exception as err:
            logger.warning(f"fulltext {label} failed: {err}")

    # ── 2. Vector search (embeddings, when present) ─────────────────────────
    vector_ids: list[str] = []
    if os.getenv("EMBEDDING_API_KEY"):
        for index in ("ref_concept_vector", "ref_section_vector"):
            try:
                cypher = (
                    f"CALL db.index.vector.queryNodes($index, $n, $q) "
                    f"YIELD node, score RETURN node, score ORDER BY score DESC LIMIT $n"
                )
                rows = list(db.execute_and_fetch(cypher, {"index": index, "q": query, "n": top_n}))
                for r in rows:
                    vector_ids.append(str(getattr(r["node"], "_id", None)))
            except Exception as err:
                logger.warning(f"vector {index} failed: {err}")

    # ── 3. Fused seed ids ───────────────────────────────────────────────────
    fused = _rrf([fulltext_ids, vector_ids]) if vector_ids else fulltext_ids
    # Fall back to a keyword MATCH on concept names when fulltext is empty
    if not fused:
        try:
            rows = list(db.execute_and_fetch(
                "MATCH (c:Concept) WHERE toLower(c.name) CONTAINS toLower($q) "
                "RETURN c LIMIT $n", {"q": query.split()[0] if query else "", "n": top_n}))
            fused = [str(getattr(r["c"], "_id", None)) for r in rows]
        except Exception as err:
            logger.warning(f"concept keyword fallback failed: {err}")

    # ── 4. Graph expansion from seeds ───────────────────────────────────────
    for seed in fused[:top_n]:
        label = seed_labels.get(seed, "")
        try:
            if label == "Section":
                # Section seed: bridge to the concepts it covers, then expand those.
                cypher = f"""
                MATCH (n:Section) WHERE id(n) = toInteger($seed)
                OPTIONAL MATCH (n)-[:COVERS]->(c0:Concept)
                OPTIONAL MATCH (n)-[:PREREQ_OF*1..{bounded_int(hops, 1, 5)}]->(p:Concept)
                RETURN c0, p
                """
                rows = list(db.execute_and_fetch(cypher, {"seed": seed}))
                for r in rows:
                    for key in ("c0", "p"):
                        node = r.get(key)
                        if node is None:
                            continue
                        concepts.append({"name": getattr(node, "name", "")})
            else:
                # Concept seed (or fallback): expand formulas/strategies from it.
                cypher = f"""
                MATCH (n) WHERE id(n) = toInteger($seed)
                OPTIONAL MATCH (n)-[:HAS_FORMULA]->(f:Formula)
                OPTIONAL MATCH (n)<-[:DERIVED_FROM]-(s:Strategy)
                RETURN f, s
                """
                rows = list(db.execute_and_fetch(cypher, {"seed": seed}))
                for r in rows:
                    for key in ("f", "s"):
                        node = r.get(key)
                        if node is None:
                            continue
                        if key == "f":
                            formulas.append({"id": getattr(node, "id", ""),
                                             "expression": getattr(node, "expression", "")})
                        elif key == "s":
                            strategies.append({"name": getattr(node, "name", ""),
                                               "signal_method": getattr(node, "signal_method", "")})
        except Exception as err:
            logger.warning(f"expansion for {seed} failed: {err}")

    # dedupe expanded concepts/formulas/strategies
    concepts = list({c["name"]: c for c in concepts if c.get("name")}.values())
    formulas = list({(f.get("id"), f.get("expression")): f for f in formulas if f.get("id")}.values())
    strategies = list({s.get("name"): s for s in strategies if s.get("name")}.values())

    # ── 5. Fetch best matching sections for citation ────────────────────────
    if fused:
        try:
            rows = list(db.execute_and_fetch(
                "CALL db.index.fulltext.queryNodes('ref_section_fulltext', $q) "
                "YIELD node, score RETURN node, score ORDER BY score DESC LIMIT $n",
                {"q": query, "n": min(4, top_n)}))
            for r in rows:
                n = r["node"]
                sections.append({"book": getattr(n, "book", ""),
                                 "chapter": getattr(n, "chapter", ""),
                                 "title": getattr(n, "title", ""),
                                 "body": (getattr(n, "body", "") or "")[:600]})
        except Exception as err:
            logger.warning(f"section citation fetch failed: {err}")

    # dedupe
    def _sec_label(s):
        t = (s.get("title") or "").strip()
        if not t or t.lower() in ("section", "chapter", "untitled", ""):
            # Fall back to a body prefix so citations stay meaningful
            body = (s.get("body") or "").strip().replace("\n", " ")[:90]
            return body + "…" if body else "(untitled section)"
        return t
    uniq_sections = list({(s["book"], s.get("title"), s.get("chapter")): s for s in sections}.values())
    for s in uniq_sections[:5]:
        sources.append({"book": s["book"], "chapter": s["chapter"], "section": _sec_label(s)})
    for c in list({c["name"] for c in concepts})[:6]:
        sources.append({"concept": c})
    for f in formulas[:3]:
        sources.append({"formula": f["id"]})
    for st in strategies[:3]:
        sources.append({"strategy": st["name"]})

    logger.info(f"graphrag_retrieve: {len(concepts)} concepts, "
                f"{len(uniq_sections)} sections, {len(formulas)} formulas, {len(strategies)} strategies")
    return {"concepts": concepts, "sections": uniq_sections,
            "formulas": formulas, "strategies": strategies, "sources": sources}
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


def synthesize(context: dict, question: str = "") -> dict:
    """Call the LLM to produce a grounded financial-engineer answer.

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
    payload = {
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.3,
        "max_tokens": int(os.getenv("FE_MAX_TOKENS", "2000")),
    }
    headers = {"Authorization": f"Bearer {LLM_KEY}", "Content-Type": "application/json"}

    if not LLM_KEY:
        # Deterministic fallback when no LLM key configured — never crashes the UI.
        answer = (
            f"Context loaded for **{screen}** — but no LLM key is configured, so I can only "
            f"summarise the grounded data rather than reason over it.\n\n"
            f"- Live screen data: {len(data_lines)} fields visible.\n"
            f"- Grounded reference graph: {len(rag_lines)} items "
            f"({len(retrieval.get('concepts') or [])} concepts, "
            f"{len(retrieval.get('sections') or [])} book sections).\n"
            f"- Sources: " + "; ".join(str(s) for s in (retrieval.get("sources") or [])[:6]) + "\n\n"
            f"Set GROQ_API_KEY to enable full natural-language analysis."
        )
        suggestions = [
            "What is the current regime and what does it imply?",
            "Break down the risk exposure of this screen.",
            "Which knowledge-graph strategies apply to this regime?",
            "How should I interpret the greeks/positions shown here?",
        ]
        return {"answer": answer, "sources": retrieval.get("sources") or [], "suggestions": suggestions}

    try:
        with httpx.Client(timeout=45.0) as client:
            resp = client.post(f"{LLM_URL}/chat/completions", json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        answer = data["choices"][0]["message"]["content"].strip()
    except Exception as err:
        logger.error(f"FinancialEngineer LLM failed: {err}")
        answer = f"LLM call failed ({err}). Showing grounded context only — see sources below."
        if rag_lines:
            answer += "\n\n" + "\n".join(rag_lines[:6])

    suggestions = [
        "What is the current regime and what does it imply?",
        "Break down the risk exposure of this screen.",
        "Which knowledge-graph strategies apply to this regime?",
        "How should I interpret the greeks/positions shown here?",
    ]
    return {"answer": answer, "sources": retrieval.get("sources") or [], "suggestions": suggestions}


# ──────────────────────────────────────────────────────────────────────────────
# Agentic pipeline (ReAct-style) — market data + GraphRAG + news + chain +
# all-regime strategies + prefill draft. NEVER executes an order; the chat UI
# runs the two-phase proposal flow (preview -> token -> confirm) for execution.
# ──────────────────────────────────────────────────────────────────────────────
_STOP_TICKERS = {"SPY", "QQQ", "XLF", "XLE", "GLD", "TLT", "BTC", "ETH", "IWM",
                 "US", "ETF", "THE", "AND", "FOR", "WITH", "FROM", "THIS",
                 "THAT", "THEN", "WHEN", "WHAT", "WHICH", "WOULD", "SHOULD",
                 "YOUR", "PAGE", "SCREEN", "CHAIN", "NEWS", "REGIME", "RISK"}

_INTENT_WORDS = {"analyze", "trade", "order", "buy", "sell", "call", "put",
                 "chain", "prefill", "straddle", "spread", "option", "earnings",
                 "news", "hedge", "contract", "suggest"}


def _find_tickers(text: str) -> list[str]:
    words = re.findall(r"\b[A-Z][A-Z0-9\.\-]{1,6}\b", (text or "").upper())
    seen, out = set(), []
    for w in words:
        if w in _STOP_TICKERS or w in seen or w.isdigit() or "." in w:
            continue
        seen.add(w)
        out.append(w)
    return out[:3]


def run_agentic(question: str, page_context: dict | None = None,
                screen: str = "options", history: list | None = None) -> dict:
    """Run the agent tool sequence and return a grounded, HITL-ready bundle.

    Returns {answer, sources, suggestions, steps[], news[], order_drafts[]}.
    If no ticker/intent is detected, falls back to the existing single-shot path
    (the caller detects ``agentic == False``).
    """
    from agent.fe_tools import call_tool

    page_context = page_context or {}
    # With an LLM key the model chooses its own tools (fe_agent.run, bounded and
    # grounding-checked); the fixed sequence below is the fallback without one.
    if LLM_KEY and os.getenv("FE_AGENT_LOOP", "1") != "0":
        try:
            try:
                from agent import fe_agent
            except ModuleNotFoundError:
                import fe_agent
            out = fe_agent.run(
                question or "", fe_agent.openai_compatible_model(LLM_URL, LLM_KEY, LLM_MODEL),
                page_context=page_context, history=history, call_tool=call_tool,
                max_steps=int(os.getenv("FE_AGENT_MAX_STEPS", "6")),
                max_tool_calls=int(os.getenv("FE_AGENT_MAX_TOOL_CALLS", "10")),
            )
            out.setdefault("suggestions", [])
            return out
        except Exception as err:
            logger.warning(f"FE agent loop failed, using the scripted pipeline: {err}")
    q = (question or "").strip()
    tickers = _find_tickers(q + " " + page_context.get("underlying", ""))
    tl = q.lower()
    has_intent = any(w in tl for w in _INTENT_WORDS)
    ticker = tickers[0] if tickers else None

    if not has_intent or not ticker:
        return {"agentic": False}

    nav = 100000.0
    try:
        p = call_tool("portfolio")
        nav = float((p.get("result", {}).get("alpaca_account") or {}).get(
            "equity")) or 100000.0
    except Exception:
        pass

    steps: list[dict] = []
    news: list[dict] = []
    order_drafts: list[dict] = []
    sources: list[dict] = []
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
        sources += (r["result"].get("sources") or [])[:6]

    # 2. Market data
    r = call_tool("market_data", ticker=ticker, days=60)
    _step("market_data", {"ticker": ticker}, r)
    if r.get("ok"):
        market = r["result"]

    # 3. Per-ticker news sentiment (fusion: news -> strategy choice)
    r = call_tool("news_sentiment", ticker=ticker)
    _step("news_sentiment", {"ticker": ticker}, r)
    if r.get("ok"):
        news = (r["result"].get("items") or [])[:8]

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
    r = call_tool("prefill_order", underlying=ticker, expiration=expiration,
                  contract_type=ctype, strategy=best,
                  lens="defensive", nav=nav)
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
        "news_aggregate_sentiment": round(sum((n.get("sentiment") or 0) for n in news) / len(news), 3) if news else 0.0,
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