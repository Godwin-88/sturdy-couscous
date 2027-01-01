export const API_BASE =
  (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000";

export const WS_BASE = API_BASE.replace(/^http/, "ws");

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    // Keep the server's reason (FastAPI `detail`) so a screen can say why, not just that it failed.
    let detail = "";
    try {
      const body = await res.json();
      const d = body?.detail;
      detail = typeof d === "string" ? d : d ? JSON.stringify(d) : "";
    } catch {
      /* non-JSON error body */
    }
    throw new Error(`${res.status} ${res.statusText} — ${path}${detail ? `: ${detail}` : ""}`);
  }
  return res.json() as Promise<T>;
}

// ── Types ──────────────────────────────────────────────────────────────────────

export interface AgentStatus {
  /** null: no cycle finished within the last hour, so nothing is known. */
  regime:            string | null;
  regime_confidence: number | null;
  active_strategies: string[];
  signals_generated: number | null;
  orders_approved:   number | null;
  last_cycle_at:     string | null;
  halted:            boolean;
  cycle_duration_s:  number | null;
}

export interface Position {
  ticker:          string;
  direction:       string;
  quantity:        number;
  avg_entry_price: number;
  current_price:   number;
  unrealised_pnl:  number;
  status:          string;
}

export interface Portfolio {
  nav:          number;
  cash:         number;
  drawdown_pct: number;
  halted:       boolean;
  updated_at?:  string;
  source?:      "alpaca" | "ledger";
  equity?:      number;
  buying_power?: number;
  nav_history?: { t: string; equity: number }[];
}

export interface Signal {
  order_id:     string;
  strategy:     string;
  ticker:       string;
  direction:    string;
  quantity:     number;
  fill_price:   number;
  mode:         string;
  signal_score: number;
  created_at:   string;
  /** Best-effort option metadata enriched by the API (null for equity rows). */
  option?: {
    contract_type: "call" | "put" | null;
    strike:        number | null;
    expiry:        string | null;
    dte:           number | null;
    delta:         number | null;
    premium:       number | null;
    iv:            number | null;
  } | null;
  /** Live ref price when the order is unfilled (mark ≈ current market). */
  mark?: number | null;
  /** asset class of the row: "option" | "crypto" | "equity". */
  asset_class?: string | null;
}

export interface GraphNode {
  id:         number;
  labels:     string[];
  properties: Record<string, unknown>;
}

export interface GraphEdge {
  source:   number;
  target:   number;
  rel_type: string;
  props?:   Record<string, unknown>;
}

export interface Contradiction {
  strategy_a:    string;
  strategy_b:    string;
  via_concept_a: string;
  via_concept_b: string;
  suppressed:    boolean;
}

export interface TradeLogEntry {
  ticker:       string;
  strategy:     string;
  direction:    string;
  entry_date:   string;
  exit_date:    string;
  entry_price:  number;
  exit_price:   number;
  qty:          number;
  pnl:          number;
  fee:          number;
  slippage?:    number;
  hold_days:    number;
  regime:       string;
  asset_class?: string;
}

export interface StrategyBreakdown {
  strategy:  string;
  total_pnl: number;
  n_trades:  number;
  win_rate:  number;
  avg_pnl:   number;
}

export interface WalkForwardWindow {
  id:           number;
  train_start:  string;
  train_end:    string;
  test_start:   string;
  test_end:     string;
  sharpe_ratio: number;
  total_return: number;
  max_drawdown: number;
  n_trades:     number;
  final_nav:    number;
}

export interface MarketQuote {
  ticker:       string;
  display:      string;
  asset_class:  string;
  last:         number;
  prev_close:   number;
  daily_chg:    number;
  realized_vol: number;
  volume:       number | null;
  error?:       string;
}

export interface SignalLineage {
  strategy:      string;
  strategy_desc: string | null;
  concepts:      { name: string; definition: string; category: string; difficulty: string }[];
  formulas:      { id: string; name: string; expression: string; output: string }[];
  regimes:       string[];
  categories:    string[];
}

export interface EligibleStrategy {
  name:        string;
  description: string;
  db_status:   string;
  active:      boolean;
}

export interface RiskMetrics {
  nav:                number;
  nav_source?:        string;
  gross_exposure:     number;
  net_exposure:       number;
  gross_pct_nav:      number;
  net_pct_nav:        number;
  drawdown_current:   number;
  drawdown_limit:     number;
  drawdown_remaining: number;
  kelly_fraction:     number | null;
  concentration:      { ticker: string; mkt_val: number; pct_nav: number; direction: string; pnl: number }[];
  n_positions:        number;
  halted:             boolean;
  halt_reason?:       string | null;
  daily_loss?:        number;
  daily_loss_limit?:  number | null;
  warnings?:          string[];
  exposure_source?:   string;
  option_book?: {
    symbol:      string;
    underlying?: string;
    qty:         number;
    mkt_val:     number;
    side:        string;
    right?:      string;
    strike?:     number;
    expiry?:     string;
    dte?:        number;
    iv?:         number | null;
    greeks?:     Record<string, number> | null;
    greeks_source?: string;
  }[];
}

export interface NewsItem {
  id: string; title: string; link: string; feed: string; also: string[]; tickers: string[]; concepts: string[]; event: string | null;
  tone: number | null; tone_words: number | null; reader: "off" | "ok" | "failed"; model: string | null; novelty: number; published_at: string | null; first_seen_at: string;
}
export interface NewsFeed { feed: string; since: string; last_answer: string | null; last_new: string | null; problem: string | null; silent: boolean }
export interface NewsResult { items: NewsItem[]; scores: Record<string, { score: number; stories: number }>; attention: Record<string, { count: number; expected: number | null; p: number | null; weeks: number }>; min_stories: number; feeds: NewsFeed[]; failed: number }

export interface MacroEvent {
  name:      string;
  symbol:    string | null;
  date:      string;
  at:        "before" | "during" | "after" | null;
  estimated: boolean;
  impact:    "HIGH" | "MEDIUM" | "LOW";
}

export interface MacroResult {
  pre_event_signals: Record<string, number>;
  upcoming:          MacroEvent[];
  unknown:           string[];
}

// ── API calls ──────────────────────────────────────────────────────────────────

export interface SuggestedSignal {
  signal_id:               string;
  cycle_id?:               string | null;
  timestamp?:              string | null;
  created_at?:             string | null;
  strategy?:               string;
  ticker?:                 string;
  venue?:                  string;
  venue_symbol?:           string;
  asset_class?:            string;
  regime?:                 string;
  direction?:              string;
  score?:                  number;
  quant_score?:            number;
  sentiment_score?:        number;
  news_overlay?:           number;
  macro_overlay?:          number;
  kg_formula_contribution?: number;
  contradiction_blocked?:  boolean;
  graph_path?:             string[] | null;
  kelly_fraction?:         number | null;
  var_contribution_pct?:   number | null;
  order_id?:               string | null;
  fill_price?:             number | null;
  fill_timestamp?:         string | null;
  option?: {
    contract_type: "call" | "put" | null;
    strike:        number | null;
    expiry:        string | null;
    dte:           number | null;
    delta:         number | null;
    premium:       number | null;
    iv:            number | null;
  } | null;
}

export const signalsApi = {
  placeOrder: (req: { ticker: string; direction: string; quantity: number; order_type?: string; limit_price?: number | null; venue?: string; signal_id?: string | null; reason?: string; preview?: boolean; proposal_token?: string | null }) =>
    apiFetch<{ order_id: string; status: string; mode: string; venue: string; ticker: string; direction: string; quantity: number; filled_qty: number; fill_price: number | null; fee_usd: number | null; client_order_id: string | null; signal_id?: string | null; created_at: string; proposal_token?: string | null; risk_preview?: { ref_price: number; market_price: number | null; price_at: number | null; estimated_notional_usd?: number; estimated_fee_usd?: number; max_loss_est_usd?: number; note?: string; notional?: number; fee_usd?: number } | null }>("/signals/place", { method: "POST", body: JSON.stringify(req) }),
  suggested: (limit = 100, ticker?: string) =>
    apiFetch<SuggestedSignal[]>(`/signals/suggested?${new URLSearchParams({ ...(ticker ? { ticker } : {}), limit: String(limit) }).toString()}`),
  exportSignals: (format = "json", startDate?: string, endDate?: string) => {
    const p = new URLSearchParams();
    p.set("format", format);
    if (startDate) p.set("start_date", startDate);
    if (endDate) p.set("end_date", endDate);
    return apiFetch<SignalExport[]>(`/signals/export?${p.toString()}`);
  },
  venuesStatus: () => apiFetch<{ venues: { name: string; type: string; status: string; mode: string; last_heartbeat: string | null }[] }>("/venues/status"),
};

// ── Alpaca paper-trading API (Phase 3: wire Alpaca into the UI) ─────────────────

export interface AlpacaAccount {
  status:         string;
  cash:           number;
  equity:         number;
  buying_power:   number;
}

export interface AlpacaPosition {
  symbol:           string;
  qty:              number;
  avg_entry_price:  number;
  current_price:    number;
  market_value:     number;
  side:              "buy" | "sell";
}

export type AlpacaPortfolio = Portfolio & {
  source:       "alpaca" | "ledger";
  equity:       number;
  buying_power: number;
  nav_history:  { t: string; equity: number }[];
  base_value?:  number;
};

export const alpacaApi = {
  account:      () => apiFetch<AlpacaAccount>("/alpaca/account"),
  positions:    () => apiFetch<AlpacaPosition[]>("/alpaca/positions"),
  portfolio:    () => apiFetch<AlpacaPortfolio>("/alpaca/portfolio"),
  bars:        (symbol: string) => apiFetch<{ t: string; o: number; h: number; l: number; c: number; v: number }[]>(`/alpaca/bars/${encodeURIComponent(symbol)}`),
};

/** Alpaca's account when it is connected; otherwise the platform's own book. */
export const accountApi = {
  portfolio: async (): Promise<AccountPortfolio> => {
    const a = await alpacaApi.portfolio() as AccountPortfolio;
    return a.source === "alpaca" ? a : apiFetch<AccountPortfolio>("/positions/portfolio");
  },
  positions: async (): Promise<AlpacaPosition[]> => {
    const a = await alpacaApi.account();
    if (a.status !== "unconfigured") return alpacaApi.positions();
    const rows = await apiFetch<{ ticker: string; direction: string; quantity: number; avg_entry_price: number; current_price: number }[]>("/positions");
    return rows.map(r => {
      const sign = r.direction === "buy" ? 1 : -1, option = /^[A-Z]{1,6}\d{6}[CP]\d{8}$/.test(r.ticker) ? 100 : 1;
      return { symbol: r.ticker, qty: sign * Number(r.quantity), avg_entry_price: Number(r.avg_entry_price), current_price: Number(r.current_price),
        market_value: sign * Number(r.quantity) * Number(r.current_price) * option, side: sign > 0 ? "buy" : "sell" };
    });
  },
};

export interface AccountPortfolio {
  source: string;
  nav: number | null; equity: number | null; cash: number | null; buying_power: number | null; drawdown_pct: number | null;
  halted: boolean; nav_history: { t: string; equity: number }[]; updated_at: string | null; value_unknown?: boolean;
}

// ── Options trading (Alpaca) ──────────────────────────────────────────────────

export interface OptionGreeks {
  delta: number | null; gamma: number | null; theta: number | null;
  vega: number | null; rho: number | null;
}

export interface OptionContractRow {
  symbol:             string;
  underlying_symbol:  string;
  root_symbol:        string;
  expiration_date:    string;
  contract_type:      "call" | "put";
  strike_price:       number;
  multiplier:         number;
  style:              string;
  tradable:           boolean;
  bid?:                number | null;
  ask?:                number | null;
  last?:               number | null;
  volume?:             number | null;
  open_interest?:      number | null;
  implied_volatility?: number | null;
  greeks?:             OptionGreeks | null;
  spread_pct?:         number | null;
  /** volatility at the bid and at the ask */
  iv_bid?:             number | null;
  iv_ask?:             number | null;
  /** why this quote cannot be used, or null */
  problem?:            string | null;
  spot?:               number | null;
}

type FourGreeks = Record<"delta" | "gamma" | "theta" | "vega", number>;
/** A set of contracts, weighed by the engine; money after the cost of getting in. */
export interface OptionPosition {
  underlying: string; spot: number; first_expiry: string;
  legs: { symbol: string; expiry: string; strike: number; right: "call" | "put"; quantity: number; bid: number; ask: number; iv: number; round_trip: number; points: number }[];
  cash_now: number; value: number; round_trip: number; greeks: FourGreeks & { rho: number };
  max_profit: number | null; max_loss: number | null; stress_loss: number | null; break_evens: number[]; note: string | null; warnings: string[];
  /** Puts against the chance that the company fails; needs its credit spread. */
  default: { symbol: string; checked: boolean; holds?: boolean; floor?: number; says: string }[];
  chart: { spots: number[]; lines: { days: number; profit: number[] }[]; greeks: Record<keyof FourGreeks, (number | null)[]> };
}

export interface AlpacaAsset {
  symbol: string; name: string | null; asset_class: string | null; tradable: boolean;
}

export interface OptionPlaceRequest {
  contract_symbol: string;
  qty: number;
  side: "buy" | "sell";
  position_intent: "buy_to_open" | "sell_to_open" | "buy_to_close" | "sell_to_close";
  order_type?: "market" | "limit";
  limit_price?: number | null;
  reason?: string;
  label?: string;
  order_class?: "simple" | "vertical" | "mleg";
  legs?: {
    symbol: string;
    side: "buy" | "sell";
    qty: number;
    position_intent: "buy_to_open" | "sell_to_open" | "buy_to_close" | "sell_to_close";
  }[];
  preview?: boolean;
  proposal_token?: string | null;
}

export interface OptionPlaceResult {
  order_id: string; alpaca_order_id: string; contract_symbol: string;
  underlying_symbol: string; expiration_date: string; contract_type: string;
  strike_price: number; side: string; position_intent: string;
  quantity: number; status: string; filled_avg_price: number | null;
  mode: string; created_at: string;
}

export interface OptionLeg {
  symbol:           string;
  strike:           number;
  contract_type:    "call" | "put";
  side:             "buy_to_open" | "sell_to_open" | "buy_to_close" | "sell_to_close";
  contracts:        number;
  mid:              number;
  delta?:           number | null;
  bid?:             number | null;
  ask?:             number | null;
  spread_pct?:      number | null;
  open_interest?:   number | null;
  implied_volatility?: number | null;
  premium_total?:   number;
  collateral_required?: number;
  net_credit?:      number;
  net_debit?:       number;
  max_profit?:      number;
  max_loss?:        number;
}

export interface OptionSuggestion {
  strategy:        string;
  signal_method:   string;
  regime:          string;
  regime_weight:   number;
  confidence:      number;
  graph_path:      string[];
  legs:            OptionLeg[];
  est_premium:     number;
  /** null: unlimited */
  max_profit_low:  number | null;
  /** the loss if the price doubles when `loss_unlimited` */
  loss_unlimited?: boolean;
  max_loss:        number;
  max_loss_pct_nav: number | null;
  risk_reward_pct: number | null;
  /** What it is worth to us beside its price. null: it could not be valued, and `value.why_not` or a note says why. */
  value: { before_costs: number; from_direction: number; from_volatility: number; cost: number; models: number | null; edge: number; sigma: number; implied?: number; contracts: number | null; fraction: number | null; odd: boolean; why_not: string | null } | null;
  worth_it: boolean;
  rank?:           number;
  lens?:           string;
  hedge?:          { hedge_req: boolean; hedge_reason: string };
  notes:           string[];
  budget_pct:      number;
  liquidity_ok:    boolean;
  round_trip?:     number;
}

export interface OptionSuggestionRejected {
  strategy: string; signal_method: string; max_loss: number | null;
  max_loss_pct_nav: number | null; reason: string; expiration?: string;
}

export interface OptionSuggestionsResult {
  underlying:        string;
  expiration:        string | null;
  regime:            string;
  regime_confidence: number;
  spot_estimate:     number | null;
  dte:               number;
  chain_size:        number;
  lens:              string;
  nav:               number;
  max_loss_cap_pct:  number;
  active_strategies: string[];
  all_strategies:    { name: string; method: string | null; regimes: string[] }[];
  suggestions:       OptionSuggestion[];
  rejected:          OptionSuggestionRejected[];
}

export interface OptionPnl {
  underlying:         string;
  option_positions:   number;
  equity_positions:   number;
  contracts:          number;
  underlyings:        string[];
  premium_income_usd: number;
  premium_cost_usd:   number;
  net_premium_usd:    number;
  unrealized_pnl_usd: number | null;   // null: a price is missing
  hedge_sleeve_mv_usd: number;
  net_option_pnl_usd: number | null;
}

// ── Financial Engineer Chat API ───────────────────────────────────────────────

export interface ChatSource {
  book?: string;
  chapter?: string;
  section?: string;
  concept?: string;
  formula?: string;
  strategy?: string;
}

export interface FeStep {
  tool: string;
  args: Record<string, unknown>;
  ok: boolean;
  summary: string;
}

export interface FeNews {
  headline: string;
  sentiment?: number;
  concepts?: string[];
}

export interface OrderDraftLeg {
  symbol?: string;
  strike?: number;
  contract_type?: string;
  side?: string;
  contracts?: number;
}

export interface OrderDraft {
  underlying: string;
  expiration?: string | null;
  contract_type?: string | null;
  strategy?: string;
  signal_method?: string;
  regime?: string;
  expected_edge?: number | null;
  worth_it?: boolean;
  why_not?: string | null;
  graph_path?: string[];
  legs: OrderDraftLeg[];
  est_premium?: number;
  max_profit?: number;
  max_loss?: number;
  risk_reward_pct?: number;
  max_losspct_nav?: number;
  budget_pct?: number;
  liquidity_ok?: boolean;
  notes?: string[];
  nav?: number;
  agentic?: boolean;
}

export interface ChatMessage {
  role: string;
  content: string;
  sources?: ChatSource[];
  suggestions?: string[];
  steps?: FeStep[];
  news?: FeNews[];
  pages?: TheoryPage[];
  order_drafts?: OrderDraft[];
}

export interface TheoryPage { id: string; kind: string; text: string | null; here: string | null; book: string | null; place: string | null }

export interface ChatAnswer {
  pages?: TheoryPage[];
  stop_reason?: string;
  answer: string;
  sources: ChatSource[];
  suggestions: string[];
  agentic?: boolean;
  steps?: FeStep[];
  news?: FeNews[];
  order_drafts?: OrderDraft[];
  market_data?: Record<string, unknown>;
  strategy_matrix?: unknown[];
}

export interface ChatContext {
  screen: string;
  hint: string;
  live: Record<string, unknown>;
  retrieval: {
    concepts: { name: string }[];
    sections: { book: string; chapter: string; title: string; body: string }[];
    formulas: { id: string; expression: string }[];
    strategies: { name: string; signal_method: string }[];
    sources: ChatSource[];
  };
  generated_at: string;
}

export const chatApi = {
  context: (screen: string, pageContext?: Record<string, unknown>) => {
    const p = new URLSearchParams();
    const ctx = pageContext ?? {};
    if (ctx.underlying) p.set("underlying", String(ctx.underlying));
    if (ctx.expiration) p.set("expiration", String(ctx.expiration));
    if (ctx.contract_type) p.set("contract_type", String(ctx.contract_type));
    if (ctx.contract_symbol) p.set("contract_symbol", String(ctx.contract_symbol));
    if (ctx.strike != null) p.set("strike", String(ctx.strike));
    if (ctx.regime) p.set("regime", String(ctx.regime));
    else {
      const extra = (ctx as Record<string, any>).extra;
      if (extra && typeof extra === "object" && extra.regime) p.set("regime", String(extra.regime));
    }
    const qs = p.toString();
    return apiFetch<ChatContext>(`/chat/context/${screen}${qs ? `?${qs}` : ""}`);
  },
  ask: (screen: string, question: string, history: { role: string; content: string }[], pageContext?: Record<string, unknown>, mode?: string, runId?: string) =>
    apiFetch<ChatAnswer>("/chat/ask", {
      method: "POST",
      body: JSON.stringify({ screen, question, history, page_context: pageContext ?? {}, mode: mode ?? "auto", run_id: runId }),
    }),
  stop: (runId: string) => apiFetch<{ stopped: boolean }>(`/chat/stop/${runId}`, { method: "POST" }),
  history: (screen: string) => apiFetch<ChatMessage[]>(`/chat/history/${screen}`),
  clearHistory: (screen: string) =>
    apiFetch<{ deleted: boolean }>(`/chat/history/${screen}`, { method: "DELETE" }),
};

export interface HedgeState {
  underlying:       string;
  regime:           string;
  confidence:       number;
  greeks:           { delta: number; gamma: number; theta: number; vega: number };
  positions:        { symbol: string; underlying: string; cls: string; qty: number; delta: number | null; gamma: number | null; theta: number | null; vega: number | null; iv?: number; problem?: string | null }[];
  spot:             number | null;
  hedge_shares:     number;
  band_shares:      number | null;
  needs_rebalance:  boolean;
  reason:           string;
  proposal:         { symbol: string; side: string; qty: number } | null;
  hedges?:          HedgeLine[];
  proposals?:       { symbol: string; side: string; qty: number }[];
}

export const optionsApi = {
  underlyings: (q = "") => apiFetch<{ assets: AlpacaAsset[] }>(`/options/underlyings?q=${encodeURIComponent(q)}`),
  expirations: (underlying: string) => apiFetch<{ underlying: string; expirations: string[] }>(`/options/expirations?underlying=${encodeURIComponent(underlying)}`),
  strikes:     (underlying: string, expiration?: string, contract_type?: string) => {
    const p = new URLSearchParams({ underlying: underlying.toUpperCase() });
    if (expiration) p.set("expiration", expiration);
    if (contract_type) p.set("contract_type", contract_type);
    return apiFetch<{ underlying: string; strikes: number[] }>(`/options/strikes?${p.toString()}`);
  },
  chain:       (underlying: string, opts?: { expiration?: string; contract_type?: string; strike_gte?: number; strike_lte?: number }) => {
    const p = new URLSearchParams({ underlying: underlying.toUpperCase() });
    if (opts?.expiration) p.set("expiration", opts.expiration);
    if (opts?.contract_type) p.set("contract_type", opts.contract_type);
    if (opts?.strike_gte != null) p.set("strike_gte", String(opts.strike_gte));
    if (opts?.strike_lte != null) p.set("strike_lte", String(opts.strike_lte));
    return apiFetch<{ underlying: string; rows: OptionContractRow[] }>(`/options/chain?${p.toString()}`);
  },
  snapshot:    (contract: string) => apiFetch<OptionContractRow>(`/options/snapshot?contract=${encodeURIComponent(contract)}`),
  suggestions: (underlying: string, opts?: { expiration?: string; contract_type?: string; regime?: string; lens?: string; nav?: number; strategy?: string }) => {
    const p = new URLSearchParams({ underlying: underlying.toUpperCase() });
    if (opts?.expiration) p.set("expiration", opts.expiration);
    if (opts?.contract_type) p.set("contract_type", opts.contract_type);
    if (opts?.regime) p.set("regime", opts.regime);
    if (opts?.lens) p.set("lens", opts.lens);
    if (opts?.nav != null) p.set("nav", String(opts.nav));
    if (opts?.strategy) p.set("strategy", opts.strategy);
    return apiFetch<OptionSuggestionsResult>(`/options/suggestions?${p.toString()}`);
  },
  position:    (legs: { symbol: string; quantity: number }[], creditSpread?: number) => apiFetch<OptionPosition>("/options/position", { method: "POST", body: JSON.stringify({ legs, credit_spread: creditSpread }) }),
  place:       (req: OptionPlaceRequest) =>
    apiFetch<OptionPlaceResult>("/options/place", { method: "POST", body: JSON.stringify(req) }),
  hedge:       {
    state:     (underlying = "SPY") =>
      apiFetch<{ hedge_state: HedgeState }>(`/options/hedge/state?underlying=${encodeURIComponent(underlying)}`),
    rebalance: (underlying = "SPY", confirm = false) =>
      apiFetch<{ status: string; message?: string; order?: Record<string, unknown>; hedge_state: HedgeState }>(
        `/options/hedge/rebalance?underlying=${encodeURIComponent(underlying)}&confirm=${confirm}`,
        { method: "POST" }),
  },
  pnl:         (underlying = "SPY") =>
    apiFetch<{ option_pnl: OptionPnl }>(`/options/pnl?underlying=${encodeURIComponent(underlying)}`),
};

export const marketApi = {
  downloadData: (req: { tickers: string[]; start: string; end: string; interval?: string; fred_series?: string[]; combine?: boolean }) =>
    apiFetch<{ prices?: Record<string, unknown>[]; prices_by_ticker?: Record<string, unknown[]>; fred?: Record<string, unknown>; tickers: string[]; rows: number; start: string; end: string; interval: string }>("/market/data", { method: "POST", body: JSON.stringify(req) }),
  listFredSeries: () => apiFetch<{ series: { id: string; name: string }[] }>("/market/fred-series"),
};

export const agentApi = {
  status:         () => apiFetch<AgentStatus>("/agent/status"),
  risk:           () => apiFetch<RiskMetrics>("/agent/risk"),
  positions:      () => apiFetch<Position[]>("/positions"),
  portfolio:      () => apiFetch<Portfolio>("/positions/portfolio"),
  signals:        (limit = 50) => apiFetch<Signal[]>(`/signals?limit=${limit}`),
  liveSignals:    () => apiFetch<Signal[]>("/signals/live"),
  graphNodes:     (nodeType?: string, limit = 300) =>
    apiFetch<GraphNode[]>(`/graph/nodes?${nodeType ? `node_type=${nodeType}&` : ""}limit=${limit}`),
  graphEdges:     (limit = 800) => apiFetch<GraphEdge[]>(`/graph/edges?limit=${limit}`),
  contradictions: () => apiFetch<Contradiction[]>("/graph/contradictions"),
  suppressContradiction: (a: string, b: string) =>
    apiFetch<unknown>(`/graph/contradictions/suppress?strategy_a=${encodeURIComponent(a)}&strategy_b=${encodeURIComponent(b)}`, { method: "POST" }),
  unsuppressContradiction: (a: string, b: string) =>
    apiFetch<unknown>(`/graph/contradictions/suppress?strategy_a=${encodeURIComponent(a)}&strategy_b=${encodeURIComponent(b)}`, { method: "DELETE" }),
  signalLineage:  (strategy: string) =>
    apiFetch<SignalLineage>(`/graph/signal-lineage?strategy=${encodeURIComponent(strategy)}`),
  eligibleStrategies: (regime: string) =>
    apiFetch<EligibleStrategy[]>(`/graph/eligible-strategies?regime=${encodeURIComponent(regime)}`),
  regimeGraph:    (regime: string) =>
    apiFetch<Record<string, unknown>[]>(`/graph/regime?regime=${regime}`),
  marketQuotes:   (tickers?: string) =>
    apiFetch<MarketQuote[]>(`/market/quotes${tickers ? `?tickers=${tickers}` : ""}`),
  news: (name?: string, hours = 24) => apiFetch<NewsResult>(`/intelligence/news?hours=${hours}${name ? `&name=${encodeURIComponent(name)}` : ""}`),
  macroLatest: () => apiFetch<MacroResult>("/intelligence/macro"),
};

// ── Research API types ─────────────────────────────────────────────────────────

export interface GraphSummary {
  total_nodes: number;
  total_edges: number;
  by_label: Record<string, number>;
  orphaned_nodes: number;
  strategies_without_concepts: number;
  formula_coverage_pct: number;
  last_kg_update: string | null;
}

export interface GraphImportance {
  name: string;
  centrality: number;
}

export interface StrategyCatalog {
  name: string;
  status: string;
  asset_class: string;
  venue: string;
  description: string;
  regimes: string[];
  concepts: string[];
  formulas: string[];
  live_signals_7d: number;
}

export interface FormulaCatalog {
  id: string;
  name: string;
  expression: string;
  output: string;
  description: string;
  concepts: string[];
  strategies: string[];
  live_usage_30d: number;
}

export interface GraphGaps {
  orphaned_nodes: { labels: string[]; name: string; cnt: number }[];
  uncovered_strategies: { name: string; asset_class: string }[];
  sparse_regimes: { regime: string; strategy_count: number }[];
}

export interface AgentPerformance {
  summary: {
    total_cycles: number;
    avg_duration_s: number;
    avg_regime_confidence: number;
    cycles_with_signals: number;
    cycles_with_rejections: number;
  };
  agent_breakdown: {
    agent_name: string;
    appearances: number;
    successes: number;
  }[];
}

export interface SignalAttribution {
  order_id: string;
  strategy: string;
  ticker: string;
  direction: string;
  quantity: number;
  fill_price: number;
  signal_score: number;
  kelly_fraction: number;
  var_contribution: number;
  rejection_reason: string | null;
  quant_score?: number;
  sentiment_score?: number;
  news_overlay?: number;
  macro_overlay?: number;
  kg_formula_contribution?: number;
  contradiction_blocked?: boolean;
  kg_graph_path?: string[];
  slippage_bps?: number;
  created_at: string;
}

export interface RejectedSignals {
  total: number;
  by_reason: Record<string, { count: number; signals: unknown[] }>;
}

export interface AgentAudit {
  id: number;
  cycle_id: string;
  timestamp: string;
  duration_s: number;
  regime: string;
  regime_confidence: number;
  sub_agents: unknown[];
  signals: unknown[];
  rejections: unknown[];
}

export interface GraphEdgeDrift {
  id: number;
  source: string;
  target: string;
  rel_type: string;
  weight: number | null;
  agent_run: string;
  recorded_at: string;
}

export interface ExecutionFill {
  order_id: string;
  strategy: string;
  ticker: string;
  direction: string;
  quantity: number;
  fill_price: number;
  fee_usd: number;
  mode: string;
  signal_score: number;
  kelly_fraction: number;
  var_contribution: number;
  raw_response: unknown;
  created_at: string;
}

export interface OrderLifecycle {
  order_id: string;
  strategy: string;
  ticker: string;
  direction: string;
  quantity: number;
  fill_price: number;
  fee_usd: number;
  mode: string;
  signal_score: number;
  kelly_fraction: number;
  var_contribution: number;
  rejection_reason: string | null;
  signal_timestamp?: string;
  contradiction_blocked?: boolean;
  fill_timestamp?: string;
  created_at: string;
}

export interface GraphSimulateResult {
  scenario: string;
  params: Record<string, unknown>;
  affected_strategies: string[];
  predicted_new_activations: number;
  predicted_signal_changes: { strategy: string; current_score: number; projected_score: number; change_pct: string }[];
  contradiction_risk: { new_contradictions: number; severity: string };
}

export interface StrategyForecast {
  strategy: string;
  horizon_days: number;
  historical_scores: number;
  avg_historical_score: number | null;
  signal_decay_curve: { day: number; projected_score: number }[];
  regime_transition_probs: Record<string, number>;
}

export interface GraphRecommendation {
  type: string;
  priority: string;
  reason: string;
  suggestion: string;
}

export interface GraphEditResult {
  operation: string;
  validation_passed: boolean;
  affected_strategies: string[];
}

export interface GraphQueryResult {
  results: Record<string, unknown>[];
  execution_time_ms: number;
  result_count: number;
}

export interface SignalExport {
  signal_id: string;
  cycle_id: string;
  timestamp: string;
  strategy: string;
  ticker: string;
  venue: string;
  direction: string;
  score: number;
  quant_score: number;
  sentiment_score: number;
  news_overlay: number;
  macro_overlay: number;
  kg_formula_contribution: number;
  contradiction_blocked: boolean;
  kelly_fraction: number;
  var_contribution_pct: number;
  fill_price: number;
  fill_timestamp: string;
  slippage_bps: number;
}

export interface RegimeForecast {
  regimes: string[];
  transition_matrix: Record<string, Record<string, number>>;
  observation_period_days: number;
}

export interface ABTestResult {
  config_a: Record<string, unknown>;
  config_b: Record<string, unknown>;
  n_signals: number;
  signals: unknown[];
  note: string;
}

export interface AgentClusters {
  total_cycles: number;
  outlier_count: number;
  outliers: unknown[];
  avg_duration_s: number;
  std_duration_s: number;
}

export interface VenueStatus {
  venues: { name: string; type: string; status: string; mode: string; last_heartbeat: string | null }[];
}

// ── Research API calls ─────────────────────────────────────────────────────────

export const researchApi = {
  // Descriptive
  graphSummary:        () => apiFetch<GraphSummary>("/graph/summary"),
  graphImportance:     (algorithm = "pagerank", limit = 20) =>
    apiFetch<GraphImportance[]>(`/graph/importance?algorithm=${algorithm}&limit=${limit}`),
  strategies:          (assetClass?: string, status?: string) => {
    const params = new URLSearchParams();
    if (assetClass) params.set("asset_class", assetClass);
    if (status) params.set("status", status);
    return apiFetch<StrategyCatalog[]>(`/strategies?${params.toString()}`);
  },
  formulas:            (limit = 100) => apiFetch<FormulaCatalog[]>(`/formulas?limit=${limit}`),
  graphGaps:           () => apiFetch<GraphGaps>("/graph/gaps"),
  graphVersions:       (limit = 20) => apiFetch<unknown[]>(`/graph/versions?limit=${limit}`),
  agentPerformance:    (days = 30) => apiFetch<AgentPerformance>(`/agent/performance?days=${days}`),

  // Diagnostic
  signalAttribution:   (signalId: string) => apiFetch<SignalAttribution>(`/signals/${encodeURIComponent(signalId)}/attribution`),
  rejectedSignals:     (reason?: string, limit = 50) => {
    const params = new URLSearchParams();
    if (reason) params.set("reason", reason);
    params.set("limit", String(limit));
    return apiFetch<RejectedSignals>(`/signals/rejected?${params.toString()}`);
  },
  activationHistory:   (strategy: string) =>
    apiFetch<unknown[]>(`/strategies/${encodeURIComponent(strategy)}/activation-history`),
  edgeDrift:           (source: string, target: string, relType = "TRANSMITS_TO") =>
    apiFetch<GraphEdgeDrift[]>(`/graph/edge-drift?source=${encodeURIComponent(source)}&target=${encodeURIComponent(target)}&rel_type=${encodeURIComponent(relType)}`),
  agentAudit:          (limit = 20) => apiFetch<AgentAudit[]>(`/agent/audit?limit=${limit}`),
  contradictionsHistory: () => apiFetch<{ currently_suppressed: string[]; edit_history: unknown[] }>("/graph/contradictions/history"),
  executionFills:      (orderId?: string) => {
    const params = new URLSearchParams();
    if (orderId) params.set("order_id", orderId);
    return apiFetch<ExecutionFill[]>(`/execution/fills?${params.toString()}`);
  },
  orderLifecycle:      (orderId: string) => apiFetch<OrderLifecycle>(`/orders/${encodeURIComponent(orderId)}/lifecycle`),

  // Predictive
  graphSimulate:       (scenario: string, params: Record<string, unknown>) =>
    apiFetch<GraphSimulateResult>("/graph/simulate", { method: "POST", body: JSON.stringify({ scenario, params }) }),
  strategyForecast:    (name: string, horizonDays = 30) =>
    apiFetch<StrategyForecast>(`/strategies/${encodeURIComponent(name)}/forecast?horizon_days=${horizonDays}`),
  signalDecay:         (strategy?: string) => {
    const params = new URLSearchParams();
    if (strategy) params.set("strategy", strategy);
    return apiFetch<unknown[]>(`/signals/decay?${params.toString()}`);
  },
  contradictionRisk:   () => apiFetch<{ active_contradictions: unknown[]; regime_transition_probs: Record<string, number>; risk_level: string }>("/graph/contradiction-risk"),
  regimeForecast:      (days = 90) => apiFetch<RegimeForecast>(`/agent/regime-forecast?days=${days}`),
  graphSensitivity:    (source: string, target: string, relType: string, weightDelta = 0.1) =>
    apiFetch<unknown>("/graph/sensitivity", { method: "POST", body: JSON.stringify({ source, target, rel_type: relType, weight_delta: weightDelta }) }),

  // Prescriptive
  graphRecommendations: () => apiFetch<GraphRecommendation[]>("/graph/recommendations"),
  coverageGaps:        () => apiFetch<{ regime_gaps: unknown[]; asset_class_gaps: unknown[] }>("/graph/coverage-gaps"),
  venuesOptimize:      () => apiFetch<{ venue_stats: unknown[]; recommendation: string }>("/venues/optimize"),
  graphEdit:           (operation: string, source?: string, target?: string, relType?: string, properties?: Record<string, unknown>) =>
    adminFetch<GraphEditResult>("/graph/edit", { method: "POST", body: JSON.stringify({ operation, source, target, rel_type: relType, properties: properties ?? {} }) }),
  alertsSuggest:       (behaviorPattern: string, metric: string, threshold: number) =>
    apiFetch<unknown>("/alerts/suggest", { method: "POST", body: JSON.stringify({ behavior_pattern: behaviorPattern, metric, threshold }) }),

  // Analytical
  graphQuery:          (query: string, params?: Record<string, unknown>) =>
    apiFetch<GraphQueryResult>("/graph/query", { method: "POST", body: JSON.stringify({ query, params: params ?? {} }) }),
  signalsExport:       (format = "json", startDate?: string, endDate?: string) => {
    const p = new URLSearchParams();
    p.set("format", format);
    if (startDate) p.set("start_date", startDate);
    if (endDate) p.set("end_date", endDate);
    return apiFetch<SignalExport[]>(`/signals/export?${p.toString()}`);
  },
  causalChain:         (nodeName: string, nodeLabel = "Concept", direction = "both", maxDepth = 5) =>
    apiFetch<{ node: { name: string; label: string }; upstream_paths: unknown[]; downstream_paths: unknown[] }>(
      "/graph/causal-chain", { method: "POST", body: JSON.stringify({ node_name: nodeName, node_label: nodeLabel, direction, max_depth: maxDepth }) }
    ),
  graphCentrality:     (algorithm = "pagerank", limit = 20) =>
    apiFetch<GraphImportance[]>(`/graph/centrality?algorithm=${algorithm}&limit=${limit}`),
  graphTrends:         (days = 30) =>
    apiFetch<{ signal_trend: unknown[]; strategy_trend: unknown[] }>(`/graph/trends?days=${days}`),
  correlate:           (artifactTypes: string[], startDate: string, endDate: string) =>
    apiFetch<Record<string, unknown>>("/analysis/correlate", { method: "POST", body: JSON.stringify({ artifact_types: artifactTypes, start_date: startDate, end_date: endDate }) }),
  abTest:              (configA: Record<string, unknown>, configB: Record<string, unknown>, signalIds: string[]) =>
    apiFetch<ABTestResult>("/analysis/ab-test", { method: "POST", body: JSON.stringify({ config_a: configA, config_b: configB, signal_ids: signalIds }) }),
  agentClusters:       (days = 90) => apiFetch<AgentClusters>(`/agent/clusters?days=${days}`),

  // Deployment / Integration
  reconciliationStatus:() => apiFetch<{ venues: string[]; positions_by_venue: Record<string, unknown[]>; total_open_positions: number; status: string }>("/reconciliation/status"),
  venuesStatus:        () => apiFetch<VenueStatus>("/venues/status"),
};

// ── Analytics API types ────────────────────────────────────────────────────────

export interface AnalyticsSeries {
  id: string;
  name: string;
  ticker: string;
  metric: string;
  source: string;
  granularities: string[];
  default_granularity: string;
  type: string;
  description: string;
}

export interface OptionChainProfile {
  underlying: string;
  expiration: string | null;
  contract_type: string | null;
  spot: number | null;
  n_contracts: number;
  dte: number | null;
  iv: {
    atm_strike: number | null;
    atm_iv: number | null;
    min_iv: number | null;
    max_iv: number | null;
    q1_iv: number | null;
    median_iv: number | null;
    q3_iv: number | null;
    smile: { strike: number; iv: number; mid: number | null; spread_pct: number | null; contract_type?: string | null }[];
  };
  skew: { iv_25d_call: number | null; iv_25d_put: number | null; risk_reversal_25d: number | null; note: string };
  expected_move: {
    straddle_mid: number | null;
    atm_iv: number | null;
    move_pct: number | null;
    ann_pct: number | null;
    days: number | null;
    method: string;
  };
  oi: { total: number | null; top_strikes: { strike: number; oi: number; mid: number | null; contract_type?: string | null }[] };
  greeks: {
    delta: { median: number | null; mean: number | null; p25: number | null; p75: number | null };
    gamma: { median: number | null; mean: number | null; p25: number | null; p75: number | null };
    theta: { median: number | null; mean: number | null; p25: number | null; p75: number | null };
    vega: { median: number | null; mean: number | null; p25: number | null; p75: number | null };
  };
  spreads: { avg_spread_pct: number | null; p90_spread_pct: number | null; max_spread_pct: number | null };
  term_structure: { expiration: string; dte: number | null; atm_iv: number | null }[];
  source: string;
}

export interface AnalyticsDataPoint {
  timestamp: string;
  value: number | string | null;
  open?: number | null;
  high?: number | null;
  low?: number | null;
  volume?: number | null;
  confidence?: number | null;
}

export interface AnalyticsDataResponse {
  series_id: string;
  data: AnalyticsDataPoint[];
  count: number;
  missing_gaps: { from: string; to: string; gap_days: number }[];
  metadata?: Record<string, unknown>;
}

export interface DescriptiveStats {
  series_id: string;
  n: number;
  basic: {
    mean: number;
    median: number;
    std: number;
    variance: number;
    skewness: number;
    excess_kurtosis: number;
    min: number;
    max: number;
    range: number;
    iqr: number;
    q1: number;
    q3: number;
  };
  percentiles: Record<string, number>;
  annualized: { ann_mean: number | null; ann_std: number | null };
  normality_tests: {
    jarque_bera: { statistic: number; p_value: number; interpretation: string };
    shapiro_wilk?: { statistic: number; p_value: number };
    anderson_darling: { statistic: number };
  };
  stationarity_tests: {
    adf?: { statistic: number; p_value: number; critical_values: unknown; interpretation: string };
    kpss?: { statistic: number; p_value: number; interpretation: string };
  };
  rolling: { window: number; series: { timestamp: string; mean: number; std: number; skew: number; kurt: number }[] };
  histogram: { bins: number[]; counts: number[]; bin_width: number };
}

export interface AutocorrelationResult {
  series_id: string;
  n: number;
  max_lag: number;
  acf: { lag: number; acf: number; ci_lower: number; ci_upper: number }[];
  pacf: { lag: number; pacf: number; ci_lower: number; ci_upper: number }[];
  ljung_box: { statistic: number; p_value: number; interpretation: string } | null;
  confidence_band_95: number;
}

export interface VolatilityAnalysis {
  series_id: string;
  n_returns: number;
  rolling_volatility: Record<string, { value: number }[]>;
  garch: {
    parameters: { omega: number; alpha: number; beta: number };
    persistence: number;
    half_life_days: number | null;
    log_likelihood: number;
    aic: number;
    bic: number;
    conditional_volatility: number[];
    interpretation: string;
  } | null;
  arch_lm: { statistic: number; p_value: number; interpretation: string } | null;
  volatility_term_structure: Record<string, number>;
  current_realized_vol_21d: number | null;
}

export interface SignalICResult {
  strategy: string;
  ticker: string | null;
  forward_horizon_days: number;
  n_observations: number;
  n_days: number;
  summary: {
    ic_mean: number;
    ic_std: number;
    information_ratio: number;
    t_statistic: number;
    interpretation: string;
  };
  ic_timeseries: { timestamp: string; ic: number }[];
}

export interface FactorExposure {
  market_model: {
    alpha: number;
    beta: number;
    alpha_tstat: number;
    beta_tstat: number;
    r_squared: number;
    adj_r_squared: number;
    f_statistic: number;
    f_p_value: number;
  };
  interpretation: string;
}

export interface AIInterpretation {
  panel: string;
  model: string;
  provider: string;
  interpretation: string;
  status: string;
}

export interface AnomalyResult {
  series_id: string;
  method: string;
  n_observations: number;
  n_anomalies: number;
  anomaly_rate: number;
  anomalies: { timestamp: string; value: number; anomaly_score?: number; method: string; cumulative_sum?: number }[];
}

export interface GrangerCausalityResult {
  tickers: string[];
  n_observations: number;
  max_lag_tested: number;
  results: {
    cause: string;
    effect: string;
    best_lag: number;
    f_statistic: number;
    p_value: number;
    significant: boolean;
    interpretation: string;
  }[];
  directionality: Record<string, { causes: string[]; caused_by: string[] }>;
  summary: { n_pairs_tested: number; n_significant: number; n_directional_assets: number };
}

export interface ForecastResult {
  ticker: string;
  model: string;
  horizon: number;
  conf_level: number;
  n_observations: number;
  order?: { p: number; d: number; q: number };
  seasonal?: string;
  tickers?: string[];
  best_lag?: number;
  coint_rank?: number;
  k_ar_diff?: number;
  forecasts?: Record<string, number[]>;
  impulse_responses?: Record<string, number[]>;
  fevd?: Record<string, Record<string, number>>;
  alpha?: number[][];
  beta?: number[][];
  aic: number;
  bic: number;
  forecast: number[];
  conf_int_lower: number[];
  conf_int_upper: number[];
  residuals: number[];
  residual_std: number;
  ljung_box_p?: number;
  rmse: number;
  mae: number;
  historical: number[] | Record<string, number[]>;
}

export interface GarchVariantResult {
  parameters: Record<string, { value: number; std_err: number | null; t_stat: number | null; p_value: number | null }>;
  aic: number;
  bic: number;
  log_likelihood: number;
  persistence: number;
  half_life_days: number | null;
  ljung_box_p: number;
  converged: boolean;
  error?: string;
}

export interface GarchResult {
  ticker: string;
  n_returns: number;
  p: number;
  q: number;
  models: Record<string, GarchVariantResult>;
  conditional_volatilities: Record<string, number[]>;
  news_impact_curves: Record<string, { shocks: number[]; conditional_variances: number[] }>;
  model_comparison: { variant: string; aic: number; bic: number; log_likelihood: number; persistence: number; half_life_days: number | null; converged: boolean }[];
  best_model: string | null;
}

export interface PCAResult {
  tickers: string[];
  n_observations: number;
  n_components: number;
  scree: { component: number; eigenvalue: number; explained_variance_pct: number; cumulative_pct: number }[];
  eigenvalues: number[];
  explained_variance_ratio: number[];
  cumulative_variance: number[];
  factor_loadings: Record<string, Record<string, number>>;
  risk_decomposition: Record<string, { n_components: number; variance_explained_pct: number }>;
  significant_components: number;
  components_for_90pct_variance: number;
  pc1_interpretation: string;
  pc2_interpretation: string | null;
  pc1_loadings: Record<string, number>;
  projection: { pc1: number; pc2: number }[];
}

export interface CovHealthResult {
  tickers: string[];
  n_observations: number;
  n_assets: number;
  condition_number: number;
  is_ill_conditioned: boolean;
  shrinkage: { ledoit_wolf_alpha: number; oas_alpha: number; shrinkage_intensity_ratio: number };
  eigenvalue_spectrum: { values: number[]; fractions: number[]; distribution: { min: number; max: number; median: number; mean: number; std: number; condition_number: number; is_ill_conditioned: boolean } };
  correlation_matrices: { raw: number[][]; ledoit_wolf: number[][]; oas: number[][] };
  distance_matrix: number[][];
  minimum_spanning_tree: { edges: { from: string; to: string; correlation: number; distance: number }[]; total_distance: number; n_edges: number };
  all_pairs: { asset_i: string; asset_j: string; correlation: number; distance: number }[];
}

// ── Analytics API calls ────────────────────────────────────────────────────────

export const analyticsApi = {
  series:          () => apiFetch<AnalyticsSeries[]>("/analytics/series"),
  forecast:        (req: { ticker: string; model?: string; horizon?: number; conf_level?: number; max_p?: number; max_q?: number; max_d?: number; compare_tickers?: string[]; vecm_k_ar_diff?: number }) =>
    apiFetch<ForecastResult>("/analytics/forecast", { method: "POST", body: JSON.stringify(req) }),
  grangerCausality: (req: { ticker: string; compare_tickers?: string[] }) =>
    apiFetch<GrangerCausalityResult>("/analytics/granger-causality", { method: "POST", body: JSON.stringify({ ticker: req.ticker, compare_tickers: req.compare_tickers ?? ["SPY", "QQQ"] }) }),
  data:            (seriesId: string, startDate?: string, endDate?: string, granularity = "1d") => {
    const p = new URLSearchParams();
    p.set("series_id", seriesId);
    if (startDate) p.set("start_date", startDate);
    if (endDate) p.set("end_date", endDate);
    p.set("granularity", granularity);
    return apiFetch<AnalyticsDataResponse>(`/analytics/data?${p.toString()}`);
  },
  descriptive:     (seriesId: string, startDate?: string, endDate?: string, rollingWindow = 21) => {
    const p = new URLSearchParams();
    p.set("series_id", seriesId);
    if (startDate) p.set("start_date", startDate);
    if (endDate) p.set("end_date", endDate);
    p.set("rolling_window", String(rollingWindow));
    return apiFetch<DescriptiveStats>(`/analytics/descriptive?${p.toString()}`);
  },
  autocorrelation: (seriesId: string, startDate?: string, endDate?: string, maxLag = 50) => {
    const p = new URLSearchParams();
    p.set("series_id", seriesId);
    if (startDate) p.set("start_date", startDate);
    if (endDate) p.set("end_date", endDate);
    p.set("max_lag", String(maxLag));
    return apiFetch<AutocorrelationResult>(`/analytics/autocorrelation?${p.toString()}`);
  },
  volatility:      (seriesId: string, startDate?: string, endDate?: string) => {
    const p = new URLSearchParams();
    p.set("series_id", seriesId);
    if (startDate) p.set("start_date", startDate);
    if (endDate) p.set("end_date", endDate);
    return apiFetch<VolatilityAnalysis>(`/analytics/volatility?${p.toString()}`);
  },
  signalIC:        (strategy: string, ticker?: string, startDate?: string, endDate?: string, forwardHorizon = 5) => {
    const p = new URLSearchParams();
    p.set("strategy", strategy);
    if (ticker) p.set("ticker", ticker);
    if (startDate) p.set("start_date", startDate);
    if (endDate) p.set("end_date", endDate);
    p.set("forward_horizon", String(forwardHorizon));
    return apiFetch<SignalICResult>(`/analytics/signals/ic?${p.toString()}`);
  },
  factors:         (seriesId: string, startDate?: string, endDate?: string) => {
    const p = new URLSearchParams();
    p.set("series_id", seriesId);
    if (startDate) p.set("start_date", startDate);
    if (endDate) p.set("end_date", endDate);
    return apiFetch<FactorExposure>(`/analytics/factors?${p.toString()}`);
  },
  interpret:       (panel: string, computedData: Record<string, unknown>, context?: Record<string, unknown>) =>
    apiFetch<AIInterpretation>("/analytics/interpret", { method: "POST", body: JSON.stringify({ panel, computed_data: computedData, context: context ?? {} }) }),
  garch:           (req: { ticker: string; variants?: string[]; p?: number; q?: number; power?: number; horizon?: number }) =>
    apiFetch<GarchResult>("/analytics/garch", { method: "POST", body: JSON.stringify(req) }),
  pca:             (req: { tickers: string[]; n_components?: number }) =>
    apiFetch<PCAResult>("/analytics/pca", { method: "POST", body: JSON.stringify(req) }),
  covarianceHealth:(req: { tickers: string[] }) =>
    apiFetch<CovHealthResult>("/analytics/covariance-health", { method: "POST", body: JSON.stringify(req) }),
  anomalies:       (seriesId: string, startDate?: string, endDate?: string, method = "isolation_forest") => {
    const p = new URLSearchParams();
    p.set("series_id", seriesId);
    if (startDate) p.set("start_date", startDate);
    if (endDate) p.set("end_date", endDate);
    p.set("method", method);
    return apiFetch<AnomalyResult>(`/analytics/anomalies?${p.toString()}`);
  },
  optionsChain:    (underlying: string, params?: { expiration?: string; contract_type?: string; strike_gte?: number; strike_lte?: number }) => {
    const p = new URLSearchParams();
    if (params?.expiration) p.set("expiration", params.expiration);
    if (params?.contract_type) p.set("contract_type", params.contract_type);
    if (params?.strike_gte != null) p.set("strike_gte", String(params.strike_gte));
    if (params?.strike_lte != null) p.set("strike_lte", String(params.strike_lte));
    const q = p.toString();
    return apiFetch<OptionChainProfile>(`/analytics/options-chain?underlying=${encodeURIComponent(underlying)}${q ? `&${q}` : ""}`);
  },
};

// ── Hypothesis Board Types ──────────────────────────────────────────────────────

export interface Hypothesis {
  hypothesis_id:       string;
  title:               string;
  description?:        string;
  primary_series:      string;
  benchmark_series?:   string;
  regime_filter?:      string;
  test_window_start?:  string;
  test_window_end?:    string;
  status:              string;  // IDEA | TESTING | VALIDATED | REJECTED | DEPLOYED | MONITORING
  status_path:         string[];
  evidence?:           any;
  ic_comparison?:      any;
  jobson_korkie?:      any;
  regime_conditional?: any;
  ai_synthesis?:       string;
  backtest_run_id?:    string;
  paper_signal_weights?: any;
  created_at:          string;
  updated_at:          string;
  evidence_list?:      HypothesisEvidence[];
  test_log?:           HypothesisTestLog[];
}

export interface HypothesisEvidence {
  evidence_type: string;  // 'chart' | 'test_result' | 'interpretation' | 'csv_export'
  tier:           string;  // 'descriptive' | 'diagnostic' | 'predictive' | 'prescriptive' | 'cognitive'
  series_id?:     string;
  label?:         string;
  data:           any;
  attached_at?:   string;
}

export interface HypothesisTestLog {
  test_type:        string;  // 'ic_t_test' | 'jobson_korkie' | 'granger_causality'
  raw_p_value:      number;
  bonferroni_p:     number;
  bh_corrected_p:   number;
  tests_in_family:  number;
  significant_raw:  boolean;
  significant_bonf: boolean;
  significant_bh:   boolean;
  test_detail?:     any;
  created_at?:      string;
}

export interface MultipleTestingContext {
  total_tests_logged:    number;
  active_hypotheses:     number;
  suggested_correction:  string;
}

// ── WebMCP agent-surface API (Part B) ──────────────────────────────────────────

export interface GraphQueryResult {
  rows: Record<string, unknown>[];
  count: number;
}

export interface OrderProposal {
  preview: boolean;
  proposal_token: string;
  order: {
    ticker: string;
    direction: string;
    quantity: number;
    order_type: string;
    limit_price: number | null;
    venue: string;
    signal_id: string | null;
  };
  risk_preview: {
    ref_price: number;
    estimated_notional_usd: number;
    estimated_fee_usd: number;
    max_loss_est_usd: number;
    note: string;
  };
  expires_at: string;
  created_at: string;
}

export const webmcpApi = {
  queryGraph: (cypher: string, params?: Record<string, unknown>) =>
    apiFetch<GraphQueryResult>("/graph/query", { method: "POST", body: JSON.stringify({ cypher, params: params ?? {} }) }),
  proposeOrder: (req: {
    ticker: string; direction: "buy" | "sell"; quantity: number;
    order_type?: string; limit_price?: number | null; venue?: string; signal_id?: string | null;
  }) =>
    apiFetch<OrderProposal>("/signals/place", { method: "POST", body: JSON.stringify({ ...req, preview: true }) }),
  submitOrder: (req: {
    ticker: string; direction: "buy" | "sell"; quantity: number;
    proposal_token: string; reason: string; order_type?: string; limit_price?: number | null; venue?: string; signal_id?: string | null;
  }) =>
    apiFetch<{ order_id: string; status: string; mode: string; venue: string; ticker: string; direction: string; quantity: number; fill_price: number; fee_usd: number; created_at: string }>(
      "/signals/place", { method: "POST", body: JSON.stringify(req) }),
  activeStrategies: (regime: string) =>
    apiFetch<{ strategies: string[] }>(`/graph/eligible-strategies?regime=${encodeURIComponent(regime)}`),
};

// ── Hypothesis Board API ────────────────────────────────────────────────────────

export const hypothesisApi = {
  list:              (statusFilter?: string) => {
    const p = statusFilter ? `?status_filter=${statusFilter}` : "";
    return apiFetch<Hypothesis[]>(`/hypothesis${p}`);
  },
  get:               (id: string) => apiFetch<Hypothesis>(`/hypothesis/${id}`),
  create:            (body: { title: string; description?: string; primary_series: string; benchmark_series?: string; regime_filter?: string; test_window_start?: string; test_window_end?: string }) =>
    apiFetch<{ hypothesis_id: string; created_at: string }>("/hypothesis", { method: "POST", body: JSON.stringify(body) }),
  update:            (id: string, body: { title?: string; description?: string; status?: string; regime_filter?: string; test_window_start?: string; test_window_end?: string }) =>
    apiFetch<{ status: string; hypothesis_id: string }>(`/hypothesis/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  delete:            (id: string) => apiFetch<{ status: string; hypothesis_id: string }>(`/hypothesis/${id}`, { method: "DELETE" }),
  attachEvidence:    (id: string, body: { evidence_type: string; tier: string; series_id?: string; label?: string; data: any }) =>
    apiFetch<{ evidence_id: number }>(`/hypothesis/${id}/evidence`, { method: "POST", body: JSON.stringify(body) }),
  detachEvidence:    (id: string, evidenceId: number) =>
    apiFetch<{ status: string; evidence_id: number }>(`/hypothesis/${id}/evidence/${evidenceId}`, { method: "DELETE" }),
  logTest:           (id: string, body: { test_type: string; raw_p_value: number; tests_in_family?: number; test_detail?: any }) =>
    apiFetch<{ test_log_id: number; raw_p_value: number; bonferroni_p: number; bh_corrected_p: number; significant_raw: boolean; significant_bonf: boolean; significant_bh: boolean; tests_in_family: number }>(`/hypothesis/${id}/test-log`, { method: "POST", body: JSON.stringify(body) }),
  deployToPaper:     (id: string) =>
    apiFetch<{ status: string; hypothesis_id: string; channel: string }>(`/hypothesis/${id}/deploy-to-paper`, { method: "POST" }),
  multipleTestingContext: () =>
    apiFetch<MultipleTestingContext>("/hypothesis/multiple-testing-correction"),
};

// ── Crypto (Alpaca universe, spot-only) ───────────────────────────────────────

export interface CryptoAsset { symbol: string; pair: string; name: string; tradable: boolean; exchange?: string | null; asset_class?: string | null; }
export interface CryptoPricePt { t: string; close: number; volume?: number; }
export interface CryptoStrategyInfo {
  name: string; method: string | null; regimes: string[]; risk_weight: number | null;
  computable?: boolean; tradeable_venue?: string | null;
}
export interface CryptoCard {
  strategy: string; signal_method: string; side: string; qty_rec: number;
  est_premium: number; max_profit_low: number; max_loss: number;
  max_loss_pct_nav: number; risk_reward_pct: number; score: number;
  regime?: string | null; activated?: boolean; liquidity_ok: boolean; notes: string[];
}
export interface CryptoSuggestions {
  pair: string; lens: string; nav: number; regime: string | null;
  spot: number | null; mom_12_1?: number | null; mom_21_7?: number | null;
  rv_21?: number | null; rv_pctile?: number | null; above_200ma?: boolean | null;
  tape_rows: number; strategy_filter?: string | null; filter_note?: string | null;
  all_strategies?: CryptoStrategyInfo[];
  suggestions: CryptoCard[];
}
export interface CryptoPreview {
  preview: boolean; proposal_token: string; spot: number;
  risk_preview: { estimated_notional_usd: number; estimated_fee_usd: number; max_loss_est_usd: number; note: string };
}
export interface CryptoConfirm {
  order_id: string; status: string; mode: string; venue: string;
  pair: string; side: string; qty: number; filled_avg_price: number | null; created_at: string;
}

export const cryptoApi = {
  searchPairs:  (q = "") => apiFetch<CryptoAsset[]>("/alpaca/crypto/assets" + (q ? `?q=${encodeURIComponent(q)}` : "")),
  tape:         (pair: string, days = 90) => apiFetch<{ pair: string; rows: number; prices: CryptoPricePt[] }>(`/crypto/tape?pair=${encodeURIComponent(pair)}&days=${days}`),
  suggestions:  (pair: string, lens = "defensive", nav = 100000, regime?: string | null, strategy?: string | null) =>
    apiFetch<CryptoSuggestions>(`/crypto/suggestions?pair=${encodeURIComponent(pair)}&lens=${lens}&nav=${nav}${regime ? `&regime=${encodeURIComponent(regime)}` : ""}${strategy ? `&strategy=${encodeURIComponent(strategy)}` : ""}`),
  preview:      (body: { pair: string; side: string; qty: number; order_type?: string; limit_price?: number | null }) =>
    apiFetch<CryptoPreview>("/crypto/preview", { method: "POST", body: JSON.stringify(body) }),
  confirm:      (body: { pair: string; side: string; qty: number; order_type?: string; limit_price?: number | null; proposal_token: string; reason: string }) =>
    apiFetch<CryptoConfirm>("/crypto/confirm", { method: "POST", body: JSON.stringify(body) }),
};

// ── Settings / credential vault ──────────────────────────────────────────────
const AUTH_TOKEN_KEY = "ga_auth_token";

export const authStore = {
  getToken: (): string | null => {
    try { return localStorage.getItem(AUTH_TOKEN_KEY); } catch { return null; }
  },
  setToken: (t: string | null) => {
    try {
      if (t) localStorage.setItem(AUTH_TOKEN_KEY, t);
      else localStorage.removeItem(AUTH_TOKEN_KEY);
    } catch { /* ignore */ }
  },
};

export async function apiFetchAuth<T>(path: string, init?: RequestInit): Promise<T> {
  const token = authStore.getToken();
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers ?? {}),
    },
  });
  if (res.status === 401) authStore.setToken(null);
  if (!res.ok) {
    let detail = "";
    try { detail = (await res.json()).detail ?? ""; } catch { /* noop */ }
    throw new Error(detail || `${res.status} ${res.statusText} - ${path}`);
  }
  return res.json() as Promise<T>;
}

export interface ConnectorField {
  name: string; label: string; kind: "text" | "secret" | "url" | "select" | "toggle" | "model";
  help: string; required: boolean; default: string; value: string;
  options: { value: string; label: string }[];
  /** Secrets only: whether one is stored, and its last four characters. The value never leaves the server. */
  saved: boolean | null; hint: string;
}
export interface ConnectorInfo {
  id: string; name: string; group: "brokers" | "ai" | "data" | "alerts" | "chains"; summary: string; limits: string; signup: string;
  orders: string[]; practice: boolean; service: string;
  state: "ok" | "problem" | "unchecked" | "off"; source: "settings" | "env" | null; note: string; checked_at: string | null;
  fields: ConnectorField[];
}
export interface ConnectorsState {
  user: string; can_save: boolean; live: boolean; live_allowed: boolean;
  connectors: ConnectorInfo[];
  ai: { active: string | null; model: string | null; off: boolean };
  orders: {
    stocks: string; crypto: string; chosen: boolean;
    busy: Record<"stocks" | "crypto", { held: number; open_orders: number }>;
    options: Record<"stocks" | "crypto", string[]>;
  };
}
export interface ConnectorCheck { ok: boolean; message: string; models?: string[]; need?: string }
export interface SettingsLogRow { subject: string; action: string; who: string; at: string }

const send = (method: string, body?: unknown): RequestInit => ({ method, ...(body === undefined ? {} : { body: JSON.stringify(body) }) });

export const settingsApi = {
  account: () => apiFetchAuth<{ exists: boolean; min_passphrase: number }>("/api/settings/account"),
  register: (username: string, passphrase: string) =>
    apiFetchAuth<{ token: string; user: string }>("/api/settings/register", send("POST", { username, passphrase })),
  login: (username: string, passphrase: string) =>
    apiFetchAuth<{ token: string; user: string }>("/api/settings/login", send("POST", { username, passphrase })),
  resetPassphrase: (passphrase: string, adminKey: string) =>
    apiFetchAuth<{ token: string; user: string }>("/api/settings/reset-passphrase", { ...send("POST", { passphrase }), headers: { "X-Admin-Key": adminKey } }),
  connectors: () => apiFetchAuth<ConnectorsState>("/api/settings/connectors"),
  check: (id: string, values: Record<string, string>) =>
    apiFetchAuth<ConnectorCheck>(`/api/settings/connectors/${id}/check`, send("POST", { values })),
  save: (id: string, values: Record<string, string>, anyway = false) =>
    apiFetchAuth<ConnectorCheck & { saved: boolean; can_force?: boolean }>(`/api/settings/connectors/${id}`, send("PUT", { values, anyway })),
  remove: (id: string) => apiFetchAuth<{ removed: boolean; still_in_env: boolean }>(`/api/settings/connectors/${id}`, send("DELETE")),
  chooseAi: (provider: string) => apiFetchAuth<{ provider: string }>("/api/settings/ai", send("PUT", { provider })),
  chooseOrders: (stocks: string, crypto: string) =>
    apiFetchAuth<{ stocks: string; crypto: string }>("/api/settings/orders", send("PUT", { stocks, crypto })),
  log: () => apiFetchAuth<SettingsLogRow[]>("/api/settings/log"),
};

// ── Trading controls (/trading/*) ────────────────────────────────────────────
// Reads are open; changes need the operator's admin key (X-Admin-Key), kept in
// sessionStorage for this browser session only.
export interface TradingOrder {
  client_order_id: string;
  cycle_id: string | null;
  agent_name: string;
  symbol: string;
  asset_class: string;
  side: "buy" | "sell";
  quantity: number;
  order_type: string;
  limit_price: number | null;
  venue: string;
  mode: "paper" | "live";
  state: string;
  broker_order_id: string | null;
  filled_qty: number;
  avg_fill_price: number | null;
  fees: number;
  reason: string | null;
  /** The platform's view is closed until the person wrote down their own. */
  sealed?: boolean;
  payload?: {
    strategy?: string;
    score?: number;
    win_prob?: number;
    agreement?: number;
    rationale?: string;
    regime?: string;
    evidence?: { n: number; z_bar: number };
    /** P(edge > cost), from the sources' own record. */
    confidence?: number;
    expected_edge?: number;
    components?: { source: string; score: number; weight: number; status: string; ic_post: number; n_eff: number }[];
    [k: string]: unknown;
  };
  created_at: string;
  updated_at: string;
  requested_at?: string;
}

export interface TradingOrderHistory {
  order: TradingOrder;
  events: { id: number; from_state: string | null; to_state: string; detail: Record<string, unknown>; created_at: string }[];
  fills: { id: number; fill_id: string; quantity: number; price: number; fee: number; filled_at: string }[];
  risk_decisions: { id: number; approved: boolean; reason: string | null; engine_version: string; created_at: string }[];
  steps: { at: string; name: string; duration_ms: number | null; outcome: "ok" | "refused" | "failed" | "unknown"; reason: string | null; body: Record<string, unknown> }[] | null;
  /** The check that refused the order, or the one closest to its limit when all passed. */
  deciding: { name: string; passed: boolean; value: number | null; limit: number | null; detail: string; unit: "share" | "USD" | "s" | "bp" | "sessions" | "orders" | null } | null;
}

export interface AgentAutonomy {
  agent_name: string;
  autonomy_level: number;
  max_auto_notional: number | null;
  enabled: boolean;
  changed_by: string;
  changed_at: string;
}

export interface BrokerComparison { venue: string; state: "ok" | "break" | "unknown" | "never"; compared_at: string | null; tried_at: string | null; problem: string | null }

export interface TradingControlsState {
  brokers?: BrokerComparison[];
  kill_switch: { on: boolean; reason: string | null; changed_by: string | null; changed_at: string | null };
  risk_limits: Record<string, unknown>;
  risk_limit_overrides: Record<string, unknown>;
  autonomy: AgentAutonomy[];
  autonomy_levels: Record<string, string>;
  engine: { name: string; version: string };
}

export interface DecisionReplay {
  decision_id: number;
  identical: boolean;
  recorded_engine_version: string;
  engine_version: string;
  recorded: { approved: boolean; checks: { name: string; passed: boolean; detail: string }[] };
  replayed: { approved: boolean; checks: { name: string; passed: boolean; detail: string }[] };
}

const ADMIN_KEY_STORAGE = "ga-trading-admin-key";
export const tradingAdminKey = {
  get: (): string => { try { return sessionStorage.getItem(ADMIN_KEY_STORAGE) ?? ""; } catch { return ""; } },
  set: (k: string) => { try { if (k) sessionStorage.setItem(ADMIN_KEY_STORAGE, k); else sessionStorage.removeItem(ADMIN_KEY_STORAGE); } catch { /* ignore */ } },
};

async function adminFetch<T>(path: string, init: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", "X-Admin-Key": tradingAdminKey.get() },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail ?? detail; } catch { /* not json */ }
    throw new Error(`${res.status} — ${typeof detail === "string" ? detail : JSON.stringify(detail)}`);
  }
  return res.json() as Promise<T>;
}

export interface OwnerSetting {
  name: string;
  title: string;
  value: boolean | number | null;
  default: boolean | number | null;
  in_use: boolean;
  from_step: number;
  changed_by?: string | null;
  changed_at?: string | null;
  reason?: string | null;
}

export interface PositionExtremes {
  underlyings: Record<string, { up: number; down: number; calls: number; pnl_half: number | null; pnl_double: number | null }>;
  options: { symbol: string; underlying: string; expiry: string; sessions: number; strike: number; right: string; contracts: number; strike_in_sd: number | null }[];
}

/** Our own books, every holding and how much of each limit is used. null: not known. */
export interface BookPosition {
  symbol: string; underlying: string; kind: "equity" | "option" | "crypto" | "event"; name: string | null; sector: string | null; quantity: number; entry: number; price: number;
  marked_at: string | null; opened_at: string | null; value: number; share: number | null; gain: number; moves_like: number | null;
  greeks: { delta: number; gamma: number; theta: number; vega: number } | null; why: string | null; sessions: number | null;
  /** A careful price of a far put without a quote, from the last quoted strikes; to look at only. */
  cautious: { price: number; alpha: number; from: number; edge: boolean } | null;
}
export interface Book {
  worth: number | null; cash: number; at: string; positions: BookPosition[]; limits: { id: "drawdown" | "day" | "var" | "gross" | "scenario" | "correlation" | "vega" | "options"; used: number | null; limit: number }[];
  largest_name: number; names: Record<string, number>; gross: number; net: number; var: number | null; var_method: string | null; confidence: number; extremes: PositionExtremes["underlyings"]; unknown: string[]; stopped: string | null;
  /** What the gate multiplies the loss on a bad day by; above 1 while past figures were too low. */
  charge: number; risk: BookRisk | null;
}
export interface GridCell { move: { sd?: number; pct?: number }; points: number; days: number }
/** The gate's calculation for the whole book (engine `risk::book`). Losses are positive. */
export interface BookRisk {
  var: { plain: number; scaled: number; shortfall: number; shrunk: number; uncertain: number }; simulated: { var: number; es: number; var_se: number } | null; because: string; es: number;
  worst: { loss: number; what: string }; grid: [GridCell, number][]; alone: Record<string, { loss: number; what: string }>; failing: [number, number];
  weighted_vega: number; vega_buckets: number[]; vega_risk: number; option_loss: number | null; gamma: Record<string, [number[], number]>; daily_vol: Record<string, number>;
  stability: Record<string, { later: [number, number, number][]; delta_vol: [number, number]; vega: number; vega_far: number; flips: boolean }>;
}
export interface RiskRecord {
  rows: { session: string; worth: number; var: number; es: number; because: string | null; loss: number | null; traded: boolean | null }[];
  score: { n: number; breaks: number; coverage_lr: number; cluster_lr: number; z2: number; verdict: "short" | "ok" | "watch" | "bad"; charge: number }; charge: number; case: number | null; not_scored: number;
}
export interface CaseRow {
  id: number; kind: string; key: string; urgent: boolean; what: string; link: string; evidence: Record<string, unknown>; opened_at: string; seen_at: string; times: number;
  closed_at: string | null; closed_by: string | null; reason: string | null;
}

export interface ExpiryReport {
  alerts: { symbol: string; underlying: string; sessions: number; contracts: number; spot: number | null; strike: number; day_loss_share: number | null }[];
  proposals: { underlying: string; expiry: string; reason: string; legs: { symbol: string; side: string; quantity: number }[] }[];
  awaiting: { symbol: string; underlying: string; possible_shares: number }[];
  /** Short calls whose holder gains by taking the shares before a dividend. */
  assignments: { symbol: string; underlying: string; contracts: number; unknown?: string; ex_date?: string; dividend?: number; announced?: boolean; owed?: number }[];
}

export interface HedgeLine {
  symbol: string; net_delta: number | null; trade: number; reason: string; gamma: number | null; spot: number | null;
  /** Half width in shares; `bands`: at a risk aversion of 3, as set, and 30. */
  band: number | null; bands: [number, number, number] | null; cost: number | null; risk_removed: number | null; skew: { on: boolean; why?: string; slope?: number } | null;
}
/** Why a day made or lost money (agent/trading/days.py); parts are null when the split is not available. */
export interface DayParts { pnl: number; delta: number | null; gamma: number | null; vega: number | null; theta: number | null; income: number | null; trades: number | null; costs: number | null; unexplained: number | null; why: string | null }
export interface DayRow extends DayParts { session: string; worth: number | null; holdings: number; large: boolean; notes: number; first: boolean }
export interface DayDetail {
  session: string; taken_at: string; worth: number | null; total: DayParts; check: { ledger: number | null; since: string | null; gap?: number; adds_up?: boolean; why: string | null };
  rows: (DayParts & { symbol: string; underlying: string; since: string | null; large: boolean; exact: { time: number; price: number; volatility: number; quotes: number } | null })[];
  no_price: string[]; notes: { id: number; note: string; written_by: string; written_at: string }[];
  orders: { client_order_id: string; symbol: string; side: string; quantity: number; price: number | null; agent_name: string; source: string | null; rationale: string | null; thesis: string | null; state: string }[];
}
export interface JournalGroup { n: number; result: number; expected: number | null; mean: number | null; error: number | null; won: number; said: number | null; miss: number | null }
export interface JournalOrder {
  client_order_id: string; symbol: string; side: string; state: string; agent_name: string; quantity: number; filled: number; reason: string | null; written_at: string; thesis: string | null; win_prob: number | null; expected_edge: number | null; expected_cost: number | null;
  volatility: { implied: number | null; forecast: number | null } | null; ends_when: string; taken: boolean | null; entry: number | null; exit: number | null; until: string | null; result: number | null; expected: number | null;
}
export interface JournalView {
  orders: JournalOrder[]; groups: { taken?: JournalGroup; not_taken?: JournalGroup }; checks: { session: string; underlying: string; expiry: string; edge: number | null; closing: number | null; propose: boolean; why: string | null }[];
  premium: { weight: number; n: number; months: number; skill: number | null; chance: number | null; mean: number | null };
}
/** Index puts that hold the book above a floor (agent/trading/protection.py). */
export interface Protection {
  why: string | null; worth?: number; floor?: number; moves_like?: number; index?: string; strike?: number | null; contracts?: number | null; expiry?: string; spot?: number; cost?: number | null; cost_year?: number; quote?: { symbol: string; strike: number; ask: number } | null;
}

/** What one source's record proves so far (agent/trading/proof.py). */
export interface SourceEvidence {
  source: string; kind: "own" | "relative"; horizon: number; results: number; sessions: number; separate: number; ic: number | null; ic_error: number | null; ic_after_costs: number | null;
  p_skill: number; p_after_costs: number; proven: boolean; says: string; needed: number | null; ready: string | null;
  direction: { n: number; hits: number; base_rate: number; visible: number; admitted: boolean; why: string } | null; remainder: { ic: number | null; differs?: boolean; why?: string } | null;
}
interface StudySkill { ic: number; t: number; separate: number; results: number }
export interface EvidenceReport {
  session: string | null; why?: string; at?: string | null; half_life?: number; needs?: number; sources?: SourceEvidence[];
  pairs?: { a: string; b: string; sessions: number; scores?: number | null; profit?: [number, number, number] | null }[];
  breadth?: { names: number; since: string | null; forecasts: number; scored: number; measured: { rho: number; names: number; sessions: number } | null; a_year: number | null; years: { ic: number; needed: number; years: number; with_fading: number | null }[] };
  book?: { session: string; names: number; net: number; market: number; funds: Record<string, number>; left_market: number; left_sector: number } | null;
  volatility?: { symbol: string; why?: string; spread?: { outer: number; faults: string[] } | null;
    value?: { enough: boolean; against_no_change: number | null; against_base_rate: number | null; slope: { estimate: number; se: number } | null; faults: string[] } }[];
  study?: { at: string; result: { first: string; last: string; names: number; signals: Record<string, { whole: StudySkill; after_costs: StudySkill; first_half: StudySkill; second_half: StudySkill }>; neighbours?: Record<string, { links: NearSkill; random: NearSkill; frozen: NearSkill; adds: boolean }> } } | null;
}
interface NearSkill { ic: number; error: number }
/** Where the risk of what is held comes from (agent/trading/causes.py). */
export interface Causes {
  held: number; worth: number | null; why: string | null; no_links: string | null;
  risk: { causes: { cause: string; share: number }[]; names: Record<string, number>; bets: number; beta: number; volatility: number; gross: number; one_cause: string | null; days: number } | null;
  one_bet: { names: string[]; share: number; of: number; one: boolean; groups: number; links: number; kinds: string[]; central: string[];
    shock: { name: string; fall: number; passed_on: number; alone: number; with_others: number; others: { symbol: string; fall: number }[] } } | null;
  factors: { session: string; names: number; factors: { number: number; since: string; changed: boolean; share: number; pair: boolean; names: { symbol: string; loading: number }[] }[] } | null;
}
export interface EvidenceDays { source: string; days: { session: string; names: number; gross: number; net: number }[]; scores: { symbol: string; score: number; fund: string | null; session: string; due_session: string }[] }

export interface StrategySummary {
  strategy: string;
  status: "shadow" | "paper" | "live" | "n/a";
  observations: number;
  skill: { ic_hat: number; ic_post: number; n_eff: number; se: number; weight: number; prob_positive: number; n_obs: number };
  sharpe: number | null;
  psr: number | null;
  dsr: number | null;
  min_track_record: number | null;
  n_trials: number;
  record: (CurveRecord & { worst_over_average_win: number | null }) | null;
  sells_options: boolean;
  plan: null | { fall: number; size: number; says: string; since: string | null; bets: number; halve_at: number | null; stop_at: number | null; at?: string; reason?: string };
}
export interface TailIndex { alpha: number; error: number | null; days: number; fitted: boolean }
export interface Tails { n: number; falls: TailIndex; rises: TailIndex; largest_day: number; largest_day_share: number; es_over_var: number; total: number; without_best: number; without_worst: number }
export interface PerformanceReport {
  label: string; days: { day: string; worth: number; flow: number; return: number | null }[]; n: number; least: number; enough: boolean; rare: boolean; options: boolean;
  record: (CurveRecord & { worst_over_average_win: number | null }) | null; luck: { low: number[]; high: number[]; p_value: number } | null; tails: Tails | null; trades: number; fees: number;
  kinds: { thesis: string; orders: number; result: number }[];
  claim: Record<string, unknown> | null; withheld: string[];
}
/** The agents' last whole-book decision: what each limit costs, the old rule beside the new one, and what each source brings. */
export interface BookPlan {
  plan: { id: number; at: string; nav: number; status: "solved" | "restored" | "no proof"; why: string | null; volatility: number | null; proof: { gap: number } | null; fraction: number } | null;
  limits: { limit: string; bound: number; used: number; a_year: number }[]; rows: { symbol: string; before: number; weight: number | null; alone: number | null; expected: number | null }[];
  sources: { source: string; expected: number; share: number | null; risk: number; realised: number | null; mean: number | null; error: number | null; n: number }[]; expected?: number; shared: number | null; session?: string;
}
interface Chances { target_before_floor: number; ever_to_floor: number; target_in_time: number | null; floor_in_time: number | null; warning: string | null }
export interface Goals extends Chances { half_edge: Chances | null; careful_fraction: number; fraction: number; in_force: number; cap: number | null; sharpe: number | null; largest_loss_accepted: number; goal_gain: number; goal_years: number; enforce_drawdown_size_cap: boolean }
export interface BookTails { rows: (Tails & { name: string; value: number })[]; book: (Tails & { name: string; value: number }) | null; options: number; lost: string[] }
export interface LossPlanSuggestion { halve_at: number; stop_at: number; years: number; bets: number; horizon_days: number }
export interface LossPlanView {
  plan: null | { id: number; at: string; halve_at: number; stop_at: number; reason: string; made_by: string; run_id: string | null };
  fall: number; bets: number; since: string | null; size: number; says: string; returns: number[];
  tests: { run_id: string; name: string; finished_at: string; trusted: boolean; plan: LossPlanSuggestion }[];
  history: { id: number; at: string; halve_at: number; stop_at: number; made_by: string; reason: string }[];
}

export interface PromotionDecision {
  approved: boolean;
  reason: string;
  decision_id: number;
  n_trials: number;
  observations: number;
  checks: { name: string; passed: boolean; value: number; limit: number; detail: string }[];
  psr: number | null;
  dsr: number | null;
}

export interface CalibrationReport {
  report: { n: number; brier?: number; reliability?: number; resolution?: number; uncertainty?: number; ece?: number;
            bins?: { lo: number; hi: number; n: number; mean_forecast: number; observed: number }[] };
}

export interface BackupStatus {
  alarms: string[];
  runs: Record<string, { kind: string; finished_at: string | null; ok: boolean | null; last_good: string | null }>;
  copies: string;
}

export interface HealthPart { id: string; name: string; ok: boolean | null; says: string; age_s: number | null; link: string }
export interface PlatformPromise {
  code: string; what: string; target: number; link: string; events: number; failed: number; allowed: number; left: number;
  last_hour: number; this_session: number; cause: string | null; last_failure: string | null; kept: number | null;
  level: "urgent" | "ordinary" | null; release_ok: boolean;
}
export interface SystemEvent {
  id: number; at: string; trace_id: string; span_id: string; parent_id: string | null; service: string; name: string; duration_ms: number | null;
  outcome: "ok" | "refused" | "failed" | "unknown"; reason: string | null; cause: string | null; body: Record<string, unknown>;
}
export type AnswerStatus = "ok" | "nothing to say" | "failed" | "late";
export interface AgentSaid { status: AnswerStatus; version: string; data_at: number; valid_until: number; content: Record<string, number>; units: Record<string, string>; why: string | null; took_s: number | null }
export interface AgentCard {
  name: string; title: string; purpose: string; inputs: string; outputs: Record<string, string>; tools: string; rights: string; limit_s: number; valid_s: number; without: string;
  bets: "always" | "proven" | "none"; level: number | null; level_name: string | null;
}
export interface AgentInTeam extends AgentCard { last?: { at: string; cycle_id: string; said: AgentSaid } | null; counts: Partial<Record<AnswerStatus, number>> }
export interface EventCause { name: string; outcome: SystemEvent["outcome"]; cause: string | null; n: number; first: string; last: string }
interface AlarmMessage { kind: string; at: string; sent: boolean; error: string | null }
interface AlarmBase { id: number; code: string; urgent: boolean; what: string; done: string | null; link: string; opened_at: string; closed_at: string | null }
export interface AlarmRow extends AlarmBase { messages: number; last_message: AlarmMessage | null }

export type Figure = "price" | "day" | "month" | "quarter" | "year" | "volatility" | "drawdown" | "beta" | "from_high";
export interface Asset extends Record<Figure, number | null> {
  symbol: string; name: string; class: "stock" | "fund" | "crypto"; exchange: string | null; currency: string; multiplier: number; sector: string | null;
  tradable: boolean | null; shortable: boolean | null; fractionable: boolean | null; calendar: "nyse" | "every_day"; dollar_volume: number | null;
  first_price: string | null; source: string; updated_at: string; days: number; last: string | null; universes: string[]; venues: string[];
  stats_day: string | null; stats_days: number | null; trend: number[] | null;
  signal?: { score: number; win_prob: number | null; at: string; proven: boolean; sources?: number } | null;
  status: { view: string | null; optimise: string | null; trade: string | null };
}
export interface Universe { name: string; filter: Record<string, unknown> | null; agent: boolean; members: string[] }
export interface AssetPage { assets: Asset[]; sectors: string[]; total: number; found: number; kinds: Partial<Record<Asset["class"], number>>; figures_day: string | null; broker_list: boolean }
export interface LivePrice { price: number; at: string | null; bid: number | null; ask: number | null; source: string }
export interface TradePlace { venue: string; name: string; venue_symbol: string; quoted_in: string; bid: number | null; ask: number | null; fee: number | null; average: number | null; cost: number | null; problem: string | null; connected: boolean }
export interface Comparison { symbols: string[]; days: number; first: string; last: string; dates: string[]; growth: Record<string, number[]>; correlation: number[][] }

export const assetsApi = {
  find: (q: string) => apiFetch<AssetPage>(`/assets?${q}`),
  one: (symbol: string) => apiFetch<Asset>(`/assets/${symbol.split("/").map(encodeURIComponent).join("/")}`),
  live: (symbols: string[]) => apiFetch<{ prices: Record<string, LivePrice>; problem: string | null }>(`/assets/live?symbols=${encodeURIComponent(symbols.join(","))}`),
  venues: (symbol: string, amount: number) => apiFetch<{ symbol: string; amount: number; places: TradePlace[] }>(`/assets/venues?symbol=${encodeURIComponent(symbol)}&amount=${amount}`),
  compare: (symbols: string[], days = 365) => apiFetch<Comparison>(`/assets/compare?symbols=${encodeURIComponent(symbols.join(","))}&days=${days}`),
  links: (symbol: string) => apiFetch<{ links: Record<string, { symbol: string; name: string | null; weight: number; source: string; since: string; known_at: string }[]>; runs: Record<string, { ran_at: string; says: string }> }>(`/assets/links?symbol=${encodeURIComponent(symbol)}`),
  universes: () => apiFetch<Universe[]>("/universes"),
  create: (name: string, filter?: Record<string, unknown>) => adminFetch<{ name: string }>("/universes", { method: "POST", body: JSON.stringify({ name, filter }) }),
  setMember: (universe: string, symbol: string, member: boolean) =>
    adminFetch<{ changed: boolean }>(`/universes/${encodeURIComponent(universe)}/members`, { method: "PUT", body: JSON.stringify({ symbol, member }) }),
};

export interface PriceIssue { symbol: string; session: string; source: string; kind: "held" | "bad_bar" | "sources_differ"; detail: string; at: string }

// ── Portfolios ────────────────────────────────────────────────────────────────
export interface PortfolioRequest { names: string[]; universe?: string | null; exclude: string[]; method: "least" | "equal" | "growth"; amount: number; cap: number; sector_cap?: number | null; most_beta?: number | null; locked: Record<string, number> }
interface LaterFigures { return: number; error: number; volatility: number; worst_fall: number }
export interface PortfolioAnswer {
  method: PortfolioRequest["method"]; amount: number; day: string; shared_days: number; left_out: Record<string, string>; proof: { gap: number } | null; invested: number;
  limits: { limit: string; bound: number; used: number; risk_less: number | null; a_year?: number }[];
  rows: { symbol: string; sector: string | null; weight: number; dollars: number; price: number; volatility: number; beta: number; locked: boolean; risk_share: number }[];
  risk: { volatility: number; day: number; worst_day: number; largest_loss: number; bets: number; beta: number; causes: { cause: string; share: number }[] } | null;
  later: { quarters: number; without_answer: number; method: LaterFigures; equal: LaterFigures } | null;
}
export interface PortfolioDrift { rows: { symbol: string; target: number; now: number; apart: number }[]; apart: number; held: number }
export interface PortfolioLine { id: number; name: string; version: number; at: string; method: PortfolioRequest["method"]; amount: number; names: number; volatility: number | null; apart: number; held: number }
export interface PortfolioOrder { symbol: string; side: "buy" | "sell"; quantity: number; price: number; dollars: number; cost: number; thesis: string }
export interface PortfolioView {
  id: number; name: string; version: number; at: string; request: PortfolioRequest; answer: PortfolioAnswer; drift: PortfolioDrift; versions: { version: number; at: string; method: PortfolioRequest["method"] }[];
  proposals: { id: number; at: string; version: number; orders: { client_order_id: string; symbol: string; side: string; quantity: number; state: string; reason: string | null; avg_fill_price: number | null }[] }[];
}
type SentOrder = PortfolioOrder & { state: string; reason: string | null; filled: number };
export interface PortfolioSent { id: number; orders: SentOrder[]; refused: SentOrder[]; after: PortfolioDrift }
export const portfoliosApi = {
  list: () => apiFetch<PortfolioLine[]>("/portfolios"),
  one: (id: number) => apiFetch<PortfolioView>(`/portfolios/${id}`),
  solve: (r: PortfolioRequest) => apiFetch<PortfolioAnswer>("/portfolios/solve", { method: "POST", body: JSON.stringify(r) }),
  create: (name: string, request: PortfolioRequest) => apiFetch<{ id: number; version: number }>("/portfolios", { method: "POST", body: JSON.stringify({ name, request }) }),
  change: (id: number, name: string, request: PortfolioRequest) => apiFetch<{ id: number; version: number }>(`/portfolios/${id}`, { method: "PUT", body: JSON.stringify({ name, request }) }),
  close: (id: number) => apiFetch<{ closed: boolean }>(`/portfolios/${id}`, { method: "DELETE" }),
  orders: (id: number, version: number) => apiFetch<{ version: number; orders: PortfolioOrder[]; cost: number; buys: number; sales: number }>(`/portfolios/${id}/orders?version=${version}`),
  propose: (id: number, version: number, reason: string) => adminFetch<PortfolioSent>(`/portfolios/${id}/propose`, { method: "POST", body: JSON.stringify({ version, reason }) }),
};

export interface Reason {
  term: string;
  tenets: { id: string; definition: string; here: string | null; book: string; place: string }[];
  formulas: { id: string; name: string | null; expression: string; rule: string | null; units: string | null; source: string | null }[];
}
export const kgApi = { reason: (term: string) => apiFetch<Reason>(`/graph/reason?term=${encodeURIComponent(term)}`) };

export interface ChatRun {
  id: string; at: string; screen: string; question: string; provider: string | null; model: string | null; stop_reason: string; answered: boolean;
  steps: { tool: string; ok: boolean; ms: number }[]; attempts: { model: string; ms: number; in: number; out: number; error: string | null }[];
  tokens_in: number; tokens_out: number; cost: number | null; numbers: number; unconfirmed: number; duration_ms: number;
}
export interface ChatRecord {
  model: string | null; second: string | null; prompt: string; over: boolean; runs: ChatRun[];
  test: { at: string; passed: number; cases: number; hostile_failed: number; live: boolean; low: number; high: number } | null;
  today: { runs: number; runs_limit: number; usd: number | null; usd_limit: number | null; tokens_in: number; tokens_out: number };
}

export const operateApi = {
  chat: () => apiFetch<ChatRecord>("/operate/chat"),
  health: () => apiFetch<{ ready: boolean; parts: HealthPart[]; promises: PlatformPromise[] | null }>("/operate/health"),
  causes: (hours: number) => apiFetch<EventCause[]>(`/operate/causes?hours=${hours}`),
  events: (q: { name?: string; outcome?: string; cause?: string; order?: string; hours?: number; limit?: number }) => {
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== "") p.set(k, String(v));
    return apiFetch<SystemEvent[]>(`/operate/events?${p}`);
  },
  prices: () => apiFetch<{ issues: PriceIssue[]; names: { symbol: string; source: string; first: string; last: string; days: number }[] }>("/operate/prices"),
  confirmPrice: (symbol: string, session: string, reason: string) =>
    adminFetch<{ confirmed: boolean }>("/operate/prices/confirm", { method: "POST", body: JSON.stringify({ symbol, session, reason }) }),
  trace: (id: string) => apiFetch<SystemEvent[]>(`/operate/traces/${encodeURIComponent(id)}`),
  team: () => apiFetch<AgentInTeam[]>("/operate/team"),
  agent: (name: string) => apiFetch<AgentCard & { messages: { at: string; cycle_id: string; said: AgentSaid }[] }>(`/operate/team/${encodeURIComponent(name)}`),
  cases: () => apiFetch<CaseRow[]>("/operate/cases"),
  closeCase: (id: number, reason: string) => adminFetch<CaseRow>(`/operate/cases/${id}/close`, { method: "POST", body: JSON.stringify({ reason }) }),
  alarms: () => apiFetch<{ alarms: AlarmRow[]; email: boolean; last_well: { session: string; at: string; sent: boolean; error: string | null } | null }>("/operate/alarms"),
  alarm: (id: string) => apiFetch<AlarmBase & { messages: AlarmMessage[] }>(`/operate/alarms/${encodeURIComponent(id)}`),
};

/** One open event contract with our value of both sides (agent/trading/digitals.py). Prices of one dollar. */
export interface EventOffer {
  market_id: string; name: string; asset: string; strike: number; closes: number; seconds: number; left: number; spot: number; sigma: number; sigma_error: number; fair: number; deviations: number;
  up_ask: number | null; down_ask: number | null; side: "up" | "down" | null; paid: number | null; edge: number | null; pair: number | null; band: number | null; contracts: number; stake: number; reason: string;
}
export interface EventRecord {
  record: { on: boolean; why: string | null; windows: number; recent: number; needed: number; bets: number; wins: number; expected_wins: number; mean: number | null; luck: number | null; band: number | null;
    buckets: { from: number; to: number; windows: number; said: number; came: number; band: number | null }[] };
  forecasts: { market_id: string; asset: string; strike: number; closes_at: string; fair: number; bought: "up" | "down" | null; paid: number | null; price: number | null; up: boolean | null; result: number | null }[];
}
export interface EventStatus { enabled: boolean; relay_reachable: boolean; dry_run: boolean; claimable?: number; balances?: { somi?: number | null; tusdc?: number | null }; gates?: { freeze?: boolean } }
interface EventFill {
  marketId?: string; market_id?: string; marketSymbol?: string; symbol?: string; side?: string; qty?: number; txHash?: string; tx_hash?: string; confirmations?: number; reorg_detected?: boolean; reorgDetected?: boolean; state?: string; reason?: string;
  fillPrice?: number; timestamp?: string | number; ts?: string;
}
export const eventsApi = {
  offers: () => apiFetch<{ at: number; offers: EventOffer[]; skipped: { market_id: string; name: string; reason: string }[] }>("/dreamdex/offers"),
  record: () => apiFetch<EventRecord>("/dreamdex/record"),
  status: () => apiFetch<EventStatus>("/dreamdex/status"),
  fills: () => apiFetch<{ fills: EventFill[] }>("/dreamdex/fills"),
  claim: () => apiFetch<{ results?: unknown[] }>("/dreamdex/claim", { method: "POST" }),
  /** A refusal is an answer with its reason, not a failure of the request. */
  order: async (marketId: string, side: "up" | "down", qty: number, reason: string) => {
    const r = await fetch(`${API_BASE}/dreamdex/order`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ marketId, side, qty, reason }) });
    const j = await r.json();
    return (j.state ? j : { ok: false, state: "refused", reason: String(j.detail ?? r.statusText) }) as { ok: boolean; state: string; reason: string | null; estPrice: number | null };
  },
};

export type OverrideKind = "own_bet" | "own_exit" | "declined" | "agent";
export interface Override { id: number; kind: OverrideKind; client_order_id: string | null; detail: { agent?: string; from?: number; to?: number }; who: string; reason: string; made_at: string; month: string; symbol: string | null; side: "buy" | "sell" | null; state: string | null; agent_name: string | null; filled: number | null; horizon_days: number | null; until: string | null; notional: number | null; effect: number | null }
export interface Run { wins: boolean; length: number; of: number; rate: number; chance: number }
export interface OverridesReport {
  rows: Override[]; months: { month: string; kind: OverrideKind; made: number; scored: number; better: number; effect: number }[];
  total: { scored: number; effect: number; mean: number | null; error: number | null }; runs: { yours: Run | null; platform: Run | null };
  estimates: { n: number; yours: number; platform: number; said: number; platform_said: number; won: number } | null;
  other: { kind: string; at: string; reason: string | null }[]; loss: number; loss_limit: number; hours: number;
}
export interface Duty { id: number; country: string; service: string; duty: string; owner: string; review_on: string; done: boolean; note: string | null }
export interface Clearance { id: number; country: string; service: string; granted: boolean; signed_by: string; signed_on: string; valid_until: string; document: string }
export interface OthersView { services: Record<string, string>; purposes: Record<string, string>; duties: Duty[]; clearances: Clearance[]; open: { country: string; service: string; missing: string[] }[]; consents: { purpose: string; given: number; taken_back: number }[] }

export interface GateAnswer { gate: string; passed: boolean; who: string; at: string; decision: { reason: string } }
export interface LearnedRule { id: number; stage: string; acts: boolean; made_at: string; fingerprint: string; rule: { correction: Record<string, number> }; card: { learners: unknown[]; months: number }; gates: GateAnswer[] }
export interface LearnedUse { use: "hedge_band" | "option_order"; title: string; rule: LearnedRule | null; sessions: number; sessions_needed: number; trials: number; trials_needed: number; tries: number }
export interface TeamView { examined: { at: string; model: string; better: boolean; result: { team: number; single: number; questions: number } } | null; count: number; candidates: number;
  proposals: { at: string; team: string; question: string; proposal: { rule?: string; reason?: string }; refused: string | null; result: { ic: number; error: number } | null }[] }
export interface LearningView { uses: LearnedUse[]; explore_share: number; live: boolean; deep: { graph: boolean; months: number; months_needed: number; may: boolean }; team: TeamView;
  net: { tries: number; last: { source: string; at: string; admitted: boolean; ladder: { steps: { over: string; of: string; gain: number; error: number; passed: boolean }[] } | null }[] } }

export const tradingApi = {
  learning: () => apiFetch<LearningView>("/trading/learning"),
  letRuleLive: (id: number) => adminFetch<LearnedRule>(`/trading/learning/${id}/live`, { method: "POST" }),
  controls: () => apiFetch<TradingControlsState>("/trading/controls"),
  orders: (state?: string, limit = 200) =>
    apiFetch<TradingOrder[]>(`/trading/orders?limit=${limit}${state ? `&state=${encodeURIComponent(state)}` : ""}`),
  order: (coid: string) => apiFetch<TradingOrderHistory>(`/trading/orders/${encodeURIComponent(coid)}`),
  approvals: () => apiFetch<TradingOrder[]>("/trading/approvals"),
  backups: () => apiFetch<BackupStatus>("/trading/backups"),
  replay: (decisionId: number) => apiFetch<DecisionReplay>(`/trading/decisions/${decisionId}/replay`),
  setKillSwitch: (on: boolean, reason?: string) =>
    adminFetch<{ on: boolean }>("/trading/kill-switch", { method: "POST", body: JSON.stringify({ on, reason }) }),
  approve: (coid: string, note?: string) =>
    adminFetch<{ state: string }>(`/trading/approvals/${encodeURIComponent(coid)}/approve`, { method: "POST", body: JSON.stringify({ note }) }),
  decline: (coid: string, note?: string) =>
    adminFetch<{ state: string }>(`/trading/approvals/${encodeURIComponent(coid)}/decline`, { method: "POST", body: JSON.stringify({ note }) }),
  estimate: (coid: string, chance: number) =>
    adminFetch<{ chance: number }>(`/trading/approvals/${encodeURIComponent(coid)}/estimate`, { method: "POST", body: JSON.stringify({ chance }) }),
  overrides: () => apiFetch<OverridesReport>("/trading/overrides"),
  others: () => apiFetch<OthersView>("/trading/others"),
  addDuty: (b: Omit<Duty, "id">) => adminFetch<{ ok: boolean }>("/trading/others/duties", { method: "POST", body: JSON.stringify(b) }),
  addClearance: (b: Omit<Clearance, "id">) => adminFetch<{ ok: boolean }>("/trading/others/clearances", { method: "POST", body: JSON.stringify(b) }),
  setLimits: (overrides: Record<string, unknown>, reason: string) =>
    adminFetch<{ risk_limits: Record<string, unknown> }>("/trading/risk-limits", { method: "PUT", body: JSON.stringify({ overrides, reason }) }),
  settings: () => apiFetch<OwnerSetting[]>("/trading/settings"),
  setSetting: (name: string, value: unknown, reason: string) =>
    adminFetch<{ name: string }>(`/trading/settings/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify({ value, reason }) }),
  book: () => apiFetch<Book>("/trading/book"),
  defaultLimits: () => apiFetch<Record<string, unknown>>("/trading/limits/defaults"),
  riskRecord: () => apiFetch<RiskRecord>("/trading/risk/record"),
  extremes: () => apiFetch<PositionExtremes>("/trading/positions/extremes"),
  expiry: () => apiFetch<ExpiryReport>("/trading/expiry"),
  setAutonomy: (agent: string, level: number, max_auto_notional: number | null, reason: string, enabled = true) =>
    adminFetch<AgentAutonomy>(`/trading/agents/${encodeURIComponent(agent)}`, {
      method: "PUT", body: JSON.stringify({ level, max_auto_notional, enabled, reason }),
    }),
  reconcile: () => adminFetch<Record<string, unknown>>("/trading/reconcile", { method: "POST" }),
  strategies: () => apiFetch<StrategySummary[]>("/trading/strategies"),
  performance: () => apiFetch<PerformanceReport>("/trading/performance"),
  tails: () => apiFetch<BookTails>("/trading/tails"),
  plan: () => apiFetch<BookPlan>("/trading/plan"),
  goals: (fraction?: number) => apiFetch<Goals>(`/trading/goals${fraction ? `?fraction=${fraction}` : ""}`),
  lossPlan: (strategy: string) => apiFetch<LossPlanView>(`/trading/strategies/${encodeURIComponent(strategy)}/loss-plan`),
  putLossPlan: (strategy: string, body: { halve_at: number; stop_at: number; reason: string; run_id?: string }) =>
    adminFetch<LossPlanView>(`/trading/strategies/${encodeURIComponent(strategy)}/loss-plan`, { method: "PUT", body: JSON.stringify(body) }),
  calibration: () => apiFetch<CalibrationReport>("/trading/calibration"),
  causes: () => apiFetch<Causes>("/trading/book/causes"),
  days: () => apiFetch<{ days: DayRow[] }>("/trading/days"),
  day: (session: string) => apiFetch<DayDetail>(`/trading/days/${encodeURIComponent(session)}`),
  dayNote: (session: string, note: string) => adminFetch<{ id: number }>(`/trading/days/${encodeURIComponent(session)}/notes`, { method: "POST", body: JSON.stringify({ note }) }),
  journal: () => apiFetch<JournalView>("/trading/journal"),
  protection: (floor: number, months: number) => apiFetch<Protection>(`/trading/protection?floor=${floor}&months=${months}`),
  evidence: () => apiFetch<EvidenceReport>("/trading/evidence"),
  evidenceDays: (source: string) => apiFetch<EvidenceDays>(`/trading/evidence/${encodeURIComponent(source)}`),
  promote: (strategy: string, requested: "shadow" | "paper" | "live") =>
    adminFetch<PromotionDecision>(`/trading/strategies/${encodeURIComponent(strategy)}/promote`, {
      method: "POST", body: JSON.stringify({ requested }),
    }),
};

// ── Backtests ─────────────────────────────────────────────────────────────────
export type RunState = "waiting" | "running" | "done" | "failed" | "stopped";
export interface RunOrder {
  name: string; start: string; end: string; names: string[]; capital: number; warmup: number; only: string[]; trust: Record<string, number>;
  params: Record<string, number>; vary: Record<string, number[]>; skill_every?: number; open_locked?: boolean; seed?: number;
}
export interface Verdict { word: string; tone: "good" | "warn" | "bad" | "plain"; says: string }
export interface Run {
  run_id: string; name: string; state: RunState; family: string; progress: number; message: string | null; error: string | null; created_at: string; started_at: string | null;
  finished_at: string | null; start_date: string; end_date: string; engine: string | null; spec: RunOrder;
  summary: null | { verdict: Verdict; sharpe: number | null; sharpe_error: number | null; total: number; annual: number | null; fall: number; market: number; trades: number; variants: number; trusted: boolean; opened: boolean };
}
export interface CurveRecord {
  n: number; years: number; sharpe: number | null; sharpe_error: number | null; annual_return: number | null; total_return: number; annual_vol: number; hit_rate: number | null; average_win: number | null; average_loss: number | null;
  time_in_profit: number; time_in_profit_by_luck: number | null; longest_losing_run: number; longest_losing_run_by_luck: number | null; drawdown: { depth: number; peak: string | null; trough: string | null; recovered: string | null; longest: number }; skew: number | null; worst: number | null;
}
export interface RunPart { name: string; days: number; total: number; market: number }
export interface ClosedPart { days: number; sharpe: number | null; sharpe_error: number | null; total: number; fall: number }
export interface RunResult {
  chosen: number; free: number; seen: { earlier: number; families: number }; record: CurveRecord; market: CurveRecord; verdict: Verdict; expected: number | null;
  search: null | { trials: number; years: number; luck: number; years_needed: number; sharpe: number[]; overfit: number | null; dsr: number; neighbours: { count: number; weak: number } };
  luck: null | { p_value: number; sharpe_low: number; sharpe_high: number; end_low: number; end_high: number };
  loss_plan: null | { years: number; loss_median: number; loss_p90: number; /** in years of 252 sessions */ under_median: number; under_p90: number }[];
  tails: null | { total: number; without_best: number; without_worst: number; largest_day: number; es_over_var: number };
  sources: { source: string; bets: number; ic: number; chance: number; weight: number; sharpe: number | null }[]; plans: Record<string, LossPlanSuggestion>;
  years: RunPart[]; regimes: RunPart[]; checks: { name: string; passed: boolean | null; says: string }[];
  variants: { params: Record<string, number>; sharpe: number | null; total: number; fall: number; trades: number }[];
  locked: { first: string; last: string; opened: null | { run_id: string; at: string; result: { before?: ClosedPart; closed?: ClosedPart } } }; note: string | null; opened: boolean;
  stopped: unknown[]; silence: Record<string, [number, number]>; names: { symbol: string; gain: number }[]; gain: number;
  cash: { interest: number; dividends: number; costs: number; traded: number; other: number }; trusted: Record<string, number>; assumptions: string[]; engine: string;
}
export interface RunDays { columns: { day: string[]; worth: number[]; benchmark: (number | null)[]; bills: (number | null)[]; invested: number[]; costs: number[]; regime: (string | null)[] }; others: Record<string, number[]>; capital: number }
export interface RunTrade {
  n: number; day: string; symbol: string; side: "buy" | "sell"; quantity: number; filled: number; reference: number | null; opened: number | null; price: number | null; cost: number | null;
  state: string; reason: string | null; why: string | null; sources: { source: string; score: number; weight: number }[] | null;
}
export interface RunOptions {
  strategies: { name: string; says: string | null; target: string | null; regimes: string[]; speaks: boolean }[]; params: { id: string; title: string; low: number; high: number; now: number }[];
  names: string[]; lists: { name: string; names: string[] }[]; begins: string | null; first: string | null; most: number;
}
export interface RunCheck { ok: boolean; refused: string[]; first?: string; last?: string; days?: number; warmup?: number; note?: string | null; variants?: number; earlier?: number; families?: number; family?: string; locked?: RunResult["locked"] }
export type LivePart = "data" | "signal" | "size" | "gate" | "price" | "cost";
export interface LiveExpected { cost: number; chance: number; paid: number; cycles: number }
export interface LiveDayLine { session: string; live: number | null; replayed: number | null; parts: Record<LivePart, number>; expected: LiveExpected | null; problem: string | null; found: number; orders: number }
export interface LiveDay extends Omit<LiveDayLine, "found" | "orders"> {
  case: number | null;
  found: { cycle_id: string; part: string; what: string; more: number; settings: Record<string, [number, number]> }[];
  orders: { cycle_id: string; at: number; symbol: string; replayed: number; live: number; arrival: number; price: number | null; close: number; cost: number; model: number; state: string | null; reason: string | null }[];
}
export const backtestApi = {
  export: (id: string) => apiFetch<Record<string, unknown>>(`/backtest/runs/${id}/export`),
  live: () => apiFetch<{ days: LiveDayLine[]; waiting: number; fills: { agree: boolean; says: string }; parts: LivePart[] }>("/backtest/live"),
  liveDay: (session: string) => apiFetch<LiveDay>(`/backtest/live/${session}`),
  options: () => apiFetch<RunOptions>("/backtest/options"),
  runs: () => apiFetch<{ runs: Run[]; attempts: number }>("/backtest/runs"),
  check: (o: RunOrder) => apiFetch<RunCheck>("/backtest/check", { method: "POST", body: JSON.stringify(o) }),
  start: (o: RunOrder) => apiFetch<{ run_id: string }>("/backtest/runs", { method: "POST", body: JSON.stringify(o) }),
  run: (id: string) => apiFetch<Run & { result: RunResult | null }>(`/backtest/runs/${id}`),
  days: (id: string) => apiFetch<RunDays>(`/backtest/runs/${id}/days`),
  orders: (id: string) => apiFetch<RunTrade[]>(`/backtest/runs/${id}/orders`),
  stop: (id: string) => apiFetch<{ stopped: boolean }>(`/backtest/runs/${id}/stop`, { method: "POST" }),
  remove: (id: string) => apiFetch<{ removed: boolean }>(`/backtest/runs/${id}`, { method: "DELETE" }),
};
