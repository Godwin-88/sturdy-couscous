import { Link } from "react-router-dom";
import clsx from "clsx";
import ErrorBoundary from "@/components/ErrorBoundary";
import { Block, Stat, Term } from "@/components/info/Info";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { LineChart } from "@/components/options/LineChart";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { backtestApi, type LiveDayLine } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { date } from "./BacktestsPage";

const usd = (v: number | null | undefined) => (v == null ? "Not known" : `${v > 0.005 ? "+" : v < -0.005 ? "−" : ""}$${Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
const qty = (v: number) => (v ? `${v > 0 ? "Buy" : "Sell"} ${Math.abs(v).toLocaleString("en-US", { maximumFractionDigits: 4 })}` : "None");
const PART = { data: "Data", signal: "Forecast", size: "Size", gate: "Risk check", price: "Price", cost: "Cost" } as const;
const WHY = { data: "Prices that were corrected after the decision", signal: "Another forecast on the same prices", size: "Another size on the same forecast", gate: "What the risk check or you did not let through",
  price: "The price moved on the way, or part of it was not filled", cost: "Spread, impact and fee against the model" } as const;
const word = (d: LiveDayLine) => (d.problem ? { w: "Not comparable", c: "text-red-400" } : d.found ? { w: "Differs without a reason", c: "text-amber-300" } : !d.orders ? { w: "No orders", c: "text-slate-300" } : { w: "Explained", c: "text-emerald-400" });

/** Results, Live against backtest: each session decided again in the evening, and every dollar of the difference with its cause. */
export default function LivePage() {
  const { levels, go } = useDrillDown("live"), id = levels[0];
  const { data, error } = usePolling(backtestApi.live, 60_000);
  useCrumbLabel(id ? sectionUrl("live", id) : null, id ? date(id) : null);
  if (error && !data) return <Failed what="The comparison could not be read" error={error} />;
  if (!data) return <Loading />;
  const days = data.days, known = days.filter(d => d.live != null && d.replayed != null).reverse();
  let sum = 0, cost = 0, off = 0;
  const run = known.map(d => (sum += d.live! - d.replayed!)), band = known.map(d => { cost += d.expected?.cost ?? 0; off += (d.expected?.chance ?? 0) ** 2; return 2 * Math.sqrt(off); });
  const list = <>
    <h1 className="text-xl font-semibold text-slate-100">Live against backtest</h1>
    {!id && <p className="mb-4 mt-1 max-w-3xl text-sm text-slate-300">Every evening the day's decisions are made again by the backtest. What differs is split into its causes, so you see whether the tests can be believed.{data.waiting > 0 && ` ${data.waiting} ${data.waiting === 1 ? "day waits" : "days wait"} for final prices.`}</p>}
    {!days.length ? <p className="text-sm text-slate-300">No session was compared yet. The first comparison comes in the evening after the agent's next full session.</p>
      : id ? <ul className="mt-3 text-sm">{days.map(d => <li key={d.session}><button onClick={() => go(d.session)} aria-current={d.session === id} className={clsx("w-full border-b border-slate-800 px-2 py-2.5 text-left hover:bg-slate-900", d.session === id && "bg-slate-800")}>
        <span className="flex justify-between gap-2"><span className="font-medium text-slate-100">{date(d.session)}</span><span className="tabular-nums text-slate-300">{d.live == null ? "" : usd(d.live - d.replayed!)}</span></span><span className={word(d).c}>{word(d).w}</span></button></li>)}</ul>
      : <div className="space-y-5">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4"><Stat label="Live less replay" value={usd(sum)} note={`${known.length} ${known.length === 1 ? "day" : "days"}`} /><Stat label="Paid for trading" value={usd(known.reduce((a, d) => a + (d.expected?.paid ?? 0), 0))} note={`The model says ${usd(cost)}`} />
          <Stat label="Fills against the model" value={data.fills.agree ? "Agree" : "Differ"} tone={data.fills.agree ? undefined : "warn"} note={data.fills.says.replace(/^./, c => c.toUpperCase())} /><Stat label="Days with a bug" value={days.filter(d => d.found).length} tone={days.some(d => d.found) ? "warn" : undefined} /></div>
        {known.length > 1 && <Block title="Running difference"><LineChart x={run.map((_, i) => i)} rest={run.length - 1} height={240} base={0} fmt={v => usd(v)} fmtX={i => date(known[Math.max(0, Math.min(known.length - 1, Math.round(i)))].session)} label="Live less replay, added up, with what chance allows"
          lines={[{ name: "Live less replay", y: run, hue: 0 }, { name: "Chance, above", y: band, hue: 1, dash: true }, { name: "Chance, below", y: band.map(v => -v), hue: 1, dash: true }]} /></Block>}
        <div className="overflow-x-auto"><table className="w-full text-sm"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="py-2 text-left font-normal">Session</th><th scope="col" className="pl-4 text-left font-normal">Standing</th>
          {["Live", "Replay", "Difference"].map(h => <th key={h} scope="col" className={hd}><W>{h}</W></th>)}{data.parts.map(p => <th key={p} scope="col" className={hd}><W>{PART[p]}</W></th>)}</tr></thead>
          <tbody>{days.map(d => <tr key={d.session} onClick={() => go(d.session)} className="cursor-pointer border-b border-slate-800 hover:bg-slate-900"><td className="whitespace-nowrap py-2.5"><Link to={sectionUrl("live", d.session)} onClick={e => e.stopPropagation()} className="font-medium text-slate-100 hover:underline">{date(d.session)}</Link></td>
            <td className={clsx("whitespace-nowrap pl-4", word(d).c)}>{word(d).w}</td><td className={fig}>{d.live == null ? "" : usd(d.live)}</td><td className={fig}>{d.replayed == null ? "" : usd(d.replayed)}</td><td className={fig}>{d.live == null ? "" : usd(d.live - d.replayed!)}</td>
            {data.parts.map(p => <td key={p} className={fig}>{d.live == null ? "" : usd(d.parts[p])}</td>)}</tr>)}</tbody></table></div></div>}
  </>;
  return <Split wide list={list} title={id ? date(id) : undefined} onClose={() => go()} open={id && <ErrorBoundary name="This day"><Day key={id} id={id} /></ErrorBoundary>} />;
}
const fig = "whitespace-nowrap py-2.5 pl-4 text-right tabular-nums", hd = "pl-4 text-right font-normal";
const W = ({ children }: { children: string }) => <Term>{children}</Term>;

function Day({ id }: { id: string }) {
  const { data: d, error } = usePolling(() => backtestApi.liveDay(id), 600_000, [id]);
  if (error && !d) return <Failed what="This day could not be read" error={error} />;
  if (!d) return <Loading />;
  const parts = Object.entries(d.parts) as [keyof typeof PART, number][], most = Math.max(...parts.map(([, v]) => Math.abs(v)), 0.01);
  return (
    <div className="space-y-5">
      {d.problem && <p role="alert" className="rounded-lg border border-slate-600 bg-slate-900 p-4 text-sm text-red-400">This day cannot be compared: {d.problem}</p>}
      {d.found.length > 0 && <div className="rounded-lg border border-slate-600 bg-slate-900 p-4 text-sm"><p className="text-lg font-semibold text-amber-300">The same data gave another decision</p>
        <ul className="mt-2 space-y-1 text-slate-200">{d.found.slice(0, 5).map((f, i) => <li key={i}>{PART[f.part as keyof typeof PART]}: {Object.entries(f.settings).map(([k, [a, b]]) => `the ${k} is ${a} live and ${b} in the test`).join("; ") || f.what}</li>)}</ul>
        {d.case && <Link className="mt-2 inline-block text-brand-400 hover:underline" to={sectionUrl("cases", String(d.case))}>Open its case</Link>}</div>}
      {d.live != null && <>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4"><Stat label="Live" value={usd(d.live)} note="Today's orders, at the close" /><Stat label="Replay" value={usd(d.replayed)} /><Stat label="Difference" value={usd(d.live - d.replayed!)} /><Stat label="Paid for trading" value={usd(d.expected?.paid)} note={`The model says ${usd(d.expected?.cost)}`} /></div>
        <Block title="Where the difference comes from"><table className="w-full"><tbody>{parts.map(([k, v]) => <tr key={k} className="border-b border-slate-800"><th scope="row" className="w-28 py-2 text-left font-normal text-slate-100"><W>{PART[k]}</W></th><td className="hidden py-2 pr-4 text-slate-300 md:table-cell">{WHY[k]}</td>
          <td className="w-1/4 py-2" aria-hidden><div className="relative h-2.5"><span className="absolute inset-y-0 left-1/2 w-px bg-slate-500" /><span className={clsx("absolute inset-y-0 rounded-sm", v < 0 ? "bg-red-400" : "bg-brand-500")} style={{ width: `${48 * Math.abs(v) / most}%`, [v < 0 ? "right" : "left"]: "50%" }} /></div></td><td className={fig}>{usd(v)}</td></tr>)}
          <tr><th scope="row" className="py-2 text-left font-semibold text-slate-100">Together</th><td className="hidden md:table-cell" /><td /><td className={clsx(fig, "font-semibold text-slate-100")}>{usd(d.live - d.replayed!)}</td></tr></tbody></table></Block>
        <Block title="Orders of the day">{!d.orders.length ? <p className="text-slate-300">Neither the agent nor the replay wanted to trade in {d.expected?.cycles ?? 0} cycles.</p> : <div className="overflow-x-auto"><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="py-2 text-left font-normal">Time</th><th scope="col" className="pl-4 text-left font-normal">Name</th>
          {["Replay", "Live", "Price on arrival", "Price paid", "Cost", "Cost in the model"].map(h => <th key={h} scope="col" className={hd}><W>{h}</W></th>)}</tr></thead>
          <tbody>{d.orders.map((o, i) => <tr key={i} className="border-b border-slate-800 text-slate-300"><td className="whitespace-nowrap py-2">{new Date(o.at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</td><td className="pl-4 text-slate-100">{o.symbol}</td>
            <td className={fig}>{qty(o.replayed)}</td><td className={fig}>{qty(o.live)}</td><td className={fig}>{o.arrival.toFixed(2)}</td><td className={fig}>{o.price == null ? "" : o.price.toFixed(2)}</td><td className={fig}>{o.live ? usd(o.cost) : ""}</td><td className={fig}>{usd(o.model)}</td></tr>)}</tbody></table></div>}</Block></>}
    </div>);
}
