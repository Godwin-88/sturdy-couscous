import { Link } from "react-router-dom";
import clsx from "clsx";
import ErrorBoundary from "@/components/ErrorBoundary";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { Block, Stat } from "@/components/info/Info";
import { usd } from "@/components/options/query";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi, type Causes } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { RiskHead } from "./RiskHead";

const pc = (v: number, d = 0) => `${v < 0 ? "−" : ""}${Math.abs(100 * v).toFixed(d)}%`;
const LINK: Record<string, string> = { SAME_SECTOR: "the same sector", HELD_WITH: "held by the same funds", MOVES_WITH: "moving alike", NAMED_WITH: "named together in the news", SUPPLIES: "supplier and customer" };
const and = (v: string[]) => (v.length < 2 ? v.join("") : `${v.slice(0, -1).join(", ")} and ${v[v.length - 1]}`);

/** Protect, Risk, By cause: where the risk comes from, and how much of it is one bet. */
export function CauseView() {
  const { data: d, error } = usePolling(tradingApi.causes, 120_000);
  return <Split onClose={() => undefined} list={<div><RiskHead view="causes" />{error && !d ? <Failed what="The causes could not be worked out" error={error} /> : !d ? <Loading /> : <ErrorBoundary name="By cause"><Body d={d} /></ErrorBoundary>}</div>} />;
}

function Body({ d }: { d: Causes }) {
  const r = d.risk, b = d.one_bet, f = d.factors;
  return (
    <div className="space-y-5 text-sm">
      {!d.held ? <p className="text-slate-300">Nothing is held, so there is no risk to divide. <Link className="text-brand-400 hover:underline" to={sectionUrl("assets")}>Find something to buy</Link></p>
        : d.why ? <p role="status" className="text-amber-300">The causes cannot be worked out now: {d.why}.</p> : r && <>
          <p className="max-w-3xl text-slate-200">{r.one_cause ? `More than half of the risk comes from one cause: ${r.one_cause === "The market" ? "the market itself" : r.one_cause}.` : "No single cause brings more than half of the risk."}{b?.one && ` ${b.names.length} of ${b.of} names are one bet.`}</p>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4"><Stat label="Separate bets" value={r.bets.toFixed(1)} note={`From ${Object.keys(r.names).length} ${Object.keys(r.names).length === 1 ? "name" : "names"}`} /><Stat label="Book beta" value={r.beta.toFixed(2)} note="Against SPY" />
            <Stat label="Volatility" value={pc(r.volatility, 1)} note="A year, of what is at work" /><Stat label="Gross exposure" value={usd(r.gross)} note={d.worth ? `${pc(r.gross / d.worth)} of the account` : undefined} /></div>
          <div className="grid gap-5 xl:grid-cols-2">
            <Block title="By cause"><Bars rows={r.causes.filter(c => Math.abs(c.share) >= 0.005).sort((x, y) => y.share - x.share).map(c => [c.cause, c.share])} /><p className="mt-3 text-xs text-slate-400">Shares of the variance over {r.days} days. They add up to 100%.</p></Block>
            <Block title="One bet?">{!b ? <p className="text-slate-300">{d.no_links}</p> : <>
              <p className={b.one ? "text-amber-300" : "text-slate-200"}>{b.names.length > 1 ? `${and(b.names)} hang together and carry ${pc(b.share)} of the risk.` : `The group with most of the risk is ${b.names[0]} alone, with ${pc(b.share)} of it.`}</p>
              <p className="mt-2 text-slate-300">The holdings fall into {b.groups} {b.groups === 1 ? "group" : "groups"}. They have {b.links.toLocaleString()} {b.links === 1 ? "link" : "links"} to other names: {and(b.kinds.map(k => LINK[k] ?? k))}. Most connected: {and(b.central)}.</p></>}</Block>
            <Block title="By name"><Bars rows={Object.entries(r.names).sort((x, y) => y[1] - x[1]).slice(0, 12)} link /></Block>
            {b && <Block title="If the heaviest falls"><p className="text-slate-200">{b.shock.name} falls by {pc(-b.shock.fall)}. Alone that costs {usd(-b.shock.alone * r.gross)}; with half passed on to the names linked to it, {usd(-b.shock.with_others * r.gross)}.</p>
              {b.shock.others.length > 0 && <ul className="mt-3">{b.shock.others.map(o => <li key={o.symbol} className="flex justify-between border-b border-slate-800 py-1.5"><span className="text-slate-300">{o.symbol}</span><span className="tabular-nums text-slate-100">{pc(o.fall, 1)}</span></li>)}</ul>}<p className="mt-3 text-xs text-slate-400">The half is an assumption, not a measurement.</p></Block>}
          </div></>}
      <Block title="Movements without a name">{!f ? <p className="text-slate-300">They are worked out after the next close.</p> : !f.factors.length ? <p className="text-slate-300">The {f.names} names that the agent follows share no movement that is more than chance.</p> : <div className="overflow-x-auto"><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="py-2 text-left font-normal">Movement</th><th scope="col" className="pl-4 text-right font-normal">Share</th><th scope="col" className="pl-4 text-left font-normal">Names, by weight</th><th scope="col" className="pl-4 text-left font-normal">Known since</th></tr></thead>
        <tbody>{f.factors.map(x => <tr key={x.number} className="border-b border-slate-800"><td className="py-2.5 font-medium text-slate-100">Number {x.number}</td><td className="pl-4 text-right tabular-nums">{pc(x.share)}</td><td className="pl-4 text-slate-300">{x.names.map(n => `${n.symbol} ${n.loading < 0 ? "−" : "+"}${Math.abs(n.loading).toFixed(2)}`).join(", ")}</td>
          <td className={clsx("pl-4", x.changed ? "text-amber-300" : "text-slate-300")}>{new Date(`${x.since}T12:00`).toLocaleDateString()}{x.changed && ", another one than before"}{x.pair && ", one of a pair"}</td></tr>)}</tbody></table></div>}</Block>
    </div>);
}

function Bars({ rows, link }: { rows: [string, number][]; link?: boolean }) {
  const most = Math.max(1e-9, ...rows.map(([, v]) => Math.abs(v)));
  return <ul className="space-y-2">{rows.map(([k, v]) => <li key={k}><span className="flex justify-between gap-3">{link ? <Link className="text-slate-100 hover:underline" to={sectionUrl("assets", "list", k)}>{k}</Link> : <span className="text-slate-200">{k}</span>}<span className="tabular-nums text-slate-100">{pc(v)}</span></span>
    <span aria-hidden className="mt-1 block h-1.5 rounded bg-slate-800"><span className={clsx("block h-1.5 rounded", v < 0 ? "bg-emerald-500" : "bg-brand-500")} style={{ width: `${100 * Math.abs(v) / most}%` }} /></span></li>)}</ul>;
}
