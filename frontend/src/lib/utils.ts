export function fmt$  (v: number | null | undefined) { return v == null ? "—" : `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`; }
export function fmtPct(v: number) { return `${(v * 100).toFixed(2)}%`; }
export function fmtN  (v: number | null | undefined, d = 4) { return v == null ? "N/A" : v.toFixed(d); }

export function relTime(iso: string | null): string {
  if (!iso) return "never";
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (diff < 60)  return `${Math.floor(diff)}s ago`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  return `${Math.floor(diff / 3600)}h ago`;
}

export const LABEL_COLOR: Record<string, string> = {
  Concept:      "#6a84de",
  Strategy:     "#10b981",
  Regime:       "#4a63c8",
  Formula:      "#334a9e",
  Ticker:       "#ef4444",
  Category:     "#4a63c8",
  QuizQuestion: "#ef4444",
};
