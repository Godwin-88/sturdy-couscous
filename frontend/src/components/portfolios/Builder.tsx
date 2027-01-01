import { useState } from "react";
import clsx from "clsx";
import { X } from "lucide-react";
import { Term } from "@/components/info/Info";
import { button, field, primary } from "@/components/options/query";
import { usePolling } from "@/hooks/usePolling";
import { assetsApi, portfoliosApi, type PortfolioAnswer, type PortfolioRequest } from "@/lib/api";
import { AnswerView, METHODS } from "./AnswerView";

const part = (s: string) => (s.trim() === "" ? null : Number(s) / 100);
const show = (v: number | null | undefined) => (v == null ? "" : String(+(100 * v).toFixed(4)));

/** Names and limits on the left, the answer on the right. Saving works it out again on the server. */
export function Builder({ name: first, from, id, saved, cancel }: { name?: string; from?: Partial<PortfolioRequest>; id?: number; saved: (id: number) => void; cancel: () => void }) {
  const [name, setName] = useState(first ?? ""), [names, setNames] = useState(from?.names ?? []), [universe, setUniverse] = useState(from?.universe ?? ""), [exclude, setExclude] = useState(from?.exclude ?? []), [locked, setLocked] = useState<Record<string, string>>(Object.fromEntries(Object.entries(from?.locked ?? {}).map(([k, v]) => [k, show(v)])));
  const [method, setMethod] = useState<PortfolioRequest["method"]>(from?.method ?? "least"), [amount, setAmount] = useState(String(from?.amount ?? 10000)), [cap, setCap] = useState(show(from?.cap ?? 0.3)), [sector, setSector] = useState(show(from?.sector_cap)), [beta, setBeta] = useState(from?.most_beta == null ? "" : String(from.most_beta));
  const [typed, setTyped] = useState(""), [busy, setBusy] = useState<"solve" | "save">(), [error, setError] = useState<string>(), [got, setGot] = useState<{ key: string; a: PortfolioAnswer }>();
  const lists = usePolling(assetsApi.universes, 600_000).data ?? [];
  const fixed = Object.fromEntries(Object.entries(locked).filter(([k, v]) => v.trim() !== "" && (names.includes(k) || universe)).map(([k, v]) => [k, Number(v) / 100]));
  const ask: PortfolioRequest = { names, universe: universe || null, exclude, method, amount: Number(amount), cap: part(cap) ?? 1, sector_cap: part(sector), most_beta: beta.trim() === "" || method === "growth" ? null : Number(beta), locked: method === "growth" ? {} : fixed }, key = JSON.stringify(ask);
  const good = (names.length > 1 || !!universe) && ask.amount > 0 && ask.cap > 0 && ask.cap <= 1 && [ask.sector_cap, ask.most_beta, ...Object.values(fixed)].every(v => v == null || Number.isFinite(v));
  const add = () => { const more = typed.toUpperCase().split(/[\s,;]+/).filter(Boolean); setNames([...new Set([...names, ...more])]); setExclude(exclude.filter(x => !more.includes(x))); setTyped(""); };
  const run = async (what: "solve" | "save", f: () => Promise<void>) => { setBusy(what); setError(undefined); try { await f(); } catch (e) { setError((e as Error).message); } finally { setBusy(undefined); } };
  const solve = () => run("solve", async () => setGot({ key, a: await portfoliosApi.solve(ask) }));
  const save = () => run("save", async () => { const r = id ? await portfoliosApi.change(id, name, ask) : await portfoliosApi.create(name, ask); saved(r.id); });
  const box = (label: string, v: string, set: (v: string) => void, unit: string, hint?: string) => (
    <label className="block"><span className="mb-1 block text-slate-300"><Term>{label}</Term></span><span className="flex items-center gap-2"><input className={`${field} w-28 text-right tabular-nums`} inputMode="decimal" value={v} placeholder={hint} onChange={e => set(e.target.value)} /><span className="text-slate-400">{unit}</span></span></label>);
  return (
    <div className="grid items-start gap-6 xl:grid-cols-[22rem_minmax(0,1fr)]">
      <form className="space-y-5 text-sm" onSubmit={e => { e.preventDefault(); if (typed.trim()) add(); else if (good && !busy) void solve(); }}>
        <label className="block"><span className="mb-1 block text-slate-300">Name of the portfolio</span><input className={`${field} w-full`} value={name} maxLength={80} onChange={e => setName(e.target.value)} placeholder="Quiet mix" /></label>
        <fieldset className="space-y-2"><legend className="mb-1 font-medium text-slate-100">What may be in it</legend>
          <select aria-label="A list" className={`${field} w-full`} value={universe} onChange={e => setUniverse(e.target.value)}><option value="">No list, only the names below</option>{lists.map(u => <option key={u.name} value={u.name}>{u.agent ? "Agent may trade" : u.name}{u.filter ? "" : ` (${u.members.length})`}</option>)}</select>
          <span className="flex gap-2"><input aria-label="Add names" className={`${field} min-w-0 flex-1`} value={typed} onChange={e => setTyped(e.target.value)} placeholder="AAPL, SPY, BTC/USD" /><button type="submit" className={button} disabled={!typed.trim()}>Add</button></span>
          {names.length > 0 && <ul className="max-h-72 overflow-y-auto">{names.map(s => <li key={s} className="flex items-center gap-2 border-b border-slate-800 py-1"><span className="min-w-0 flex-1 truncate text-slate-100">{s}</span>
            {method !== "growth" && <input aria-label={`Fixed part of ${s}, in %`} className="h-7 w-20 rounded border border-slate-600 bg-slate-950 px-2 text-right text-xs tabular-nums text-slate-100" inputMode="decimal" placeholder="free" value={locked[s] ?? ""} onChange={e => setLocked({ ...locked, [s]: e.target.value })} />}{method !== "growth" && <span className="text-xs text-slate-400">%</span>}
            <button type="button" aria-label={`Take ${s} out`} className="rounded p-1 text-slate-400 hover:bg-slate-700" onClick={() => { setNames(names.filter(x => x !== s)); if (universe) setExclude([...new Set([...exclude, s])]); }}><X size={14} /></button></li>)}</ul>}
          {universe && <label className="block"><span className="mb-1 block text-slate-300">Leave these out</span><input className={`${field} w-full`} value={exclude.join(", ")} onChange={e => setExclude(e.target.value.toUpperCase().split(/,\s*/))} placeholder="None" /></label>}
          {names.length > 0 && method !== "growth" && <p className="text-xs text-slate-400">A figure beside a name fixes its part; the rest is divided over the free ones.</p>}</fieldset>
        <fieldset><legend className="mb-1 font-medium text-slate-100">How to divide</legend>{(Object.keys(METHODS) as (keyof typeof METHODS)[]).map(m => <label key={m} className={clsx("mt-1 flex cursor-pointer gap-3 rounded-lg border px-3 py-2", method === m ? "border-brand-400 bg-slate-900" : "border-slate-700 hover:bg-slate-900")}>
          <input type="radio" name="method" className="mt-1 accent-brand-500" checked={method === m} onChange={() => setMethod(m)} /><span><span className="text-slate-100">{METHODS[m][0]}</span><span className="block text-xs text-slate-400">{METHODS[m][1]}</span></span></label>)}</fieldset>
        <fieldset className="grid grid-cols-2 gap-3"><legend className="mb-1 font-medium text-slate-100">Amount and limits</legend>{box("Amount", amount, setAmount, "$")}{box("Most in one name", cap, setCap, "%")}{box("Most in one sector", sector, setSector, "%", "no limit")}{method !== "growth" && box("Market beta at most", beta, setBeta, "", "no limit")}</fieldset>
        {error && <p role="alert" className="text-red-400">{error}</p>}
        <div className="flex flex-wrap gap-2"><button type="button" className={primary} disabled={!good || !!busy} onClick={() => void solve()}>{busy === "solve" ? "Loading prices and solving…" : "Work it out"}</button>
          <button type="button" className={button} disabled={!got || got.key !== key || !name.trim() || !!busy} title={!got || got.key !== key ? "Work it out first" : !name.trim() ? "Give it a name" : undefined} onClick={() => void save()}>{busy === "save" ? "Saving…" : id ? "Save as a new version" : "Save"}</button><button type="button" className={button} onClick={cancel}>Cancel</button></div>
      </form>
      <div className={clsx(got && got.key !== key && "opacity-50")}>{got ? <AnswerView a={got.a} /> : <p className="text-sm text-slate-300">Choose names and limits, then work it out. Nothing is ordered here: a saved portfolio shows the orders it would take, and you send them with your admin key.</p>}</div>
    </div>);
}
