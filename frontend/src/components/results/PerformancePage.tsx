import { useState } from "react";
import { Link } from "react-router-dom";
import clsx from "clsx";
import { Block, Stat, Term } from "@/components/info/Info";
import { Failed, Loading } from "@/components/OperatePages";
import { LineChart } from "@/components/options/LineChart";
import { button, usd } from "@/components/options/query";
import { date, pct, share } from "@/components/backtest/BacktestsPage";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi, type PerformanceReport } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

/** Results, Performance: what our own book earned, how sure that is, and whether it may be shown to others. */
export default function PerformancePage() {
  const { data: d, error } = usePolling(tradingApi.performance, 60_000);
  if (error && !d) return <Failed what="The performance could not be read" error={error} />;
  if (!d) return <Loading />;
  const r = d.record, now = d.days[d.days.length - 1];
  return (
    <div className="space-y-5 p-4 md:p-8">
      <header className="flex flex-wrap items-start justify-between gap-3"><div><h1 className="text-xl font-semibold text-slate-100">Performance</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-300">{!d.days.length ? "The book has no history yet." : `${d.label.replace(/^./, c => c.toUpperCase())} since ${date(d.days[0].day)}, after all costs. ${d.n < d.least ? `${d.n} of ${d.least} days are here. Until then a ratio would say more than is known.` : "Every figure stands with its error."}`}</p></div>
        {d.days.length > 0 && <Export d={d} />}</header>
      {r && now ? <>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          <Stat label="Net worth" value={usd(now.worth)} note={`After ${date(now.day)}`} />
          <Stat label="Total return" value={pct(r.total_return, 2)} tone={r.total_return < 0 ? "bad" : undefined} note={r.annual_return == null ? `${d.n} ${d.n === 1 ? "day" : "days"}` : `${pct(r.annual_return)} a year`} />
          {d.rare ? <Stat label="Skew" value={r.skew == null ? "Too short" : r.skew.toFixed(2)} note={d.options ? "Options were held" : "Rare large losses"} />
            : <Stat label="Sharpe ratio" value={r.sharpe == null ? "Too short" : r.sharpe.toFixed(2)} note={r.sharpe == null ? `${d.n} of ${d.least} days` : `± ${(r.sharpe_error ?? 0).toFixed(2)}`} />}
          <Stat label="Worst fall" value={pct(-r.drawdown.depth, 2)} note={r.drawdown.depth > 0 ? (r.drawdown.recovered ? "Recovered" : "Not recovered yet") : undefined} />
          <Stat label="Worst day" value={pct(r.worst, 2)} note={r.worst_over_average_win ? `${r.worst_over_average_win.toFixed(1)} average gains` : undefined} />
          <Stat label="Chance it is luck" value={d.luck ? share(d.luck.p_value, 0) : "Too short"} tone={d.luck ? (d.luck.p_value < 0.05 ? "good" : "warn") : undefined} note="Below 5% is wanted" /></div>
        <Block title="Worth of the book"><Curve d={d} /></Block>
        <div className="grid gap-5 xl:grid-cols-2">
          <Block title="Day by day"><dl>{([["Days in profit", share(r.hit_rate)], ["Average gain", pct(r.average_win, 2)], ["Average loss", pct(r.average_loss == null ? null : -Math.abs(r.average_loss), 2)],
            ["Longest losing run", `${r.longest_losing_run} days${r.longest_losing_run_by_luck == null ? "" : `; luck gives ${r.longest_losing_run_by_luck.toFixed(0)}`}`],
            ["Time above the start", `${share(r.time_in_profit)}${r.time_in_profit_by_luck == null ? "" : `; luck does as much or more in ${share(r.time_in_profit_by_luck)} of cases`}`], ["Time under water", `${r.drawdown.longest} days`], ["Volatility", d.n < 20 ? "Too short" : share(r.annual_vol, 1)]] as [string, string][])
            .map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="text-slate-400"><W>{k}</W></dt><dd className="text-right tabular-nums text-slate-100">{v}</dd></div>)}</dl></Block>
          <Block title="Does it hang on a few days?">{d.tails ? <dl>{([["Sum of daily returns", pct(d.tails.total)], ["Without the best days", pct(d.tails.without_best)], ["Without the worst days", pct(d.tails.without_worst)], ["Share of the largest day", share(d.tails.largest_day_share)],
            ["Tail index of losses", tail(d.tails.falls)], ["Bad days against the limit day", d.tails.es_over_var.toFixed(2)]] as [string, string][]).map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="text-slate-400"><W>{k}</W></dt><dd className="text-right tabular-nums text-slate-100">{v}</dd></div>)}</dl>
            : <p className="text-slate-300">This needs 60 days; {d.n} are here. What you hold now has longer histories: <Link className="text-brand-400 hover:underline" to={sectionUrl("risk", "tails")}>see its large days</Link>.</p>}</Block></div>
        {d.kinds.length > 0 && <Block title="What each kind of order earned"><table className="w-full max-w-2xl"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="py-1.5 text-left font-normal">Kind</th><th scope="col" className="py-1.5 text-right font-normal">Orders</th><th scope="col" className="py-1.5 text-right font-normal">Result</th></tr></thead>
          <tbody>{d.kinds.map(k => <tr key={k.thesis} className="border-b border-slate-800"><td className="py-2 text-slate-200">{KIND[k.thesis] ?? k.thesis}</td><td className="text-right tabular-nums">{k.orders}</td><td className={clsx("text-right tabular-nums", k.result < 0 ? "text-red-400" : "text-slate-100")}>{usd(k.result, 2)}</td></tr>)}</tbody></table>
          <p className="mt-2 text-xs text-slate-400">Each fill from its price to the last one, after fees. A hedge is meant to cost a little; for a sale it is what leaving saved.</p></Block>}
        <p className="text-xs text-slate-400">{d.trades} fills, {usd(d.fees, 2)} in fees. Money put in or taken out is no gain and no loss. <Link className="text-brand-400 hover:underline" to={sectionUrl("live")}>Compare with the backtest</Link></p></>
        : <p className="text-sm text-slate-300">The first day's result comes after the next session. <Link className="text-brand-400 hover:underline" to={sectionUrl("holdings")}>See what is held</Link></p>}
    </div>);
}
/** Today: the same curve in small, with the way to the rest. */
export function BookCard() {
  const { data: d, error } = usePolling(tradingApi.performance, 60_000), last = d?.days[d.days.length - 1];
  return <Block title="Worth of the book" action={<Link className="text-sm text-brand-400 hover:underline" to={sectionUrl("account")}>Performance</Link>}>
    {!d ? <p className="text-slate-300">{error ? `Not readable now: ${error}` : "Loading…"}</p> : !last ? <p className="text-slate-300">The book has no history yet.</p> : <>
      <p className="mb-3 text-slate-200"><span className="text-2xl font-semibold tabular-nums text-slate-100">{usd(last.worth)}</span> {last.return != null && <span className="ml-2 tabular-nums">{pct(last.return, 2)} on {date(last.day)}</span>}{d.record && <span className="ml-2 tabular-nums text-slate-300">{pct(d.record.total_return, 2)} in all</span>}</p>
      <Curve d={d} small /></>}
  </Block>;
}
const KIND: Record<string, string> = { bet: "Bets", hedge: "Hedges", exit: "Sales of what was held", arbitrage: "Locked-in gains", "not said": "Before this was asked" };
const W = ({ children }: { children: string }) => <Term>{children}</Term>;
export const tail = (t: { alpha: number; error: number | null; fitted: boolean }) => (t.fitted ? `${t.alpha.toFixed(1)} ± ${(t.error ?? 0).toFixed(1)}` : "3, assumed");

function Curve({ d, small }: { d: PerformanceReport; small?: boolean }) {
  let v = 100;
  const y = d.days.map((p, i) => (i ? (v *= 1 + (p.return ?? 0)) : 100)), x = y.map((_, i) => i);
  if (y.length < 2) return <p className="text-slate-300">One day only.</p>;
  const day = (i: number) => date(d.days[Math.max(0, Math.min(x.length - 1, Math.round(i)))].day);
  const band = d.luck ? { lo: [100, ...d.luck.low.map(v => 100 * v)], hi: [100, ...d.luck.high.map(v => 100 * v)] } : undefined;
  return <><LineChart x={x} rest={x.length - 1} height={small ? 200 : 300} base={100} fmt={v => v.toFixed(1)} fmtX={day} label="Worth of 100 put in at the start"
    lines={[{ name: "Worth of 100", y, hue: 0 }, ...(band ? [{ name: "Luck, high", y: band.hi, hue: 1, dash: true }, { name: "Luck, low", y: band.lo, hue: 1, dash: true }] : [])]} />
    {!small && <p className="mt-2 text-xs text-slate-400">{band ? "Between the dashed lines end nine of ten books that held the same on shuffled days, so without skill." : d.options ? "With options in the book there is no range of luck: their value does not follow shuffled days." : `The range of luck is drawn from ${d.least} days on.`}</p>}</>;
}

function Export({ d }: { d: PerformanceReport }) {
  const [open, setOpen] = useState(false);
  const save = () => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(d.claim, null, 2)], { type: "application/json" })); a.download = "graphalpha-record.json"; a.click(); URL.revokeObjectURL(a.href); };
  return <div className="max-w-sm text-sm"><button className={clsx(button, "ml-auto block")} aria-expanded={open} onClick={() => (d.claim ? save() : setOpen(!open))}>Record for others</button>
    {open && !d.claim && <div role="status" className="mt-2 rounded-lg border border-slate-600 bg-slate-900 p-3 text-slate-200">It cannot be shown to others yet:<ul className="mt-1 list-disc pl-5">{d.withheld.map(x => <li key={x}>{x}</li>)}</ul></div>}</div>;
}
