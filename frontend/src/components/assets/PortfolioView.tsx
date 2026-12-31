import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import clsx from "clsx";
import { analyticsApi, type PortfolioOptimizationResult } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

const METHODS = [["risk_parity", "Equal risk", "Every name adds the same risk. Needs no forecast."], ["mvo", "Best past Sharpe", "The best mix looking back. It leans on what already went well."]] as const;
const share = (v: number) => `${(v * 100).toFixed(1)}%`;

/** Weights for the chosen names from past prices, beside equal weights and beside what the method did afterwards. No orders. */
export function PortfolioView({ symbols }: { symbols: string[] }) {
  const n = symbols.length, least = Math.ceil(100 / Math.max(n, 1));
  const [method, setMethod] = useState<string>("risk_parity");
  const [cap, setCap] = useState(40);
  const most = Math.min(100, Math.max(cap, least));
  const [got, setGot] = useState<{ key: string; r?: PortfolioOptimizationResult; error?: string }>();
  const ok = n >= 2 && n <= 30, key = `${symbols.join()}|${method}|${most}`;
  useEffect(() => {
    if (!ok) return;
    let stop = false;
    const t = window.setTimeout(() => analyticsApi.optimize({ tickers: symbols.map(s => s.replace("/", "-")), method, max_weight: most / 100 })
      .then(r => { if (!stop) setGot({ key, r }); }, e => { if (!stop) setGot({ key, error: (e as Error).message }); }), 400);
    return () => { stop = true; window.clearTimeout(t); };
  }, [key]);  // eslint-disable-line react-hooks/exhaustive-deps
  if (!ok) return <p className="text-sm text-slate-300">{n < 2 ? "Tick at least two names in the list." : `${n} names are chosen. Thirty is the most; untick some.`}</p>;
  const r = got?.r, about = METHODS.find(m => m[0] === method)!;
  const rows = r ? Object.entries(r.optimal_weights).sort((a, b) => b[1] - a[1]) : [];
  const top = rows[0]?.[1] || 1;
  const later = r?.later_data;
  return (
    <div className="space-y-5 text-sm text-slate-200">
      <div className="space-y-2">
        <div role="radiogroup" aria-label="Method" className="flex">{METHODS.map(m => <button key={m[0]} role="radio" aria-checked={method === m[0]} onClick={() => setMethod(m[0])}
          className={clsx("border-b-2 px-2.5 py-1.5", method === m[0] ? "border-brand-400 text-slate-100" : "border-transparent text-slate-400 hover:text-slate-200")}>{m[1]}</button>)}</div>
        <p className="text-slate-300">{about[2]}</p>
        <label className="flex items-center gap-3 text-slate-300">At most {most}% in one name
          <input type="range" min={Math.max(5, least)} max={100} step={5} value={most} onChange={e => setCap(Number(e.target.value))} className="w-40 accent-brand-500" /></label>
      </div>
      {!got ? <p className="text-slate-400">Loading prices and solving…</p> : <div className={clsx("space-y-5", got.key !== key && "opacity-40")}>
        {got.error && <p role="alert" className="text-red-400">{got.error}</p>}
        {r && <>
          <div><h3 className="mb-1 font-medium text-slate-100">Weights</h3>
            <ul>{rows.map(([s, w]) => <li key={s} className="grid grid-cols-[6rem_1fr_4rem] items-center gap-3 py-1"><span>{s}</span>
              <span className="h-2 rounded-r bg-[var(--chart-1)]" style={{ width: `${Math.max(0, (100 * w) / top)}%` }} aria-hidden /><span className="text-right tabular-nums">{share(w)}</span></li>)}</ul></div>
          <div><h3 className="mb-1 font-medium text-slate-100">Did the method work afterwards?</h3>
            {later ? <><table className="w-full"><thead className="text-xs text-slate-400"><tr><td />{["Return a year", "Volatility", "Sharpe"].map(h => <th key={h} scope="col" className="py-1 text-right font-normal">{h}</th>)}</tr></thead>
              <tbody>{([[about[1], later.method], ["Equal weights", later.equal_weight]] as const).map(([l, x]) => <tr key={l} className="border-t border-slate-700"><th scope="row" className="py-1.5 text-left font-normal">{l}</th>
                <td className="text-right tabular-nums">{share(x.return)}</td><td className="text-right tabular-nums">{share(x.volatility)}</td><td className="text-right tabular-nums">{x.sharpe_ratio.toFixed(2)}</td></tr>)}</tbody></table>
              <p className="mt-1 text-xs text-slate-400">Fitted on earlier prices, then measured on the next quarter, {later.quarters} times. That few quarters cannot prove one is better.</p></>
              : <p className="text-slate-300">There is too little shared history to test it.</p>}</div>
          <p className="text-xs text-slate-400">{r.shared_days} days that all names have, {r.from} to {r.to}. Past prices, not a forecast. No order is placed: open a name to trade it, or see <Link className="text-brand-400 hover:underline" to={sectionUrl("risk", "rebalance")}>Portfolios</Link>.</p>
        </>}
      </div>}
    </div>
  );
}
