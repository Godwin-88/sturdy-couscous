import { useState } from "react";
import clsx from "clsx";
import { AdminKeyBox } from "@/components/AdminKeyBox";
import { Term } from "@/components/info/Info";
import { Failed, Loading } from "@/components/OperatePages";
import { share } from "@/components/backtest/BacktestsPage";
import { field, primary } from "@/components/options/query";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi } from "@/lib/api";

const num = (v: number) => String(+(100 * v).toFixed(4));
const chance = (v: number | null) => (v == null ? "" : v > 0.995 ? "Above 99%" : v < 0.005 ? "Below 1%" : share(v));

/** What the size of the bets means for the goal: the chance to reach it, and of losing more than was accepted (plan SR8). */
export function GoalPane() {
  const [f, setF] = useState<number>(), { data: g, error, refresh } = usePolling(() => tradingApi.goals(f), 300_000, [f]);
  const [edit, setEdit] = useState<{ gain: string; loss: string; years: string; cut: boolean }>(), [why, setWhy] = useState(""), [busy, setBusy] = useState(false), [fault, setFault] = useState<string>();
  if (error && !g) return <Failed what="The goal could not be read" error={error} />;
  if (!g) return <Loading />;
  const e = edit ?? { gain: num(g.goal_gain), loss: num(g.largest_loss_accepted), years: String(g.goal_years), cut: g.enforce_drawdown_size_cap };
  const changes = ([["goal_gain", Number(e.gain) / 100, g.goal_gain], ["largest_loss_accepted", Number(e.loss) / 100, g.largest_loss_accepted], ["goal_years", Number(e.years), g.goal_years], ["enforce_drawdown_size_cap", e.cut, g.enforce_drawdown_size_cap]] as const).filter(([, a, b]) => (typeof a === "number" && typeof b === "number" ? Math.abs(a - b) > 1e-9 : a !== b));
  const ok = changes.length > 0 && changes.every(([, v]) => typeof v === "boolean" || Number.isFinite(v)) && why.trim().length > 2;
  const save = async () => { setBusy(true); setFault(undefined); try { for (const [k, v] of changes) await tradingApi.setSetting(k, v, why); setEdit(undefined); setWhy(""); refresh(); } catch (x) { setFault((x as Error).message); } finally { setBusy(false); } };
  const at = f ?? g.in_force, rows = [[`Gain ${num(g.goal_gain)}% before losing ${num(g.largest_loss_accepted)}%`, "target_before_floor"], [`Ever lose ${num(g.largest_loss_accepted)}%`, "ever_to_floor"], ...(g.sharpe ? [[`Gain it within ${g.goal_years} years`, "target_in_time"], [`Lose it within ${g.goal_years} years`, "floor_in_time"]] : [])] as [string, "target_before_floor" | "ever_to_floor" | "target_in_time" | "floor_in_time"][];
  return (
    <div className="space-y-6 text-sm">
      <div><label className="block text-slate-200">Size of the bets: <b className="font-medium tabular-nums text-slate-100">{share(at)}</b> of <Term>Kelly</Term>{Math.abs(at - g.in_force) < 0.005 ? ", in force" : <button className="ml-2 text-brand-400 hover:underline" onClick={() => setF(undefined)}>back to {share(g.in_force)}, in force</button>}
        <input type="range" min={0.05} max={1.5} step={0.05} value={at} onChange={x => setF(Number(x.target.value))} className="mt-2 w-full accent-brand-500" /></label>
        {g.warning && <p className="text-amber-300">Above full Kelly more risk lowers growth.</p>}</div>
      <table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="py-1.5 text-left font-normal">Chance to</th><th scope="col" className="py-1.5 text-right font-normal"><Term>If we are right</Term></th><th scope="col" className="py-1.5 pl-4 text-right font-normal"><Term>If our edge is half</Term></th></tr></thead>
        <tbody>{rows.map(([t, k]) => <tr key={k} className="border-b border-slate-800"><th scope="row" className="py-2 text-left font-normal text-slate-300">{t}</th><td className="text-right tabular-nums text-slate-100">{chance(g[k])}</td><td className={clsx("pl-4 text-right tabular-nums", k.includes("floor") && !k.includes("before") && (g.half_edge?.[k] ?? 1) > 0.05 ? "text-amber-300" : "text-slate-100")}>{g.half_edge ? chance(g.half_edge[k]) : "Only loses"}</td></tr>)}</tbody></table>
      <p className="text-slate-300">To keep the chance of ever losing {num(g.largest_loss_accepted)}% under 5% even with half the edge, the size would have to be {share(g.careful_fraction)} of Kelly. {g.enforce_drawdown_size_cap ? "That is switched on." : "That is strict, so it is switched off."}{!g.sharpe && " How long it takes is not shown: our own record is still too short to say how good the bets are."}</p>
      <form className="space-y-3 border-t border-slate-600 pt-4" onSubmit={x => { x.preventDefault(); if (ok && !busy) void save(); }}>
        <div className="flex items-center justify-between"><h3 className="font-medium text-slate-100">Your goal</h3><AdminKeyBox /></div>
        {([["Gain you aim for", "gain", "%"], ["Largest loss you accept", "loss", "%"], ["Years you give it", "years", ""]] as const).map(([t, k, u]) => <label key={k} className="flex items-center justify-between gap-3"><span className="text-slate-300">{t}</span><span className="flex w-36 items-center gap-2"><input inputMode="decimal" className={`${field} w-24 text-right tabular-nums`} value={e[k]} onChange={x => setEdit({ ...e, [k]: x.target.value })} /><span className="text-slate-400">{u}</span></span></label>)}
        <label className="flex items-start gap-3 text-slate-200"><input type="checkbox" className="mt-0.5 h-4 w-4 accent-brand-500" checked={e.cut} onChange={x => setEdit({ ...e, cut: x.target.checked })} />Cut the agents' sizes so that this loss stays unlikely</label>
        <label className="block"><span className="mb-1 block text-slate-300">Why</span><input className={`${field} w-full`} value={why} onChange={x => setWhy(x.target.value)} /></label>
        {fault && <p role="alert" className="text-red-400">{fault}</p>}<button className={primary} disabled={!ok || busy}>{busy ? "Saving" : "Save"}</button></form>
    </div>);
}
