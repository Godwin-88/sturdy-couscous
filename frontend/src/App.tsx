import { useState, useRef, useEffect } from "react";
import { Navigate, useNavigate, useLocation, Link } from "react-router-dom";
import clsx from "clsx";
import {
  Terminal, Search, Lightbulb, Zap, Shield, Edit3, ChevronDown, ChevronUp,
} from "lucide-react";

import { MarketState, MarketStateCard } from "@/components/MarketState";
import DaysPage from "@/components/results/DaysPage";
import PerformancePage, { BookCard } from "@/components/results/PerformancePage";
import GraphCanvas         from "@/components/GraphCanvas";
import OrdersPage          from "@/components/orders/OrdersPage";
import PortfoliosPage      from "@/components/portfolios/PortfoliosPage";
import BacktestsPage       from "@/components/backtest/BacktestsPage";
import LivePage            from "@/components/backtest/LivePage";
import ContradictionsPanel from "@/components/ContradictionsPanel";
import BookPage            from "@/components/book/BookPage";
import RiskPage            from "@/components/book/RiskPage";
import OverridesPage       from "@/components/protect/OverridesPage";
import OthersPage          from "@/components/OthersPage";
import LearningPage          from "@/components/LearningPage";
import CasesPage           from "@/components/CasesPage";
import NewsPage from "@/components/NewsPage";
import TeamPage            from "@/components/TeamPage";
import CryptoPanel from "@/components/CryptoPanel";
import DreamDEXPanel from "@/components/DreamDEXPanel";
import DefiWorkspace from "@/components/DefiWorkspace";
import CreditWorkspace from "@/components/credit/CreditWorkspace";
import OptionsPage        from "@/components/options/OptionsPage";
import OptionPnlPanel     from "@/components/OptionPnlPanel";
import AnalyticsPanel     from "@/components/AnalyticsPanel";
import ContextMenu, { type ContextMenuSeries } from "@/components/ContextMenu";
import HypothesisBoard     from "@/components/HypothesisBoard";
import CypherConsole       from "@/components/CypherConsole";
import KGEditModal         from "@/components/KGEditModal";
import ContradictionManager from "@/components/ContradictionManager";
import SimulateModal       from "@/components/SimulateModal";
import SignalLineageModal  from "@/components/SignalLineageModal";
import RecommendationsPanel from "@/components/RecommendationsPanel";
import ScreenChat from "@/components/ScreenChat";
import SettingsPanel from "@/components/SettingsPanel";
import TradingControls from "@/components/TradingControls";
import Breadcrumbs from "@/components/nav/Breadcrumbs";
import Sidebar from "@/components/nav/Sidebar";
import ErrorBoundary from "@/components/ErrorBoundary";
import Today from "@/components/Today";
import PlannedPage from "@/components/PlannedPage";
import BackupsPage from "@/components/BackupsPage";
import { AssetsFrame, AssetsPage } from "@/components/AssetsPage";
import { AlarmsPage, CyclesPage, PricesPage, HealthPage } from "@/components/OperatePages";
import Workspace from "@/components/workspace/Workspace";
import { locate, redirectFor, sectionUrl } from "@/lib/nav";
import { researchApi, hypothesisApi } from "@/lib/api";
import { getScreenContext } from "@/lib/screenContext";
import { registerWebMCPTools, unregisterWebMCPTools } from "@/webmcp/tools";

/** Screen ids the global chat and screen context already use. */
const SCREEN_ID: Record<string, string> = {
  orders: "signals", hypotheses: "hypothesis", holdings: "dashboard", account: "dashboard", optionpnl: "options", workspace: "analytics",
};

export default function App() {
  const navigate = useNavigate();
  const location = useLocation();
  const appRef = useRef<HTMLDivElement>(null);

  // ── Theme (midnight default, persisted via localStorage "ga-theme") ──
  const [lightMode, setLightMode] = useState(() => {
    try { return localStorage.getItem("ga-theme") === "light"; } catch { return false; }
  });
  const toggleTheme = () => {
    const next = !lightMode;
    setLightMode(next);
    if (next) document.documentElement.dataset.theme = "light";
    else delete document.documentElement.dataset.theme;
    try { localStorage.setItem("ga-theme", next ? "light" : "midnight"); } catch { /* ignore */ }
  };

  const [menuOpen, setMenuOpen] = useState(false);

  // The URL is the navigation state: /<menu>/<place>/<item>.
  const section = locate(location.pathname)?.place.section ?? "dashboard";
  const currentScreen = SCREEN_ID[section] ?? section;

  const handleCreateHypothesis = (series: ContextMenuSeries) => {
    navigate(`/research/experiments/new?series=${encodeURIComponent(series.id)}&ticker=${encodeURIComponent(series.ticker)}`);
  };

  const handlePinToHypothesis = (series: ContextMenuSeries) => {
    const hypId = prompt("Enter hypothesis ID to pin this evidence to:");
    if (!hypId) return;
    hypothesisApi.attachEvidence(hypId, {
      evidence_type: "chart",
      tier: "diagnostic",
      series_id: series.id,
      label: `Pinned: ${series.name}`,
      data: { series },
    }).then(() => alert("Evidence pinned!")).catch(() => alert("Failed to pin evidence"));
  };

  // Components drill across sections with onNavigate("risk"), onNavigate("signals"), ...
  const handleOpNav = (tab: string) => navigate(sectionUrl(tab));

  // Analytics carries the current options-chain selection when present, so the
  // menu link stays anchored on the same underlying/expiry.
  const analyticsUrl = () => {
    const ctx = getScreenContext("options");
    if (!ctx?.underlying) return "/research/market";
    const p = new URLSearchParams({ series: `px:${ctx.underlying}:Close` });
    p.set("underlying", ctx.underlying);
    if (ctx.expiration) p.set("expiration", ctx.expiration);
    if (ctx.contract_type) p.set("contract_type", ctx.contract_type);
    if (ctx.strike != null) p.set("strike", String(ctx.strike));
    return `/research/market?${p.toString()}`;
  };

  // WebMCP tool registration — once on mount, unregister on unmount.
  useEffect(() => {
    registerWebMCPTools();
    return () => unregisterWebMCPTools();
  }, []);

  return (
    <div ref={appRef} className="flex h-screen bg-slate-950 overflow-hidden">
      <ContextMenu
        containerRef={appRef}
        onCreateHypothesis={handleCreateHypothesis}
        onPinToHypothesis={handlePinToHypothesis}
        onAnalyze={(series) => {
          navigate(`/research/market?series=${encodeURIComponent(series.id)}&start=${series.startDate || ""}&end=${series.endDate || ""}`);
        }}
      />

      <Sidebar light={lightMode} onTheme={toggleTheme} marketUrl={analyticsUrl} open={menuOpen} onClose={() => setMenuOpen(false)} />

      <main className="flex-1 min-w-0 overflow-hidden flex flex-col">
        <Breadcrumbs onMenu={() => setMenuOpen(true)} />
        <div className="flex-1 min-h-0"><ErrorBoundary key={location.pathname.split("/").slice(0, 3).join("/")} name="This page"><Page onNavigate={handleOpNav} /></ErrorBoundary></div>
      </main>

      {/* Global Financial Engineer chat — screen-aware, right slide-over. WebMCP agent-activity trace
          lives inside it too, so there is ONE assistant (no second bot). */}
      <ScreenChat screen={currentScreen} small={section === "workspace"} />
    </div>
  );
}

/** The page at the current address; an address from before the eight menus is sent on. */
function Page({ onNavigate }: { onNavigate: (tab: string) => void }) {
  const { pathname, search } = useLocation();
  const spot = locate(pathname);
  if (!spot) {
    const to = redirectFor(pathname);
    return to ? <Navigate to={to + search} replace /> : <NotFound />;
  }
  if (spot.place.planned) return <PlannedPage place={spot.place} />;
  const scroll = (page: JSX.Element) => <div className="h-full overflow-y-auto">{page}</div>;
  switch (spot.place.section) {
    case "dashboard":    return spot.rest.length ? <NotFound /> : <Today overview={<DashboardTab />} />;
    case "workspace":    return <Workspace />;
    case "holdings":     return <BookPage key="holdings" section="holdings" />;
    case "agentwork":    return <TeamPage />;
    case "account":      return scroll(<PerformancePage />);
    case "optionpnl":    return scroll(<div className="p-4"><OptionPnlPanel /></div>);
    case "cycles":       return <CyclesPage />;
    case "prices":       return <PricesPage />;
    case "assets":       return <AssetsPage />;
    case "health":       return <HealthPage />;
    case "alarms":       return <AlarmsPage />;
    case "backups":      return <BackupsPage />;
    case "orders":       return <OrdersPage />;
    case "portfolios":   return <PortfoliosPage />;
    case "options":      return <OptionsPage />;
    case "crypto":       return <AssetsFrame><CryptoPanel /></AssetsFrame>;
    case "controls":     return <TradingControls />;
    case "risk":         return <RiskPage />;
    case "cases":        return <CasesPage />;
    case "days":         return <DaysPage />;
    case "backtest":     return <BacktestsPage />;
    case "live":         return <LivePage />;
    case "overrides":    return <OverridesPage />;
    case "others":       return <OthersPage />;
    case "learning":     return <LearningPage />;
    case "marketstate":  return scroll(<MarketState />);
    case "analytics":    return scroll(<div className="p-3"><AnalyticsPanel /></div>);
    case "hypotheses":   return scroll(<div className="p-3"><HypothesisBoard key={spot.rest[0] === "new" ? "new" : "board"} initialMode={spot.rest[0] === "new" ? "create" : undefined} /></div>);
    case "intelligence": return scroll(<NewsPage />);
    case "graph":        return <GraphTab />;
    case "dreamdex":     return <AssetsFrame><DreamDEXPanel /></AssetsFrame>;
    case "defi":         return scroll(<DefiWorkspace />);
    case "credit":       return scroll(<CreditWorkspace />);
    case "settings":     return scroll(<SettingsPanel />);
    default:             return <NotFound />;
  }
}

function NotFound() {
  return (
    <div className="h-full flex flex-col items-center justify-center gap-2 text-sm text-slate-300" data-testid="not-found">
      <div>This page does not exist.</div>
      <Link to="/today" className="text-brand-400 hover:underline">Go to Today</Link>
    </div>
  );
}

/** Below the answer on Today: the market's state and the account. */
function DashboardTab() {
  return (
    <div className="grid gap-4 xl:grid-cols-[340px_minmax(0,1fr)]">
      <div className="space-y-4"><ErrorBoundary name="The market state"><MarketStateCard /></ErrorBoundary><ErrorBoundary name="Contradictions"><ContradictionsPanel /></ErrorBoundary></div>
      <div className="space-y-4 min-w-0"><ErrorBoundary name="The book"><BookCard /></ErrorBoundary></div>
    </div>
  );
}

// ═══════════════════════════════════════════════════════════════════════════════
//  KG Explorer Tab — with embedded Cypher Console + 5 interactive modals
// ═══════════════════════════════════════════════════════════════════════════════
function GraphTab() {
  const [summary, setSummary] = useState<{ total_nodes: number; total_edges: number; by_label: Record<string, number>; formula_coverage_pct: number; orphaned_nodes: number; strategies_without_concepts: number } | null>(null);
  const [gaps, setGaps] = useState<{ orphaned_nodes: { labels: string[]; name: string; cnt: number }[]; uncovered_strategies: { name: string; asset_class: string }[]; sparse_regimes: { regime: string; strategy_count: number }[] } | null>(null);
  const [importance, setImportance] = useState<{ name: string; centrality: number }[]>([]);
  const [loading, setLoading] = useState(true);
  const [graphKey, setGraphKey] = useState(0);

  // Modal/panel state
  const [showConsole, setShowConsole] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [contraOpen, setContraOpen] = useState(false);
  const [simOpen, setSimOpen] = useState(false);
  const [lineageOpen, setLineageOpen] = useState(false);
  const [recsOpen, setRecsOpen] = useState(false);

  useEffect(() => {
    Promise.all([
      researchApi.graphSummary(),
      researchApi.graphGaps(),
      researchApi.graphImportance("degree", 10),
    ]).then(([s, g, i]) => {
      setSummary(s as typeof summary);
      setGaps(g as typeof gaps);
      setImportance(i);
    }).catch(() => null).finally(() => setLoading(false));
  }, []);

  const refreshGraph = () => setGraphKey(k => k + 1);

  const actions = [
    { icon: <Terminal size={14} />, label: "Query",    onClick: () => setShowConsole(!showConsole), active: showConsole, color: "text-emerald-400" },
    { icon: <Edit3 size={14} />,    label: "Edit",     onClick: () => setEditOpen(true),             active: false,        color: "text-brand-400" },
    { icon: <Zap size={14} />,      label: "Simulate", onClick: () => setSimOpen(true),              active: false,        color: "text-brand-400" },
    { icon: <Search size={14} />,   label: "Lineage",  onClick: () => setLineageOpen(true),          active: false,        color: "text-brand-400" },
    { icon: <Shield size={14} />,   label: "Conflicts",onClick: () => setContraOpen(true),           active: false,        color: "text-red-400" },
    { icon: <Lightbulb size={14} />,label: "Fix KG",   onClick: () => setRecsOpen(true),             active: false,        color: "text-brand-400" },
  ];

  return (
    <>
      <div className="h-full flex flex-col">
        <div className="flex-1 flex gap-3 p-3 min-h-0">
          {/* Left sidebar — KG Summary + action buttons */}
          <div className="w-72 shrink-0 flex flex-col gap-3 overflow-y-auto">
            {/* KG Summary */}
            <div className="rounded-xl border border-slate-700 bg-slate-900 p-3 space-y-2">
              <div className="text-[10px] text-slate-500 uppercase tracking-wider font-semibold">KG Summary</div>
              {loading ? (
                <div className="text-xs text-slate-500 animate-pulse">Loading...</div>
              ) : summary ? (
                <div className="grid grid-cols-2 gap-2">
                  <StatBox label="Nodes" value={String(summary.total_nodes)} />
                  <StatBox label="Edges" value={String(summary.total_edges)} />
                  <StatBox label="Coverage" value={`${(summary.formula_coverage_pct * 100).toFixed(0)}%`} />
                  <StatBox label="Orphans" value={String(summary.orphaned_nodes)} color="text-brand-400" />
                </div>
              ) : null}
              {summary && Object.keys(summary.by_label).length > 0 && (
                <div className="space-y-1 pt-1 border-t border-slate-700">
                  {Object.entries(summary.by_label).sort((a, b) => b[1] - a[1]).map(([label, count]) => (
                    <div key={label} className="flex justify-between text-xs font-mono">
                      <span className="text-slate-400">{label}</span>
                      <span className="text-slate-200">{count}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Action buttons */}
            <div className="rounded-xl border border-slate-700 bg-slate-900 p-3 space-y-2">
              <div className="text-[10px] text-slate-500 uppercase tracking-wider font-semibold">Actions</div>
              <div className="grid grid-cols-2 gap-1.5">
                {actions.map(a => (
                  <button key={a.label} onClick={a.onClick}
                    className={clsx(
                      "flex items-center gap-1.5 px-2.5 py-2 rounded-lg text-xs font-mono transition-colors border",
                      a.active
                        ? "bg-emerald-600/20 border-emerald-500/30 text-emerald-400"
                        : "bg-slate-800 border-slate-700 text-slate-400 hover:text-slate-200 hover:bg-slate-700"
                    )}>
                    {a.icon}
                    {a.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Gaps */}
            {gaps && (gaps.uncovered_strategies.length > 0 || gaps.sparse_regimes.length > 0) && (
              <div className="rounded-xl border border-brand-800/50 bg-brand-950/20 p-3 space-y-2">
                <div className="text-[10px] text-brand-400 uppercase tracking-wider font-semibold">⚠ Gaps</div>
                {gaps.uncovered_strategies.length > 0 && <div className="text-xs text-brand-300">{gaps.uncovered_strategies.length} strategies without concepts</div>}
                {gaps.sparse_regimes.length > 0 && <div className="text-xs text-brand-300">{gaps.sparse_regimes.length} regimes with {'<'}2 strategies</div>}
              </div>
            )}

            {/* Top concepts */}
            {importance.length > 0 && (
              <div className="rounded-xl border border-slate-700 bg-slate-900 p-3 space-y-2">
                <div className="text-[10px] text-slate-500 uppercase tracking-wider font-semibold">Top Concepts</div>
                {importance.slice(0, 8).map((c, i) => (
                  <div key={c.name} className="flex items-center gap-2 text-xs font-mono">
                    <span className="text-slate-600 w-4">{i + 1}.</span>
                    <span className="text-slate-300 flex-1 truncate">{c.name}</span>
                    <span className="text-brand-400">{c.centrality}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Graph Canvas */}
          <div className="flex-1 min-h-0" key={graphKey} data-series-id="kg-explorer" data-series-name="KG Explorer" data-series-source="neo4j">
            <GraphCanvas />
          </div>
        </div>

        {/* Cypher Console — collapsible bottom drawer */}
        {showConsole && (
          <div className="h-1/2 border-t border-slate-700 shrink-0 flex flex-col bg-slate-900">
            <button onClick={() => setShowConsole(false)}
              className="flex items-center gap-1 px-3 py-1 text-[10px] text-slate-500 hover:text-slate-300 bg-slate-800 border-b border-slate-700">
              <ChevronDown size={12} /> Close Console
            </button>
            <div className="flex-1 min-h-0 overflow-hidden">
              <CypherConsole />
            </div>
          </div>
        )}
        {!showConsole && (
          <button onClick={() => setShowConsole(true)}
            className="flex items-center justify-center gap-1 py-1 text-[10px] text-slate-500 hover:text-slate-300 bg-slate-900 border-t border-slate-800">
            <ChevronUp size={12} /> Open Cypher Console
          </button>
        )}
      </div>

      {/* Modals */}
      <KGEditModal open={editOpen} onClose={() => setEditOpen(false)} onSuccess={refreshGraph} />
      <ContradictionManager open={contraOpen} onClose={() => setContraOpen(false)} />
      <SimulateModal open={simOpen} onClose={() => setSimOpen(false)} />
      <SignalLineageModal open={lineageOpen} onClose={() => setLineageOpen(false)} />
      <RecommendationsPanel open={recsOpen} onClose={() => setRecsOpen(false)} />
    </>
  );
}

function StatBox({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <div className="bg-slate-800 rounded-lg p-2 text-center border border-slate-700">
      <div className="text-[10px] text-slate-500 uppercase">{label}</div>
      <div className={`text-sm font-bold font-mono ${color ?? "text-slate-100"}`}>{value}</div>
    </div>
  );
}

