import { Term } from "@/components/info/Info";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { apiFetch } from "@/lib/api";
import { usePolling } from "@/hooks/usePolling";
import { sectionUrl } from "@/lib/nav";
import { useSubview } from "@/hooks/useDrillDown";
import { parts } from "@/components/workspace/ChartView";

const { lin, T, INK, DIM, FOOT, BG } = parts;
type Name = "calm" | "nervous" | "crisis";
interface Day { session: string; p: Partial<Record<Name, number>>; state: string }
interface Model { year: number; first_day: string; last_day: string; choice: { states: number; scores: (number | null)[] } | null; states: { name: string; volatility: number; stays: number; correlation: number; credit_fall: number }[] }
interface State { now: Day | null; why: string | null; days: Day[]; model: Model | null }

const NAMES: Name[] = ["calm", "nervous", "crisis"];
const FILL: Record<Name, string> = { calm: "var(--chart-1)", nervous: "var(--chart-4)", crisis: "var(--chart-5)" };
const MEANS: Record<Name, string> = { calm: "Small daily moves", nervous: "Larger moves, for two or three weeks", crisis: "Very large moves, everything falls together" };
const RANGES = [[126, "6 months"], [504, "2 years"], [2520, "10 years"]] as const;
const pct = (v?: number) => (v === undefined ? "–" : v > 0 && v < 0.005 ? "under 1%" : v > 0.995 && v < 1 ? "over 99%" : `${Math.round(100 * v)}%`);
const date = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const load = (days: number) => () => apiFetch<State>(`/signals/market-state?days=${days}`);

function Bar({ p }: { p: Day["p"] }) {
  return (
    <div className="flex h-3 gap-[2px]" role="img" aria-label={NAMES.map(n => `${n} ${pct(p[n] ?? 0)}`).join(", ")}>
      {NAMES.map(n => (p[n] ?? 0) > 0.002 && <div key={n} style={{ width: `${100 * (p[n] ?? 0)}%`, background: FILL[n] }} className="min-w-[3px] first:rounded-l last:rounded-r" />)}
    </div>
  );
}

function Numbers({ p }: { p: Day["p"] }) {
  return (
    <dl className="grid grid-cols-3 gap-2 text-sm">
      {NAMES.map(n => <div key={n}><dt className="flex items-center gap-1.5 capitalize text-slate-300"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: FILL[n] }} />{n}</dt>
        <dd className="text-lg tabular-nums text-slate-100">{pct(p[n] ?? 0)}</dd></div>)}
    </dl>
  );
}

/** On Today: how wild the market is, in one look. */
export function MarketStateCard() {
  const { data, error } = usePolling<State>(load(21), 300_000);
  return (
    <section className="rounded-xl border border-slate-700 p-4 space-y-3" aria-labelledby="state-card">
      <div className="flex items-baseline justify-between"><h2 id="state-card" className="text-sm font-semibold text-slate-100"><Term>Market state</Term></h2>
        <Link to={sectionUrl("marketstate")} className="text-sm text-brand-300 hover:underline">Details</Link></div>
      {data?.now ? <><p className="text-sm text-slate-300">After {date(data.now.session)} the market looks <strong className="text-slate-100">{data.now.state}</strong>.</p><Bar p={data.now.p} /><Numbers p={data.now.p} /></>
        : <p className="text-sm text-slate-300">{error ? "The market state could not be read." : data ? `Not known: ${data.why}. The agent takes no new risk until it is.` : "Loading…"}</p>}
    </section>
  );
}

function History({ days }: { days: Day[] }) {
  const box = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(0), [at, setAt] = useState<number | null>(null);
  useEffect(() => { const el = box.current!, ro = new ResizeObserver(() => setW(Math.floor(el.clientWidth))); ro.observe(el); return () => ro.disconnect(); }, []);
  const h = 260, n = days.length, x = lin(0, Math.max(1, n - 1), 0, w), y = lin(0, 1, h, 0), d = days[at ?? n - 1];
  const area = (k: number) => {
    const sum = (i: number, m: number) => NAMES.slice(0, m).reduce((a, s) => a + (days[i].p[s] ?? 0), 0);
    const up = days.map((_, i) => `${x(i).toFixed(1)} ${y(Math.min(1, sum(i, k + 1))).toFixed(1)}`), down = days.map((_, i) => `${x(i).toFixed(1)} ${y(sum(i, k)).toFixed(1)}`).reverse();
    return `M${[...up, ...down].join("L")}Z`;
  };
  const marks = days.map((a, i) => ({ i, m: n > 900 ? a.session.slice(0, 4) : a.session.slice(0, 7) })).filter((a, i, all) => i && a.m !== all[i - 1].m);
  const every = Math.max(1, Math.ceil(marks.length / Math.max(2, w / 90)));
  const pick = (e: React.PointerEvent<SVGSVGElement>) => setAt(Math.max(0, Math.min(n - 1, Math.round(((e.clientX - e.currentTarget.getBoundingClientRect().left) / w) * (n - 1)))));
  return (
    <div className="space-y-2">
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-sm tabular-nums text-slate-200" aria-live="off"><span>{date(d.session)}</span>
        {NAMES.map(s => <span key={s} className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: FILL[s] }} /><span className="capitalize">{s}</span> {pct(d.p[s] ?? 0)}</span>)}</p>
      <div ref={box} className="border border-slate-600 bg-[var(--chart-bg)]" style={{ height: h + FOOT + 2 }}>
        {w > 100 && <svg width={w} height={h + FOOT} role="img" aria-label="Probability of each market state on each day" onPointerMove={pick} onPointerDown={pick} onPointerLeave={() => setAt(null)} style={{ touchAction: "pan-y" }}>
          {NAMES.map((s, k) => <path key={s} d={area(k)} fill={FILL[s]} stroke={BG} strokeWidth={n > w / 2 ? 0 : 1} />)}
          {at !== null && <line x1={x(at)} x2={x(at)} y1={0} y2={h} stroke={INK} strokeDasharray="2 2" />}
          {marks.filter((_, i) => i % every === 0).map(m => <g key={m.i}><line x1={x(m.i)} x2={x(m.i)} y1={h} y2={h + 4} stroke={DIM} /><T x={Math.min(w - 26, Math.max(26, x(m.i)))} y={h + FOOT / 2 + 2} a="middle">{m.m}</T></g>)}
        </svg>}
      </div>
    </div>
  );
}

function ModelView({ m }: { m: Model }) {
  return (
    <div className="space-y-4 text-sm text-slate-300">
      <p className="max-w-3xl">A hidden Markov model with {m.states.length} states, fitted on {date(m.first_day)} to {date(m.last_day)}. It is fitted again each January and uses nothing later than the day it judges.
        {m.choice ? ` Tried on years it had not seen, ${m.choice.states} states did best.` : ""}</p>
      <div className="overflow-x-auto"><table className="w-full min-w-[36rem] text-left">
        <thead className="text-slate-400"><tr><th className="py-2 font-normal">State</th><th className="font-normal"><Term>Market volatility a year</Term></th><th className="font-normal"><Term>Lasts on average</Term></th><th className="font-normal"><Term>Sectors move together</Term></th><th className="font-normal">High-yield bonds below their high</th></tr></thead>
        <tbody className="tabular-nums text-slate-100">{m.states.map(s => <tr key={s.name} className="border-t border-slate-700">
          <td className="py-2"><span className="mr-2 inline-block h-2.5 w-2.5 rounded-sm" style={{ background: FILL[s.name as Name] }} /><span className="capitalize">{s.name}</span><span className="block text-slate-400">{MEANS[s.name as Name]}</span></td>
          <td>{pct(s.volatility)}</td><td>{Math.round(s.stays)} sessions</td><td>{s.correlation.toFixed(2)}</td><td>{(100 * (1 - Math.exp(s.credit_fall))).toFixed(1)}%</td></tr>)}</tbody></table></div>
      <p className="max-w-3xl">The state says how wild the market is, not where it goes. Each strategy counts with the probability of the states it is made for. The size of a position follows the volatility forecast; in our test this model did not predict volatility better than the forecast does.</p>
    </div>
  );
}

export function MarketState() {
  const [view, setView] = useSubview("marketstate", ["history", "model"] as const, "history");
  const [days, setDays] = useState<number>(504);
  const { data, error } = usePolling<State>(load(days), 300_000, [days]);
  return (
    <div className="space-y-5 p-4">
      <header className="space-y-1"><h1 className="text-lg font-semibold text-slate-100">Market state</h1>
        <p className="text-sm text-slate-300">{data?.now ? <>After {date(data.now.session)} the market looks <strong className="text-slate-100">{data.now.state}</strong>, {pct(Math.max(...Object.values(data.now.p)))} probable.</>
          : error ? "The market state could not be read." : data ? `Not known: ${data.why}. The agent takes no new risk until it is.` : "Loading…"}</p></header>
      {data?.now && <div className="max-w-xl space-y-3"><Bar p={data.now.p} /><Numbers p={data.now.p} /></div>}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-700">
        <div role="tablist" aria-label="Market state" className="flex gap-4">{(["history", "model"] as const).map(v => <button key={v} role="tab" aria-selected={view === v} onClick={() => setView(v)}
          className={`min-h-[40px] border-b-2 text-sm capitalize ${view === v ? "border-brand-400 text-slate-100" : "border-transparent text-slate-300 hover:text-slate-100"}`}>{v}</button>)}</div>
        {view !== "model" && <div className="flex gap-1" role="group" aria-label="Period">{RANGES.map(([n, label]) => <button key={n} aria-pressed={days === n} onClick={() => setDays(n)}
          className={`min-h-[36px] rounded px-3 text-sm ${days === n ? "bg-slate-700 text-slate-100" : "text-slate-300 hover:bg-slate-800"}`}>{label}</button>)}</div>}
      </div>
      {data && (view === "model" ? (data.model ? <ModelView m={data.model} /> : <p className="text-sm text-slate-300">No model has been fitted yet.</p>)
        : data.days.length > 1 ? <History days={data.days} /> : <p className="text-sm text-slate-300">No day has been judged yet.</p>)}
    </div>
  );
}
