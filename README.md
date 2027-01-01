# GraphAlpha

**Knowledge Graph-Grounded Autonomous Trading Agent on Alpaca**

GraphAlpha is a production-grade agentic trading system that grounds every trading decision in a 324-concept financial knowledge graph stored in Neo4j. It fuses quantitative signals with LLM sentiment, executes on Alpaca (paper trading), and provides a full quant workspace via a React dashboard.

---

## 🏆 BUIDL CTC 2026 Fall — Attestcoin Protocol Integration

**Tracks: DeFi · RWA · AI — "One knowledge graph. Every decision attested or on-chain."**

| Submission item | Where |
|---|---|
| **Whitepaper (rationale + Mermaid diagrams)** | [`docs/BUIDL_CTC_2026_WHITEPAPER.md`](docs/BUIDL_CTC_2026_WHITEPAPER.md) |
| **SDK/docs feedback report (Attestcoin/CC3)** | [`docs/BUIDL_CTC_2026_FEEDBACK_REPORT.md`](docs/BUIDL_CTC_2026_FEEDBACK_REPORT.md) |
| P10 CreditGraph merge | [`docs/p10_creditgraph_merge.md`](docs/p10_creditgraph_merge.md) |
| P11 Web3 × DeFi expansion | [`docs/p11_web3_defi_expansion.md`](docs/p11_web3_defi_expansion.md) |
| Tenet ledger (U1–U33) | [`docs/p9_tenets_financial_engineering.md`](docs/p9_tenets_financial_engineering.md) |

**What the integration actually does (all on testnet, verified):**

1. **Attestcoin (AI track — no centralized oracle).** Every cycle, `fund_attestation.py`
   snapshots the live Alpaca paper book → canonical digest → anchors NAV on a
   Sepolia `NAVAnchor` contract → **proves it via the Attestcoin Protocol**
   (Merkle inclusion + continuity, verified on-chain by CC3's precompile). Live
   proof: `Evidence ev_d60df323bf25 · status=verified · verifier=attestcoin-usc-sdk ·
   CC3 header 11689519`.
2. **RWA.** The systematic strategy is a real-world-asset claim: tokenized
   (`ClaimToken.sol` ERC-20 fund share) and financed on Creditcoin — the
   `fund_graphalpha` borrower collateralizes its *attested NAV*, with real CC3
   testnet CTC `transferKeepAlive` disbursements (executor funded, 10,000 CTC).
3. **DeFi.** A deterministic lending pool prices utilization (How-to-DeFi Ch.5
   quadratic curve), caps borrows by attested-NAV LTV + liquidity, runs a
   liquidation monitor (warn 70% / liq 80%), and **never originates a loan
   without a human-approved CreditDecision** (U6/U21).

**Testnet footprint (BUIDL CTC submission):** Ethereum Sepolia (source, chainKey 1) · Creditcoin CC3 (attestation + settlement). Other chains in the repository (e.g. Somnia/DreamDEX) are separate experiments and are not part of this submission.

---

## File Tree

```
graphalpha/
├── agent/                          # Python agent worker (orchestrator + sub-agents)
│   ├── orchestrator.py             # 7-agent cycle orchestrator
│   ├── regime_agent.py             # Market regime classification (7 regimes)
│   ├── signal_agent.py             # Quant + LLM signal fusion
│   ├── news_agent.py               # RSS sentiment aggregation
│   ├── macro_calendar.py           # Macro event pre-sizing
│   ├── kg_signal_generator.py      # KG Formula node evaluation
│   ├── risk_agent.py               # Kelly + VaR + sector caps
│   ├── execution_agent.py          # Alpaca/Kraken order submission
│   ├── research_agent.py           # VARLiNGAM refit, FRED, Speechmatics
│   ├── Dockerfile
│   └── requirements.txt
│
├── api/                            # FastAPI gateway
│   ├── main.py                     # App entry, CORS, WebSocket, Prometheus
│   ├── routes/
│   │   ├── agent.py                # /agent/status, /agent/risk, /agent/performance
│   │   ├── signals.py              # /signals, /signals/live, /signals/place
│   │   ├── positions.py            # /positions, /positions/portfolio
│   │   ├── market.py               # /market/quotes, /market/data, /market/fred-series
│   │   ├── graph.py                # /graph/nodes, /graph/edges, /graph/query
│   │   ├── backtest.py             # /backtest/runs, /backtest/live
│   │   ├── research.py             # 100+ endpoints (KG, strategies, hypotheses, venues)
│   │   ├── analytics.py            # /analytics/forecast, /analytics/pca, etc.
│   │   └── intelligence.py         # /intelligence/news, /intelligence/macro
│   ├── models/                     # Pydantic models
│   ├── schemas/                    # JSON schema v1 (signal, approved_order)
│   ├── common/                     # Schema validator, versioning
│   └── tests/
│
├── frontend/                       # React + Vite + Tailwind
│   ├── src/
│   │   ├── App.tsx                 # Main app with sidebar + routing
│   │   ├── components/
│   │   │   ├── RegimePanel.tsx     # Live regime + confidence
│   │   │   ├── results/            # Performance: growth with its error and the range of luck
│   │   │   ├── GraphCanvas.tsx     # Sigma.js KG visualization
│   │   │   ├── AgentLog.tsx        # WebSocket live event stream
│   │   │   ├── SignalsTable.tsx    # Order history + Place Order + Export
│   │   │   ├── OrderDetailDrawer.tsx # Attribution, Lifecycle, KG Path
│   │   │   ├── backtest/                       # Tests over the past, with the live agents, gate and order system
│   ├── run.py                      # The worker: takes the waiting tests one by one
│   ├── loop.py                     # Each past session, decided and booked by the live code
│   ├── judge.py                    # Luck, attempts, closed days, verdict
│   ├── replay_day.py               # Every evening: the day's decisions made again and compared
│   └── environment.py              # Practice world for agents that learn
│
├── agent/trading/                  # Trading core: single pre-trade gate (Rust quant_engine),
│                                   #   OMS, kill switch, autonomy L0-L3, approvals, reconciliation
│
├── common/                         # Shared Python library
│   ├── schema_validator.py         # JSON schema validation
│   ├── schema_registry.py          # Schema version registry
│   ├── redis_publisher.py          # Redis pub/sub helper
│   └── versioning.py               # Version management
│
├── graph/schema/                   # KG schema definitions
├── schemas/                        # JSON schemas (signal_v1, approved_order_v1)
├── infra/                          # Prometheus, Postgres init
├── scripts/                        # Deploy, load graph, verify, ablation
├── tests/                          # Integration tests (P1-P8)
├── docs/                           # Architecture, runbook, parity evidence
│
├── master.cypher                   # 7,200+ line KG definition
├── docker-compose.yml              # All services
├── docker-compose.prod.yml         # Production overrides
├── Makefile                        # Build/test/deploy commands
├── .env.example                    # Environment template
├── start.sh                        # One-command local stack (Docker)
└── dev.sh                          # API + frontend on the host, databases in Docker
```

---

## Architecture Overview

```mermaid
graph TB
    subgraph Frontend["React Frontend (port 5173)"]
        F1[Dashboard]
        F2[KG Explorer]
        F3[Signals / Orders]
        F4[Backtest]
        F5[Intelligence]
        F6[Analytics]
        F7[Hypotheses]
        F8[Risk Workspace]
    end

    subgraph API["FastAPI Gateway (port 8000)"]
        A1[REST Routes<br/>30+ endpoints]
        A2[WebSocket /ws/events]
        A3[WebSocket /ws/signals]
        A4[Prometheus /metrics]
    end

    subgraph Agent["Agent Worker (5-min cycle)"]
        O[Orchestrator]
        O --> R[RegimeAgent]
        O --> S[SignalAgent]
        O --> N[NewsAgent]
        O --> M[MacroCalendarAgent]
        O --> K[KGSignalGenerator]
        O --> RI[RiskAgent]
        O --> E[ExecutionAgent]
        O --> RS[ResearchAgent]
    end

    subgraph Data["Data Layer"]
        MG[(Memgraph<br/>324 Concepts)]
        PG[(PostgreSQL<br/>orders, positions, hypotheses)]
        RD[(Redis<br/>cache, pub/sub, signals)]
    end

    subgraph External["External"]
        YF[yfinance]
        AP[Alpaca Trading API]
        LLM[Groq / Featherless LLM]
        SM[Speechmatics]
        FR[FRED API]
    end

    F1 & F2 & F3 & F4 & F5 & F6 & F7 & F8 -->|REST + WS| A1 & A2 & A3
    A1 & A2 & A3 -->|Redis pub/sub| O
    R -->|ACTIVATED_BY query| MG
    S -->|CONTRADICTED_BY query| MG
    K -->|Formula nodes| MG
    R & S & RI & E & RS & N & M & K --> YF
    E -->|Paper / Live| AP
    S -->|Sentiment fusion| LLM
    RS -->|Earnings transcription| SM
    RS -->|Macro data| FR
    E -->|Audit log + positions| PG
    O -->|Status + signals cache| RD
    A4 -->|Metrics| O
```

---

## Data Model

```mermaid
erDiagram
    MEMGRAPH-KG {
        Concept 324 "Financial concepts"
        Strategy 26 "Trading strategies"
        Regime 7 "Market regimes"
        Formula 99 "Quant formulas"
        Ticker 10 "Asset tickers"
        QuizQuestion 51 "Validation questions"
    }

    POSTGRESQL {
        order_audit "Immutable order log"
        positions "Open positions"
        portfolio_state "NAV, cash, drawdown"
        backtest_runs "Backtest results"
        hypotheses "Hypothesis board"
        hypothesis_evidence "Evidence attachments"
        hypothesis_test_log "Statistical test results"
        kg_query_log "KG query audit"
        agent_cycle_log "Agent cycle history"
    }

    REDIS {
        agent_status "Latest cycle state"
        latest_signals "Current signal list"
        trade_suggestions "Pending suggestions"
        approved_suggestions "Approved queue"
        market_quotes "Cached quotes"
        news_latest "Latest news"
        macro_calendar "Upcoming events"
    }

    MEMGRAPH-KG ||--o{ POSTGRESQL : "strategies reference"
    MEMGRAPH-KG ||--o{ REDIS : "signals cached"
    POSTGRESQL ||--o{ REDIS : "status published"
```

### Knowledge Graph Schema

```mermaid
graph LR
    subgraph Nodes
        C[Concept<br/>324 nodes]
        S[Strategy<br/>26 nodes]
        R[Regime<br/>7 nodes]
        F[Formula<br/>99 nodes]
        T[Ticker<br/>10 nodes]
        Q[QuizQuestion<br/>51 nodes]
    end

    subgraph Edges["18 Relationship Types"]
        C -->|PREREQ_OF| C
        C -->|BELONGS_TO| C
        C -->|HAS_FORMULA| F
        C -->|DERIVED_FROM| C
        S -->|ACTIVATED_BY| R
        S -->|CONTRADICTED_BY| S
        C -->|TRANSMITS_TO| C
        S -->|MONITORS| T
        S -->|HEDGES| S
        S -->|REPLICATES_WITH| S
        C -->|GENERALIZES_TO| C
        C -->|MOTIVATES| C
        F -->|TRAINED_BY| C
        F -->|EVALUATED_BY| C
        F -->|FITTED_TO| T
        C -->|CORRELATED_WITH| C
        S -->|HAS_SIGNAL| C
        Q -->|TESTS| C
    end
```

---

## Agent Pipeline

Each cycle (default 5 minutes) the orchestrator runs all sub-agents in sequence:

```mermaid
flowchart TB
    Start([Cycle Start]) --> Regime[RegimeAgent<br/>SPY / VIX / HYG classification]
    Regime --> GraphQuery{Query Memgraph<br/>ACTIVATED_BY}
    GraphQuery --> ActiveStrats[Active Strategies for Regime]

    ActiveStrats --> News{NewsAgent<br/>RSS sentiment}
    News --> Macro{MacroCalendarAgent<br/>Pre-event sizing}
    Macro --> KG{KGSignalGenerator<br/>Formula evaluation}
    KG --> Signal[SignalAgent<br/>Quant + LLM fusion]

    Signal --> Merge[Merge KG signals<br/>Apply news overlay<br/>Apply macro overlay]
    Merge --> Check[Check CONTRADICTED_BY]
    Check -->|Not contradicted| Risk[RiskAgent<br/>Kelly + VaR + sector caps]
    Check -->|Contradicted| Blocked[Blocked]

    Risk -->|Approved| Exec[ExecutionAgent<br/>Kraken order submit]
    Risk -->|Rejected| Rejected[Rejected]

    Exec --> Cache[Cache to Redis<br/>Write audit to Postgres]
    Cache --> CB{Circuit Breaker<br/>drawdown > 10%?}
    CB -->|Yes| Halt[Set HALTED]
    CB -->|No| Sleep[Sleep LOOP_INTERVAL]
    Halt --> Sleep
    Rejected --> Sleep
    Blocked --> Sleep
    Sleep -->|Next tick| Start

    style Blocked fill:#ffcccc
    style Rejected fill:#ffcccc
    style Halt fill:#ff9999
```

### Sub-Agent Responsibilities

| Agent | File | Cycle | Responsibility |
|---|---|---|---|
| **RegimeAgent** | `regime_agent.py` | Every tick | Classifies market regime (7 regimes) from SPY, VIX, TNX, HYG via yfinance; queries Memgraph for `ACTIVATED_BY` strategies |
| **SignalAgent** | `signal_agent.py` | Every tick | Generates per-strategy quant signals (GARCH, BN, DYNOTEARS, momentum); fuses 70/30 with LLM sentiment; checks `CONTRADICTED_BY` edges |
| **NewsAgent** | `news_agent.py` | Every tick | RSS sentiment aggregation; produces per-ticker and per-concept sentiment scores |
| **MacroCalendarAgent** | `macro_calendar.py` | Every hour | Upcoming macro events; produces pre-event size modifiers that reduce signal scores |
| **KGSignalGenerator** | `kg_signal_generator.py` | Every tick | Evaluates KG Formula nodes against ticker prices; merges results into main signal list |
| **RiskAgent** | `risk_agent.py` | Every tick | Half-Kelly position sizing, parametric VaR (99% confidence), sector concentration caps (40%), max position caps (15-20%) |
| **ExecutionAgent** | `execution_agent.py` | Every tick | Submits orders to Kraken (paper or live); writes immutable audit log to PostgreSQL |
| **ResearchAgent** | `research_agent.py` | Every hour | VARLiNGAM weekly refit; updates `TRANSMITS_TO` causal edge weights; Speechmatics earnings transcription; FRED macro ingestion |

---

## API Reference

All endpoints documented at http://localhost:8000/docs.

### Agent & Status

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Health check |
| `GET` | `/agent/status` | Latest cycle: regime, confidence, strategies, signals, halted |
| `GET` | `/agent/risk` | Pre-trade risk metrics (concentration, exposure, drawdown) |
| `GET` | `/agent/performance` | Agent cycle stats (total cycles, avg duration, success rates) |
| `GET` | `/agent/audit` | Agent cycle audit log |
| `GET` | `/agent/regime-forecast` | Regime transition matrix forecast |
| `GET` | `/agent/clusters` | Agent cycle outlier detection |

### Signals & Orders

| Method | Path | Description |
|---|---|---|
| `GET` | `/signals` | Order history (paginated, up to 200 rows) |
| `GET` | `/signals/live` | Latest signals cached in Redis |
| `POST` | `/signals/place` | Place a manual order (ticker, side, qty, venue) |
| `GET` | `/signals/export` | Export signals as JSON/CSV |
| `GET` | `/signals/{id}/attribution` | Signal attribution breakdown |
| `GET` | `/signals/rejected` | Rejected signals grouped by reason |
| `GET` | `/signals/decay` | Signal decay curves |
| `GET` | `/execution/fills` | Fill forensics (slippage, fees, venue) |
| `GET` | `/orders/{id}/lifecycle` | Order timeline (signal → approved → filled) |

### Positions & Portfolio

| Method | Path | Description |
|---|---|---|
| `GET` | `/positions` | Open positions |
| `GET` | `/positions/portfolio` | NAV, cash, drawdown, halt status |
| `GET` | `/portfolio/rebalance` | Current vs optimal weights with suggested trades |

### Knowledge Graph

| Method | Path | Description |
|---|---|---|
| `GET` | `/graph/nodes` | KG nodes (filter by label, limit) |
| `GET` | `/graph/edges` | KG edges (limit) |
| `GET` | `/graph/summary` | KG stats (nodes, edges, coverage, orphans) |
| `GET` | `/graph/gaps` | Orphaned nodes, uncovered strategies, sparse regimes |
| `GET` | `/graph/importance` | Node centrality (pagerank, degree) |
| `GET` | `/graph/contradictions` | All active CONTRADICTED_BY pairs |
| `POST` | `/graph/contradictions/suppress` | Suppress/unsuppress a contradiction |
| `GET` | `/graph/signal-lineage` | Strategy → concepts → formulas lineage |
| `GET` | `/graph/eligible-strategies` | Strategies eligible for a regime |
| `GET` | `/graph/regime` | Regime subgraph |
| `POST` | `/graph/query` | Arbitrary Cypher query |
| `POST` | `/graph/edit` | CRUD operations on KG |
| `POST` | `/graph/simulate` | What-if scenario simulation |
| `GET` | `/graph/recommendations` | Auto-fix suggestions for KG gaps |
| `GET` | `/graph/versions` | KG version history |
| `GET` | `/graph/edge-drift` | Edge weight changes over time |
| `POST` | `/graph/causal-chain` | Upstream/downstream causal paths |
| `POST` | `/graph/sensitivity` | Edge weight sensitivity analysis |
| `GET` | `/graph/coverage-gaps` | Regime and asset class coverage gaps |
| `GET` | `/graph/trends` | Signal and strategy trends |
| `GET` | `/graph/centrality` | Centrality algorithms |

### Market Data

| Method | Path | Description |
|---|---|---|
| `GET` | `/market/quotes` | Cross-asset quotes with realised vol and IV rank |
| `GET` | `/market/watchlist` | Default 6-class watchlist |
| `POST` | `/market/data` | Download yfinance OHLCV + FRED economic data (user-selected tickers) |
| `GET` | `/market/fred-series` | List available FRED series IDs |

### Backtest

| Method | Path | Description |
|---|---|---|
| `GET` | `/backtest/options` | Names, signals and parameters a test can use |
| `POST` | `/backtest/check` | What a test would use, and why it would be refused |
| `GET`, `POST` | `/backtest/runs` | List the tests; order one |
| `GET`, `DELETE` | `/backtest/runs/{id}` | One test with its verdict; delete it |
| `GET` | `/backtest/runs/{id}/days`, `/orders` | Its days and orders |
| `POST` | `/backtest/runs/{id}/stop` | Stop it |
| `GET` | `/backtest/runs/{id}/export` | The result for others; refused if it could mislead |
| `GET` | `/backtest/live`, `/backtest/live/{session}` | Each real session against its own replay |

### Analytics

| Method | Path | Description |
|---|---|---|
| `GET` | `/analytics/series` | Available analytics series |
| `GET` | `/analytics/data` | Time series data |
| `GET` | `/analytics/descriptive` | Descriptive statistics |
| `GET` | `/analytics/autocorrelation` | ACF/PACF + Ljung-Box |
| `GET` | `/analytics/volatility` | GARCH, ARCH-LM, vol term structure |
| `GET` | `/analytics/anomalies` | Anomaly detection |
| `POST` | `/analytics/forecast` | ARIMA/VAR/VECM forecasting |
| `POST` | `/analytics/granger-causality` | Granger causality tests |
| `POST` | `/analytics/garch` | Multi-variant GARCH comparison |
| `POST` | `/analytics/pca` | PCA risk decomposition |
| `POST` | `/analytics/covariance-health` | Covariance matrix condition |
| `GET` `POST` | `/portfolios` | Saved portfolios; a new one is solved on the server and kept as version 1 |
| `POST` | `/portfolios/solve` | Least risk, equal risk or best expected growth over chosen names, with risk by cause |
| `GET` | `/portfolios/{id}/orders` | What would be traded now; sends nothing |
| `POST` | `/portfolios/{id}/propose` | Sends the list through the risk check, sales first (admin key) |
| `GET` | `/trading/plan` | The agents' whole-book decision, the price of each limit, what each signal brings |
| `GET` | `/trading/goals` | Chances that the size in force implies for the owner's goal |
| `GET` | `/analytics/signals/ic` | Information coefficient analysis |
| `GET` | `/analytics/factors` | Market factor exposure |
| `POST` | `/analytics/interpret` | AI interpretation of computed data |

### Intelligence

| Method | Path | Description |
|---|---|---|
| `GET` | `/intelligence/news` | Latest news sentiment snapshot |
| `GET` | `/intelligence/macro` | Upcoming macro events and pre-event signals |

### Strategies & Formulas

| Method | Path | Description |
|---|---|---|
| `GET` | `/strategies` | Strategy catalog (regimes, concepts, backtest stats) |
| `GET` | `/strategies/{name}/activation-history` | Strategy activation history |
| `GET` | `/strategies/{name}/forecast` | Strategy signal forecast |
| `POST` | `/strategies/{name}/optimize` | Strategy parameter optimization |
| `GET` | `/formulas` | Formula catalog |

### Hypotheses

| Method | Path | Description |
|---|---|---|
| `GET` | `/hypothesis` | List hypotheses (filterable by status) |
| `POST` | `/hypothesis` | Create hypothesis |
| `GET` | `/hypothesis/{id}` | Get hypothesis with evidence |
| `PUT` | `/hypothesis/{id}` | Update hypothesis |
| `DELETE` | `/hypothesis/{id}` | Delete hypothesis |
| `POST` | `/hypothesis/{id}/evidence` | Attach evidence |
| `DELETE` | `/hypothesis/{id}/evidence/{eid}` | Detach evidence |
| `POST` | `/hypothesis/{id}/test-log` | Log statistical test result |
| `POST` | `/hypothesis/{id}/deploy-to-backtest` | Deploy to backtest engine |
| `POST` | `/hypothesis/{id}/deploy-to-paper` | Deploy as paper signal weight |
| `GET` | `/hypothesis/multiple-testing-correction` | Multiple testing context |

### Venues & Risk

| Method | Path | Description |
|---|---|---|
| `GET` | `/venues/status` | Per-venue connection status (Kraken, IBKR) |
| `GET` | `/venues/optimize` | Venue routing optimization |
| `GET` | `/reconciliation/status` | Cross-venue position sync |
| `GET` | `/parity/status` | C++/Python risk engine parity |
| `POST` | `/risk/stress-test` | Portfolio stress test scenarios |

### WebSocket Endpoints

| Path | Description |
|---|---|
| `WS /ws/events` | Live agent event stream (Redis pub/sub relay) |
| `WS /ws/signals` | Latest signals pushed every 5 seconds |

---

## Frontend

React + TypeScript + Vite + Tailwind CSS + Sigma.js + Recharts

### Sidebar Navigation (Lifecycle Stages)

```mermaid
graph TB
    subgraph TESTING["TESTING Stage"]
        BT[Backtest]
        AN[Analytics]
        HY[Hypotheses]
    end

    subgraph DEPLOYED["DEPLOYED Stage"]
        SG[Signals / Orders]
        RK[Risk Workspace]
    end

    subgraph MONITORING["MONITORING Stage"]
        DB[Dashboard]
        IN[Intelligence]
        KG[KG Explorer]
    end

    TESTING --> DEPLOYED --> MONITORING
```

### Component Architecture

```mermaid
graph TB
    subgraph App["App.tsx"]
        SB[Sidebar]
        RT[Router]
    end

    subgraph Workspaces["Workspace Components"]
        BW[BacktestsPage]
        RW[RiskWorkspace]
        ST[SignalsTable]
    end

    subgraph Modals["Modal Components"]
        PO[PlaceOrderModal]
        DS[DataSourceModal]
        OD[OrderDetailDrawer]
        SM[StressTestModal]
        RP[RebalancePanel]
        AP[AgentPerformanceModal]
        PS[ParityStatusModal]
        KE[KGEditModal]
        CM[ContradictionManager]
        SIM[SimulateModal]
        SL[SignalLineageModal]
        REC[RecommendationsPanel]
        CC[CypherConsole]
    end

    subgraph Panels["Panel Components"]
        RG[RegimePanel]
        PL[PnLDashboard]
        GC[GraphCanvas]
        AL[AgentLog]
        CP[ContradictionsPanel]
        IP[IntelligencePanel]
        APL[AnalyticsPanel]
        HB[HypothesisBoard]
    end

    subgraph Hooks["Custom Hooks"]
        WS[useWebSocket]
        PLG[usePolling]
    end

    subgraph Lib["Library"]
        API[api.ts<br/>signalsApi, marketApi, agentApi, researchApi, analyticsApi, hypothesisApi]
        UT[utils.ts<br/>fmt$, fmtPct, relTime, fmtN]
    end

    SB -->|TESTING| BW & AN & HY
    SB -->|DEPLOYED| ST & RW
    SB -->|MONITORING| DB & IN & KG

    BW --> DS & PO
    ST --> OD & PO
    RW --> SM & RP & AP & PS
    KG --> KE & CM & SIM & SL & REC & CC

    DB --> RG & PL & GC & AL & CP
    IN --> IP
    AN --> APL
    HY --> HB

    RG & PL & GC & AL & CP & ST & BW & RW & IP & APL & HB --> WS & PLG
    RG & PL & GC & AL & CP & ST & BW & RW & IP & APL & HB --> API & UT
```

### Components

| Component | Purpose |
|---|---|
| **RegimePanel** | Live regime display with confidence bar and active strategies list |
| **PnLDashboard** | NAV / P&L stats, positions table, NAV sparkline |
| **GraphCanvas** | Interactive Sigma.js KG with ForceAtlas2 layout, node type filter, detail sidebar |
| **AgentLog** | WebSocket live event stream with status indicator |
| **SignalsTable** | Order history with sub-tabs (All/Rejected/Fills), Place Order modal, Export, venue status badges |
| **OrderDetailDrawer** | Bottom drawer with Attribution, Lifecycle, KG Path tabs |
| **BacktestsPage** | The tests as a list; one test with result, luck, checks, days and orders; a form for a new one |
| **RiskWorkspace** | Sub-tabs: Overview, Stress, Rebalance, Agents, Parity |
| **IntelligencePanel** | News sentiment and macro calendar display |
| **AnalyticsPanel** | Full quant analytics suite (descriptive, forecast, PCA, GARCH, etc.) |
| **HypothesisBoard** | Hypothesis lifecycle management (IDEA → TESTING → VALIDATED → DEPLOYED → MONITORING) |
| **CypherConsole** | Interactive Cypher query editor with results table |
| **KGEditModal** | CRUD form for KG nodes/edges |
| **ContradictionManager** | Suppress/unsuppress CONTRADICTED_BY pairs |
| **SimulateModal** | What-if KG scenario simulation |
| **SignalLineageModal** | Strategy → concepts → formulas lineage explorer |
| **RecommendationsPanel** | Auto-fix suggestions for KG gaps |
| **StressTestModal** | Portfolio stress test scenario builder |
| **RebalancePanel** | Current vs optimal portfolio weights |
| **AgentPerformanceModal** | Agent cycle statistics |
| **ParityStatusModal** | C++/Python risk engine parity status |
| **ContextMenu** | Right-click chart context menu (Analyze, Hypothesis, Pin) |

### Hooks

| Hook | Purpose |
|---|---|
| `useWebSocket` | Auto-reconnecting WebSocket hook for live events and signals |
| `usePolling` | Generic polling hook with configurable interval |

---

## Tests over the past

A test runs the live code: the same agents, sizer, pre-trade gate, order system and ledger, with the clock set back and a
ledger of its own. There is no second engine, so a test cannot be right while the live agent is wrong.

```mermaid
flowchart TB
    Order[Research, Backtests, New test] --> Check[Days, attempts and closed days are checked]
    Check --> Worker[run.py takes it]
    Worker --> Day[One past session: regime, signals, combination, size]
    Day --> Gate[Pre-trade gate, as live]
    Gate --> Fill[Next session's prices, our costs, splits, dividends, interest]
    Fill -->|next session| Day
    Fill -->|done| Judge[judge.py: luck, number of attempts, tails, fragility]
    Judge --> Verdict[Verdict with its reasons]
    Live[Every evening] --> Replay[replay_day.py decides the real day again]
    Replay --> Split[Difference split into data, forecast, size, check, price, cost]
```

- **Nothing is bought without proof.** A signal has to earn its weight inside the test, as live. "Trust from the start" is possible, is named on the result, and cannot be exported.
- **Attempts count.** Each variant ever run for a family of signals raises the bar (deflated Sharpe ratio, chance of overfitting).
- **The last days stay closed** and can be opened once, for the final variant.
- **Left out, and said on each result:** companies that no longer exist, and news, results and the economic calendar before December 2026.
---

## Environment Variables

```env
# ── LLM Configuration ────────────────────────────────────────────
GROQ_API_KEY=                     # Groq API key (primary LLM)
GROQ_BASE_URL=https://api.groq.com/openai/v1
GROQ_MODEL=llama-3.3-70b-versatile
FEATHERLESS_API_KEY=              # Fallback LLM
FEATHERLESS_BASE_URL=https://api.featherless.ai/v1

# ── Neo4j ────────────────────────────────────────────────────
NEO4J_HOST=neo4j
NEO4J_PORT=7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=graphalpha

# Legacy Memgraph (kept for backward compat during migration)
MEMGRAPH_HOST=memgraph
MEMGRAPH_PORT=7687

# ── PostgreSQL ──────────────────────────────────────────────────
POSTGRES_HOST=postgres
POSTGRES_DB=graphalpha
POSTGRES_USER=graphalpha
POSTGRES_PASSWORD=changeme

# ── Redis ───────────────────────────────────────────────────────
REDIS_HOST=redis
REDIS_PORT=6379

# ── Alpaca (trading) ────────────────────────────────────────────
ALPACA_API_KEY_ID=                  # Get from app.alpaca.markets
ALPACA_API_SECRET_KEY=             # Get from app.alpaca.markets
ALPACA_BASE_URL=https://paper-api.alpaca.markets
TRADING_MODE=paper                  # paper | live
DEFAULT_VENUE=alpaca

# Legacy Kraken (kept for backward compat)
KRAKEN_API_KEY=
KRAKEN_API_SECRET=
KRAKEN_TRADING_MODE=paper

# ── IBKR (trading) ──────────────────────────────────────────────
IBKR_HOST=
IBKR_PORT=
IBKR_CLIENT_ID=
IBKR_TRADING_MODE=paper

# ── Speechmatics (earnings transcription) ───────────────────────
SPEECHMATICS_API_KEY=

# ── FRED (macro data) ───────────────────────────────────────────
FRED_API_KEY=c674d7dd46f4f29024e5b511ddbe69b4

# ── Agent behaviour ─────────────────────────────────────────────
AGENT_LOOP_INTERVAL_SECONDS=300    # 5-minute cycle
AGENT_MAX_DRAWDOWN_HALT=0.10       # halt at 10% drawdown from peak
KG_SIGNAL_TICKERS=SPY,QQQ,XLF,XLE,GLD

# ── Risk limits ─────────────────────────────────────────────────
AGENT_KELLY_FRACTION=0.5           # half-Kelly multiplier
AGENT_MAX_POSITION_PCT=0.20        # max 20% NAV per position
RISK_MAX_SECTOR_PCT=0.40           # max 40% NAV per sector
RISK_VAR_CONFIDENCE=0.99
RISK_MAX_VAR_PCT=0.05

# ── Backtest ────────────────────────────────────────────────────
# What a trade costs, each side, in basis points; one schedule for sizing, paper fills and backtests
COST_SHARES_FEE_BPS=0.5
COST_SHARES_HALF_SPREAD_BPS=5
COST_CRYPTO_FEE_BPS=25
COST_CRYPTO_HALF_SPREAD_BPS=10
# Dollars per option contract and side: set your broker's own fee
COST_OPTION_FEE=0.65
BT_TRADE_THRESHOLD=0.05

# ── API ─────────────────────────────────────────────────────────
CORS_ORIGINS=*
VITE_API_URL=http://localhost:8000
```

---

## Quick Start (Local Docker)

### Prerequisites (Linux)

- Docker Engine with the Compose v2 plugin (`docker compose version`), daemon running,
  and your user in the `docker` group (or run with `sudo`)
- 8 GB RAM minimum (16 GB recommended); Neo4j alone is capped at 4 GB
- Ports 5173, 8000, 7474, 7687, 5432, 6379 free

### One command

```bash
git clone https://github.com/Godwin-88/sturdy-couscous graphalpha
cd graphalpha
./start.sh
```

`start.sh` does everything and stops with the reason if a step fails:
1. Checks Docker, Compose, the daemon, RAM and that the ports are free
2. Creates `.env` from `.env.example` on first run, with generated database
   passwords and a `TRADING_ADMIN_KEYS` key (an existing `.env` is never
   overwritten; only missing keys are added)
3. Builds the images; the first build compiles the Rust `quant_engine` at
   `QUANT_ENGINE_REF` (several minutes, cached afterwards)
4. Starts Neo4j, Postgres and Redis and waits for their health checks
5. Applies every Postgres migration (all idempotent, so an existing database is
   brought up to date)
6. Loads the knowledge graph if it is empty
7. Starts the API, agent worker and frontend, waits for `/health`, and checks
   the API imports the Rust engine

```bash
./start.sh --with dreamdex,monitoring   # optional: dreamdex, monitoring, research, creditgraph, web3, ibkr
./start.sh --rebuild                    # after QUANT_ENGINE_REF or requirements change
./start.sh status                       # containers, health
./start.sh logs api                     # follow one service
./start.sh stop                         # stop, keep data
./start.sh reset                        # delete all data volumes (asks first)
```

Add your API keys (Alpaca paper, LLM provider) to `.env`; without them the stack
runs in simulated mode. `make up` still works and calls `./start.sh`. `dev.sh`
runs the API and frontend on the host instead, with only the databases in Docker.

**Access points after `./start.sh`:**

| Service | URL |
|---|---|
| Frontend dashboard | http://localhost:5173 |
| API + Swagger docs | http://localhost:8000/docs |
| Neo4j Browser (KG) | http://localhost:7474 |
| Prometheus | http://localhost:9090 |
| Grafana | http://localhost:3001 |

### 3. Verify the graph loaded

```bash
make verify-graph
```

Expected output: Concept ~324, Strategy ~26, Regime 7, Formula ~99.

### 4. Watch the agent run

```bash
make logs-agent
```

The orchestrator runs every 300 seconds by default. The frontend dashboard updates live via WebSocket.

---

## Makefile Reference

```bash
make up                  # ./start.sh: build, start, migrate, load KG
make up-all              # Build + start all services
make down                # Stop and remove containers
make logs                # Follow API + agent logs
make logs-agent          # Follow agent worker only
make test                # Run API tests
make load-graph          # Reload master.cypher into running Memgraph
make verify-graph        # Print node/edge counts from Memgraph
make shell-memgraph      # Open mgconsole Cypher shell
make shell-api           # Bash into running API container
make shell-agent         # Bash into running agent container
make up-monitoring       # Start Prometheus + Grafana
make enable-live-trading # Prompts for CONFIRM; switches paper -> live in .env
make deploy              # Deploy to Vultr VM
```

---

## Testing Checklist

### Layer 1 — Infrastructure

```bash
docker compose ps                        # all services healthy
make verify-graph                        # Concept ~324, Strategy ~26, Regime 7
curl http://localhost:8000/health        # {"status":"ok","version":"1.0.0"}
```

### Layer 2 — Knowledge Graph

In Memgraph Lab (http://localhost:3000):

```cypher
MATCH (s:Strategy)-[:ACTIVATED_BY]->(r:Regime) RETURN s.name, r.name LIMIT 20;
MATCH (c1:Concept)-[:CONTRADICTED_BY]->(c2:Concept) RETURN c1.name, c2.name;
MATCH (c:Concept)-[:HAS_FORMULA]->(f:Formula) RETURN c.name, f.expression LIMIT 10;
```

### Layer 3 — Agent Pipeline

```bash
make logs-agent
# Wait up to 30s for first cycle

curl http://localhost:8000/agent/status | python3 -m json.tool
```

### Layer 4 — Frontend

Open http://localhost:5173 and verify:

- **Dashboard**: Regime name displayed, confidence bar non-zero, NAV = $10,000
- **KG Explorer**: Graph renders within 5s, nodes coloured per type
- **Signals**: Table renders, Place Order modal works, venue badges show "paper"
- **Backtests**: order a test, follow its progress, read the verdict with its checks
- **Analytics**: Series list, descriptive stats, charts render
- **Hypotheses**: Create, edit, deploy hypotheses through lifecycle stages
- **Risk**: Overview, Stress Test, Rebalance, Agent Performance, Parity tabs

---

## Academic Differentiators

1. **Knowledge graph-grounded signal selection** — Uses a live financial KG to constrain agent decisions at runtime. The graph is a causal model that gates which strategies are epistemically valid for the current market regime.

2. **CONTRADICTED_BY check** — SignalAgent traverses `CONTRADICTED_BY` edges every cycle and blocks signals from strategies whose concepts are mutually contradicting.

3. **Results judged against luck**: a test counts every attempt of its family, is compared with the same positions on shuffled markets, and keeps its last days closed.

4. **51 QuizQuestion nodes as validation harness** — The M6-M8 Q&A bank is encoded as `QuizQuestion` nodes with `TESTS` edges, enabling automated KG coverage checks.

5. **VARLiNGAM-derived TRANSMITS_TO weights** — ResearchAgent refits the VARLiNGAM model weekly on fresh price data and updates Memgraph `TRANSMITS_TO` edges. The graph evolves with the market.

6. **7-agent orchestration with signal overlays** — NewsAgent and MacroCalendarAgent produce per-ticker sentiment and pre-event size modifiers that the orchestrator merges into the signal list before risk evaluation.

7. **Live against backtest**: every session is decided again in the evening, and what only a bug explains opens a case.