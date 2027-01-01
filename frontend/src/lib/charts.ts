import { API_BASE } from "@/lib/api";

export type RangeId = "1D" | "5D" | "1M" | "3M" | "6M" | "1Y" | "5Y" | "MAX";
export type SourceId = "auto" | "yahoo" | "kraken" | "alpaca";
export type ViewId = "auto" | "growth" | "actual" | "scaled" | "delta" | "gamma" | "theta" | "vega";

export interface ChartType {
  id: string; code: string; name: string; group: string; hint: string;
  min: number; max: number; ranges: RangeId[]; sources: string[]; size?: string; views?: ViewId[]; missing?: string;
}
export interface Source {
  id: string; name: string; about: string; why_not: string | null;
  fields?: { id: string; name: string }[];
  codes?: { id: string; name: string }[];
}
export interface Catalog { max_panels: number; types: ChartType[]; sources: Source[]; ranges: RangeId[] }

export interface Panel {
  id: string; type: string; symbols: string[]; linked: boolean; range: RangeId; source: SourceId; view: ViewId; size?: number;
}
export interface PageContext { symbol: string; range: RangeId; source: SourceId }
export interface WorkspaceData { id: string; name: string; panels: Panel[]; context: PageContext; updated_at: string }

export interface Bar { t: string; o: number; h: number; l: number; c: number; v: number; open?: boolean }
export interface Pane { title: string; unit: string; base: number | null; series: { name: string; i: number; y: (number | null)[] }[] }
type Num = number | null;
export type ChartData = { type: string; symbols: string[]; range: RangeId | null } & (
  | { status: "unavailable"; reason: string }
  | ({ status: "ok"; as_of: string; source: string; note?: string | null } & (
      | { kind: "time"; t: string[]; panes: Pane[]; area?: boolean }
      | { kind: "ohlc"; style: "bars" | "candles"; bars: Bar[]; uneven?: boolean; size?: number }
      | { kind: "renko"; size: number; bricks: { t: string; lo: number; hi: number; up: boolean }[] }
      | { kind: "pnf"; size: number; columns: { t: string; lo: number; hi: number; up: boolean }[] }
      | { kind: "profile"; step: number; rows: { p: number; v: number; up: number }[]; poc: number; lo: number; hi: number; last: number }
      | { kind: "tpo"; step: number; rows: { p: number; s: string }[]; poc: number; lo: number; hi: number; last: number; ib_low: number; ib_high: number; session: string }
      | { kind: "footprint"; step: number; first: number; rows: number; cols: { t: string; o: number; c: number; delta: number; cells: { r: number; sell: number; buy: number }[] }[] }
      | { kind: "depth"; bids: { p: number; q: number }[]; asks: { p: number; q: number }[] }
      | { kind: "curve"; x: "term" | "strike"; unit: string; what?: string; lines: { name: string; date: string; points: [number, number][] }[] }
      | { kind: "matrix"; scale: "sequential" | "diverging"; unit?: string; columns: string[]; rows: { name: string; date?: string; cells: Num[] }[] }
      | { kind: "months"; rows: { y: number; m: number; r: number }[] }
      | { kind: "rotation"; benchmark: string; tails: { name: string; points: { x: number; y: number }[] }[] }
      | { kind: "breadth"; t: string[]; adv: number[]; dec: number[]; line: number[] }
      | { kind: "scatter"; points: { name: string; vol: number; ret: number }[] }
      | { kind: "treemap"; items: { name: string; v: number; r: Num; short: boolean }[] }
      | { kind: "bridge"; steps: { name: string; v: number; total?: boolean }[] }
      | { kind: "limits"; items: { name: string; used: Num; limit: Num }[] }
    ))
);
export type Drawn = Extract<ChartData, { status: "ok" }>;

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`${API_BASE}/charts${path}`, { ...init, headers: { "Content-Type": "application/json" } });
  if (!r.ok) {
    const d = await r.json().then(b => b?.detail).catch(() => null);
    const first = Array.isArray(d) ? String(d[0]?.msg ?? "").replace(/^Value error, /, "") : d;
    throw new Error(typeof first === "string" && first ? first : `The server answered ${r.status}.`);
  }
  return r.json();
}

const body = (w: Pick<WorkspaceData, "name" | "panels" | "context">) => JSON.stringify({ name: w.name, panels: w.panels, context: w.context });
let catalogOnce: Promise<Catalog> | null = null;

export const chartsApi = {
  /** Connections change under Settings, so the page asks again on each visit; calls at the same time share one answer. */
  catalog: () => {
    catalogOnce ??= call<Catalog>("/catalog").finally(() => setTimeout(() => { catalogOnce = null; }, 5000));
    return catalogOnce;
  },
  data: (query: string, signal: AbortSignal) => call<ChartData>(`/data?${query}`, { signal }),
  list: () => call<WorkspaceData[]>("/workspaces"),
  create: (w: Pick<WorkspaceData, "name" | "panels" | "context">) => call<WorkspaceData>("/workspaces", { method: "POST", body: body(w) }),
  save: (w: WorkspaceData) => call<WorkspaceData>(`/workspaces/${encodeURIComponent(w.id)}`, { method: "PUT", body: body(w) }),
  remove: (id: string) => call<unknown>(`/workspaces/${encodeURIComponent(id)}`, { method: "DELETE" }),
};

// ── Lines: [source:]CODE[@field] ─────────────────────────────────────────────

export interface LineSpec { source: string; code: string; field: string }
export function parseLine(s: string): LineSpec {
  const m = /^(?:([a-z]+):)?([^@]*)(?:@([a-z]+))?$/.exec(s.trim());
  return { source: m?.[1] ?? "", code: m?.[2] ?? s, field: m?.[3] ?? "" };
}
export const writeLine = (l: LineSpec) => (l.source ? `${l.source}:` : "") + l.code + (l.field ? `@${l.field}` : "");
const OCC = /^([A-Z]{1,6}\d?)(\d{2})(\d{2})(\d{2})([CP])(\d{8})$/;
const FIRST = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** An option contract as people write it: SPY 720C 29 Jan 27. Null for anything else. */
export function contractName(code: string): { under: string; leg: string; expiry: string; full: string; call: boolean; strike: number } | null {
  const m = OCC.exec(code); if (!m) return null;
  const strike = Number(m[6]) / 1000, leg = `${strike}${m[5]}`, expiry = `${Number(m[4])} ${FIRST[Number(m[3]) - 1]} ${m[2]}`;
  return { under: m[1], leg, expiry, full: `${m[1]} ${leg} ${expiry}`, call: m[5] === "C", strike };
}
export const sayLine = (s: string) => { const l = parseLine(s); return (contractName(l.code)?.full ?? l.code) + (l.field ? ` ${l.field === "iv" ? "implied volatility" : l.field}` : ""); };
export const isPriceSource = (s: string) => ["", "auto", "yahoo", "kraken", "alpaca"].includes(s);

const ORDER: RangeId[] = ["1D", "5D", "1M", "3M", "6M", "1Y", "5Y", "MAX"];
/** The wanted period, or the closest one this chart can show. */
export function fitRange(t: ChartType, want: RangeId): RangeId {
  if (!t.ranges.length || t.ranges.includes(want)) return want;
  const at = ORDER.indexOf(want);
  return [...t.ranges].sort((a, b) => Math.abs(ORDER.indexOf(a) - at) - Math.abs(ORDER.indexOf(b) - at))[0];
}

/** What a chart really shows: a linked one takes the page's symbol for its first line, and its period and source. */
export function effective(p: Panel, t: ChartType, page: PageContext) {
  let symbols = p.symbols;
  if (p.linked && t.max > 0) {
    const first = parseLine(p.symbols[0] ?? page.symbol);
    if (isPriceSource(first.source)) {
      const lead = writeLine({ source: "", code: page.symbol, field: first.field });
      symbols = [lead, ...p.symbols.slice(1).filter(s => s !== lead)];
    }
  }
  return { symbols, range: fitRange(t, p.linked ? page.range : p.range), source: p.linked ? page.source : p.source };
}

export function queryFor(p: Panel, t: ChartType, page: PageContext): string {
  const e = effective(p, t, page);
  const q = new URLSearchParams({ type: p.type, symbols: e.symbols.join(","), range: e.range, source: e.source, view: p.view });
  if (p.size && t.size) q.set("size", String(p.size));
  return q.toString();
}

const BASKET = ["TLT", "GLD", "BTC-USD"];
const isCrypto = (s: string) => /^[A-Z0-9]{2,8}-(USD|EUR|GBP)$/.test(s);
/** A new chart that shows something at once. */
export function newPanel(t: ChartType, page: PageContext, symbols: string[] = [], range?: RangeId, source?: SourceId): Panel {
  const live = t.sources.length === 1 && t.sources[0] === "kraken";
  let sy = symbols.length ? symbols : t.max > 0 ? [page.symbol] : [];
  let linked = !symbols.length && !range && !source;
  if (t.id === "rotation" && !symbols.length) { sy = ["SPY", "XLK", "XLE", "XLF", "XLV", "XLI"]; linked = false; }
  else if (live && !symbols.length && !isCrypto(page.symbol)) { sy = ["BTC-USD"]; linked = false; }
  else for (const s of BASKET) if (sy.length < Math.min(t.max, t.max > 2 ? 4 : t.min) && sy.length > 0 && !symbols.length && !sy.includes(s)) sy.push(s);
  return { id: `p${Math.random().toString(36).slice(2, 9)}`, type: t.id, symbols: sy.slice(0, t.max || 0), linked,
    range: fitRange(t, range ?? page.range), source: source ?? page.source, view: "auto" };
}

/** A workspace that another page asks for: its name in the menu and its first charts. `about`: "options" for the options of a name; contracts come as a list. */
export function focusFor(focus: string, about: string | null): { name: string; layout: Pick<WorkspaceData, "panels" | "context"> } {
  const codes = [...new Set(focus.trim().toUpperCase().split(",").filter(Boolean))].slice(0, 4), legs = codes.map(contractName);
  if (legs.length && legs.every(Boolean)) {
    const l = legs.map(x => x!), same = l.every(x => x.expiry === l[0].expiry);
    const name = same ? `${l[0].under} ${l.map(x => x.leg).join(" ")} ${l[0].expiry}` : `${l[0].under} ${l.map(x => `${x.leg} ${x.expiry}`).join(", ")}`;
    return { name: name.slice(0, 60), layout: { context: { symbol: l[0].under, range: "6M", source: "auto" }, panels: ["", "iv", "delta", "gamma", "theta", "vega"].map((field, i) =>
      ({ id: `p${i + 1}`, type: codes.length > 1 ? "compare" : "line", symbols: codes.map(code => writeLine({ source: "option", code, field })), linked: true, range: "6M", source: "auto", view: codes.length > 1 ? "actual" : "auto" })) } };
  }
  const symbol = codes[0] ?? "";
  if (about === "options") return { name: `${symbol} options`, layout: { context: { symbol, range: "1Y", source: "auto" }, panels: ([["skew", "auto"], ["vol-surface", "auto"], ["greeks-strike", "delta"], ["greeks-strike", "gamma"], ["greeks-strike", "theta"], ["greeks-strike", "vega"]] as [string, ViewId][])
    .map(([type, view], i) => ({ id: `p${i + 1}`, type, symbols: [symbol], linked: true, range: "1Y", source: "auto", view })) } };
  return { name: symbol, layout: focusOn(symbol) };
}

/** The first charts of a workspace about one name: its price, against the market, its falls, where it traded, its months, and its options or its order book. */
function focusOn(symbol: string): Pick<WorkspaceData, "panels" | "context"> {
  const coin = isCrypto(symbol), beside = coin ? (symbol === "BTC-USD" ? "ETH-USD" : "BTC-USD") : symbol === "SPY" ? "QQQ" : "SPY";
  const one = (type: string, more: Partial<Panel> = {}): Panel => ({ id: type.replace(/\W/g, "").slice(0, 12), type, symbols: [symbol], linked: true, range: "1Y", source: "auto", view: "auto", ...more });
  return { context: { symbol, range: "1Y", source: "auto" },
    panels: [one("candles"), one("compare", { symbols: [symbol, beside] }), one("drawdown"), one("volume-profile"), one("months", { linked: false, range: "5Y" }), one(coin ? "depth" : "skew")] };
}

/** "AAPL GPC 1Y", "kraken BTC-USD GP", "SPY TLT COMP 5Y", or just "AAPL". */
export function readCommand(text: string, cat: Catalog): { type?: ChartType; symbols: string[]; range?: RangeId; source?: SourceId } {
  const out: ReturnType<typeof readCommand> = { symbols: [] };
  for (const raw of text.trim().split(/[\s,]+/).filter(Boolean)) {
    const up = raw.toUpperCase();
    const type = cat.types.find(t => t.code === up);
    if (type && !out.type) { out.type = type; continue; }
    if (cat.ranges.includes(up as RangeId)) { out.range = up as RangeId; continue; }
    if (["YAHOO", "KRAKEN", "ALPACA"].includes(up)) { out.source = up.toLowerCase() as SourceId; continue; }
    const at = raw.lastIndexOf(":");
    const [code, field] = raw.slice(at + 1).split("@");
    out.symbols.push(writeLine({ source: at > 0 ? raw.slice(0, at).toLowerCase() : "", code: code.toUpperCase(), field: (field ?? "").toLowerCase() }));
  }
  return out;
}

// ── Numbers and times ────────────────────────────────────────────────────────

export function num(x: number | null | undefined, digits?: number): string {
  if (x == null || !Number.isFinite(x)) return "–";
  if (Object.is(x, -0) || Math.abs(x) < 1e-12) x = 0;
  const a = Math.abs(x);
  const d = digits ?? (a >= 1000 ? 0 : a >= 100 ? 1 : a >= 1 ? 2 : a >= 0.01 ? 4 : a === 0 ? 0 : 6);
  return x.toLocaleString("en-US", { minimumFractionDigits: Math.min(d, 4), maximumFractionDigits: d }).replace("-", "−");
}
export const pct = (x: number | null | undefined, d = 1) => (x == null ? "–" : `${x > 0 ? "+" : ""}${num(100 * x, d)}%`);
export const big = (x: number) => (Math.abs(x) >= 1e9 ? `${num(x / 1e9, 1)}B` : Math.abs(x) >= 1e6 ? `${num(x / 1e6, 1)}M` : Math.abs(x) >= 1e3 ? `${num(x / 1e3, 1)}K` : num(x));

const MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** Times are shown as the market wrote them (its own clock), not in the reader's zone. */
export function when(t: string, style: "full" | "day" | "month" | "time" = "full"): string {
  const [y, m, d] = t.slice(0, 10).split("-").map(Number);
  const clock = t.length > 10 ? t.slice(11, 16) : "";
  if (style === "time") return clock || `${d} ${MONTH[m - 1]}`;
  if (style === "month") return `${MONTH[m - 1]} ${String(y).slice(2)}`;
  if (style === "day") return `${d} ${MONTH[m - 1]}`;
  return `${d} ${MONTH[m - 1]} ${y}${clock ? ` ${clock}` : ""}`;
}
/** How old the last figure is. A daily figure has only a date. */
export function age(t: string): string {
  if (t.length <= 10) return when(t);
  const s = (Date.now() - new Date(t).getTime()) / 1000;
  return s < 90 ? "just now" : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 129600 ? `${Math.round(s / 3600)} h ago` : when(t);
}
