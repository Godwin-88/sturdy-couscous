import { useState, type ReactNode } from "react";
import clsx from "clsx";
import { Term } from "@/components/info/Info";
import { button, field, primary } from "@/components/options/query";
import { ideasApi, type Idea } from "@/lib/api";
import { said } from "./next";

const VIEW = [["up", "It rises"], ["down", "It falls"], ["other", "Something else"]] as const;
const area = clsx(field, "h-auto w-full py-2");

/** The idea in the person's own words. Everything is asked before anything is tested or bought. */
export function IdeaForm({ of, symbol, done, cancel }: { of?: Idea; symbol?: string; done: (id: string) => void; cancel: () => void }) {
  const [t, setT] = useState({ symbol: of?.symbol ?? symbol ?? "", view: of?.view ?? ("up" as Idea["view"]), claim: of?.claim ?? "", why: of?.why ?? "", refute: of?.refute ?? "", sessions: String(of?.sessions ?? 20), stop: String(of?.stop ?? ""), target: String(of?.target ?? "") });
  const [busy, setBusy] = useState(false), [error, setError] = useState<string>();
  const set = (k: keyof typeof t) => (e: { target: { value: string } }) => setT({ ...t, [k]: e.target.value });
  const ready = [t.claim, t.why, t.refute].every(x => x.trim().length >= 3) && t.symbol.trim() !== "" && Number(t.sessions) >= 1;
  const save = async () => {
    setBusy(true); setError(undefined);
    const level = (x: string) => (t.view === "other" || !x.trim() ? null : Number(x));
    const body = { ...t, symbol: t.symbol.trim().toUpperCase(), sessions: Math.round(Number(t.sessions)), stop: level(t.stop), target: level(t.target) };
    try { done((of ? await ideasApi.rewrite(of.id, body) : await ideasApi.write(body)).id); } catch (e) { setError(said(e)); setBusy(false); }
  };
  const ask = (name: ReactNode, box: ReactNode) => <label className="block"><span className="mb-1 block text-slate-300">{name}</span>{box}</label>;
  // The information mark is a button: inside a label it would take the clicks that are meant for the field.
  const told = (name: string, id: string, box: ReactNode) => <div><div className="mb-1 flex items-center text-slate-300"><Term id={name}><label htmlFor={id}>{name}</label></Term></div>{box}</div>;
  return (
    <form className="max-w-2xl space-y-5 text-sm" onSubmit={e => { e.preventDefault(); if (ready && !busy) void save(); }}>
      <div className="grid gap-4 sm:grid-cols-[10rem_minmax(0,1fr)]">
        {ask("Stock, fund or coin", <input autoFocus={!t.symbol} className={clsx(field, "w-full")} value={t.symbol} maxLength={15} onChange={set("symbol")} placeholder="SPY or BTC/USD" />)}
        <div><span className="mb-1 block text-slate-300">What will the price do?</span><div role="group" aria-label="Direction" className="flex gap-1 rounded-lg border border-slate-600 p-0.5">
          {VIEW.map(([id, name]) => <button key={id} type="button" aria-pressed={t.view === id} onClick={() => setT({ ...t, view: id })} className={clsx("flex-1 rounded-md py-1.5", t.view === id ? "bg-brand-600 font-medium text-white" : "text-slate-300 hover:bg-slate-800")}>{name}</button>)}</div></div>
      </div>
      {told("What you expect", "idea-claim", <textarea id="idea-claim" rows={2} className={area} value={t.claim} maxLength={2000} onChange={set("claim")} placeholder="SPY ends higher than today within 20 trading days" />)}
      {ask("Why should that happen?", <textarea rows={3} className={area} value={t.why} maxLength={2000} onChange={set("why")} />)}
      {told("What would prove you wrong", "idea-refute", <textarea id="idea-refute" rows={2} className={area} value={t.refute} maxLength={2000} onChange={set("refute")} placeholder="It closes below last month's low" />)}
      <div className="grid gap-4 sm:grid-cols-3">
        {ask("Trading days you give it", <input className={clsx(field, "w-full")} type="number" min="1" max="750" value={t.sessions} onChange={set("sessions")} />)}
        {t.view !== "other" && <>{ask("Get out as wrong at", <input className={clsx(field, "w-full")} type="number" min="0" step="any" value={t.stop} onChange={set("stop")} placeholder="Price, if any" />)}
          {ask("Get out as done at", <input className={clsx(field, "w-full")} type="number" min="0" step="any" value={t.target} onChange={set("target")} placeholder="Price, if any" />)}</>}
      </div>
      <p className="text-xs text-slate-400">The platform reminds you when one of these is reached. It does not sell for you. You can change the text until a test or an order rests on it.</p>
      {error && <p role="alert" className="text-red-400">{error}</p>}
      <div className="flex gap-2"><button type="submit" disabled={!ready || busy} className={primary}>{busy ? "One moment…" : of ? "Save the change" : "Write it down"}</button><button type="button" className={button} onClick={cancel}>Cancel</button></div>
    </form>
  );
}
