import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Check, Search } from "lucide-react";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { AdminKeyBox } from "@/components/TradingControls";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { assetsApi, type Asset, type Universe } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

const KIND: Record<Asset["class"], string> = { stock: "Stock", fund: "Fund", crypto: "Crypto" };
const dollars = (v: number | null) => (v === null ? "Not known" : v >= 1e9 ? `$${(v / 1e9).toFixed(1)} billion` : v >= 1e6 ? `$${(v / 1e6).toFixed(1)} million` : `$${Math.round(v).toLocaleString()}`);
const looksLikeSymbol = (q: string) => /^[A-Za-z]{1,5}([./-][A-Za-z]{1,4})?$/.test(q);
const field = "rounded-lg border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100";

/** Invest, Assets: every name the platform knows, and the lists it belongs to. The search stays in the address. */
export function AssetsPage() {
  const { levels, go } = useDrillDown("assets");
  const [params, setParams] = useSearchParams();
  const get = (k: string) => params.get(k) ?? "";
  const set = (k: string, v: string) => setParams(p => { const n = new URLSearchParams(p); if (v) n.set(k, v); else n.delete(k); return n; }, { replace: true });
  const [text, setText] = useState(get("q"));
  useEffect(() => { const t = setTimeout(() => { if (text !== get("q")) set("q", text); }, 250); return () => clearTimeout(t); });
  const [found, setFound] = useState(0);   // names looked up: the list is read again
  const query = `${params}#${found}`;
  const symbol = levels.join("/") || undefined;
  const universes = usePolling(assetsApi.universes, 60_000);
  useCrumbLabel(symbol ? sectionUrl("assets", ...levels) : null, symbol);
  const open = (s: string) => go(...s.split("/"));
  const list = (
    <>
      <h1 className="text-xl font-semibold text-slate-100">Assets</h1>
      <div className="mt-4 flex flex-wrap gap-2">
        <label className="relative min-w-[14rem] flex-1"><span className="sr-only">Symbol or name</span>
          <Search size={16} className="absolute left-3 top-2.5 text-slate-400" aria-hidden />
          <input value={text} onChange={e => setText(e.target.value)} placeholder="Symbol or name" className={`${field} w-full pl-9`} /></label>
        <select aria-label="Kind" value={get("class")} onChange={e => set("class", e.target.value)} className={field}>
          <option value="">All kinds</option>{Object.entries(KIND).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <select aria-label="List" value={get("universe")} onChange={e => set("universe", e.target.value)} className={field}>
          <option value="">All lists</option>{(universes.data ?? []).map(u => <option key={u.name} value={u.name}>{u.agent ? "Agent may trade" : u.name}</option>)}</select>
      </div>
      <Results key={query} q={{ q: get("q"), class: get("class"), sector: get("sector"), universe: get("universe") }} chosen={symbol} open={open} setSector={v => set("sector", v)} />
    </>
  );
  return <Split list={list} title={symbol} onClose={() => go()}
    open={symbol ? <Detail key={symbol} symbol={symbol} universes={universes.data ?? []} changed={universes.refresh} loaded={() => setFound(n => n + 1)} /> : undefined} />;
}

function Results({ q, chosen, open, setSector }: { q: { q: string; class: string; sector: string; universe: string }; chosen?: string; open: (s: string) => void; setSector: (v: string) => void }) {
  const { data, error } = usePolling(() => assetsApi.find(q), 60_000);
  if (error && !data) return <Failed what="The register could not be read" error={error} />;
  if (!data) return <Loading />;
  const word = q.q.trim().toUpperCase();
  return (
    <>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-sm text-slate-400">
        <span>{data.assets.length < 100 ? `${data.assets.length} of ${data.total.toLocaleString()}` : `First 100 of ${data.total.toLocaleString()}, most traded first`}</span>
        <select aria-label="Sector" value={q.sector} onChange={e => setSector(e.target.value)} className={field}>
          <option value="">All sectors</option>{data.sectors.map(s => <option key={s}>{s}</option>)}</select>
      </div>
      <ul className="mt-2">{data.assets.map(a => (
        <li key={a.symbol} className="border-t border-slate-600">
          <button onClick={() => open(a.symbol)} aria-current={chosen === a.symbol} className={`flex w-full items-baseline gap-3 px-2 py-2.5 text-left text-sm hover:bg-slate-800 ${chosen === a.symbol ? "bg-slate-800" : ""}`}>
            <span className="w-20 shrink-0 font-medium text-slate-100">{a.symbol}</span>
            <span className="min-w-0 flex-1 truncate text-slate-300">{a.name}</span>
            <span className="hidden w-40 shrink-0 truncate text-slate-400 sm:block">{a.sector ?? KIND[a.class]}</span>
            <span className={`w-24 shrink-0 text-right ${a.status.trade ? "text-slate-400" : "text-emerald-400"}`}>{a.status.trade ? "View only" : "Can trade"}</span>
          </button>
        </li>))}</ul>
      {word && looksLikeSymbol(word) && !data.assets.some(a => a.symbol === word) && (
        <p className="mt-4 text-sm text-slate-300">{word} is not in the register yet. <button onClick={() => open(word)} className="text-brand-400 hover:underline">Look it up</button></p>)}
      {!data.assets.length && !word && <p className="mt-4 text-sm text-slate-300">No name fits. Type a symbol to look it up.</p>}
      {!data.broker_list && <p className="mt-6 text-sm text-slate-400">Names are added one by one as you look them up. <Link className="text-brand-400 hover:underline" to="/settings/connections">Connect Alpaca</Link> to have its whole list of stocks, funds and crypto here.</p>}
    </>
  );
}

function Can({ what, why }: { what: string; why: string | null }) {
  return <li className="flex items-baseline gap-3 border-t border-slate-600 py-2"><span className="w-28 shrink-0 text-slate-400">{what}</span>
    <span className={why ? "text-slate-300" : "text-emerald-400"}>{why ? `No: ${why}` : "Yes"}</span></li>;
}

function Detail({ symbol, universes, changed, loaded }: { symbol: string; universes: Universe[]; changed: () => void; loaded: () => void }) {
  const { data: a, error, refresh } = usePolling(() => assetsApi.one(symbol), 120_000);
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState<string>();
  const [name, setName] = useState("");
  const known = !!a;
  useEffect(() => { if (known) loaded(); }, [known]);  // eslint-disable-line react-hooks/exhaustive-deps
  if (error && !a) return <p role="alert" className="text-sm text-red-400">{error}</p>;
  if (!a) return <p className="text-sm text-slate-300">Looking it up and loading its prices…</p>;
  const act = async (key: string, f: () => Promise<unknown>) => {
    setBusy(key); setProblem(undefined);
    try { await f(); refresh(); changed(); } catch (e) { setProblem((e as Error).message); } finally { setBusy(undefined); }
  };
  const facts: [string, string][] = [["Kind", KIND[a.class]], ["Sector", a.sector ?? "Not known"], ["Exchange", a.exchange ?? "Not known"], ["Traded a day", dollars(a.dollar_volume)],
    ["Trades", a.calendar === "nyse" ? "On exchange days" : "Every day"], ["Prices", a.days ? `${a.days.toLocaleString()} days, last ${a.last}` : "None yet"]];
  return (
    <div className="space-y-6 text-sm text-slate-200">
      <p className="text-base text-slate-100">{a.name}</p>
      <dl className="grid grid-cols-[8rem_1fr] gap-y-1.5">{facts.map(([k, v]) => <div key={k} className="contents"><dt className="text-slate-400">{k}</dt><dd>{v}</dd></div>)}</dl>
      <Link to={`/research/market?series=${encodeURIComponent(`px:${a.symbol.replace("/", "-")}:Close`)}`} className="inline-block text-brand-400 hover:underline">Open the chart</Link>
      <div><h3 className="mb-1 font-medium text-slate-100">What you can do with it</h3>
        <ul><Can what="Look at it" why={a.status.view} /><Can what="In a portfolio" why={a.status.optimise} /><Can what="Trade" why={a.status.trade} /></ul></div>
      <div>
        <div className="mb-1 flex items-center"><h3 className="font-medium text-slate-100">Lists</h3><AdminKeyBox /></div>
        <ul>{universes.map(u => {
          const inside = u.members.includes(a.symbol);
          return <li key={u.name} className="flex items-center justify-between gap-3 border-t border-slate-600 py-2">
            <span>{u.agent ? "Agent may trade" : u.name}{u.agent && <span className="block text-xs text-slate-400">The agent opens positions only in these names. It still needs a proven signal.</span>}</span>
            {u.filter ? <span className="shrink-0 text-slate-400">{inside ? "Fits the filter" : "Does not fit"}</span>
              : <button disabled={busy === u.name} aria-pressed={inside} onClick={() => void act(u.name, () => assetsApi.setMember(u.name, a.symbol, !inside))}
                  className="flex shrink-0 items-center gap-1.5 rounded-lg border border-slate-600 px-3 py-1.5 hover:bg-slate-800 disabled:opacity-50">
                  {inside && <Check size={14} aria-hidden />}{inside ? "In the list, take out" : "Add"}</button>}
          </li>; })}</ul>
        <form className="mt-3 flex gap-2 border-t border-slate-600 pt-3" onSubmit={e => { e.preventDefault(); void act("new", async () => { await assetsApi.create(name.trim()); await assetsApi.setMember(name.trim(), a.symbol, true); setName(""); }); }}>
          <input aria-label="Name of a new list" placeholder="Name of a new list" value={name} onChange={e => setName(e.target.value)} maxLength={60} className={`${field} min-w-0 flex-1`} />
          <button disabled={!name.trim() || busy === "new"} className="shrink-0 rounded-lg border border-slate-600 px-3 py-1.5 hover:bg-slate-800 disabled:opacity-50">Make the list</button>
        </form>
        {problem && <p role="alert" className="mt-2 text-red-400">Not changed: {problem}</p>}
      </div>
    </div>
  );
}
