import { Link } from "react-router-dom";
import clsx from "clsx";
import { Block, Stat, Term } from "@/components/info/Info";
import { LineChart } from "@/components/options/LineChart";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi, type EvidenceReport, type SourceEvidence } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

const n0 = (v: number | null | undefined) => (v == null ? "Not known" : Math.round(v).toLocaleString());
const ic = (v: number | null | undefined, d = 3) => (v == null ? "Not known" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}`);
const pc = (v: number | null | undefined, d = 0) => (v == null ? "Not known" : `${v < 0 ? "−" : ""}${Math.abs(100 * v).toFixed(d)}%`);
const fig = "whitespace-nowrap py-2.5 pl-4 text-right tabular-nums";
export const RELATIVE: Record<string, { name: string; says: string }> = {
  reversal_5d: { name: "Five-day reversal", says: "Expects a stock that did worse than its market and sector in the last five days to do better in the next five, and the other way round." },
  momentum_12_1: { name: "Twelve-month momentum", says: "Expects a stock that did better than its market and sector over a year, the last month left out, to go on doing so." },
  jump_drift: { name: "Drift after a jump", says: "Expects a stock that jumped on heavy news to go on in the same direction." },
};
export const sourceName = (s: string) => RELATIVE[s]?.name ?? s.replace(/_/g, " ");
const when = (s: SourceEvidence) => (s.proven ? "Proven" : s.ready ? new Date(`${s.ready}T12:00`).toLocaleDateString(undefined, { month: "short", year: "numeric" }) : "No date");
const cap = (s: string) => s.replace(/^./, c => c.toUpperCase());

/** One source: how far its record is, and the simple answers that it must beat. */
export function SourceCard({ s, needs }: { s: SourceEvidence; needs: number }) {
  const share = s.needed ? Math.min(1, s.separate / s.needed) : 0, d = s.direction, r = s.remainder;
  return (
    <Block title="Evidence so far">
      <p className="text-slate-200">{s.results ? `${n0(s.results)} forecasts were scored. They overlap and move together, so they are worth ${n0(s.separate)} separate ones.` : "None of its forecasts is old enough to be scored."}</p>
      {s.needed != null && <div className="mt-3"><div className="mb-1 flex justify-between gap-4 text-slate-300"><span>{n0(s.separate)} now</span><span>{n0(s.needed)} needed</span></div>
        <div className="h-3 rounded bg-slate-800" role="img" aria-label={`${n0(s.separate)} of ${n0(s.needed)} separate results`}><div className={clsx("h-3 rounded", s.proven ? "bg-emerald-500" : "bg-brand-500")} style={{ width: `${100 * share}%` }} /></div></div>}
      {s.results > 0 && <p className="mt-3 text-slate-200">{s.ready ? `It could be proven in ${when(s)}, ${s.says}.` : `${cap(s.says)}.`}</p>}
      {s.results > 0 && <dl className="mt-3 grid gap-x-8 md:grid-cols-2">{([
        ["Skill", `${ic(s.ic)} ± ${s.ic_error == null ? "?" : s.ic_error.toFixed(3)}`], ["Skill after costs", ic(s.ic_after_costs)],
        ["P(skill)", `${pc(s.p_skill)}; ${pc(needs)} needed`], ["Beyond known things", r?.ic == null ? "Too early" : `${ic(r.ic)}${r.differs ? ", most of it was known" : ""}`],
        ["Right direction", d ? `${pc(d.hits, 1)} of ${n0(d.n)}` : "Too early"], ["Simplest answer", d ? pc(d.base_rate, 1) : "Too early"],
      ] as [string, string][]).map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="text-slate-400"><Term>{k}</Term></dt><dd className="text-right tabular-nums text-slate-100">{v}</dd></div>)}</dl>}
      {d && <p className="mt-3 text-slate-300">{d.admitted ? "Its direction beats the simplest answer by more than luck." : `Its direction does not beat the simplest answer by more than luck. With this many results an advantage under ${pc(d.visible, 1)} cannot be seen.`}</p>}
    </Block>);
}

/** One of the three signals on 200 stocks. */
export function Relative({ source, report }: { source: string; report: EvidenceReport }) {
  const s = report.sources?.find(x => x.source === source), { data, error } = usePolling(() => tradingApi.evidenceDays(source), 300_000, [source]);
  const days = data?.days ?? [], sum = (k: "gross" | "net") => { let t = 0; return days.map(d => (t += d[k] / (s?.horizon ?? 5)) * 100); };
  const study = report.study?.result.signals[source], near = report.study?.result.neighbours?.[source];
  return (
    <div className="space-y-5">
      <p className="text-sm text-slate-300">{RELATIVE[source].says} It is scored on {report.breadth?.names || 200} stocks and trades nothing until it is proven.</p>
      {s && <SourceCard s={s} needs={report.needs ?? 0.95} />}
      <Block title="What it would have earned">{error ? <p role="alert" className="text-red-400">{error}</p> : days.length < 5 ? <p className="text-slate-300">The first five sessions are not over yet. Each forecast is compared with the price five sessions after the next close.</p>
        : <><LineChart x={days.map((_, i) => i)} rest={days.length - 1} height={240} base={0} fmt={v => `${v.toFixed(1)}%`} fmtX={i => days[Math.round(i)]?.session ?? ""} label="Sum of its profit in percent of the money at work"
          lines={[{ name: "After costs", y: sum("net"), hue: 0 }, { name: "Before costs", y: sum("gross"), hue: 1, dash: true }]} /><p className="mt-2 text-xs text-slate-400">A fifth of the money on each day's forecasts, with market and sector hedged.</p></>}</Block>
      <div className="grid gap-5 xl:grid-cols-2">
        <Block title="Its newest forecasts">{!data?.scores.length ? <p className="text-slate-300">None yet. They are made after each close.</p> : <div className="grid gap-6 sm:grid-cols-2">{([["Better than its market", data.scores.slice(0, 8)], ["Worse than its market", data.scores.slice(-8).reverse()]] as const).map(([h, rows]) =>
          <div key={h}><p className="text-xs text-slate-400">{h}</p><ul>{rows.filter(r => (h[0] === "B" ? r.score > 0 : r.score < 0)).map(r => <li key={r.symbol} className="flex justify-between border-b border-slate-800 py-1.5"><Link className="text-slate-100 hover:underline" to={sectionUrl("assets", "list", r.symbol)}>{r.symbol}</Link><span className="tabular-nums text-slate-300">{ic(r.score, 2)}</span></li>)}</ul></div>)}</div>}</Block>
        <Block title="Over past years">{!study ? <p className="text-slate-300">It was not measured on past years yet.</p> : <><dl>{([["Skill", `${ic(study.whole.ic)}, t ${ic(study.whole.t, 1)}`], ["Skill after costs", `${ic(study.after_costs.ic)}, t ${ic(study.after_costs.t, 1)}`], ["First half, second half", `${ic(study.first_half.ic)}, ${ic(study.second_half.ic)}`],
          ...(near ? [["Neighbours add", near.adds ? `${ic(near.links.ic)}, more than chance` : `${ic(near.links.ic)}, not proven (random links ${ic(near.random.ic)})`]] : [])] as [string, string][]).map(([k, v]) =>
          <div key={k} className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="text-slate-400"><Term>{k}</Term></dt><dd className="tabular-nums text-slate-100">{v}</dd></div>)}</dl>
          <p className="mt-3 text-slate-300">{report.study!.result.names} stocks, {report.study!.result.first.slice(0, 4)} to {report.study!.result.last.slice(0, 4)}. They are today's large companies, so all of them did well enough to survive. This can rule a signal out, never in.</p></>}</Block>
      </div>
    </div>);
}

/** Below the list: the signals on 200 stocks, and how much a year of them can teach. */
export function Breadth({ report, open }: { report: EvidenceReport; open: (s: string) => void }) {
  const b = report.breadth, rows = (report.sources ?? []).filter(s => s.kind === "relative"), book = report.book;
  return (
    <div className="grid gap-5 xl:grid-cols-[3fr_2fr]">
      <Block title="Stocks against market and sector">
        {!b?.names ? <p className="text-slate-300">The 200 stocks are chosen after the next close.</p> : <p className="text-slate-300">{b.names} stocks, chosen by dollars traded on {new Date(`${b.since}T12:00`).toLocaleDateString()} and again each quarter. {n0(b.forecasts)} days of a stock were recorded and {n0(b.scored)} of them scored.</p>}
        <div className="mt-3 overflow-x-auto"><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="py-2 text-left font-normal">Signal</th>{["Skill", "Separate results", "Results needed", "Could be proven"].map(h => <th key={h} scope="col" className="pl-4 text-right font-normal"><Term>{h}</Term></th>)}</tr></thead>
          <tbody>{rows.map(s => <tr key={s.source} onClick={() => open(s.source)} className="cursor-pointer border-b border-slate-800 hover:bg-slate-800"><td className="py-2.5"><Link className="font-medium text-slate-100 hover:underline" onClick={e => e.stopPropagation()} to={sectionUrl("controls", "strategies", s.source)}>{sourceName(s.source)}</Link></td>
            <td className={fig}>{s.results ? `${ic(s.ic)} ± ${(s.ic_error ?? 0).toFixed(3)}` : "None yet"}</td><td className={fig}>{n0(s.separate)}</td><td className={fig}>{s.needed == null ? "Not known" : n0(s.needed)}</td><td className={fig}>{s.results ? when(s) : "Not known"}</td></tr>)}</tbody></table></div>
        {book && <p className="mt-3 text-slate-300">If it were traded: {book.names} positions, {pc(Math.abs(book.market), 1)} of their value in SPY {book.market < 0 ? "sold" : "bought"} against the market, and {pc(Math.abs(book.left_market), 1)} of market left.</p>}
      </Block>
      <Block title="How long proof takes">
        {!b?.a_year || !b.measured ? <p className="text-slate-300">After 60 sessions the measured correlation between the stocks says how much a year can teach.</p> : <>
          <div className="grid grid-cols-2 gap-3"><Stat label="Results a year" value={n0(b.a_year)} note={`${b.names} stocks`} /><Stat label="Correlation left" value={ic(b.measured.rho)} tone={b.measured.rho > 0.15 ? "bad" : undefined} note={b.measured.rho > 0.15 ? "Too high: a common cause is missing" : "Below 0.15 is good"} /></div>
          <table className="mt-3 w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600">{["True skill", "Results needed", "Years"].map((h, i) => <th key={h} scope="col" className={clsx("py-1.5 font-normal", i ? "text-right" : "text-left")}><Term>{h}</Term></th>)}</tr></thead>
            <tbody>{b.years.map(y => <tr key={y.ic} className="border-b border-slate-800"><td className="py-2 tabular-nums text-slate-100">{y.ic.toFixed(3)}</td><td className={fig}>{n0(y.needed)}</td><td className={fig}>{y.with_fading == null ? "Never" : y.with_fading.toFixed(1)}</td></tr>)}</tbody></table>
          <p className="mt-3 text-slate-300">Old results count half after each year. Signals made from prices alone mostly have a skill of 0.010 to 0.018.</p></>}
      </Block>
    </div>);
}

/** The forecasts of volatility against what came. */
export function VolatilityCards({ report }: { report: EvidenceReport }) {
  const rows = report.volatility ?? [];
  if (!rows.length) return null;
  const less = (v: number | null | undefined) => (v == null ? "Not known" : v <= 1 ? `${pc(1 - v)} smaller` : `${pc(v - 1)} larger`);
  return (
    <Block title="Are the volatility forecasts right?"><div className="overflow-x-auto"><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="py-2 text-left font-normal">Name</th>{["Error against last week", "Error against the average", "Slope of the forecast", "Extreme days"].map(h => <th key={h} scope="col" className="pl-4 text-right font-normal"><Term>{h}</Term></th>)}<th scope="col" className="pl-4 text-left font-normal"><Term>Faults</Term></th></tr></thead>
      <tbody>{rows.map(v => <tr key={v.symbol} className="border-b border-slate-800"><td className="py-2.5 font-medium text-slate-100">{v.symbol}</td>{v.value ? <><td className={fig}>{less(v.value.against_no_change)}</td><td className={fig}>{less(v.value.against_base_rate)}</td><td className={fig}>{v.value.slope ? `${v.value.slope.estimate.toFixed(2)} ± ${v.value.slope.se.toFixed(2)}` : "Not known"}</td><td className={fig}>{v.spread ? pc(v.spread.outer, 1) : "Too early"}</td>
        <td className="pl-4 text-slate-300">{!v.value.enough ? "Too early to say" : cap([...v.value.faults, ...(v.spread?.faults ?? [])].join(", ")) || "None found"}</td></> : <td colSpan={5} className="pl-4 text-slate-300">{v.why ?? "Too few days"}</td>}</tr>)}</tbody></table></div>
      <p className="mt-3 text-xs text-slate-400">The variance of the next five sessions, forecast each day with what was known then, over up to ten years. Extreme days should be 1%.</p></Block>);
}
