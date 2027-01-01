import OpenInWorkspace from "@/components/workspace/OpenInWorkspace";
import { useEffect, useState } from "react";
import { apiFetch, type OptionContractRow } from "@/lib/api";
import { LineChart } from "./LineChart";
import { expiryName, strikeName } from "./query";

type Cone = [number, number, number, number, number];   // lowest, 25%, 50%, 75%, highest
interface Row { sessions: number; past: number; cone: Cone | null; implied: number | null; forecast: number | null; band50: [number, number] | null; band90: [number, number] | null; method: string | null; why: string | null }
interface Verdict { says: "dear" | "cheap" | "nothing to do" | null; why: string | null; place?: number; days?: number; source?: string; implied?: number; forecast?: number }
interface Ahead { title: string; day: string; at: string | null; estimated: boolean; implied_move: number | null; why: string | null; past: { n: number; median?: number; low?: number; high?: number } }
interface Premium { ticker: string; day: string; rows: Row[]; index30: number | null; no_implied: string | null; verdict: Verdict; market: Verdict | null; event: Ahead | null }

const METHOD: Record<string, string> = { "range+implied": "daily ranges and the VIX", range: "daily ranges", garch: "GARCH on closes", ewma: "a fading average of closes" };
const p1 = (v?: number | null) => (v == null ? "–" : `${(100 * v).toFixed(1)}%`);
const LEAD: Record<string, string> = { dear: "Options are dear", cheap: "Options are cheap", "nothing to do": "Options are priced as usual" };

/** What options charge, beside what we expect and what the name has done (plan SR2). */
export function PremiumView({ name }: { name: string }) {
  const [d, setD] = useState<Premium | null>(null), [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let on = true; setD(null); setErr(null);
    apiFetch<Premium>(`/signals/vol-premium/${encodeURIComponent(name)}`).then(x => on && setD(x)).catch(e => on && setErr(e instanceof Error ? e.message : "not available"));
    return () => { on = false; };
  }, [name]);
  if (err) return <p className="px-4 pt-4 text-sm text-slate-300">No volatility forecast for {name}: {err}</p>;
  if (!d) return <p className="px-4 pt-4 text-sm text-slate-400" role="status">Working out the volatility of {name}…</p>;
  const v = d.verdict, y = (f: (r: Row) => number | null | undefined) => d.rows.map(r => { const a = f(r); return a == null ? null : 100 * a; });
  const why = [...new Set(d.rows.flatMap(r => (r.band90 ? [] : r.why ? [r.why] : [])))][0];
  return (
    <section className="space-y-4 border-b border-slate-700 px-4 py-4 text-sm" aria-label={`Implied against expected volatility of ${name}`}>
      <div className="space-y-1">
        <h3 className="text-base font-semibold text-slate-100">{v.says ? LEAD[v.says] : "Dear or cheap: not known yet"}</h3>
        <p className="max-w-3xl text-slate-300">{v.says ? <>For the next month they imply {p1(v.implied)} a year; we expect {p1(v.forecast)}. The ratio was lower on {Math.round(100 * v.place!)}% of the last {v.days} days ({v.source}).
          {v.says === "dear" && " Selling them still loses most in a crash."}</> : <>{v.why}.</>}
          {d.event && <> Results {d.event.estimated ? "are expected" : "come"} on {expiryName(d.event.day)}: {d.event.implied_move != null ? `options expect a move of ${p1(d.event.implied_move)}` : d.event.why}{d.event.past.n ? `; the last ${d.event.past.n} moved it ${p1(d.event.past.median)} in the middle case, ${p1(d.event.past.high)} at most` : ""}.</>}
          {d.market?.says && <> For the whole market (SPY): {d.market.says}, {Math.round(100 * d.market.place!)}%.</>}</p>
      </div>
      <LineChart x={d.rows.map(r => r.sessions)} rest={21} height={240} fmt={a => `${a.toFixed(1)}%`} fmtX={a => `${Math.round(a)} sessions`} label={`Volatility of ${name} by horizon`}
        band={{ lo: y(r => r.band90?.[0]), hi: y(r => r.band90?.[1]), dots: true }}
        lines={[{ name: "We expect", y: y(r => r.forecast), hue: 0 }, { name: "Options imply", y: y(r => r.implied), hue: 1 }, { name: "Past", y: y(r => r.past), hue: 2, dash: true }].filter(l => l.y.some(a => a !== null))} />
      <div className="overflow-x-auto"><table className="w-full min-w-[34rem] text-left tabular-nums">
        <thead className="text-slate-400"><tr>{["Sessions ahead", "We expect", "9 in 10 times within", "Options imply", "Last as many days", "Middle half of two years"].map(h => <th key={h} className="py-1.5 pr-3 font-normal">{h}</th>)}</tr></thead>
        <tbody className="text-slate-100">{d.rows.map(r => <tr key={r.sessions} className="border-t border-slate-700"><td className="py-1.5">{r.sessions}</td><td>{p1(r.forecast)}</td>
          <td>{r.band90 ? `${p1(r.band90[0])} to ${p1(r.band90[1])}` : "–"}</td><td>{p1(r.implied)}</td><td>{p1(r.past)}</td><td>{r.cone ? `${p1(r.cone[1])} to ${p1(r.cone[3])}` : "–"}</td></tr>)}</tbody></table></div>
      <p className="text-xs text-slate-400">Prices to {d.day}. Forecast from {METHOD[d.rows[1]?.method ?? ""] ?? "past prices"}{why ? ` (${why}; no band then)` : ""}.
        {d.index30 != null && ` Our own 30-day index from ${name} options: ${p1(d.index30)}.`}{d.no_implied && ` No implied volatility now: ${d.no_implied}.`}</p>
    </section>
  );
}

/** The volatility each strike implies: one point per strike, from the side that is out of the money and trades. */
export function Volatility({ rows, spot, name }: { rows: OptionContractRow[]; spot: number | null; name: string }) {
  const used = spot ? rows.filter(r => !r.problem && r.implied_volatility && (r.contract_type === "call") === Number(r.strike_price) >= spot && Math.abs(Number(r.strike_price) / spot - 1) <= 0.35)
    .sort((a, b) => Number(a.strike_price) - Number(b.strike_price)) : [];
  if (!spot || used.length < 4) return <p className="px-4 py-6 text-sm text-slate-300">Too few strikes have a usable quote on both sides now. Outside market hours this is normal.</p>;
  const x = used.map(r => Number(r.strike_price)), pct = (v?: number | null) => (v ? 100 * v : null);
  const at = (k: number) => used.reduce((b, r) => (Math.abs(Number(r.strike_price) - k) < Math.abs(Number(b.strike_price) - k) ? r : b));
  const mid = pct(at(spot).implied_volatility)!, low = pct(at(spot * 0.9).implied_volatility)!, high = pct(at(spot * 1.1).implied_volatility)!;
  return (
    <div className="space-y-4 px-4 py-4 text-sm">
      <OpenInWorkspace symbol={name} about="options" text="Skew, surface and Greeks in the workspace" className="text-brand-400 hover:underline" />
      <p className="text-slate-300">At today’s price, {name} options imply {mid.toFixed(1)}% a year, about {(mid / Math.sqrt(252)).toFixed(1)}% on an ordinary day.
        {x[0] <= spot * 0.91 && x[x.length - 1] >= spot * 1.09 && ` Strikes 10% lower imply ${low.toFixed(1)}%, 10% higher ${high.toFixed(1)}%: ${low > high + 0.5 ? "protection against a fall costs more than a bet on a rise" : high > low + 0.5 ? "a bet on a rise costs more than protection against a fall" : "both sides cost about the same"}.`}</p>
      <LineChart x={x} lines={[{ name: "Volatility", y: used.map(r => pct(r.implied_volatility)), hue: 0 }]} band={{ lo: used.map(r => pct(r.iv_bid)), hi: used.map(r => pct(r.iv_ask)) }}
        marks={[{ x: spot, label: `Now ${spot.toFixed(2)}` }]} fmt={v => `${v.toFixed(1)}%`} fmtX={strikeName} rest={spot} height={360} label={`Implied volatility by strike for ${name}`} />
      <p className="text-xs text-slate-400">The line is the volatility at the midpoint; each bar runs from the bid to the ask, so a long bar says little. Puts below today’s price, calls above it. Our own calculation, with the Treasury rate and the dividends of each expiry.</p>
    </div>
  );
}
