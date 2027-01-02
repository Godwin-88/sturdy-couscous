/**
 * Navigation registry: eight menus, the places inside them, and the page each place shows.
 *
 *   /<menu>/<place>                      the list
 *   /<menu>/<place>/<item>               one item, beside its list
 *   /<menu>/<place>/<item>/<edit>        what can be changed about it
 *
 * A *section* is a page component with its own named subviews; a *place* puts a section (or one
 * subview of it) under a menu. Components speak of sections (`useDrillDown("controls")`,
 * `sectionUrl("controls", "approvals", id)`); only this table knows the addresses.
 * The sidebar, the breadcrumbs and the redirects from old addresses are built from it.
 */
export interface SubView {
  id: string;
  label: string;
}

export interface Section {
  id: string;
  label: string;
  /** Named views, in display order; the first is the default. */
  subviews?: SubView[];
  /** Label for an entity segment when the page has not named it. */
  entityNoun?: string;
}

export const SECTIONS: Section[] = [
  { id: "dashboard", label: "Today" },
  { id: "workspace", label: "Workspace", entityNoun: "Chart" },
  { id: "holdings", label: "Holdings", entityNoun: "Holding" },
  { id: "agentwork", label: "Agents", entityNoun: "Agent" },
  { id: "account", label: "Performance" },
  { id: "optionpnl", label: "Option income" },
  { id: "live", label: "Live against backtest", entityNoun: "Day" },
  { id: "cycles", label: "Cycles", entityNoun: "Steps" },
  { id: "prices", label: "Prices", entityNoun: "Price" },
  { id: "assets", label: "Assets", entityNoun: "Asset" },
  { id: "health", label: "Health", entityNoun: "Cause" },
  { id: "alarms", label: "Alarms", entityNoun: "Alarm" },
  { id: "backups", label: "Backups" },
  { id: "planned", label: "Planned" },
  { id: "days", label: "Days" },
  {
    id: "orders", label: "Orders", entityNoun: "Order",
    subviews: [
      { id: "all", label: "All" },
      { id: "open", label: "Open" },
      { id: "fills", label: "Filled" },
      { id: "rejected", label: "Refused" },
      { id: "suggested", label: "Signals" },
    ],
  },
  { id: "options", label: "Options", entityNoun: "Contract" },
  { id: "crypto", label: "Crypto" },
  {
    id: "controls", label: "Trading Controls", entityNoun: "Order",
    subviews: [
      { id: "overview", label: "Overview" },
      { id: "approvals", label: "Approvals" },
      { id: "orders", label: "Order audit" },
      { id: "strategies", label: "Strategies" },
      { id: "limits", label: "Risk limits" },
      { id: "settings", label: "Owner settings" },
      { id: "agents", label: "Agent autonomy" },
    ],
  },
  {
    id: "risk", label: "Risk", entityNoun: "Holding",
    subviews: [{ id: "moves", label: "Large moves" }, { id: "options", label: "Options" }, { id: "tails", label: "Large days" }, { id: "plan", label: "Plan" }, { id: "record", label: "Track record" }],
  },
  { id: "portfolios", label: "Portfolios", entityNoun: "Portfolio" },
  { id: "cases", label: "Cases", entityNoun: "Case" },
  {
    id: "backtest", label: "Backtests", entityNoun: "Test",
  },
  { id: "overrides", label: "Overrides", entityNoun: "Decision" },
  { id: "others", label: "Others" },
  { id: "learning", label: "Learning" },
  { id: "marketstate", label: "Market state", subviews: [{ id: "history", label: "History" }, { id: "model", label: "Model" }] },
  { id: "analytics", label: "Analytics" },
  { id: "hypotheses", label: "Ideas", entityNoun: "Idea" },
  {
    id: "intelligence", label: "News", entityNoun: "Item",
    subviews: [
      { id: "stories", label: "Stories" },
      { id: "names", label: "Names" },
      { id: "calendar", label: "Calendar" },
      { id: "regimes", label: "Regimes" },
      { id: "feeds", label: "Feeds" },
    ],
  },
  {
    id: "graph", label: "KG Explorer", entityNoun: "Node",
    subviews: ["Concept", "Strategy", "Regime", "Formula", "Ticker", "Category", "QuizQuestion"].map(t => ({ id: t, label: t })),
  },
  {
    id: "dreamdex", label: "DreamDEX",
    subviews: [
      { id: "markets", label: "Open now" },
      { id: "record", label: "Track record" },
      { id: "fills", label: "At the exchange" },
    ],
  },
  {
    id: "defi", label: "DeFi",
    subviews: [
      { id: "candidates", label: "Candidates" },
      { id: "sectors", label: "Sectors" },
      { id: "governor", label: "Governor" },
      { id: "evidence", label: "Evidence" },
    ],
  },
  {
    id: "credit", label: "Credit",
    subviews: [
      { id: "fund", label: "Fund" },
      { id: "lending", label: "Lending" },
      { id: "evidence", label: "Evidence" },
    ],
  },
  {
    id: "settings", label: "Settings",
    subviews: [
      { id: "overview", label: "Overview" },
      { id: "brokers", label: "Brokers" },
      { id: "ai", label: "AI models" },
      { id: "data", label: "Data" },
      { id: "alerts", label: "Alarms" },
      { id: "chains", label: "Blockchains" },
      { id: "account", label: "Performance" },
    ],
  },
];

export interface Place {
  menu: string;
  path: string;
  label: string;
  section: string;
  /** The subview this place is; without it the place is the whole section. */
  sub?: string;
  /** Reached from another place, which stays marked in the menu; it has no entry of its own. */
  under?: string;
  /** Heading inside the menu, for places that belong together. */
  heading?: string;
  /** Not built yet: what it will answer and the step of the plan that brings it. */
  planned?: { answers: string; step: string; meanwhile?: { label: string; to: string } };
}

export interface Menu {
  id: string;
  label: string;
  /** The question this menu answers. */
  asks: string;
}

export const MENUS: Menu[] = [
  { id: "today", label: "Today", asks: "Do I need to do anything?" },
  { id: "workspace", label: "Workspace", asks: "What do the charts say?" },
  { id: "invest", label: "Invest", asks: "What do I own, and what should I buy or sell?" },
  { id: "protect", label: "Protect", asks: "How much can I lose, and what stops it?" },
  { id: "research", label: "Research", asks: "What works, and how do we know?" },
  { id: "results", label: "Results", asks: "Am I making money, and why?" },
  { id: "operate", label: "Operate", asks: "Is the platform working?" },
  { id: "settings", label: "Settings", asks: "What is connected, and what may it do?" },
];

const planned = (menu: string, id: string, label: string, p: Place["planned"], heading?: string): Place =>
  ({ menu, path: `${menu}/${id}`, label, section: "planned", sub: id, planned: p, heading });

export const PLACES: Place[] = [
  { menu: "today", path: "today", label: "Today", section: "dashboard" },
  { menu: "workspace", path: "workspace", label: "Workspace", section: "workspace" },

  { menu: "invest", path: "invest/approvals", label: "Approvals", section: "controls", sub: "approvals" },
  { menu: "invest", path: "invest/assets", label: "Assets", section: "assets" },
  { menu: "invest", path: "invest/portfolios", label: "Portfolios", section: "portfolios" },
  { menu: "invest", path: "invest/holdings", label: "Holdings", section: "holdings" },
  { menu: "invest", path: "invest/orders", label: "Orders", section: "orders" },
  { menu: "invest", path: "invest/options", label: "Options", section: "options" },
  { menu: "invest", path: "invest/crypto", label: "Crypto signals", section: "crypto", under: "invest/assets" },
  { menu: "invest", path: "invest/events", label: "Event contracts", section: "dreamdex", under: "invest/assets" },
  { menu: "invest", path: "invest/defi", label: "DeFi", section: "defi", heading: "More markets" },
  { menu: "invest", path: "invest/credit", label: "Credit", section: "credit", heading: "More markets" },

  { menu: "protect", path: "protect/risk", label: "Risk", section: "risk" },
  { menu: "protect", path: "protect/limits", label: "Limits", section: "controls", sub: "limits" },
  { menu: "protect", path: "protect/checks", label: "Order checks", section: "controls", sub: "orders" },
  { menu: "protect", path: "protect/switch", label: "Trading switch", section: "controls", sub: "overview" },
  { menu: "protect", path: "protect/overrides", label: "Overrides", section: "overrides" },

  { menu: "research", path: "research/signals", label: "Signals", section: "controls", sub: "strategies" },
  { menu: "research", path: "research/backtests", label: "Backtests", section: "backtest" },
  { menu: "research", path: "research/state", label: "Market state", section: "marketstate" },
  { menu: "research", path: "research/market", label: "Market", section: "analytics" },
  { menu: "research", path: "research/news", label: "News", section: "intelligence" },
  { menu: "research", path: "research/ideas", label: "Ideas", section: "hypotheses" },
  { menu: "research", path: "research/learning", label: "Learning", section: "learning" },
  { menu: "research", path: "research/graph", label: "Knowledge graph", section: "graph" },

  { menu: "results", path: "results/account", label: "Performance", section: "account" },
  { menu: "results", path: "results/options", label: "Option income", section: "optionpnl" },
  { menu: "results", path: "results/days", label: "Days", section: "days" },
  { menu: "results", path: "results/live", label: "Live against backtest", section: "live" },

  { menu: "operate", path: "operate/health", label: "Health", section: "health" },
  { menu: "operate", path: "operate/alarms", label: "Alarms", section: "alarms" },
  { menu: "operate", path: "operate/cases", label: "Cases", section: "cases" },
  { menu: "operate", path: "operate/cycles", label: "Cycles", section: "cycles" },
  { menu: "operate", path: "operate/prices", label: "Prices", section: "prices" },
  { menu: "operate", path: "operate/backups", label: "Backups", section: "backups" },
  { menu: "operate", path: "operate/agents", label: "Agents", section: "agentwork" },

  { menu: "settings", path: "settings/connections", label: "Connections", section: "settings" },
  { menu: "settings", path: "settings/agents", label: "Agent rights", section: "controls", sub: "agents" },
  { menu: "settings", path: "settings/preferences", label: "Preferences", section: "controls", sub: "settings" },
  { menu: "settings", path: "settings/account", label: "Account", section: "settings", sub: "account" },
  { menu: "settings", path: "settings/others", label: "Others", section: "others" },
];

/** Names of sections still used by components and saved links. */
const ALIASES: Record<string, string> = { signals: "orders", kg: "graph", hypothesis: "hypotheses", today: "dashboard" };

export function sectionById(id: string): Section | undefined {
  const key = ALIASES[id] ?? id;
  return SECTIONS.find(s => s.id === key);
}

export const menuPlaces = (menu: string) => PLACES.filter(p => p.menu === menu && !p.under);
export const menuUrl = (menu: string) => "/" + menuPlaces(menu)[0].path;

const segments = (pathname: string) => pathname.split("/").filter(Boolean).map(s => {
  try { return decodeURIComponent(s); } catch { return s; }
});

export interface Spot {
  place: Place;
  /** Segments below the place. */
  rest: string[];
  /** Levels as the section counts them: [subview, entity, ...]. */
  levels: string[];
}

/** The place an address belongs to: the longest one that matches. */
export function locate(pathname: string): Spot | undefined {
  const segs = segments(pathname);
  let best: Place | undefined;
  for (const p of PLACES) {
    const ps = p.path.split("/");
    if (ps.length <= segs.length && ps.every((x, i) => x === segs[i]) && p.path.length > (best?.path.length ?? 0)) best = p;
  }
  if (!best) return undefined;
  const rest = segs.slice(best.path.split("/").length);
  return { place: best, rest, levels: best.sub && !best.planned ? [best.sub, ...rest] : rest };
}

/** Address of a section, or of a level under it. Unknown ids lead to Today. */
export function sectionUrl(id: string, ...levels: (string | null | undefined)[]): string {
  const section = sectionById(id)?.id ?? "dashboard";
  const lv = levels.filter((x): x is string => !!x);
  const exact = PLACES.find(p => p.section === section && !!p.sub && p.sub === lv[0]);
  const whole = PLACES.find(p => p.section === section && !p.sub);
  const place = exact ?? whole ?? PLACES.find(p => p.section === section)!;
  const rest = exact ? lv.slice(1) : whole ? lv : [];
  return "/" + [place.path, ...rest.map(encodeURIComponent)].join("/");
}

/** First segments of addresses before the eight menus; they keep working. */
const OLD = new Set(["dashboard", "orders", "signals", "options", "crypto", "controls", "risk", "backtest", "analytics", "hypothesis",
  "hypotheses", "intelligence", "graph", "kg", "dreamdex", "defi", "credit", "settings"]);

/** Pages that went into another one. */
const MOVED: Record<string, string> = { "protect/exposure": "/protect/risk/moves", "protect/scenarios": "/protect/risk/moves", "operate/engine": "/operate/health", "backtest/run": "/research/backtests/new", "backtest/results": "/research/backtests", "backtest/optimize": "/research/backtests", "backtest/compare": "/research/backtests", "backtest/ablation": "/research/backtests", "backtest/templates": "/research/backtests", "risk/options": "/protect/risk", "risk/overview": "/protect/risk",
  "risk/stress": "/protect/risk/moves", "risk/rebalance": "/invest/portfolios", "risk/agents": "/operate/agents", "risk/parity": "/operate/health" };

/** Where an address without a place leads: a menu to its first place, an old address to its new one. */
export function redirectFor(pathname: string): string | undefined {
  const [first, ...rest] = segments(pathname);
  if (!first) return "/today";
  if (first === "research" && rest[0] === "experiments") return sectionUrl("hypotheses", ...rest.slice(1));
  if (MOVED[`${first}/${rest[0]}`]) return MOVED[`${first}/${rest[0]}`];
  if (rest.length === 0 && MENUS.some(m => m.id === first)) return menuUrl(first);
  return OLD.has(first) ? sectionUrl(first, ...rest) : undefined;
}

export function subviewLabel(section: Section, id: string): string | undefined {
  return section.subviews?.find(v => v.id === id)?.label;
}
