import clsx from "clsx";
import { Block, Stat, Term } from "@/components/info/Info";
import { date, pct, share } from "@/components/backtest/BacktestsPage";
import { usd } from "@/components/options/query";
import type { PortfolioAnswer, PortfolioDrift } from "@/lib/api";

export const METHODS = { least: ["Least risk", "The mix that moves least. A choice about risk, not a prediction."], equal: ["Equal risk", "Every name adds the same risk. A choice about risk, not a prediction."],
  growth: ["Best expected growth", "Follows forecasts that have proven skill, at half Kelly. Without one it holds nothing."] } as const;
export const limitName = (l: string) => { const [k, x] = [l.split(":")[0], l.split(":").slice(1).join(":")]; return k === "name" ? `Most in ${x}` : k === "sector" ? `Most in ${x}` : k === "market" ? "Moves with the market" : k === "gross" ? "Size of all holdings" : k === "var" ? "Loss on a bad day" : x ? `Most in ${x}` : `Most in ${l}`; };
const th = "px-2 py-1.5 text-right font-normal", td = "px-2 py-2 text-right tabular-nums";

/** What was worked out: the mix, what it can lose, where that comes from, what the limits cost, and how the method did afterwards. */
export function AnswerView({ a, drift }: { a: PortfolioAnswer; drift?: PortfolioDrift }) {
  const k = a.risk, rows = [...a.rows].sort((x, y) => y.weight - x.weight || x.symbol.localeCompare(y.symbol)), now = Object.fromEntries((drift?.rows ?? []).map(r => [r.symbol, r.now]));
  const top = Math.max(...rows.map(r => Math.max(r.weight, r.risk_share)), 1e-9), out = Object.entries(a.left_out), dear = a.limits.filter(l => (l.risk_less ?? l.a_year ?? 0) > 0);
  return (
    <div className="space-y-5 text-sm text-slate-200">
      {!k && <p role="status" className="rounded-lg border border-amber-500/40 px-3 py-2 text-amber-300">No position. None of these names has a forecast that has proven skill, and a guess is not a reason to hold something. Least risk and equal risk need no forecast.</p>}
      {k && <div className="grid grid-cols-[repeat(auto-fit,minmax(9.5rem,1fr))] gap-3">
        <Stat label="Invested" value={usd(a.invested * a.amount)} note={`${share(a.invested)} of ${usd(a.amount)}`} />
        <Stat label="Volatility" value={share(k.volatility, 1)} note="A year" />
        <Stat label="Loss on a bad day" value={usd(-k.day * a.amount)} note="One day in a hundred" />
        <Stat label="Worst past day" value={usd(-Math.max(k.worst_day, 0) * a.amount)} note="Of the last 250, with this mix" />
        <Stat label="Largest possible loss" value={usd(-k.largest_loss * a.amount)} note="If everything goes to zero" />
        <Stat label="Independent bets" value={k.bets.toFixed(1)} note={`Out of ${rows.filter(r => r.weight > 1e-6).length} names`} tone={k.bets < 1.5 && rows.length > 3 ? "warn" : undefined} /></div>}
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,27rem),1fr))] items-start gap-5">
        <Block title="The mix"><div className="overflow-x-auto"><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">Name</th>
          <th scope="col" className={th}><Term id="part of the amount">Weight</Term></th>{drift && <th scope="col" className={th}><Term>Held now</Term></th>}<th scope="col" className={th}><Term>Amount</Term></th><th scope="col" className={th}><Term>Part of the risk</Term></th><th scope="col" className={`${th} hidden sm:table-cell`}><Term>Volatility</Term></th><th scope="col" className={`${th} hidden sm:table-cell`}><Term>Beta</Term></th></tr></thead>
          <tbody>{rows.map(r => <tr key={r.symbol} className={clsx("border-b border-slate-800", r.weight < 1e-6 && "text-slate-400")}>
            <td className="px-2 py-2"><span className="font-medium text-slate-100">{r.symbol}</span>{r.locked && <span className="ml-2 text-xs text-amber-300">fixed</span>}<span className="block text-xs text-slate-400">{r.sector ?? "No sector"}</span>
              <span className="mt-1 block h-1.5 rounded-r bg-[var(--chart-1)]" style={{ width: `${Math.max(0, (100 * r.weight) / top)}%` }} aria-hidden /></td>
            <td className={`${td} text-slate-100`}>{share(r.weight, 1)}</td>{drift && <td className={td}>{share(now[r.symbol] ?? 0, 1)}</td>}<td className={td}>{usd(r.dollars)}</td><td className={td}>{share(r.risk_share, 1)}</td><td className={`${td} hidden sm:table-cell`}>{share(r.volatility)}</td><td className={`${td} hidden sm:table-cell`}>{r.beta.toFixed(2)}</td></tr>)}</tbody></table></div></Block>
        <div className="space-y-5">
          {k && <Block title="Where the risk comes from"><ul className="space-y-2">{k.causes.filter(c => Math.abs(c.share) >= 0.005).sort((x, y) => y.share - x.share).map(c => <li key={c.cause}><span className="flex justify-between gap-3"><span>{c.cause}</span><span className="tabular-nums text-slate-100">{share(c.share)}</span></span>
            <span className="mt-1 block h-1.5 rounded bg-slate-700" aria-hidden><span className={clsx("block h-1.5 rounded", c.share > 0.5 ? "bg-amber-400" : "bg-[var(--chart-1)]")} style={{ width: `${Math.min(100, Math.max(0, 100 * c.share))}%` }} /></span></li>)}</ul>
            <p className="mt-3 text-xs text-slate-400">The mix moves {k.beta.toFixed(2)} times as much as SPY.{k.causes[0].share > 0.5 && " More than half of its risk is the market itself."}</p></Block>}
          {k && <Block title="Price of each limit">{dear.length ? <dl>{dear.map(l => <div key={l.limit} className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="text-slate-300">{limitName(l.limit)}<span className="block text-xs text-slate-400">{l.limit === "market" ? l.bound.toFixed(2) : share(l.bound)}, all used</span></dt>
            <dd className="text-right tabular-nums text-slate-100">{l.risk_less != null ? `${(100 * l.risk_less).toFixed(2)} points less volatility` : `${usd((l.a_year ?? 0) * a.amount)} a year`}</dd></div>)}</dl> : <p className="text-slate-300">{a.method === "equal" ? "Equal risk is a rule, not a best answer, so its limits have no price." : "No limit is in the way."}</p>}
            {dear.length > 0 && <p className="mt-2 text-xs text-slate-400">What a limit one tenth looser would bring. Information only.</p>}</Block>}
        </div></div>
      {a.method !== "growth" && <Block title="How the method did afterwards">{a.later ? <><table className="w-full"><thead className="text-xs text-slate-400"><tr><td />{["Return a year", "Volatility", "Worst fall"].map(h => <th key={h} scope="col" className={th}><Term>{h}</Term></th>)}</tr></thead>
        <tbody>{([[METHODS[a.method][0], a.later.method], ["Equal parts", a.later.equal]] as const).map(([n, x]) => <tr key={n} className="border-t border-slate-800"><th scope="row" className="px-2 py-2 text-left font-normal">{n}</th><td className={td}>{pct(x.return)} <span className="text-slate-400">± {share(x.error, 0)}</span></td><td className={td}>{share(x.volatility, 1)}</td><td className={td}>{share(x.worst_fall, 1)}</td></tr>)}</tbody></table>
        <p className="mt-2 text-xs text-slate-400">Worked out on the 250 days before each of {a.later.quarters} quarters and held through it, before costs.{a.later.without_answer > 0 && ` In ${a.later.without_answer} no mix kept to the limits.`} The returns lie within each other's error: this shows how steady the risk was, not which earns more.</p></> : <p className="text-slate-300">The names share too few days to test it.</p>}</Block>}
      {out.length > 0 && <details open={out.length < 6}><summary className="cursor-pointer text-amber-300">{out.length} left out</summary><ul className="mt-2">{out.map(([s, why]) => <li key={s} className="flex gap-3 border-t border-slate-800 py-1.5"><span className="w-24 shrink-0 text-slate-100">{s}</span><span className="text-slate-300">{why}</span></li>)}</ul></details>}
      <p className="text-xs text-slate-400">{a.shared_days} days that all names have, up to {date(a.day)}.{a.proof && ` The solver proved that no better mix exists within these limits, to ${a.proof.gap.toExponential(0)}.`}</p>
    </div>);
}
