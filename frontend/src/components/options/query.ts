import { useCallback } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { locate, sectionUrl } from "@/lib/nav";

/** One contract in the position being built; below 0 it is sold. */
export interface Leg { symbol: string; quantity: number }
export interface Occ { underlying: string; expiry: string; right: "call" | "put"; strike: number }

const OCC = /^([A-Z.]{1,6}\d?)(\d{2})(\d{2})(\d{2})([CP])(\d{8})$/;
export function parseOcc(symbol: string): Occ | null {
  const m = OCC.exec(symbol.toUpperCase());
  return m && { underlying: m[1], expiry: `20${m[2]}-${m[3]}-${m[4]}`, right: m[5] === "C" ? "call" : "put", strike: Number(m[6]) / 1000 };
}
const day = (iso: string) => new Date(`${iso}T12:00:00Z`);
export const expiryName = (iso: string) => day(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "2-digit", timeZone: "UTC" });
export const daysTo = (iso: string) => Math.max(0, Math.round((day(iso).getTime() - day(new Date().toLocaleDateString("en-CA", { timeZone: "America/New_York" })).getTime()) / 864e5));
export const strikeName = (k: number) => String(+k.toFixed(3));
export const occName = (o: Occ) => `${strikeName(o.strike)} ${o.right}`;

const MAX = 1000;
export const readLegs = (s: string | null): Leg[] => (s ?? "").split(",").flatMap(x => {
  const [symbol, n] = x.split(":"), quantity = Math.trunc(Number(n));
  return parseOcc(symbol ?? "") && quantity && Math.abs(quantity) <= MAX ? [{ symbol: symbol.toUpperCase(), quantity }] : [];
}).slice(0, 4);
export const writeLegs = (l: Leg[]) => l.map(x => `${x.symbol}:${x.quantity}`).join(",");

const gcd = (a: number, b: number): number => (b ? gcd(b, a % b) : a);
/** How many times the smallest version of the position is held. */
export const sets = (l: Leg[]) => l.reduce((a, x) => gcd(a, Math.abs(x.quantity)), 0) || 1;

/** Address of the workspace with a position in it. The chat, the ideas and the regime card all use it. */
export function positionUrl(legs: Leg[]): string {
  const o = legs.length ? parseOcc(legs[0].symbol) : null;
  if (!o) return sectionUrl("options");
  return `${sectionUrl("options", o.underlying, "chain")}?${new URLSearchParams({ expiry: o.expiry, legs: writeLegs(legs) })}`;
}
/** Legs as the agent writes them. */
export const fromAgent = (legs: { symbol?: string; side?: string; contracts?: number }[]): Leg[] =>
  legs.flatMap(l => (l.symbol ? [{ symbol: l.symbol, quantity: (l.contracts ?? 1) * (l.side?.startsWith("sell") ? -1 : 1) }] : []));

export const VIEWS = [{ id: "chain", label: "Chain" }, { id: "greeks", label: "Greeks" }, { id: "volatility", label: "Volatility" }, { id: "ideas", label: "Ideas" }, { id: "hedge", label: "Holdings and hedge" }] as const;
export type View = (typeof VIEWS)[number]["id"];

export function useOptions() {
  const { pathname, search } = useLocation();
  const navigate = useNavigate();
  const params = new URLSearchParams(search), levels = locate(pathname)?.levels ?? [];
  const name = levels[0]?.toUpperCase(), view = (VIEWS.some(v => v.id === levels[1]) ? levels[1] : "chain") as View;
  const legs = readLegs(params.get("legs"));
  const set = useCallback((change: Record<string, string | null>, replace = false) => {
    const p = new URLSearchParams(window.location.search);
    for (const [k, v] of Object.entries(change)) if (v) p.set(k, v); else p.delete(k);
    navigate({ search: p.toString() }, { replace });
  }, [navigate]);
  const setLegs = (l: Leg[]) => set({ legs: writeLegs(l) || null }, legs.length > 0);
  /** One more bought (+1) or sold (−1); a leg at zero goes away. */
  const add = (symbol: string, n: 1 | -1) => {
    const at = legs.find(l => l.symbol === symbol);
    if (at) setLegs(legs.map(l => (l === at ? { ...l, quantity: l.quantity + n } : l)).filter(l => l.quantity));
    else if (legs.length < 4) setLegs([...legs, { symbol, quantity: n }]);
  };
  const go = (v: View) => navigate({ pathname: sectionUrl("options", name, v), search });
  const open = (n: string) => navigate(sectionUrl("options", n, view));
  return { name, view, level: levels[1], legs, expiry: params.get("expiry") ?? undefined, params, set, setLegs, add, go, open };
}
export type Opt = ReturnType<typeof useOptions>;

export const field = "h-9 rounded-lg border border-slate-600 bg-slate-950 px-3 text-sm text-slate-100";
export const button = "h-9 rounded-lg border border-slate-600 px-3 text-sm text-slate-100 hover:bg-slate-800 disabled:opacity-50";
export const primary = "h-9 rounded-lg bg-brand-600 px-4 text-sm font-medium text-white hover:bg-brand-500 disabled:opacity-50";
export const usd = (v: number, digits = 0) => `${v < 0 ? "−" : ""}$${Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
export const signed = (v: number, digits: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
