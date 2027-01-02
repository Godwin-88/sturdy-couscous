import OpenInWorkspace from "@/components/workspace/OpenInWorkspace";
import ChartInfo from "@/components/workspace/ChartInfo";
import { Term } from "@/components/info/Info";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import clsx from "clsx";
import { Check } from "lucide-react";
import ErrorBoundary from "@/components/ErrorBoundary";
import OrderTicket from "@/components/OrderTicket";
import { AdminKeyBox } from "@/components/AdminKeyBox";
import ChartView from "@/components/workspace/ChartView";
import { usePolling } from "@/hooks/usePolling";
import { agentApi, assetsApi, type Asset, type Universe } from "@/lib/api";
import { chartsApi, type ChartData, type RangeId } from "@/lib/charts";
import { sectionUrl } from "@/lib/nav";
import { FIGURES, KIND, money, pct, show } from "./query";

const field = "h-9 rounded-lg border border-slate-600 bg-slate-950 px-3 text-sm text-slate-100";
const button = "h-9 rounded-lg border border-slate-600 px-3 text-sm text-slate-100 hover:bg-slate-800 disabled:opacity-50";
const H = ({ children }: { children: string }) => <h3 className="mb-2 font-medium text-slate-100">{children}</h3>;
const RANGES: RangeId[] = ["1D", "5D", "1M", "3M", "6M", "1Y", "5Y"];

/** One name: price, chart, where to trade it, risk, forecasts, holding, lists. */
export function AssetDetail({ symbol, universes, changed, loaded }: { symbol: string; universes: Universe[]; changed: () => void; loaded: () => void }) {
  const { data: a, error, refresh } = usePolling(() => assetsApi.one(symbol), 120_000);
  const live = usePolling(async () => (document.hidden ? null : assetsApi.live([symbol])), 10_000);
  const [ticket, setTicket] = useState(false);
  const known = !!a;
  useEffect(() => { if (known) loaded(); }, [known]);  // eslint-disable-line react-hooks/exhaustive-deps
  if (error && !a) return <p role="alert" className="text-sm text-red-400">{error}</p>;
  if (!a) return <p className="text-sm text-slate-300">Looking it up and loading its prices…</p>;
  const p = live.data?.prices[a.symbol], price = p?.price ?? a.price;
  return (
    <div className="space-y-6 text-sm text-slate-200">
      <div>
        <p className="text-slate-300">{a.name}</p>
        <p className="text-xs text-slate-400">{[KIND[a.class], a.class === "crypto" ? null : a.sector, a.class === "crypto" ? null : a.exchange, a.calendar === "nyse" ? "trades on exchange days" : "trades every day"].filter(Boolean).join(" · ")}</p>
        <p className="mt-2 flex items-baseline gap-2"><span className="text-2xl font-semibold tabular-nums text-slate-100">{price ? money(price) : "No price"}</span>
          {a.day !== null && <span className={clsx("tabular-nums", a.day > 0 ? "text-emerald-400" : a.day < 0 ? "text-red-400" : "text-slate-300")}>{pct(a.day)} last session</span>}</p>
        <p className="text-xs text-slate-400">{p ? `${p.source}${p.at ? `, ${new Date(p.at).toLocaleString()}` : ""}${p.bid && p.ask ? ` · bid ${money(p.bid)}, ask ${money(p.ask)}` : ""}` : a.stats_day ? `Close of ${a.stats_day}` : live.data?.problem ?? ""}</p>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button className="h-9 rounded-lg bg-brand-600 px-4 text-sm font-medium text-white hover:bg-brand-500 disabled:opacity-50" disabled={!!a.status.trade} onClick={() => setTicket(true)}>Trade</button>
          <OpenInWorkspace symbol={a.symbol} text="Open in workspace" className={button} />
          <Link className={`${button} flex items-center`} to={`${sectionUrl("hypotheses", "new")}?ticker=${encodeURIComponent(a.symbol)}`}>Write an idea</Link>
          {a.class !== "crypto" && <Link className={`${button} flex items-center`} to={sectionUrl("options", a.symbol)}>Options</Link>}
        </div>
        {a.status.trade && <p className="mt-2 text-slate-300">It cannot be traded here: {a.status.trade}.</p>}
      </div>
      <Chart symbol={a.symbol} />
      {a.class === "crypto" && <Where symbol={a.symbol} />}
      <div><H>Return and risk</H>
        <dl className="grid grid-cols-2 gap-x-6">{FIGURES.filter(f => f.id !== "price" && f.id !== "day").map(f => (
          <div key={f.id} title={f.what} className="flex justify-between gap-2 border-b border-slate-700 py-1.5"><dt className="text-slate-400"><Term id={f.label}>{f.short}</Term></dt><dd className="tabular-nums">{show(f.id, a[f.id]) || <span className="text-slate-400">Too few days</span>}</dd></div>))}</dl>
        {a.status.optimise && <p className="mt-2 text-xs text-slate-400">Not ready for a portfolio: {a.status.optimise}.</p>}
      </div>
      <Forecasts a={a} />
      <Related key={a.symbol} symbol={a.symbol} />
      <Holding symbol={a.symbol} />
      <Lists a={a} universes={universes} done={() => { refresh(); changed(); }} />
      {ticket && <OrderTicket of={{ symbol: a.symbol, quantity: 1 }} onClose={() => setTicket(false)} />}
    </div>
  );
}

function Chart({ symbol }: { symbol: string }) {
  const [range, setRange] = useState<RangeId>("6M");
  const [hover, setHover] = useState<string | null>(null);
  const shared = useMemo(() => ({ hover, setHover }), [hover]);
  const [got, setGot] = useState<{ range: RangeId; data?: ChartData; error?: string }>();
  useEffect(() => {
    const c = new AbortController();
    chartsApi.data(new URLSearchParams({ type: "area", symbols: symbol.replace("/", "-"), range, source: "auto", view: "auto" }).toString(), c.signal)
      .then(data => setGot({ range, data }), e => { if (!c.signal.aborted) setGot({ range, error: (e as Error).message }); });
    return () => c.abort();
  }, [symbol, range]);
  const d = got?.data;
  return (
    <div>
      <div role="group" aria-label="Period" className="mb-1 flex items-center">{RANGES.map(r => <button key={r} aria-pressed={r === range} onClick={() => setRange(r)} className={clsx("border-b-2 px-2.5 py-1 text-xs", r === range ? "border-brand-400 text-slate-100" : "border-transparent text-slate-400 hover:text-slate-200")}>{r}</button>)}<span className="ml-auto flex pr-1"><ChartInfo type="area" title={`${symbol}, ${range}`} symbols={[symbol.replace("/", "-")]} data={got?.range === range ? d : null} /></span></div>
      <div className={clsx("h-52 border border-slate-600 bg-[var(--chart-bg)]", got && got.range !== range && "opacity-40")}>
        {!got ? <p className="p-3 text-slate-400">Loading…</p> : got.error ? <p role="alert" className="p-3 text-red-400">{got.error}</p>
          : d?.status === "ok" ? <ErrorBoundary name="This chart"><ChartView d={d} shared={shared} /></ErrorBoundary> : <p className="p-3 text-slate-300">{d?.status === "unavailable" ? d.reason : ""}</p>}
      </div>
      {d?.status === "ok" && <p className="mt-1 text-xs text-slate-400">{d.source}</p>}
    </div>
  );
}

function Where({ symbol }: { symbol: string }) {
  const [text, setText] = useState("1000"), [amount, setAmount] = useState(1000);
  const { data, error, loading } = usePolling(async () => (document.hidden ? null : assetsApi.venues(symbol, amount)), 30_000, [symbol, amount]);
  const typed = Number(text), ok = Number.isFinite(typed) && typed > 0 && typed <= 1e7;
  return (
    <div><H>Where to trade</H>
      <form className="mb-2 flex items-center gap-2 text-slate-300" onSubmit={e => { e.preventDefault(); if (ok) setAmount(typed); }}>
        <label className="flex items-center gap-2">Cost of buying $<input inputMode="decimal" value={text} onChange={e => setText(e.target.value)} className={`${field} w-28`} /></label>
        <button className={button} disabled={!ok || typed === amount}>Update</button></form>
      {error && <p role="alert" className="text-red-400">{error}</p>}
      {!data ? loading && <p className="text-slate-400">Asking each exchange…</p> : !data.places.length ? <p className="text-slate-300">No connected list has this pair yet. Lists are read once a day.</p> : (
        <table className="w-full"><thead className="text-xs text-slate-400"><tr><th className="py-1 text-left font-normal">Place</th><th className="text-right font-normal"><Term>Bid</Term></th><th className="text-right font-normal"><Term>Ask</Term></th><th className="text-right font-normal">Cost</th></tr></thead>
          <tbody>{data.places.map(r => (
            <tr key={r.venue + r.quoted_in} className="border-t border-slate-700 align-top"><td className="py-1.5">{r.name}{r.quoted_in !== "USD" && <span className="text-slate-400"> in {r.quoted_in}</span>}
                <span className="block text-xs text-slate-400">{r.connected ? "Connected" : "Not connected"}</span></td>
              {r.bid && r.ask ? <><td className="px-1.5 py-1.5 text-right tabular-nums">{money(r.bid)}</td><td className="px-1.5 py-1.5 text-right tabular-nums">{money(r.ask)}</td></> : <td colSpan={2} className="py-1.5 text-right text-xs text-slate-400">{r.problem}</td>}
              <td className="py-1.5 text-right tabular-nums">{r.cost !== null ? <>{(r.cost * 100).toFixed(2).replace(/^-0\.00$/, "0.00").replace("-", "−")}%<span className="block text-xs text-slate-400">{r.fee === null ? "plus its fee" : `fee ${(r.fee * 100).toFixed(2)}%`}</span></> : r.bid ? <span className="text-xs text-slate-400">{r.problem}</span> : ""}</td></tr>))}</tbody></table>)}
      <p className="mt-2 text-xs text-slate-400">Cost is the spread, the depth of the order book and the fee, in dollars, against the middle of all places. Below zero means cheaper than the middle. Where it says “plus its fee”, we have no confirmed fee. Orders go by the route in <Link className="text-brand-400 hover:underline" to="/settings/routes">Settings</Link>.</p>
    </div>
  );
}

function Forecasts({ a }: { a: Asset }) {
  const s = a.signal;
  return (
    <div><H>Forecast</H>
      {!s ? <p className="text-slate-300">None in the last four days. The agent forecasts only names it may trade.</p>
        : <p className="text-slate-300">{s.score > 0 ? "Up" : "Down"}, strength {Math.abs(s.score).toFixed(2)} of 1{s.sources ? `, from ${s.sources} sources` : ""}, {new Date(s.at).toLocaleString()}. {s.proven ? `Chance to win ${pct(s.win_prob, 0).replace("+", "")}.` : "No source behind it has a proven record yet, so it counts for nothing and no order follows."}</p>}
    </div>
  );
}

const KINDS: [string, string, (w: number) => string][] = [["MOVES_WITH", "Move alike", w => `${Math.round(100 * w)}% alike`], ["CUSTOMER", "Its customers", w => `${Math.round(100 * w)}% of its sales`],
  ["SUPPLIER", "Its suppliers", w => `${Math.round(100 * w)}% of their sales`], ["HELD_WITH", "Held in the same funds", () => ""], ["NAMED_WITH", "In the same news", w => `${w} stories`], ["SAME_SECTOR", "Same sector", () => ""]];

function Related({ symbol }: { symbol: string }) {
  const { data, error } = usePolling(() => assetsApi.links(symbol), 600_000), [all, setAll] = useState<string>();
  const kinds = KINDS.filter(([k]) => data?.links[k]?.length);
  return <div><H>Related names</H>
    {error && !data ? <p role="alert" className="text-red-400">{error}</p> : !data ? <p className="text-slate-400">Loading…</p> : !kinds.length ? <p className="text-slate-300">None known. Links are read once a week, for the companies of the S&amp;P 500 and the names in your lists.</p>
      : <dl>{kinds.map(([k, label, says]) => { const v = data.links[k], shown = all === k ? v : v.slice(0, 6);
        return <div key={k} className="flex gap-4 border-b border-slate-700 py-2"><dt className="w-36 shrink-0 text-slate-400"><Term>{label}</Term></dt><dd className="flex flex-wrap gap-x-4 gap-y-1">{shown.map(o => <span key={o.symbol} title={o.name ?? undefined}><Link className="text-brand-400 hover:underline" to={sectionUrl("assets", o.symbol)}>{o.symbol}</Link>{says(o.weight) && <span className="text-xs text-slate-400"> {says(o.weight)}</span>}</span>)}
          {v.length > shown.length && <button className="text-slate-300 underline" onClick={() => setAll(k)}>All {v.length}</button>}</dd></div>; })}</dl>}
    {kinds.some(([k]) => k === "MOVES_WITH") && <p className="mt-2 text-xs text-slate-400">“Move alike” is what two names share over a year beyond the market as a whole.</p>}
  </div>;
}

function Holding({ symbol }: { symbol: string }) {
  const { data, error } = usePolling(agentApi.positions, 30_000);
  const mine = data?.filter(p => p.ticker.replace("-", "/") === symbol.replace("-", "/") || p.ticker === symbol);
  return (
    <div><H>Your holding</H>
      {error && !data ? <p role="alert" className="text-red-400">Not known: {error}</p> : !data ? <p className="text-slate-400">Loading…</p> : !mine?.length ? <p className="text-slate-300">You hold none.</p>
        : mine.map((p, i) => <p key={i} className="text-slate-300"><Link className="text-brand-400 hover:underline" to={sectionUrl("orders")}>{p.direction === "short" ? "Short " : ""}{p.quantity}</Link>, bought at {money(p.avg_entry_price)}</p>)}
    </div>
  );
}

function Lists({ a, universes, done }: { a: Asset; universes: Universe[]; done: () => void }) {
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState<string>();
  const [name, setName] = useState("");
  const act = async (key: string, f: () => Promise<unknown>) => {
    setBusy(key); setProblem(undefined);
    try { await f(); done(); } catch (e) { setProblem((e as Error).message); } finally { setBusy(undefined); }
  };
  return (
    <div>
      <div className="mb-1 flex items-center"><h3 className="font-medium text-slate-100">Lists</h3><AdminKeyBox /></div>
      <ul>{universes.map(u => {
        const inside = u.members.includes(a.symbol);
        return <li key={u.name} className="flex items-center justify-between gap-3 border-t border-slate-600 py-2">
          <span>{u.agent ? "Agent may trade" : u.name}{u.agent && <span className="block text-xs text-slate-400">The agent opens positions only in these names. It still needs a proven signal.</span>}</span>
          {u.filter ? <span className="shrink-0 text-slate-400">{inside ? "Fits the filter" : "Does not fit"}</span>
            : <button disabled={busy === u.name} aria-pressed={inside} onClick={() => void act(u.name, () => assetsApi.setMember(u.name, a.symbol, !inside))} className={`${button} flex shrink-0 items-center gap-1.5`}>
                {inside && <Check size={14} aria-hidden />}{inside ? "In the list, take out" : "Add"}</button>}
        </li>; })}</ul>
      <form className="mt-3 flex gap-2 border-t border-slate-600 pt-3" onSubmit={e => { e.preventDefault(); void act("new", async () => { await assetsApi.create(name.trim()); await assetsApi.setMember(name.trim(), a.symbol, true); setName(""); }); }}>
        <input aria-label="Name of a new list" placeholder="Name of a new list" value={name} onChange={e => setName(e.target.value)} maxLength={60} className={`${field} min-w-0 flex-1`} />
        <button disabled={!name.trim() || busy === "new"} className={`${button} shrink-0`}>Make the list</button>
      </form>
      {problem && <p role="alert" className="mt-2 text-red-400">Not changed: {problem}</p>}
    </div>
  );
}
