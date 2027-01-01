import OpenInWorkspace from "@/components/workspace/OpenInWorkspace";
import { Term } from "@/components/info/Info";
import clsx from "clsx";
import { usePolling } from "@/hooks/usePolling";
import { optionsApi } from "@/lib/api";
import { expiryName, field, fromAgent, occName, type Opt, parseOcc, readLegs, usd, writeLegs } from "./query";

const REGIMES = [["Trending", "Trending"], ["MeanReverting", "Returning to its mean"], ["LowVolatility", "Quiet"], ["HighVolatility", "Volatile"], ["Recovery", "Recovery"], ["Crisis", "Crisis"], ["SystemicStress", "Systemic stress"]] as const;
const state = (r: string) => REGIMES.find(x => x[0] === r)?.[1] ?? "Neutral";

/** Structures that fit the state of the market, ranked by what they win against what they can lose. */
export function Ideas({ q }: { q: Opt }) {
  const regime = q.params.get("state") ?? "", strategy = q.params.get("strategy") ?? "", careful = q.params.get("careful") === "1";
  const { data, error, loading } = usePolling(() => optionsApi.suggestions(q.name!, { expiration: q.expiry, regime: regime || undefined, strategy: strategy || undefined, lens: careful ? "defensive" : "average" }), 120_000, [q.name, q.expiry, regime, strategy, careful]);
  const open = writeLegs(q.legs);
  return (
    <div className="px-4 py-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Market state" className={field} value={regime} onChange={e => q.set({ state: e.target.value || null }, true)}><option value="">{data && !regime ? `Measured state: ${state(data.regime)}` : "Measured state"}</option>{REGIMES.map(([id, label]) => <option key={id} value={id}>If it were: {label.toLowerCase()}</option>)}</select>
        <select aria-label="Structure" className={field} value={strategy} onChange={e => q.set({ strategy: e.target.value || null }, true)}><option value="">Every structure that fits</option>{data?.all_strategies.map(s => <option key={s.name}>{s.name}</option>)}</select>
        <label className="flex items-center gap-2 text-slate-300"><input type="checkbox" className="h-4 w-4 accent-brand-500" checked={careful} onChange={e => q.set({ careful: e.target.checked ? "1" : null }, true)} />Count losses harder, 5% of the account at most</label>
      </div>
      <p className="mt-2 text-xs text-slate-400">These structures fit the state of the market. "Expected" is what one is worth by our own volatility forecast and proven signals, less its price and all costs. The agent does not trade them until their results prove skill.</p>
      {error && <p role="alert" className="mt-4 text-red-400">No ideas: {error}</p>}
      {!data ? loading && <p className="mt-4 text-slate-300">Building and pricing each structure…</p> : <>
        {!data.suggestions.length && <p className="mt-4 text-slate-300">{!data.active_strategies.length ? "The knowledge graph names no option structure for this state of the market." : "Nothing fits and passes now."}{data.rejected.length ? " The reasons are below." : ""}</p>}
        {data.suggestions.length > 0 && <table className={clsx("mt-3 w-full", loading && "opacity-50")}>
          <thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">Structure</th><th scope="col" className="px-2 text-right font-normal"><Term>Expected</Term></th><th scope="col" className="px-2 text-right font-normal"><Term>Can win</Term></th><th scope="col" className="px-2 text-right font-normal"><Term>Can lose</Term></th><th scope="col" className="hidden px-2 text-right font-normal sm:table-cell"><Term>Cost in and out</Term></th></tr></thead>
          <tbody>{data.suggestions.map((s, i) => {
            const legs = readLegs(writeLegs(fromAgent(s.legs))), o = legs.length ? parseOcc(legs[0].symbol) : null, id = writeLegs(legs);
            return (
              <tr key={i} aria-current={open === id} onClick={() => q.set({ legs: id, expiry: o?.expiry ?? null })} className={clsx("cursor-pointer border-b border-slate-800 align-top hover:bg-slate-900", open === id && "bg-slate-800")}>
                <td className="px-2 py-2"><button className="text-left font-medium text-slate-100 hover:underline">{s.strategy}</button>{legs.length > 0 && <OpenInWorkspace symbol={s.strategy} contracts={legs.map(l => l.symbol)} className="ml-1 align-middle text-slate-400 hover:text-slate-100" />}
                  <span className="block text-xs text-slate-400">{o && expiryName(o.expiry)}: {legs.map(l => `${l.quantity > 0 ? "buy" : "sell"} ${Math.abs(l.quantity)} × ${occName(parseOcc(l.symbol)!)}`).join(", ")}</span>
                  <span className={clsx("block text-xs", s.worth_it ? "text-slate-300" : "text-amber-300")}>{s.worth_it && s.value ? `Of ${usd(s.value.before_costs)} before costs, ${usd(s.value.from_volatility)} comes from volatility and ${usd(s.value.from_direction)} from direction` : s.value?.why_not ? `Not worth it: ${s.value.why_not}` : "Its worth is not known"}</span></td>
                <td className={clsx("px-2 py-2 text-right tabular-nums", s.worth_it ? "text-emerald-400" : "text-slate-300")}>{s.value ? usd(s.value.edge) : "Not known"}{s.worth_it && s.value?.contracts != null && <span className="block text-xs text-slate-300">{s.value.contracts ? `up to ${s.value.contracts} ${s.value.contracts === 1 ? "set" : "sets"}` : "smaller than one set"}</span>}</td>
                <td className="px-2 py-2 text-right tabular-nums text-slate-100">{s.max_profit_low === null ? "Unlimited" : usd(s.max_profit_low)}</td>
                <td className="px-2 py-2 text-right tabular-nums text-slate-100">{s.loss_unlimited ? "Unlimited" : usd(s.max_loss)}{!s.loss_unlimited && s.max_loss_pct_nav !== null && <span className="block text-xs text-slate-400">{s.max_loss_pct_nav.toFixed(1)}% of the account</span>}</td>
                <td className="hidden px-2 py-2 text-right tabular-nums text-slate-300 sm:table-cell">{s.round_trip != null && usd(s.round_trip)}</td>
              </tr>); })}</tbody></table>}
        {data.rejected.length > 0 && <details className="mt-4"><summary className="cursor-pointer text-slate-300">{data.rejected.length} left out</summary>
          <ul className="mt-2">{data.rejected.map((r, i) => <li key={i} className="flex gap-3 border-t border-slate-800 py-1.5"><span className="w-48 shrink-0 text-slate-200">{r.strategy}{r.expiration && <span className="block text-xs text-slate-400">{expiryName(r.expiration)}</span>}</span><span className="text-slate-400">{r.reason}</span></li>)}</ul></details>}
      </>}
    </div>
  );
}
