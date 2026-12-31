import { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { agentApi, researchApi, signalsApi, Signal, SignalLineage, RejectedSignals, ExecutionFill, SuggestedSignal } from "@/lib/api";
import { usePolling } from "@/hooks/usePolling";
import { fmt$, relTime } from "@/lib/utils";
import { setScreenContext } from "@/lib/screenContext";
import { sectionUrl } from "@/lib/nav";
import { useCrumbLabel, useDrillDown, useSubview } from "@/hooks/useDrillDown";
import { RefreshCw, ChevronDown, ChevronRight, BookOpen, BarChart, Brain, Search, X, AlertCircle, Plus, Download, Radio, Wallet, ExternalLink, Activity, Clock, Zap, TrendingUp, Ban, Shield } from "lucide-react";
import clsx from "clsx";
import OrderDetailDrawer from "@/components/OrderDetailDrawer";
import OptionOrderModal from "@/components/OptionOrderModal";
import type { OptionOrderInitial } from "@/components/OptionOrderModal";

type SubTab = "all" | "suggested" | "rejected" | "fills";
const ORDER_SUBS: readonly SubTab[] = ["all", "suggested", "rejected", "fills"];

function isOptionTicker(ticker: string): boolean {
  return /^[A-Z]{1,5}\d{6}[CP]\d{8}$/.test(ticker);
}

function parseOptionDetails(ticker: string): { underlying: string; expiry: string; type: "C" | "P"; strike: number } | null {
  const m = ticker.match(/^([A-Z]{1,5})(\d{6})([CP])(\d{8})$/);
  if (!m) return null;
  const [, , yymmdd, cp, strikeRaw] = m;
  return {
    underlying: m[1],
    expiry: `20${yymmdd.slice(0, 2)}-${yymmdd.slice(2, 4)}-${yymmdd.slice(4, 6)}`,
    type: cp as "C" | "P",
    strike: parseInt(strikeRaw, 10) / 1000,
  };
}

function dteFromExpiry(expiry: string): number {
  const exp = new Date(expiry);
  const now = new Date();
  return Math.max(0, Math.ceil((exp.getTime() - now.getTime()) / (1000 * 60 * 60 * 24)));
}

/* Hover explanation (range + inference) for every column in the Order History table. */
const COL_HELP: Record<string, string> = {
  Time:    "Order timestamp (UTC). Newest first.",
  Strategy:"Strategy / agent that produced the order.",
  Ticker:  "Traded symbol — OCC code for options (e.g. AAPL260904C00330000), PAIR/USD for crypto.",
  Type:    "CALL / PUT for options; EQUITY or CRYPTO for spot rows.",
  Side:    "Buy = open/long leg · Sell = close/short leg.",
  Qty:     "Quantity — option contracts (each ×100 multiplier), base units for crypto, shares for equity.",
  "Fill $":"Executed average fill price. When not yet filled, ≈ shows the live ref price so the column is never blank.",
  "Δ":     "Delta: option first-order sensitivity to a $1 underlying move (range −1..+1; ≈0.5 ATM). Spot rows show the position's unit delta: +1.00 long / −1.00 short.",
  Prem:    "Premium: option = mid-market premium per contract. Spot rows = current market price (unit premium).",
  DTE:     "Days to expiry (options; 0 = expires today, red <7). SPOT rows have no expiry — badge shown instead.",
  Score:   "Agent conviction score (−1..+1). >0 positive-expected signal; ±threshold drives sizing.",
  Mode:    "Execution mode: paper (Alpaca paper) or live.",
  Actions: "View details · chain-aware Analytics · scoped Risk · create Hypothesis.",
};
function fillDisplay(s: Signal): string {
  if (s.fill_price) return fmt$(s.fill_price);
  return s.mark != null && s.mark > 0 ? `≈${fmt$(s.mark)}` : "—";
}
function premDisplay(s: Signal): string {
  if (s.option?.premium != null) return fmt$(s.option.premium);
  return s.mark != null && s.mark > 0 ? fmt$(s.mark) : "—";
}
function spotDelta(s: Signal): string {
  return s.direction === "buy" ? "+1.00" : "−1.00";
}

/** Chain-aware analytics deep link for a signal (underlying for options, else px series). */
function smartAnalyzeLink(s: Signal): string {
  const opt = parseOptionDetails(s.ticker);
  if (opt) {
    const p = new URLSearchParams({
      series: `px:${opt.underlying}:Close`,
      underlying: opt.underlying,
      expiration: opt.expiry,
      contract_type: opt.type === "C" ? "call" : "put",
    });
    return `/analytics?${p.toString()}`;
  }
  return `/analytics?series=${encodeURIComponent(`px:${s.ticker}:Close`)}`;
}

/** Scope the Risk workspace to this signal's underlying/chain (when option), then open it. */
function goRiskForSignal(s: Signal, onNavigate?: (tab: string) => void) {
  const opt = parseOptionDetails(s.ticker);
  if (opt) {
    setScreenContext("options", {
      underlying: opt.underlying,
      expiration: opt.expiry,
      contract_type: opt.type === "C" ? "call" : "put",
    });
  }
  onNavigate?.("risk");
}

export default function SignalsTable({ onNavigate }: { onNavigate?: (tab: string) => void }) {
  const navigate = useNavigate();
  const [limit, setLimit] = useState(50);
  // Drill-down in the URL: /orders/<subTab>/<orderId>
  const [subTab, setSubTab] = useSubview<SubTab>("orders", ORDER_SUBS, "all");
  const { entity: orderParam, go } = useDrillDown("orders");
  const { data, loading, refresh } = usePolling<Signal[]>(
    () => agentApi.signals(limit), 20_000, [limit]
  );
  const [rejected, setRejected] = useState<RejectedSignals | null>(null);
  const [fills, setFills] = useState<ExecutionFill[] | null>(null);
  const [suggested, setSuggested] = useState<SuggestedSignal[] | null>(null);
  const [subLoading, setSubLoading] = useState(false);

  // Place Order modal state — can be prefilled from a suggested signal
  const [placeInitial, setPlaceInitial] = useState<{ ticker: string; direction: "buy" | "sell"; quantity?: string; signal_id?: string | null; matchingNote?: string | null } | null>(null);

  // Expanded lineage state
  const [expanded, setExpanded] = useState<string | null>(null);
  const [lineage, setLineage]   = useState<Record<string, SignalLineage>>({});
  const [lineageLoading, setLineageLoading] = useState<string | null>(null);

  // Detail view: the order in the URL. A deep link to an order that is not in the
  // loaded page still opens (the drawer loads its lifecycle by id).
  const detailOrder: Signal | null = orderParam
    ? (data?.find(s => s.order_id === orderParam)
       ?? ({ order_id: orderParam, strategy: "", ticker: "", direction: "" } as unknown as Signal))
    : null;
  const setDetailOrder = (s: Signal | null) => (s ? go(subTab, s.order_id) : go(subTab));
  useCrumbLabel(
    detailOrder ? sectionUrl("orders", subTab, detailOrder.order_id) : null,
    detailOrder?.ticker ? `${detailOrder.direction} ${detailOrder.ticker}` : null,
  );

  // Place Order modal
  const [placeOpen, setPlaceOpen] = useState(false);

  // Venue status
  const [venueStatus, setVenueStatus] = useState<{ name: string; type: string; status: string; mode: string; last_heartbeat: string | null }[] | null>(null);
  useEffect(() => {
    signalsApi.venuesStatus().then(res => setVenueStatus(res.venues)).catch(() => {});
  }, []);

  const toggleLineage = async (strategy: string) => {
    if (expanded === strategy) { setExpanded(null); return; }
    setExpanded(strategy);
    if (!lineage[strategy]) {
      setLineageLoading(strategy);
      try {
        const result = await agentApi.signalLineage(strategy);
        setLineage(prev => ({ ...prev, [strategy]: result }));
      } finally {
        setLineageLoading(null);
      }
    }
  };

  // Open the place-order modal prefilled from a suggested signal (equity or option).
  const placeFromSignal = (s: SuggestedSignal) => {
    const ticker = s.venue_symbol || s.ticker || "";
    if (!ticker) return;
    setPlaceInitial({
      ticker,
      direction: (s.direction === "sell" ? "sell" : "buy") as "buy" | "sell",
      quantity: "1",
      signal_id: s.signal_id,
    });
    setPlaceOpen(true);
  };

  const switchSubTab = (tab: SubTab) => setSubTab(tab);

  // Load a sub-view's data when it is first shown (by click or by deep link).
  useEffect(() => {
    loadSubTab(subTab).catch(e => console.warn(`orders/${subTab}:`, e));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [subTab]);

  async function loadSubTab(tab: SubTab) {
    if (tab === "suggested" && suggested === null) {
      setSubLoading(true);
      try {
        const s = await signalsApi.suggested(200);
        setSuggested(s);
      } finally { setSubLoading(false); }
    }
    if (tab === "rejected" && !rejected) {
      setSubLoading(true);
      try {
        const r = await researchApi.rejectedSignals();
        setRejected(r);
      } finally { setSubLoading(false); }
    }
    if (tab === "fills" && !fills) {
      setSubLoading(true);
      try {
        const f = await researchApi.executionFills();
        setFills(f);
      } finally { setSubLoading(false); }
    }
  }

  const subTabs: { id: SubTab; label: string }[] = [
    { id: "all",       label: "Order History" },
    { id: "suggested", label: "Suggested Signals" },
    { id: "rejected",  label: "Rejected" },
    { id: "fills",     label: "Fills" },
  ];

  return (
    <div className="rounded-xl border border-slate-700 bg-slate-900 flex flex-col h-full min-h-0">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-slate-700 shrink-0">
        <div className="flex items-center gap-3">
          <span className="text-sm font-semibold text-slate-200">Order History</span>
          {/* Sub-tab navigation */}
          <div className="flex gap-0.5 bg-slate-800 rounded-lg p-0.5">
            {subTabs.map(t => (
              <button key={t.id} onClick={() => switchSubTab(t.id)}
                className={clsx("px-2.5 py-1 text-[10px] font-semibold font-mono rounded-md transition-colors",
                  subTab === t.id
                    ? "bg-brand-600 text-white"
                    : "text-slate-400 hover:text-slate-200"
                )}>
                {t.label}
              </button>
            ))}
          </div>
        </div>
        <div className="flex items-center gap-2">
          {/* Venue status badge */}
          {venueStatus && venueStatus.map(v => (
            <span key={v.name} className={clsx("flex items-center gap-1 px-1.5 py-0.5 rounded text-[9px] font-mono border",
              v.mode === "live" ? "bg-red-900/30 text-red-300 border-red-700/50" : "bg-slate-800 text-slate-400 border-slate-700")}
              title={`${v.name}: ${v.mode} mode — ${v.status}`}>
              <Radio size={8} className={v.mode === "live" ? "text-red-400 animate-pulse" : "text-slate-500"} />
              {v.name}
            </span>
          ))}
          <button onClick={() => { setPlaceInitial(null); setPlaceOpen(true); }}
            className="flex items-center gap-1 px-2 py-1 rounded text-[10px] font-mono bg-emerald-800/60 border border-emerald-700/50 text-emerald-300 hover:bg-emerald-700">
            <Plus size={10} /> Order
          </button>
          <button onClick={() => {
            signalsApi.exportSignals().then(data => {
              const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
              const url = URL.createObjectURL(blob);
              const a = document.createElement("a"); a.href = url; a.download = `signals_export.json`; a.click();
              URL.revokeObjectURL(url);
            }).catch(() => {});
          }}
            className="flex items-center gap-1 px-2 py-1 rounded text-[10px] font-mono bg-slate-800 border border-slate-700 text-slate-400 hover:text-slate-200">
            <Download size={10} /> Export
          </button>
          <select value={limit} onChange={e => setLimit(Number(e.target.value))}
            className="bg-slate-800 border border-slate-600 text-xs text-slate-300 rounded px-1.5 py-0.5">
            {[25, 50, 100, 200].map(n => <option key={n} value={n}>{n} rows</option>)}
          </select>
          <button onClick={refresh} className="p-1 rounded text-slate-400 hover:text-slate-200 hover:bg-slate-700">
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
          </button>
        </div>
      </div>

      {/* Table */}
      <div className="flex-1 overflow-auto min-h-0">
        {subTab === "all" && (
          <table className="w-full text-xs font-mono">
            <thead className="sticky top-0 bg-slate-800 z-10">
              <tr className="text-slate-400">
                <th className="py-2 px-2 w-6" />
                {["Time","Strategy","Ticker","Type","Side","Qty","Fill $","Δ","Prem","DTE","Score","Mode","Actions"].map(h => (
                  <th key={h} title={COL_HELP[h] || h} className={clsx("py-2 px-3 font-medium text-[10px] uppercase tracking-wider",
                    ["Qty","Fill $","Δ","Prem","DTE","Score"].includes(h) ? "text-right" : "text-left"
                  )}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(!data || data.length === 0) && (
                <tr><td colSpan={14} className="text-center py-8 text-slate-500">No orders yet — agent is generating signals</td></tr>
              )}
              {(data ?? []).map(s => {
                const isExpanded = expanded === s.strategy;
                const lg = lineage[s.strategy];
                const isLoadingLg = lineageLoading === s.strategy;
                const isOpt = isOptionTicker(s.ticker);
                const optDetails = isOpt ? parseOptionDetails(s.ticker) : null;
                const dte = optDetails ? dteFromExpiry(optDetails.expiry) : null;
                return [
                  <tr key={s.order_id} className={clsx("border-t border-slate-800 hover:bg-slate-800/60", isOpt && "bg-brand-950/10")}>
                    <td className="py-1.5 px-2">
                      <button onClick={() => toggleLineage(s.strategy)}
                        className="p-0.5 rounded text-slate-500 hover:text-brand-400" title="View KG lineage">
                        {isExpanded ? <ChevronDown size={11} /> : <ChevronRight size={11} />}
                      </button>
                    </td>
                    <td className="py-1.5 px-3 text-slate-500">{relTime(s.created_at)}</td>
                    <td className="py-1.5 px-3 text-slate-300 max-w-[140px] truncate" title={s.strategy}>{s.strategy}</td>
                    <td className="py-1.5 px-3 text-slate-100 font-bold">
                      <div className="flex items-center gap-1.5">
                        {isOpt && <Activity size={10} className="text-brand-400 shrink-0" />}
                        <span className="truncate">{isOpt && optDetails ? optDetails.underlying : s.ticker}</span>
                      </div>
                    </td>
                    <td className="py-1.5 px-3">
                      {isOpt && optDetails ? (
                        <span className={clsx("text-[10px] font-bold px-1 py-0.5 rounded",
                          optDetails.type === "C" ? "bg-emerald-900/50 text-emerald-300" : "bg-red-900/50 text-red-300")}>
                          {optDetails.type === "C" ? "CALL" : "PUT"}
                        </span>
                      ) : (
                        <span className="text-[10px] text-slate-500">EQUITY</span>
                      )}
                    </td>
                    <td className={clsx("py-1.5 px-3 font-bold", s.direction === "buy" ? "text-emerald-400" : "text-red-400")}>
                      {s.direction.toUpperCase()}
                    </td>
                    <td className="py-1.5 px-3 text-right text-slate-300">{s.quantity.toFixed(4)}</td>
                    <td className="py-1.5 px-3 text-right text-slate-300">{fillDisplay(s)}</td>
                    <td className="py-1.5 px-3 text-right text-brand-300">
                      {isOpt ? (s.option?.delta != null ? s.option.delta.toFixed(2) : "—") : spotDelta(s)}
                    </td>
                    <td className="py-1.5 px-3 text-right text-brand-300">{premDisplay(s)}</td>
                    <td className="py-1.5 px-3 text-right">
                      {isOpt ? (
                        <span className={clsx("text-[10px] font-bold", (s.option?.dte ?? dte)! <= 7 ? "text-red-400" : (s.option?.dte ?? dte)! <= 30 ? "text-brand-400" : "text-slate-300")}>
                          {(s.option?.dte ?? dte)}d
                        </span>
                      ) : (
                        <span className="text-[10px] font-bold text-slate-500">SPOT</span>
                      )}
                    </td>
                    <td className={clsx("py-1.5 px-3 text-right font-bold",
                      (s.signal_score ?? 0) > 0 ? "text-emerald-400" : "text-red-400")}>
                      {(s.signal_score ?? 0) >= 0 ? "+" : ""}{(s.signal_score ?? 0).toFixed(3)}
                    </td>
                    <td className="py-1.5 px-3">
                      <span className={clsx("px-1.5 py-0.5 rounded text-[10px]",
                        s.mode === "live" ? "bg-red-900 text-red-300 border border-red-700" : "bg-slate-700 text-slate-400")}>
                        {s.mode}
                      </span>
                    </td>
                    <td className="py-1.5 px-2">
                      <div className="flex items-center gap-1">
                        <button onClick={() => setDetailOrder(s)}
                          className="p-1 rounded text-slate-500 hover:text-brand-400 hover:bg-slate-700" title="View details">
                          <Search size={11} />
                        </button>
                        <button onClick={() => navigate(smartAnalyzeLink(s))}
                          className="p-1 rounded text-slate-500 hover:text-emerald-400 hover:bg-slate-700" title="Analyze (chain-aware)">
                          <BarChart size={11} />
                        </button>
                        <button onClick={() => goRiskForSignal(s, onNavigate)}
                          className="p-1 rounded text-slate-500 hover:text-brand-400 hover:bg-slate-700" title="Risk (chain-aware)">
                          <Shield size={11} />
                        </button>
                        <button onClick={() => navigate(`/research/experiments/new?series=${encodeURIComponent(s.strategy)}&ticker=${s.ticker}`)}
                          className="p-1 rounded text-slate-500 hover:text-brand-400 hover:bg-slate-700" title="Create hypothesis">
                          <Brain size={11} />
                        </button>
                      </div>
                    </td>
                  </tr>,
                  isExpanded && (
                    <tr key={`${s.order_id}-lineage`} className="bg-slate-950/80">
                      <td colSpan={14} className="px-6 py-3">
                        {isLoadingLg ? (
                          <div className="text-xs text-slate-500 animate-pulse">Loading KG lineage...</div>
                        ) : lg ? (
                          <LineageDrawer lineage={lg} />
                        ) : (
                          <div className="text-xs text-slate-500">No lineage data found</div>
                        )}
                      </td>
                    </tr>
                  ),
                ];
              })}
            </tbody>
          </table>
        )}

        {subTab === "suggested" && (
          <div className="p-4">
            {subLoading && suggested === null ? (
              <div className="text-xs text-slate-500 animate-pulse text-center py-8">Loading suggested signals...</div>
            ) : suggested && suggested.length > 0 ? (
              <div className="space-y-2">
                {suggested.map(s => {
                  const isOpt = isOptionTicker(s.venue_symbol || s.ticker || "");
                  const optDetails = isOpt ? parseOptionDetails(s.venue_symbol || s.ticker || "") : null;
                  const dte = optDetails ? dteFromExpiry(optDetails.expiry) : null;
                  const dir = (s.direction === "sell" ? "SELL" : "BUY");
                  const placed = !!s.order_id;
                  return (
                    <div key={s.signal_id}
                      className={clsx("rounded-lg border p-3",
                        isOpt ? "border-brand-800/60 bg-brand-950/20" : "border-slate-700 bg-slate-800/40")}>
                      <div className="flex items-center gap-2 text-xs">
                        {isOpt ? <Activity size={12} className="text-brand-400 shrink-0" />
                               : <Zap size={12} className={s.score != null && s.score >= 0 ? "text-emerald-400 shrink-0" : "text-red-400 shrink-0"} />}
                        <span className="font-semibold text-slate-100">{s.strategy || "—"}</span>
                        <span className="text-slate-500 font-mono text-[10px]">· {s.regime || ""}</span>
                        {placed ? (
                          <span className="ml-auto text-[10px] font-mono text-emerald-400 bg-emerald-900/40 px-1.5 py-0.5 rounded">EXECUTED</span>
                        ) : (
                          <span className="ml-auto text-[10px] font-mono text-brand-400 bg-brand-900/30 px-1.5 py-0.5 rounded">SUGGESTED</span>
                        )}
                      </div>
                      <div className="mt-1.5 flex items-center gap-2 text-xs font-mono">
                        <TrendingUp size={11} className="text-slate-500" />
                        <span className={clsx("font-bold", dir === "BUY" ? "text-emerald-400" : "text-red-400")}>{dir}</span>
                        <span className="font-bold text-slate-100">{s.venue_symbol || s.ticker}</span>
                        {isOpt && optDetails && (
                          <>
                            <span className="text-[10px] text-brand-300">{optDetails.type === "C" ? "CALL" : "PUT"}</span>
                            <span className="text-[10px] text-slate-400">K={optDetails.strike.toFixed(2)}</span>
                            {dte != null && <span className="text-[10px] text-slate-400">DTE {dte}</span>}
                          </>
                        )}
                        <span className="text-slate-500">· asset {s.asset_class || "equity_xstock"}</span>
                      </div>
                      <div className="mt-1 text-[11px] text-slate-400 font-mono leading-relaxed">
                        <span>Score <b className={s.score != null && s.score >= 0 ? "text-emerald-300" : "text-red-300"}>{s.score != null ? s.score.toFixed(3) : "—"}</b></span>
                        <span className="mx-1 text-slate-600">·</span>
                        <span>quant <b className="text-slate-300">{s.quant_score?.toFixed(3) ?? "—"}</b></span>
                        <span className="mx-1 text-slate-600">·</span>
                        <span>sentiment <b className="text-slate-300">{s.sentiment_score?.toFixed(3) ?? "—"}</b></span>
                        <span className="mx-1 text-slate-600">·</span>
                        <span>KG <b className="text-slate-300">{s.kg_formula_contribution?.toFixed(3) ?? "—"}</b></span>
                        {s.kelly_fraction != null && <><span className="mx-1 text-slate-600">·</span><span>Kelly <b className="text-slate-300">{s.kelly_fraction.toFixed(3)}</b></span></>}
                      </div>
                      {s.graph_path && s.graph_path.length > 0 && (
                        <div className="mt-1.5 flex flex-wrap items-center gap-1 text-[10px] font-mono text-brand-300">
                          <BookOpen size={10} className="text-brand-400" />
                          {s.graph_path.map((p, i) => (
                            <span key={p} className="flex items-center gap-1">
                              {i > 0 && <span className="text-slate-600">→</span>}
                              <span className="bg-brand-950/50 border border-brand-800/60 rounded px-1 py-0.5">{p}</span>
                            </span>
                          ))}
                        </div>
                      )}
                      <div className="mt-2 flex items-center gap-2">
                        <button onClick={() => placeFromSignal(s)} disabled={!!placed}
                          className={clsx("flex items-center gap-1 px-2 py-1 rounded text-[10px] font-bold font-mono border",
                            placed ? "bg-slate-800 text-slate-600 border-slate-700 cursor-not-allowed"
                                   : "bg-emerald-700/60 border-emerald-600/60 text-emerald-200 hover:bg-emerald-600")}>
                          <Plus size={10} /> {placed ? "Executed" : "Place on Alpaca Paper"}
                        </button>
                        {s.order_id && <span className="text-[10px] font-mono text-emerald-400">order {s.order_id.slice(0, 8)}…</span>}
                        <span className="text-[10px] font-mono text-slate-500 ml-auto">{relTime((s.timestamp ?? s.created_at) ?? "")}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="text-xs text-slate-500 text-center py-8">No suggested signals yet — the agent will record each suggested signal here.</div>
            )}
          </div>
        )}

        {subTab === "rejected" && (
          <div className="p-4">
            {subLoading ? (
              <div className="text-xs text-slate-500 animate-pulse text-center py-8">Loading rejected signals...</div>
            ) : rejected && Object.keys(rejected.by_reason).length > 0 ? (
              <div className="space-y-4">
                {Object.entries(rejected.by_reason).map(([reason, group]) => (
                  <div key={reason} className="bg-slate-800 rounded-lg border border-slate-700 overflow-hidden">
                    <div className="flex items-center justify-between px-3 py-2 bg-slate-800/80 border-b border-slate-700">
                      <div className="flex items-center gap-2">
                        <AlertCircle size={12} className="text-red-400" />
                        <span className="text-xs font-semibold text-slate-200 font-mono">{reason}</span>
                      </div>
                      <span className="text-[10px] text-slate-500">{group.count} signals</span>
                    </div>
                    <div className="divide-y divide-slate-700/50">
                      {(group.signals as Signal[]).slice(0, 10).map((s: Signal) => (
                        <div key={s.order_id} className="flex items-center gap-3 px-3 py-1.5 text-[10px] font-mono hover:bg-slate-700/30">
                          <span className="text-slate-500 w-20">{relTime(s.created_at)}</span>
                          <span className="text-slate-300 w-24 truncate">{s.strategy}</span>
                          <span className="text-slate-100 font-bold">{s.ticker}</span>
                          <span className={clsx(s.direction === "buy" ? "text-emerald-400" : "text-red-400")}>{s.direction.toUpperCase()}</span>
                          <span className="text-slate-500 ml-auto">{s.quantity.toFixed(2)}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-xs text-slate-500 text-center py-8">No rejected signals found.</div>
            )}
          </div>
        )}

        {subTab === "fills" && (
          <div className="p-4">
            {subLoading ? (
              <div className="text-xs text-slate-500 animate-pulse text-center py-8">Loading fills...</div>
            ) : fills && fills.length > 0 ? (
              <table className="w-full text-xs font-mono">
                <thead className="sticky top-0 bg-slate-800 z-10">
                  <tr className="text-slate-400">
                    {["Time","Strategy","Ticker","Side","Qty","Fill $","Fee $","Score","Kelly","VaR"].map(h => (
                      <th key={h} className={clsx("py-2 px-3 font-medium text-[10px] uppercase tracking-wider text-left",
                        ["Qty","Fill $","Fee $","Score","Kelly","VaR"].includes(h) ? "text-right" : "text-left"
                      )}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {fills.map(f => (
                    <tr key={f.order_id} className="border-t border-slate-800 hover:bg-slate-800/60">
                      <td className="py-1.5 px-3 text-slate-500">{relTime(f.created_at)}</td>
                      <td className="py-1.5 px-3 text-slate-300 max-w-[120px] truncate">{f.strategy}</td>
                      <td className="py-1.5 px-3 text-slate-100 font-bold">{f.ticker}</td>
                      <td className={clsx("py-1.5 px-3 font-bold", f.direction === "buy" ? "text-emerald-400" : "text-red-400")}>
                        {f.direction.toUpperCase()}
                      </td>
                      <td className="py-1.5 px-3 text-right text-slate-300">{f.quantity.toFixed(4)}</td>
                      <td className="py-1.5 px-3 text-right text-slate-300">{fmt$(f.fill_price)}</td>
                      <td className="py-1.5 px-3 text-right text-slate-300">{fmt$(f.fee_usd)}</td>
                      <td className={clsx("py-1.5 px-3 text-right font-bold",
                        f.signal_score > 0 ? "text-emerald-400" : "text-red-400")}>
                        {f.signal_score >= 0 ? "+" : ""}{f.signal_score.toFixed(3)}
                      </td>
                      <td className="py-1.5 px-3 text-right text-slate-300">{f.kelly_fraction?.toFixed(3) ?? "—"}</td>
                      <td className="py-1.5 px-3 text-right text-slate-300">{f.var_contribution?.toFixed(3) ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <div className="text-xs text-slate-500 text-center py-8">No fills data available.</div>
            )}
          </div>
        )}
      </div>

      {/* Place Order Modal (shared rich two-phase design — same as Options Agent Suggestions) */}
      {placeOpen && (
        <OptionOrderModal
          initial={{
            ticker: placeInitial?.ticker ?? "",
            direction: placeInitial?.direction ?? "buy",
            quantity: placeInitial?.quantity ? Number(placeInitial.quantity) : undefined,
            signal_id: placeInitial?.signal_id ?? null,
            matchingNote: placeInitial?.matchingNote ?? null,
          }}
          onClose={() => setPlaceOpen(false)}
          onSuccess={() => { refresh(); setPlaceOpen(false); setPlaceInitial(null); }}
        />
      )}

      {/* Detail Drawer */}
      {detailOrder && (
        <OrderDetailDrawer
          orderId={detailOrder.order_id}
          strategy={detailOrder.strategy}
          ticker={detailOrder.ticker}
          direction={detailOrder.direction}
          onClose={() => setDetailOrder(null)}
          onAnalyze={() => {
            setDetailOrder(null);
            navigate(smartAnalyzeLink(detailOrder));
          }}
          onHypothesis={() => {
            setDetailOrder(null);
            navigate(`/research/experiments/new?series=${encodeURIComponent(detailOrder.strategy)}&ticker=${detailOrder.ticker}`);
          }}
        />
      )}
    </div>
  );
}

// ── Place Order Modal (Unified: Equity + Options) ──────────────────────────────
function PlaceOrderModal({ onClose, onSuccess, initial }: { onClose: () => void; onSuccess: () => void; initial?: { ticker: string; direction: "buy" | "sell"; quantity?: string; signal_id?: string | null } | null }) {
  const [ticker, setTicker] = useState(initial?.ticker ?? "");
  const [direction, setDirection] = useState<"buy" | "sell">(initial?.direction ?? "buy");
  const [quantity, setQuantity] = useState(initial?.quantity ?? "0.01");
  const [orderType, setOrderType] = useState<"market" | "limit">("market");
  const [limitPrice, setLimitPrice] = useState("");
  const [venue, setVenue] = useState("alpaca");
  const [intent, setIntent] = useState<"buy_to_open" | "sell_to_open" | "buy_to_close" | "sell_to_close">("buy_to_open");
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<{ order_id: string; fill_price: number; fee_usd: number; mode: string } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const isOpt = isOptionTicker(ticker.trim());
  const optDetails = isOpt ? parseOptionDetails(ticker.trim()) : null;

  const submit = async () => {
    if (!ticker.trim() || !quantity) return;
    setSubmitting(true);
    setError(null);
    setResult(null);
    try {
      const payload = {
        ticker: ticker.trim().toUpperCase(),
        direction,
        quantity: Number(quantity),
        order_type: orderType,
        limit_price: orderType === "limit" ? Number(limitPrice) || null : null,
        venue,
        signal_id: initial?.signal_id ?? null,
      };
      if (isOpt) {
        const res = await signalsApi.placeOrder(payload);
        setResult(res);
      } else {
        const res = await signalsApi.placeOrder(payload);
        setResult(res);
      }
      onSuccess();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={onClose}>
      <div className="bg-slate-900 rounded-xl border border-slate-700 w-full max-w-md mx-4 shadow-2xl" onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between px-4 py-3 border-b border-slate-700">
          <div className="flex items-center gap-2">
            {isOpt ? <Activity size={14} className="text-brand-400" /> : <Wallet size={14} className="text-emerald-400" />}
            <span className="text-sm font-semibold text-slate-200">{isOpt ? "Place Option Order" : "Place Order"}</span>
            {isOpt && <span className="text-[10px] font-mono text-brand-400 bg-brand-900/40 px-1.5 py-0.5 rounded">OPTION</span>}
          </div>
          <button onClick={onClose} className="p-1 rounded text-slate-400 hover:text-slate-200"><X size={14} /></button>
        </div>
        <div className="p-4 space-y-3">
          <div className="grid grid-cols-2 gap-2">
            <div className="col-span-2">
              <div className="text-[10px] text-slate-500 mb-1 uppercase tracking-wider">Ticker / Contract Symbol</div>
              <input value={ticker} onChange={e => setTicker(e.target.value)}
                placeholder="e.g. SPY or SPY250904C00770000"
                className="w-full bg-slate-800 border border-slate-600 text-xs text-slate-300 rounded px-2 py-1.5 font-mono" />
              {isOpt && optDetails && (
                <div className="flex items-center gap-2 mt-1.5 text-[10px] font-mono">
                  <span className={clsx("px-1 py-0.5 rounded", optDetails.type === "C" ? "bg-emerald-900/50 text-emerald-300" : "bg-red-900/50 text-red-300")}>
                    {optDetails.type === "C" ? "CALL" : "PUT"}
                  </span>
                  <span className="text-slate-400">Strike {optDetails.strike.toFixed(1)}</span>
                  <span className="text-slate-500">Exp {optDetails.expiry}</span>
                  <span className={clsx("font-bold", dteFromExpiry(optDetails.expiry) <= 7 ? "text-red-400" : "text-slate-400")}>
                    {dteFromExpiry(optDetails.expiry)} DTE
                  </span>
                </div>
              )}
            </div>
            <div>
              <div className="text-[10px] text-slate-500 mb-1 uppercase tracking-wider">Side</div>
              <select value={direction} onChange={e => setDirection(e.target.value as "buy" | "sell")}
                className="w-full bg-slate-800 border border-slate-600 text-xs text-slate-300 rounded px-2 py-1.5">
                <option value="buy">Buy</option>
                <option value="sell">Sell</option>
              </select>
            </div>
            <div>
              <div className="text-[10px] text-slate-500 mb-1 uppercase tracking-wider">{isOpt ? "Contracts" : "Quantity"}</div>
              <input type="number" value={quantity} onChange={e => setQuantity(e.target.value)}
                step={isOpt ? "1" : "0.0001"} min="0"
                className="w-full bg-slate-800 border border-slate-600 text-xs text-slate-300 rounded px-2 py-1.5" />
            </div>
          </div>

          {isOpt && (
            <div className="grid grid-cols-2 gap-2">
              <div>
                <div className="text-[10px] text-slate-500 mb-1 uppercase tracking-wider">Intent</div>
                <select value={intent} onChange={e => setIntent(e.target.value as typeof intent)}
                  className="w-full bg-slate-800 border border-slate-600 text-xs text-slate-300 rounded px-2 py-1.5">
                  <option value="buy_to_open">BUY TO OPEN</option>
                  <option value="sell_to_open">SELL TO OPEN</option>
                  <option value="buy_to_close">BUY TO CLOSE</option>
                  <option value="sell_to_close">SELL TO CLOSE</option>
                </select>
              </div>
              <div>
                <div className="text-[10px] text-slate-500 mb-1 uppercase tracking-wider">Order Type</div>
                <select value={orderType} onChange={e => setOrderType(e.target.value as "market" | "limit")}
                  className="w-full bg-slate-800 border border-slate-600 text-xs text-slate-300 rounded px-2 py-1.5">
                  <option value="market">Market</option>
                  <option value="limit">Limit</option>
                </select>
              </div>
            </div>
          )}

          {!isOpt && (
            <div className="grid grid-cols-2 gap-2">
              <div>
                <div className="text-[10px] text-slate-500 mb-1 uppercase tracking-wider">Order Type</div>
                <select value={orderType} onChange={e => setOrderType(e.target.value as "market" | "limit")}
                  className="w-full bg-slate-800 border border-slate-600 text-xs text-slate-300 rounded px-2 py-1.5">
                  <option value="market">Market</option>
                  <option value="limit">Limit</option>
                </select>
              </div>
              <div>
                <div className="text-[10px] text-slate-500 mb-1 uppercase tracking-wider">Venue</div>
                <select value={venue} onChange={e => setVenue(e.target.value)}
                  className="w-full bg-slate-800 border border-slate-600 text-xs text-slate-300 rounded px-2 py-1.5">
                  <option value="alpaca">Alpaca Paper</option>
                  <option value="kraken">Kraken (legacy)</option>
                  <option value="ibkr">IBKR (legacy)</option>
                </select>
              </div>
            </div>
          )}

          {orderType === "limit" && (
            <div>
              <div className="text-[10px] text-slate-500 mb-1 uppercase tracking-wider">Limit Price ($)</div>
              <input type="number" value={limitPrice} onChange={e => setLimitPrice(e.target.value)}
                step="0.01" min="0"
                className="w-full bg-slate-800 border border-slate-600 text-xs text-slate-300 rounded px-2 py-1.5" />
            </div>
          )}

          {error && (
            <div className="text-xs text-red-400 bg-red-950/30 border border-red-800 rounded p-2">{error}</div>
          )}
          {result && (
            <div className="text-xs text-emerald-400 bg-emerald-950/30 border border-emerald-800 rounded p-2 space-y-1">
              <div className="flex items-center gap-1.5 font-bold"><ExternalLink size={11} /> Order placed</div>
              <div className="font-mono text-slate-400">ID: {result.order_id.slice(0, 8)}…</div>
              <div className="font-mono text-slate-400">Fill: {fmt$(result.fill_price)} | Fee: {fmt$(result.fee_usd)} | Mode: {result.mode}</div>
            </div>
          )}

          <button onClick={submit} disabled={submitting || !ticker.trim() || !quantity}
            className={clsx("w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg text-xs font-medium transition-colors",
              submitting ? "bg-slate-700 text-slate-500" : isOpt ? "bg-brand-700 hover:bg-brand-600 text-white" : "bg-emerald-700 hover:bg-emerald-600 text-white")}>
            <Radio size={12} className={submitting ? "animate-pulse" : ""} />
            {submitting ? "Submitting..." : isOpt ? "Submit Option Order" : "Submit Order"}
          </button>
        </div>
      </div>
    </div>
  );
}

function LineageDrawer({ lineage }: { lineage: SignalLineage }) {
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <BookOpen size={12} className="text-brand-400" />
        <span className="text-xs font-semibold text-brand-300">{lineage.strategy}</span>
        {lineage.strategy_desc && <span className="text-xs text-slate-500">— {lineage.strategy_desc}</span>}
        <div className="flex gap-1 ml-auto">
          {lineage.regimes.map(r => (
            <span key={r} className="text-[10px] px-1.5 py-0.5 rounded bg-brand-900/60 text-brand-300 border border-brand-700 font-mono">{r}</span>
          ))}
        </div>
      </div>

      {lineage.concepts.length > 0 && (
        <div>
          <div className="text-[10px] text-slate-500 uppercase tracking-wider mb-1.5">Derived Concepts ({lineage.concepts.length})</div>
          <div className="grid grid-cols-2 gap-1.5">
            {lineage.concepts.map((c, i) => (
              <div key={i} className="bg-slate-800 rounded p-2 border border-slate-700">
                <div className="flex items-center justify-between gap-1 mb-0.5">
                  <span className="text-[11px] font-semibold text-slate-200">{c.name}</span>
                  <span className={clsx("text-[9px] px-1 py-0.5 rounded font-mono",
                    c.difficulty === "hard" ? "bg-red-900/50 text-red-300" :
                    c.difficulty === "medium" ? "bg-brand-900/50 text-brand-300" :
                    "bg-slate-700 text-slate-400"
                  )}>{c.difficulty}</span>
                </div>
                {c.definition && <div className="text-[10px] text-slate-500 line-clamp-2">{c.definition}</div>}
                <div className="text-[9px] text-brand-500 mt-0.5">{c.category}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {lineage.formulas.length > 0 && (
        <div>
          <div className="text-[10px] text-slate-500 uppercase tracking-wider mb-1.5">Formulas ({lineage.formulas.length})</div>
          <div className="space-y-1">
            {lineage.formulas.map((f, i) => (
              <div key={i} className="flex items-start gap-2 bg-slate-800/60 rounded px-2 py-1.5 border border-slate-700/50">
                <span className="text-[10px] text-slate-400 font-semibold shrink-0">{f.name}</span>
                <code className="text-[10px] text-emerald-300 font-mono break-all">{f.expression}</code>
                {f.output && <span className="text-[9px] text-slate-500 shrink-0 ml-auto">→ {f.output}</span>}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}