import { useEffect, useMemo, useState } from "react";
import clsx from "clsx";
import { Block, Term } from "@/components/info/Info";
import { Failed, Loading } from "@/components/OperatePages";
import { button, field, primary, usd } from "@/components/options/query";
import { usePolling } from "@/hooks/usePolling";
import { backtestApi, ideasApi, type Run, type RunCheck, type RunOptions, type RunOrder } from "@/lib/api";
import { date } from "./BacktestsPage";

const GOOD_IC = 0.05;
const tidy = (v: number) => String(+v.toFixed(4));
const numbers = (s: string) => s.split(/[,;\s]+/).filter(Boolean).map(Number);

/** A new test, empty or filled from an old one. What it will use, and why it would be refused, is asked while it is written. */
export function NewRun({ from, closed, made, idea, names }: { from?: Run; closed: boolean; made: (id: string) => void; idea?: string; names?: string[] }) {
  const { data, error } = usePolling(backtestApi.options, 600_000);
  if (error && !data) return <Failed what="The choices could not be read" error={error} />;
  if (!data) return <Loading />;
  if (!data.first) return <p className="text-sm text-slate-300">The state of the market on past days has not been worked out yet. The agent does it in its next cycle; a test can be made after that.</p>;
  return <Form key={from?.run_id ?? "empty"} o={data} from={from} closed={closed} made={made} idea={idea} asked={names} />;
}

function Form({ o, from, closed, made, idea, asked }: { o: RunOptions; from?: Run; closed: boolean; made: (id: string) => void; idea?: string; asked?: string[] }) {
  const old = from?.spec, yesterday = new Date(Date.now() - 864e5).toISOString().slice(0, 10);
  const [name, setName] = useState(from ? `${from.name}${closed ? ", closed days" : " again"}`.slice(0, 80) : "");
  const [start, setStart] = useState(old?.start ?? o.first!), [end, setEnd] = useState(closed ? yesterday : old?.end ?? yesterday);
  const [capital, setCapital] = useState(String(old?.capital ?? 10_000)), [names, setNames] = useState<string[]>(old?.names ?? asked ?? o.names), [add, setAdd] = useState("");
  const [only, setOnly] = useState<string[]>(old?.only ?? []), [trusted, setTrusted] = useState(!!old && Object.keys(old.trust).length > 0);
  const [ic, setIc] = useState(tidy(old ? Object.values(old.trust)[0] ?? GOOD_IC : GOOD_IC));
  const [tries, setTries] = useState<Record<string, string>>(() => {
    const won = closed ? from?.summary : null, out: Record<string, string> = {};
    for (const [k, v] of Object.entries(old?.params ?? {})) out[k] = tidy(v);
    if (!won) for (const [k, v] of Object.entries(old?.vary ?? {})) out[k] = v.map(tidy).join(", ");
    return out;
  });
  const [found, setFound] = useState<RunCheck>(), [asking, setAsking] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState<string>(), [sure, setSure] = useState(false);

  // The closed days are opened for the chosen variant, which only the finished test knows.
  useEffect(() => { if (closed && from) backtestApi.run(from.run_id).then(r => r.result && setTries(t => ({ ...t, ...Object.fromEntries(Object.entries(r.result!.variants[r.result!.chosen].params).map(([k, v]) => [k, tidy(v)])) })), () => undefined); }, [closed, from]);

  const speaks = o.strategies.filter(s => s.speaks);
  const order = useMemo<RunOrder>(() => {
    const params: Record<string, number> = {}, vary: Record<string, number[]> = {};
    for (const [k, v] of Object.entries(tries)) { const x = numbers(v); if (x.length === 1) params[k] = x[0]; else if (x.length > 1) vary[k] = x; }
    return { name, start, end, names, capital: Number(capital), warmup: old?.warmup || 504, only, params, vary, open_locked: closed,
      trust: trusted ? Object.fromEntries((only.length ? only : speaks.map(s => s.name)).map(s => [s, Number(ic)])) : {} };
  }, [name, start, end, names, capital, only, trusted, ic, tries, closed]);  // eslint-disable-line react-hooks/exhaustive-deps
  const key = JSON.stringify({ ...order, name: "" }), broken = Object.values(tries).some(v => numbers(v).some(n => !Number.isFinite(n))) || !Number.isFinite(order.capital);

  useEffect(() => {
    if (broken) { setFound({ ok: false, refused: ["a field that should hold numbers holds something else"] }); return; }
    setAsking(true); let on = true;
    const t = setTimeout(() => backtestApi.check(order).then(r => on && setFound(r), e => on && setFound({ ok: false, refused: [String((e as Error).message ?? e)] })).finally(() => on && setAsking(false)), 400);
    return () => { on = false; clearTimeout(t); };
  }, [key]);  // eslint-disable-line react-hooks/exhaustive-deps

  const send = async (e: React.FormEvent) => { e.preventDefault(); setBusy(true); setError(undefined); try { const id = (await backtestApi.start(order)).run_id; if (idea) await ideasApi.link(idea, "test", id).catch(() => undefined); made(id); } catch (x) { setError((x as Error).message); setBusy(false); } };
  const addNames = () => { const more = add.toUpperCase().split(/[,;\s]+/).filter(Boolean); setNames([...new Set([...names, ...more])]); setAdd(""); };
  const pick = (s: string) => setOnly(only.includes(s) ? only.filter(x => x !== s) : [...only, s]);
  const ok = !!found?.ok && !found.refused.length, label = "mb-1 block text-slate-300";

  return (
    <form onSubmit={send} className="grid items-start gap-5 text-sm xl:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="space-y-5">
        {idea && <p className="text-slate-300">This test will be linked to your idea.</p>}
        {closed && <p className="rounded-lg border border-amber-500/40 p-3 text-amber-300">This uses the one look at the closed days. Everything except the name should stay as it was in the test before.</p>}
        <Block title="What and when">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="sm:col-span-2"><label className={label} htmlFor="bt-name">Name of the test</label><input id="bt-name" className={clsx(field, "w-full")} value={name} maxLength={80} placeholder="For example: momentum on sector funds" onChange={e => setName(e.target.value)} /></div>
            <div><label className={label} htmlFor="bt-start">First day</label><input id="bt-start" type="date" min={o.begins ?? undefined} className={clsx(field, "w-full")} value={start} onChange={e => setStart(e.target.value)} /></div>
            <div><label className={label} htmlFor="bt-end">Last day</label><input id="bt-end" type="date" className={clsx(field, "w-full")} value={end} onChange={e => setEnd(e.target.value)} /></div>
            <div><label className={label} htmlFor="bt-money">Money at the start, in dollars</label><input id="bt-money" inputMode="numeric" className={clsx(field, "w-full")} value={capital} onChange={e => setCapital(e.target.value)} /></div>
          </div>
        </Block>
        <Block title="Names it may trade" action={<select aria-label="Take a list" value="" onChange={e => setNames(o.lists.find(l => l.name === e.target.value)?.names ?? names)} className="h-9 rounded-lg border border-slate-600 bg-slate-950 px-2 text-sm text-slate-100"><option value="">Take a list</option>{o.lists.map(l => <option key={l.name} value={l.name}>{l.name} ({l.names.length})</option>)}</select>}>
          <ul className="flex max-h-40 flex-wrap gap-2 overflow-y-auto">{names.map(n => <li key={n}><button type="button" onClick={() => setNames(names.filter(x => x !== n))} aria-label={`Take out ${n}`} className="rounded border border-slate-600 px-2 py-1 text-slate-100 hover:border-red-400">{n} <span aria-hidden="true" className="text-slate-400">×</span></button></li>)}</ul>
          <div className="mt-3 flex gap-2"><input aria-label="Add names" className={clsx(field, "min-w-0 flex-1")} value={add} placeholder="Add names, such as XLK, XLV" onChange={e => setAdd(e.target.value)} onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); addNames(); } }} /><button type="button" className={button} onClick={addNames} disabled={!add.trim()}>Add</button></div>
        </Block>
        <Block title="Signals">
          <fieldset><legend className="sr-only">Which signals</legend>
            <label className="flex items-start gap-2 py-1"><input type="radio" className="mt-1" checked={!only.length} onChange={() => setOnly([])} /><span><span className="text-slate-100">All that the platform runs</span><span className="block text-slate-400">Every strategy and formula of the knowledge graph</span></span></label>
            <label className="flex items-start gap-2 py-1"><input type="radio" className="mt-1" checked={only.length > 0} onChange={() => setOnly(speaks.slice(0, 1).map(s => s.name))} /><span className="text-slate-100">Only the ones I choose</span></label></fieldset>
          {only.length > 0 && <ul className="mt-2 max-h-64 overflow-y-auto border-t border-slate-600">{speaks.map(s => <li key={s.name} className="border-b border-slate-800"><label className="flex items-start gap-3 py-2"><input type="checkbox" className="mt-1" checked={only.includes(s.name)} onChange={() => pick(s.name)} /><span><span className="text-slate-100">{s.name}</span>{s.target && <span className="text-slate-400">, trades {s.target}</span>}{s.says && <span className="block text-slate-400">{s.says}</span>}</span></label></li>)}</ul>}
          <fieldset className="mt-4 border-t border-slate-600 pt-3"><legend className="sr-only">How they are believed</legend>
            <label className="flex items-start gap-2 py-1"><input type="radio" className="mt-1" checked={!trusted} onChange={() => setTrusted(false)} /><span><span className="text-slate-100">They must prove themselves, as in real trading</span><span className="block text-slate-400">Two years of forecasts without orders come first. A signal without proof gets no money.</span></span></label>
            <label className="flex items-start gap-2 py-1"><input type="radio" className="mt-1" checked={trusted} onChange={() => setTrusted(true)} /><span><span className="text-slate-100">Trust them from the first day</span><span className="block text-slate-400">Answers only what would happen if they work. It cannot be used as proof.</span></span></label>
            {trusted && <div className="ml-6 mt-2"><label className={label} htmlFor="bt-ic"><Term>Assumed skill</Term></label><input id="bt-ic" inputMode="decimal" className={clsx(field, "w-28")} value={ic} onChange={e => setIc(e.target.value)} /><span className="ml-3 text-slate-400">0.05 is already good, 0.2 is the most</span></div>}</fieldset>
        </Block>
        <Block title="Numbers to try">
          <p className="mb-3 text-slate-300">Left empty, the agent's own number is used. Several values, divided by commas, make one variant each, and every variant counts as an attempt.</p>
          <ul>{o.params.map(p => <li key={p.id} className="grid items-center gap-x-4 gap-y-1 border-b border-slate-800 py-2 sm:grid-cols-[1fr_12rem]"><label htmlFor={`bt-${p.id}`} className="text-slate-100">{p.title}<span className="block text-xs text-slate-400">Now {tidy(p.now)}; from {tidy(p.low)} to {tidy(p.high)}</span></label>
            <input id={`bt-${p.id}`} className={clsx(field, "w-full")} placeholder={tidy(p.now)} value={tries[p.id] ?? ""} onChange={e => setTries({ ...tries, [p.id]: e.target.value })} /></li>)}</ul>
        </Block>
      </div>
      <div className="xl:sticky xl:top-0"><Block title="Before it starts">
        <div aria-live="polite" className={clsx(asking && "opacity-60")}>
          {!found ? <p className="text-slate-300">Checking…</p> : <>
            {found.first && <dl>{([["Days it uses", `${found.days}, ${date(found.first)} to ${date(found.last!)}`], ["Variants", String(found.variants)], ["Attempts", `${found.earlier} before on these signals`], ["Money", usd(order.capital)], ["Names", String(names.length)]] as [string, string][])
              .map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="text-slate-400"><Word>{k}</Word></dt><dd className="text-right tabular-nums text-slate-100">{v}</dd></div>)}</dl>}
            {found.note && <p className="mt-3 text-slate-300">{found.note}</p>}
            {found.refused.map(w => <p key={w} role="alert" className="mt-3 text-amber-300">It cannot start: {w}.</p>)}</>}
        </div>
        {closed && <label className="mt-4 flex items-start gap-2 text-slate-200"><input type="checkbox" className="mt-1" checked={sure} onChange={e => setSure(e.target.checked)} />I know that these days cannot be used again for these signals.</label>}
        {error && <p role="alert" className="mt-3 text-red-400">{error}</p>}
        <button className={clsx(primary, "mt-4 w-full")} disabled={busy || asking || !ok || (closed && !sure)}>{busy ? "Starting" : closed ? "Open the closed days" : "Start the test"}</button>
      </Block></div>
    </form>);
}
const Word = ({ children }: { children: string }) => <Term>{children}</Term>;
