import { useCallback } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import type { Asset, Figure } from "@/lib/api";
import { locate, sectionUrl } from "@/lib/nav";

/** Everything the page shows is in its address: filters, order, columns, chosen names. */
export const FIGURES: { id: Figure | "dollar_volume"; label: string; short: string; unit: "%" | "$" | "" | "$M"; what: string }[] = [
  { id: "price", label: "Price", short: "Price", unit: "$", what: "The last trade, or the last close when there is none" },
  { id: "day", label: "Last session", short: "Session", unit: "%", what: "Change over the last finished session" },
  { id: "month", label: "1 month", short: "1M", unit: "%", what: "Return with dividends over 21 sessions" },
  { id: "quarter", label: "3 months", short: "3M", unit: "%", what: "Return with dividends over 63 sessions" },
  { id: "year", label: "1 year", short: "1Y", unit: "%", what: "Return with dividends over 252 sessions" },
  { id: "from_high", label: "Below the year's high", short: "From high", unit: "%", what: "Last close against the highest close of the year" },
  { id: "volatility", label: "Volatility", short: "Volatility", unit: "%", what: "Of the last 60 daily returns, per year" },
  { id: "drawdown", label: "Worst fall", short: "Worst fall", unit: "%", what: "Largest fall from a high within the last year" },
  { id: "beta", label: "Beta to SPY", short: "Beta", unit: "", what: "How much it moves when SPY moves 1%" },
  { id: "dollar_volume", label: "Traded a day", short: "Traded a day", unit: "$M", what: "Median of the last 20 days" },
];
export const FIG = Object.fromEntries(FIGURES.map(f => [f.id, f])) as Record<Figure | "dollar_volume", (typeof FIGURES)[number]>;

export const COLUMN_SETS = {
  overview: { label: "Overview", columns: ["day", "year", "dollar_volume"] },
  performance: { label: "Performance", columns: ["month", "quarter", "year", "from_high"] },
  risk: { label: "Risk", columns: ["volatility", "drawdown", "beta", "dollar_volume"] },
  signals: { label: "Signals", columns: ["month", "volatility"] },
} as const satisfies Record<string, { label: string; columns: readonly (Figure | "dollar_volume")[] }>;
export type ColumnSet = keyof typeof COLUMN_SETS;

export const RANGE = /^(min|max)_([a-z_]+)$/;
/** What is typed in the filter box ↔ what the server gets. */
export const scale = (unit: string) => (unit === "%" ? 0.01 : unit === "$M" ? 1e6 : 1);

export const pct = (v: number | null | undefined, digits = 1) => (v === null || v === undefined ? "" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v * 100).toFixed(digits)}%`);
export const money = (v: number | null | undefined) => (v === null || v === undefined ? "" : `$${v.toLocaleString("en-US", v >= 1 ? { minimumFractionDigits: 2, maximumFractionDigits: 2 } : { maximumSignificantDigits: 4 })}`);
export const volume = (v: number | null | undefined) => (v === null || v === undefined ? "" : v >= 1e9 ? `$${(v / 1e9).toFixed(1)}B` : v >= 1e6 ? `$${(v / 1e6).toFixed(1)}M` : `$${Math.round(v / 1e3).toLocaleString("en-US")}K`);
export function show(id: Figure | "dollar_volume", v: number | null) {
  const f = FIG[id];
  if (v === null || v === undefined) return "";
  if (id === "dollar_volume") return volume(v);
  if (id === "volatility") return `${(v * 100).toFixed(1)}%`;
  return f.unit === "%" ? pct(v) : f.unit === "$" ? money(v) : v.toFixed(2);
}
export const KIND: Record<Asset["class"], string> = { stock: "Stock", fund: "Fund", crypto: "Crypto" };

export function useAssetQuery() {
  const { search } = useLocation();
  const navigate = useNavigate();
  const params = new URLSearchParams(search);
  const set = useCallback((change: Record<string, string | null>, replace = false) => {
    const p = new URLSearchParams(window.location.search);
    for (const [k, v] of Object.entries(change)) if (v) p.set(k, v); else p.delete(k);
    // From another market's page the choice leads back to the list.
    navigate({ pathname: locate(window.location.pathname)?.place.section === "assets" ? window.location.pathname : sectionUrl("assets"), search: p.toString() }, { replace });
  }, [navigate]);
  /** Opens a level and keeps the filters. */
  const go = useCallback((...levels: string[]) => navigate({ pathname: sectionUrl("assets", ...levels), search: window.location.search }), [navigate]);
  const picked = (params.get("pick") ?? "").split(",").filter(Boolean);
  const pick = (s: string) => set({ pick: (picked.includes(s) ? picked.filter(x => x !== s) : [...picked, s]).join(",") }, true);
  /** Only what the server knows; the page's own settings stay here. */
  const asked = new URLSearchParams([...params].filter(([k]) => !["pick", "cols"].includes(k)));
  return { params, set, go, picked, pick, asked };
}
