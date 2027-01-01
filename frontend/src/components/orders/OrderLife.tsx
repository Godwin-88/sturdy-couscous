import clsx from "clsx";
import type { TradingOrderHistory } from "@/lib/api";
import { at, CHECK, num, stateOf } from "./OrderView";

type Step = NonNullable<TradingOrderHistory["steps"]>[number];
type Deciding = NonNullable<TradingOrderHistory["deciding"]>;
const NAME: Record<string, string> = { comparison: "Compared with the broker", quotes: "Got the price", market_data: "Loaded prices and volumes", gate: "Risk check", approval: "Your approval", broker: "Sent to the broker", fill: "Booked the fill" };
const ms = (v: number | null) => (v == null ? "" : v < 1000 ? `${Math.max(1, Math.round(v))} ms` : v < 90_000 ? `${(v / 1000).toFixed(1)} s` : v < 5_400_000 ? `${Math.round(v / 60_000)} min` : `${(v / 3_600_000).toFixed(1)} h`);
const share = (v: number) => `${(100 * v).toFixed(Math.abs(v) < 0.01 ? 2 : 1)}%`;

/** "14.1% where 10.0% is allowed" */
export function against(d: Deciding): string {
  if (d.value == null || d.limit == null || !d.unit) return d.detail;
  const f = (v: number) => d.unit === "share" ? share(v) : d.unit === "USD" ? `$${num(v, 0)}` : d.unit === "s" ? `${num(Math.max(0, v), 1)} s` : d.unit === "bp" ? `${num(v, 1)} bp` : `${num(v, 2)} ${d.unit}`;
  return `${f(d.value)} where ${f(d.limit)} is allowed`;
}

/** The figure that decided a step. */
function decided(s: Step, d: TradingOrderHistory["deciding"]): string | null {
  const b = s.body as { price?: number; price_age_s?: number; price_source?: string; filled_qty?: number; state?: string; broker?: string };
  if (s.name === "gate") return d ? `${CHECK(d.name)}: ${against(d)}` : s.reason;
  if (s.name === "broker") return s.reason ?? (b.state ? stateOf(b.state).label : null);
  if (s.name === "fill" && b.filled_qty != null) return `${num(b.filled_qty)} filled`;
  return s.outcome === "ok" ? null : s.reason;
}

/** Each step of an order as a bar on one line of time; a refused order ends at the check that refused it. */
export function OrderLife({ of }: { of: TradingOrderHistory }) {
  const steps = of.steps ?? [], d = of.deciding, refused = of.order.state === "risk_rejected";
  if (!steps.length) return <p className="text-slate-300">{refused && d ? <>It ended at the risk check. {CHECK(d.name)}: <strong className="font-medium text-red-400">{against(d)}</strong>.</> : "The time of each step is not on record for this order."}</p>;
  // Waiting for a person or for the market is not work: a new line of time starts after each pause of 10 seconds.
  const runs: Step[][] = [];
  let end = -Infinity;
  for (const s of steps) { const t = +new Date(s.at); if (t - end > 10_000) runs.push([]); runs[runs.length - 1].push(s); end = Math.max(end, t + (s.duration_ms ?? 0)); }
  const from = (r: Step[]) => +new Date(r[0].at), to = (r: Step[]) => Math.max(...r.map(s => +new Date(s.at) + (s.duration_ms ?? 0)));
  const longest = Math.max(1, ...runs.map(r => to(r) - from(r)));
  const gate = steps.find(s => s.name === "gate"), age = gate?.body.price_age_s as number | undefined, price = gate?.body.price as number | undefined;
  return (
    <div>
      {price != null && <p className="mb-2 text-slate-300">Decided at a price of {num(price, 4)}{age != null && `, ${ms(Math.max(0, age) * 1000)} old`}.</p>}
      <ol>{runs.map((r, i) => <li key={i}>
        {i > 0 && <p className="border-b border-slate-800 py-2 text-slate-400">{ms(from(r) - to(runs[i - 1]))} passed</p>}
        <ol>{r.map((s, j) => { const bad = s.outcome !== "ok", why = decided(s, d); return (
          <li key={j} className="border-b border-slate-800 py-2">
            <div className="flex items-baseline justify-between gap-3"><span className={bad ? "text-red-300" : "text-slate-100"}>{NAME[s.name] ?? s.name.replace(/_/g, " ")}{refused && s.name === "gate" && ": ended here"}</span><span className="tabular-nums text-slate-400">{ms(s.duration_ms)}</span></div>
            <div className="mt-1 h-1.5" aria-hidden="true"><div className={clsx("h-1.5 rounded", bad ? "bg-red-400" : "bg-brand-500")} style={{ marginLeft: `${Math.min(99, 100 * (+new Date(s.at) - from(r)) / longest)}%`, width: `max(2px, ${100 * (s.duration_ms ?? 0) / longest}%)` }} /></div>
            {why && <p className={clsx("mt-1 break-words", bad ? "text-red-300" : "text-slate-300")}>{why}</p>}
          </li>); })}</ol></li>)}</ol>
      <p className="mt-2 text-xs text-slate-400">Started {at(steps[0].at)}. Bars show when each step ran and for how long.{d?.passed ? " The risk check names the limit that came closest." : ""}</p>
    </div>
  );
}
