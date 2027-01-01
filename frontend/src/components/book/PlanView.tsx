import clsx from "clsx";
import { Link } from "react-router-dom";
import { Block, Stat, Term } from "@/components/info/Info";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { share } from "@/components/backtest/BacktestsPage";
import { usd } from "@/components/options/query";
import { limitName } from "@/components/portfolios/AnswerView";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { RiskHead } from "./RiskHead";

const th = "px-2 py-1.5 text-right font-normal", first = "px-2 py-1.5 text-left font-normal", td = "px-2 py-2 text-right tabular-nums";
const part = (v: number | null) => (v == null ? "" : `${v < 0 ? "−" : ""}${Math.abs(100 * v).toFixed(1)}%`);
const PERIODS = 252 / 5;       // forecasts run five sessions

/** Protect, Risk, Plan: what the agents decided for the whole book, what each limit costs them, and what each signal brings. */
export function PlanView() {
  const { data: d, error } = usePolling(tradingApi.plan, 60_000), p = d?.plan;
  const body = error && !d ? <Failed what="The plan could not be read" error={error} /> : !d ? <Loading /> : !p ? <p className="text-slate-300">The agents have not decided on a book yet. They do so in the first cycle in which a signal has proven skill; until then nothing is bet.</p> : <>
    <p className="text-slate-300">Decided {new Date(p.at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })} for a net worth of {usd(p.nav)}, at {share(p.fraction)} of Kelly. {p.status === "no proof" ? <span className="text-amber-300">No proven answer was found, so nothing new was opened: {p.why}.</span> : p.status === "restored" ? "The book was over a limit, so it was only made smaller." : "All names were weighed together, and the solver proved the answer."}</p>
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Stat label="Held by the plan" value={share(d.rows.reduce((a, r) => a + Math.abs(r.weight ?? 0), 0))} note={`${d.rows.filter(r => Math.abs(r.weight ?? 0) > 1e-6).length} names`} />
      <Stat label="Each name by itself" value={share(d.rows.reduce((a, r) => a + Math.abs(r.alone ?? 0), 0))} note="The earlier rule, which counts shared risk twice" />
      <Stat label="Expected movement a day" value={p.volatility == null ? "Not known" : usd(p.volatility * p.nav)} note="One usual day" />
      <Stat label="Expected growth" value={d.expected == null ? "Not known" : usd(d.expected * p.nav * PERIODS)} note="A year, after costs and the price of risk" /></div>
    <div className="grid items-start gap-5 2xl:grid-cols-2">
      <Block title="Price of each limit">{!d.limits.length ? <p className="text-slate-300">There is no answer to read prices from.</p> : <><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className={first}>Limit</th><th scope="col" className={th}><Term>Used</Term></th><th scope="col" className={th}><Term>One tenth looser</Term></th></tr></thead>
        <tbody>{d.limits.map(l => <tr key={l.limit} className={clsx("border-b border-slate-800", l.a_year <= 0 && "text-slate-400")}><td className="px-2 py-2">{limitName(l.limit)}</td><td className={td}>{part(l.used)} of {part(l.bound)}</td><td className={clsx(td, l.a_year > 0 && "text-slate-100")}>{l.a_year > 0 ? `${usd(l.a_year, l.a_year < 10 ? 2 : 0)} a year` : "$0"}</td></tr>)}</tbody></table>
        <p className="mt-2 text-xs text-slate-400">Expected profit by the forecasts of today. Information only: nothing loosens a limit by itself. <Link className="text-brand-400 hover:underline" to={sectionUrl("controls", "limits")}>Limits</Link></p></>}</Block>
      <Block title="What each signal brings">{!d.sources.length ? <p className="text-slate-300">No signal with proven skill took part.</p> : <><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className={first}>Signal</th><th scope="col" className={th}><Term>Expected a year</Term></th><th scope="col" className={th}><Term>A session so far</Term></th></tr></thead>
        <tbody>{d.sources.map(s => <tr key={s.source} className="border-b border-slate-800"><td className="px-2 py-2"><Link className="text-slate-100 hover:underline" to={sectionUrl("controls", "strategies", s.source)}>{s.source}</Link></td><td className={td}>{usd(s.expected * p.nav * PERIODS)}</td><td className={td}>{s.mean == null ? "None yet" : <>{usd(s.mean * p.nav, 2)} <span className="text-slate-400">± {usd((s.error ?? 0) * p.nav, 2)}, {s.n}</span></>}</td></tr>)}
          {d.shared != null && Math.abs(d.shared * p.nav) > 0.005 && <tr><td className="px-2 py-2 text-slate-300"><Term>Shared</Term></td><td className={td}>{usd(d.shared * p.nav * PERIODS)}</td><td /></tr>}</tbody></table>
        <p className="mt-2 text-xs text-slate-400">The book with a signal less the book without it. Signals that say the same share their part. One that costs money over 120 sessions, beyond its error, loses its right to bet.</p></>}</Block></div>
    <Block title="Old rule beside the new one"><div className="overflow-x-auto"><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className={first}>Name</th><th scope="col" className={th}><Term>Held before</Term></th><th scope="col" className={th}><Term>By the plan</Term></th><th scope="col" className={th}><Term>By itself</Term></th></tr></thead>
      <tbody>{d.rows.map(r => <tr key={r.symbol} className="border-b border-slate-800"><td className="px-2 py-2 text-slate-100">{r.symbol}</td><td className={td}>{part(r.before)}</td><td className={clsx(td, "text-slate-100")}>{part(r.weight)}</td><td className={td}>{part(r.alone)}</td></tr>)}</tbody></table></div></Block></>;
  return <Split list={<div className="space-y-5 text-sm"><RiskHead view="plan" />{body}</div>} onClose={() => undefined} />;
}
