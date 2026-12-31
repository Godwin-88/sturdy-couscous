/**
 * Navigation registry: every menu is a URL section, every level below it is a
 * path segment, so each view is addressable, shareable and survives back/forward.
 *
 *   /<section>                       overview
 *   /<section>/<subview>             a tab of that section
 *   /<section>/<subview>/<entity>    one item (order, contract, node, ...)
 *
 * Breadcrumbs and the sidebar are both built from this table.
 */
export type SectionGroup = "Trade" | "Analyse" | "Research" | "Markets" | "System";

export interface SubView {
  id: string;
  label: string;
}

export interface Section {
  id: string;
  label: string;
  /** First path segment (usually the id). */
  path: string;
  group: SectionGroup;
  /** Named second-level views, in display order; the first is the default. */
  subviews?: SubView[];
  /** Label for an entity segment when the page has not named it. */
  entityNoun?: string;
}

export const SECTIONS: Section[] = [
  { id: "dashboard", label: "Dashboard", path: "dashboard", group: "Trade" },
  {
    id: "orders", label: "Orders", path: "orders", group: "Trade", entityNoun: "Order",
    subviews: [
      { id: "all", label: "All orders" },
      { id: "suggested", label: "Suggested" },
      { id: "rejected", label: "Rejected" },
      { id: "fills", label: "Fills" },
    ],
  },
  { id: "options", label: "Options", path: "options", group: "Trade", entityNoun: "Contract" },
  { id: "crypto", label: "Crypto", path: "crypto", group: "Trade" },
  {
    id: "controls", label: "Trading Controls", path: "controls", group: "Trade", entityNoun: "Order",
    subviews: [
      { id: "overview", label: "Overview" },
      { id: "approvals", label: "Approvals" },
      { id: "orders", label: "Order audit" },
      { id: "strategies", label: "Strategies" },
      { id: "limits", label: "Risk limits" },
      { id: "settings", label: "Owner settings" },
      { id: "extremes", label: "Extremes & expiry" },
      { id: "agents", label: "Agent autonomy" },
    ],
  },
  {
    id: "risk", label: "Risk", path: "risk", group: "Analyse",
    subviews: [
      { id: "overview", label: "Overview" },
      { id: "options", label: "Options" },
      { id: "stress", label: "Stress" },
      { id: "rebalance", label: "Rebalance" },
      { id: "agents", label: "Agents" },
      { id: "parity", label: "Parity" },
    ],
  },
  {
    id: "backtest", label: "Backtest", path: "backtest", group: "Analyse",
    subviews: [
      { id: "run", label: "Run" },
      { id: "results", label: "Results" },
      { id: "optimize", label: "Optimize" },
      { id: "compare", label: "Compare" },
      { id: "ablation", label: "Ablation" },
      { id: "templates", label: "Templates" },
    ],
  },
  { id: "analytics", label: "Analytics", path: "analytics", group: "Analyse" },
  { id: "hypotheses", label: "Hypotheses", path: "hypothesis", group: "Analyse", entityNoun: "Hypothesis" },
  { id: "intelligence", label: "Intelligence", path: "intelligence", group: "Research" },
  {
    id: "graph", label: "KG Explorer", path: "graph", group: "Research", entityNoun: "Node",
    subviews: ["Concept", "Strategy", "Regime", "Formula", "Ticker", "Category", "QuizQuestion"].map(t => ({ id: t, label: t })),
  },
  {
    id: "dreamdex", label: "DreamDEX", path: "dreamdex", group: "Markets",
    subviews: [
      { id: "markets", label: "Markets" },
      { id: "candidates", label: "Candidates" },
      { id: "positions", label: "Positions" },
      { id: "fills", label: "Fills" },
    ],
  },
  {
    id: "defi", label: "DeFi", path: "defi", group: "Markets",
    subviews: [
      { id: "candidates", label: "Candidates" },
      { id: "sectors", label: "Sectors" },
      { id: "governor", label: "Governor" },
      { id: "evidence", label: "Evidence" },
    ],
  },
  {
    id: "credit", label: "Credit", path: "credit", group: "Markets",
    subviews: [
      { id: "fund", label: "Fund" },
      { id: "lending", label: "Lending" },
      { id: "evidence", label: "Evidence" },
    ],
  },
  {
    id: "settings", label: "Settings", path: "settings", group: "System",
    subviews: [
      { id: "overview", label: "Overview" },
      { id: "brokers", label: "Brokers" },
      { id: "ai", label: "AI models" },
      { id: "data", label: "Data" },
      { id: "chains", label: "Blockchains" },
      { id: "account", label: "Account" },
    ],
  },
];

export const GROUP_ORDER: SectionGroup[] = ["Trade", "Analyse", "Research", "Markets", "System"];

/** Old tab ids and paths still used by components and saved links. */
const ALIASES: Record<string, string> = { signals: "orders", kg: "graph", hypothesis: "hypotheses" };

export function sectionById(id: string): Section | undefined {
  const key = ALIASES[id] ?? id;
  return SECTIONS.find(s => s.id === key);
}

export function sectionByPath(segment: string | undefined): Section | undefined {
  if (!segment) return undefined;
  return SECTIONS.find(s => s.path === segment) ?? sectionById(segment);
}

/** URL of a section (or a level under it). Unknown ids fall back to the dashboard. */
export function sectionUrl(id: string, ...levels: (string | null | undefined)[]): string {
  const s = sectionById(id) ?? SECTIONS[0];
  const rest = levels.filter((x): x is string => !!x).map(encodeURIComponent);
  return "/" + [s.path, ...rest].join("/");
}

export function subviewLabel(section: Section, id: string): string | undefined {
  return section.subviews?.find(v => v.id === id)?.label;
}
