import OpenInWorkspace from "@/components/workspace/OpenInWorkspace";
import { Term } from "@/components/info/Info";
import { useEffect, useMemo, useState } from "react";
import { Navigate } from "react-router-dom";
import clsx from "clsx";
import { Search, X } from "lucide-react";
import ErrorBoundary from "@/components/ErrorBoundary";
import { Trend } from "@/components/AssetsPage";
import { Failed, Loading } from "@/components/OperatePages";
import { useCrumbLabel } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { agentApi, assetsApi, optionsApi, type AlpacaAsset } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { setScreenContext } from "@/lib/screenContext";
import { Chain } from "./Chain";
import { Greeks } from "./Greeks";
import { Hedge } from "./Hedge";
import { Ideas } from "./Ideas";
import { PositionPane } from "./PositionPane";
import { daysTo, expiryName, field, type Opt, parseOcc, positionUrl, useOptions, VIEWS } from "./query";
import { PremiumView, Volatility } from "./Volatility";

/** Invest, Options: names and expiries on the left, the chain and its views in the middle, the position being built on the right. */
export default function OptionsPage() {
  const q = useOptions();
  const old = q.level ? parseOcc(q.level) : null;                       // an address that named one contract
  useCrumbLabel(q.name ? sectionUrl("options", q.name) : null, q.name);
  useCrumbLabel(q.name && !old ? sectionUrl("options", q.name, q.view) : null, VIEWS.find(v => v.id === q.view)!.label);
  if (old) return <Navigate replace to={positionUrl([{ symbol: q.level!.toUpperCase(), quantity: 1 }])} />;
  if (!q.name) return <Names q={q} />;
  return <One key={q.name} q={q} name={q.name} />;
}

function Find({ q, wide }: { q: Opt; wide?: boolean }) {
  const [text, setText] = useState(""), [found, setFound] = useState<AlpacaAsset[]>([]);
  useEffect(() => {
    if (!text.trim()) { setFound([]); return; }
    let live = true; const t = window.setTimeout(() => optionsApi.underlyings(text.trim()).then(r => live && setFound(r.assets.slice(0, 8)), () => live && setFound([])), 250);
    return () => { live = false; window.clearTimeout(t); };
  }, [text]);
  return (
    <form className="relative" onSubmit={e => { e.preventDefault(); if (/^[A-Za-z.]{1,6}$/.test(text.trim())) { q.open(text.trim().toUpperCase()); setText(""); } }}>
      <label><span className="sr-only">Stock or fund</span><Search size={16} className="absolute left-3 top-2.5 text-slate-400" aria-hidden />
        <input value={text} onChange={e => setText(e.target.value)} placeholder={wide ? "Stock or fund" : "Another name"} className={clsx(field, "w-full pl-9")} /></label>
      {found.length > 0 && <ul className="absolute z-20 mt-1 w-72 rounded-lg border border-slate-600 bg-slate-900 py-1 shadow-lg">{found.map(a => (
        <li key={a.symbol}><button type="button" onClick={() => { q.open(a.symbol); setText(""); }} className="flex w-full gap-2 px-3 py-1.5 text-left text-sm hover:bg-slate-800"><span className="w-14 shrink-0 font-medium text-slate-100">{a.symbol}</span><span className="truncate text-slate-400">{a.name}</span></button></li>))}</ul>}
    </form>
  );
}

/** Where to begin: what you hold options on, then the names the agent may trade. */
function Names({ q }: { q: Opt }) {
  const held = usePolling(agentApi.positions, 60_000), lists = usePolling(assetsApi.universes, 600_000), agent = lists.data?.find(u => u.agent)?.name;
  const page = usePolling(async () => (agent ? assetsApi.find(new URLSearchParams({ universe: agent, limit: "100" }).toString()) : null), 600_000, [agent]);
  const mine = [...new Set((held.data ?? []).flatMap(p => parseOcc(p.ticker)?.underlying ?? []))];
  const rows = (page.data?.assets ?? []).filter(a => a.class !== "crypto");
  return (
    <div className="h-full overflow-y-auto px-4 py-5"><div className="mx-auto max-w-3xl text-sm">
      <h1 className="mb-3 text-lg font-semibold text-slate-100">Options</h1>
      <Find q={q} wide />
      {mine.length > 0 && <><h2 className="mb-1 mt-6 font-medium text-slate-100">You hold options on</h2><ul className="flex flex-wrap gap-2">{mine.map(s => <li key={s}><button onClick={() => q.open(s)} className="rounded-lg border border-slate-600 px-3 py-1.5 text-slate-100 hover:bg-slate-800">{s}</button></li>)}</ul></>}
      <h2 className="mb-1 mt-6 font-medium text-slate-100">Names the agent may trade</h2>
      {(lists.error || page.error) && <p role="alert" className="text-red-400">Not loaded: {lists.error ?? page.error}</p>}
      {!page.data ? page.loading && <p className="text-slate-400">Loading…</p> : <table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">Name</th><th scope="col" className="px-2 text-right font-normal"><Term>Price</Term></th><th scope="col" title="Of the last 60 daily returns, per year" className="px-2 text-right font-normal"><Term>Moved, per year</Term></th><th scope="col" className="hidden px-2 text-left font-normal sm:table-cell"><Term>Half a year</Term></th></tr></thead>
        <tbody>{rows.map(a => <tr key={a.symbol} onClick={() => q.open(a.symbol)} className="cursor-pointer border-b border-slate-800 hover:bg-slate-900"><td className="px-2 py-2"><button className="font-medium text-slate-100 hover:underline">{a.symbol}</button><span className="block text-xs text-slate-400">{a.name}</span></td>
          <td className="px-2 text-right tabular-nums text-slate-100">{a.price?.toFixed(2)}</td><td className="px-2 text-right tabular-nums text-slate-300">{a.volatility != null && `${(100 * a.volatility).toFixed(0)}%`}</td><td className="hidden px-2 sm:table-cell"><span className="flex items-center gap-1"><Trend v={a.trend} /><OpenInWorkspace symbol={a.symbol} /></span></td></tr>)}</tbody></table>}
    </div></div>
  );
}

function One({ q, name }: { q: Opt; name: string }) {
  const dates = usePolling(() => optionsApi.expirations(name), 600_000, [name]);
  const list = dates.data?.expirations ?? [];
  // About forty days is where most trading is, and neither the last week nor a year of waiting.
  const best = useMemo(() => list.reduce<string | undefined>((b, d) => (b === undefined || Math.abs(daysTo(d) - 40) < Math.abs(daysTo(b) - 40) ? d : b), undefined), [list.join()]);  // eslint-disable-line react-hooks/exhaustive-deps
  const expiry = q.expiry ?? best;
  const chain = usePolling(async () => (expiry && !document.hidden ? optionsApi.chain(name, { expiration: expiry }) : null), 20_000, [name, expiry]);
  const [kept, setKept] = useState<typeof chain.data>(null);
  useEffect(() => { if (chain.data) setKept(chain.data); }, [chain.data]);
  const rows = kept?.rows.filter(r => r.expiration_date === expiry) ?? [], spot = rows.find(r => r.spot)?.spot ?? null, blind = rows.length > 0 && !rows.some(r => r.implied_volatility) ? rows.find(r => r.problem)?.problem : undefined;
  const open = q.legs.length > 0 && parseOcc(q.legs[0].symbol)?.underlying === name;
  useEffect(() => { setScreenContext("options", { underlying: name, expiration: expiry, ...(open ? { contract_symbol: q.legs[0].symbol, strike: parseOcc(q.legs[0].symbol)!.strike } : {}) }); }, [name, expiry, q.legs[0]?.symbol, open]);  // eslint-disable-line react-hooks/exhaustive-deps
  const needsChain = q.view === "chain" || q.view === "volatility" || q.view === "greeks";

  return (
    <div className="flex h-full min-h-0">
      <nav aria-label="Expiries" className="hidden w-48 shrink-0 flex-col border-r border-slate-600 p-3 lg:flex">
        <Find q={q} />
        <h2 className="mb-1 mt-4 px-2.5 text-xs text-slate-400">{name} expiries</h2>
        <ul className="min-h-0 flex-1 overflow-y-auto">{list.map(d => <li key={d}><button aria-current={d === expiry} onClick={() => q.set({ expiry: d })} className={clsx("flex w-full items-baseline justify-between rounded-lg px-2.5 py-1.5 text-left text-sm", d === expiry ? "bg-slate-800 text-slate-100" : "text-slate-300 hover:bg-slate-800")}>
          <span>{expiryName(d)}</span><span className="text-xs tabular-nums text-slate-400">{daysTo(d)} d</span></button></li>)}</ul>
      </nav>
      <div className={clsx("flex min-w-0 flex-1 flex-col", open && "hidden xl:flex")}>
        <header className="border-b border-slate-600 px-4 pt-4">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-2"><h1 className="text-lg font-semibold text-slate-100">{name}</h1>
            {spot && <span className="tabular-nums text-slate-100">{spot.toFixed(2)}</span>}
            <select aria-label="Expiry" className={`${field} lg:hidden`} value={expiry ?? ""} onChange={e => q.set({ expiry: e.target.value })}>{list.map(d => <option key={d} value={d}>{expiryName(d)}, {daysTo(d)} days</option>)}</select>
            {expiry && <span className="hidden text-sm text-slate-400 lg:inline">expiring {expiryName(expiry)}, in {daysTo(expiry)} days</span>}
            <span className="ml-auto flex flex-wrap gap-4 text-sm"><OpenInWorkspace symbol={name} text={`${name} in the workspace`} className="text-brand-400 hover:underline" /><OpenInWorkspace symbol={name} about="options" text="Options in the workspace" className="text-brand-400 hover:underline" /></span></div>
          <div role="tablist" aria-label="Views" className="mt-1 flex overflow-x-auto">{VIEWS.map(v => <button key={v.id} role="tab" aria-selected={v.id === q.view} onClick={() => q.go(v.id)}
            className={clsx("whitespace-nowrap border-b-2 px-3 py-2 text-sm", v.id === q.view ? "border-brand-400 text-slate-100" : "border-transparent text-slate-400 hover:text-slate-200")}>{v.label}</button>)}</div>
        </header>
        <div className="min-h-0 flex-1 overflow-auto"><ErrorBoundary name="This view">
          {q.view === "volatility" && name && <PremiumView name={name} />}
          {dates.error ? <Failed what="The options of this name could not be read" error={dates.error} /> : dates.data && !list.length ? <p className="p-4 text-sm text-slate-300">No options on {name} are listed at Alpaca.</p>
            : q.view === "ideas" ? <Ideas q={q} /> : q.view === "hedge" ? <Hedge q={q} />
            : needsChain && chain.error && !kept ? <Failed what="The chain could not be read" error={chain.error} />
            : !rows.length ? (chain.loading || kept?.rows.length || !kept ? <Loading /> : <p className="p-4 text-sm text-slate-300">No quotes came back for this expiry.</p>)
            : <>{blind && <p role="status" className="px-4 pt-3 text-sm text-amber-300">Volatility and Greeks cannot be worked out: {blind}.</p>}
              {q.view === "greeks" ? <Greeks rows={rows} spot={spot} name={name} legs={q.legs.map(l => l.symbol)} /> : q.view === "volatility" ? <Volatility rows={rows} spot={spot} name={name} /> : <Chain q={q} rows={rows} spot={spot} />}</>}
        </ErrorBoundary></div>
      </div>
      {open && <section aria-label="Your position" className="h-full w-full overflow-y-auto border-l border-slate-600 px-4 pb-24 pt-5 xl:w-[440px] xl:shrink-0">
        <div className="mb-3 flex items-start justify-between gap-3"><h2 className="text-lg font-semibold text-slate-100">Position on {name}</h2>
          <button onClick={() => q.setLegs([])} aria-label="Clear the position" className="rounded p-1 text-slate-300 hover:bg-slate-700"><X size={18} /></button></div>
        <ErrorBoundary name="This position"><PositionPane q={q} /></ErrorBoundary></section>}
    </div>
  );
}
