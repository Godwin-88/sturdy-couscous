import { Term } from "@/components/info/Info";
import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import clsx from "clsx";
import ErrorBoundary from "@/components/ErrorBoundary";
import OrderTicket, { type Ticket } from "@/components/OrderTicket";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { label } from "@/components/book/BookPage";
import { button, field, parseOcc, positionUrl, primary } from "@/components/options/query";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { signalsApi, tradingApi, type SuggestedSignal, type TradingOrder } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { at, num, OrderView, says, stateOf } from "./OrderView";

const TABS = [
  { id: "all", label: "All", has: () => true },
  { id: "open", label: "Open", has: (s: string) => ["proposed", "accepted", "submitted", "partially_filled", "unknown", "pending_approval"].includes(s) },
  { id: "fills", label: "Filled", has: (s: string) => ["filled", "partially_filled"].includes(s) },
  { id: "rejected", label: "Refused", has: (s: string) => ["risk_rejected", "broker_rejected", "submit_failed", "declined"].includes(s) },
  { id: "suggested", label: "Signals", has: () => false },
] as const;
type Tab = (typeof TABS)[number]["id"];

/** Invest, Orders: every order by where it stands, and the signals behind them. One opens on the right with its whole life. */
export default function OrdersPage() {
  const { levels, go } = useDrillDown("orders"), { search } = useLocation(), nav = useNavigate();
  const tab: Tab = TABS.find(t => t.id === levels[0])?.id ?? "all", id = levels[1], symbol = new URLSearchParams(search).get("symbol");
  const [ticket, setTicket] = useState<Ticket>();
  const bar = (
    <>
      <div className="flex items-center justify-between gap-3"><h1 className="text-xl font-semibold text-slate-100">Orders</h1><button className={primary} onClick={() => setTicket({ symbol: "" })}>New order</button></div>
      <div role="tablist" aria-label="Orders" className="mb-3 mt-3 flex overflow-x-auto border-b border-slate-600">{TABS.map(t => <button key={t.id} role="tab" aria-selected={t.id === tab} onClick={() => go(t.id)}
        className={clsx("whitespace-nowrap border-b-2 px-3 py-2 text-sm", t.id === tab ? "border-brand-400 text-slate-100" : "border-transparent text-slate-400 hover:text-slate-200")}>{t.label}</button>)}</div>
      {symbol && tab !== "suggested" && <p className="mb-3 text-sm text-slate-300">Only {label(symbol)}. <button className="text-brand-400 hover:underline" onClick={() => nav(sectionUrl("orders", tab))}>Show all</button></p>}
    </>
  );
  return <>
    {tab === "suggested" ? <Signals bar={bar} id={id} open={s => go(tab, s)} order={setTicket} /> : <Orders key={tab} bar={bar} id={id} open={o => nav(sectionUrl("orders", tab, o) + search)} base={["orders", tab]}
      load={() => tradingApi.orders(undefined, 300)} keep={o => TABS.find(t => t.id === tab)!.has(o.state) && (!symbol || o.symbol === symbol)} none={tab === "all" ? "No order was ever placed." : "None."} />}
    {ticket && <OrderTicket of={ticket} onClose={() => setTicket(undefined)} />}
  </>;
}

/** Orders on the left, the open one on the right. Approvals and Order checks use the same list. */
export function Orders({ bar, id, open, base, load, keep = () => true, none }: { bar: React.ReactNode; id?: string; open: (id: string | null) => void; base: [string, string]; load: () => Promise<TradingOrder[]>; keep?: (o: TradingOrder) => boolean; none: string }) {
  const { data, error, refresh } = usePolling(load, 15_000);
  const rows = data?.filter(keep), one = data?.find(o => o.client_order_id === id);
  const list = <>{bar}
    {error && !data ? <Failed what="The orders could not be read" error={error} /> : !rows ? <Loading /> : !rows.length ? <p className="text-sm text-slate-300">{none}</p>
      : <ul className="text-sm">{rows.map(o => (
        <li key={o.client_order_id}><button onClick={() => open(o.client_order_id)} aria-current={o.client_order_id === id} className={clsx("flex w-full flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 border-b border-slate-800 px-2 py-2.5 text-left hover:bg-slate-900", o.client_order_id === id && "bg-slate-800")}>
          <span className="font-medium text-slate-100">{says(o)}</span><span className={stateOf(o.state).cls}>{stateOf(o.state).label}{o.state === "filled" && o.avg_fill_price ? ` at ${num(o.avg_fill_price)}` : ""}</span>
          <span className="w-full text-xs text-slate-400">{at(o.created_at)}{o.payload?.strategy && `, ${o.payload.strategy}`}</span></button></li>))}</ul>}</>;
  return <Split list={list} title={one ? says(one) : "Order"} onClose={() => open(null)} open={id && <ErrorBoundary name="This order"><OrderView key={id} id={id} path={sectionUrl(base[0], base[1], id)} changed={refresh} /></ErrorBoundary>} />;
}

const when = (s: SuggestedSignal) => s.timestamp ?? s.created_at;
const what = (s: SuggestedSignal) => s.venue_symbol || s.ticker || "";

function Signals({ bar, id, open, order }: { bar: React.ReactNode; id?: string; open: (id: string | null) => void; order: (t: Ticket) => void }) {
  const { data, error } = usePolling(() => signalsApi.suggested(200), 60_000), [find, setFind] = useState("");
  const rows = data?.filter(s => `${what(s)} ${s.strategy}`.toLowerCase().includes(find.toLowerCase())), one = data?.find(s => s.signal_id === id);
  useCrumbLabel(id ? sectionUrl("orders", "suggested", id) : null, one ? `${one.strategy}, ${label(what(one))}` : null);
  const list = <>{bar}
    <p className="mb-3 max-w-prose text-sm text-slate-300">What each strategy said in every cycle. A signal alone is no reason to trade: see its <Link className="text-brand-400 hover:underline" to={sectionUrl("controls", "strategies")}>record</Link> first.</p>
    <label><span className="sr-only">Find</span><input className={`${field} mb-2 w-full max-w-xs`} value={find} onChange={e => setFind(e.target.value)} placeholder="Name or strategy" /></label>
    {error && !data ? <Failed what="The signals could not be read" error={error} /> : !rows ? <Loading /> : !rows.length ? <p className="text-sm text-slate-300">None.</p>
      : <ul className="text-sm">{rows.map(s => <li key={s.signal_id}><button onClick={() => open(s.signal_id)} aria-current={s.signal_id === id} className={clsx("flex w-full flex-wrap items-baseline justify-between gap-x-4 border-b border-slate-800 px-2 py-2.5 text-left hover:bg-slate-900", s.signal_id === id && "bg-slate-800")}>
        <span className="font-medium text-slate-100">{label(what(s))}</span><span className="tabular-nums text-slate-300">{s.direction === "sell" ? "Sell" : "Buy"}, {(s.score ?? 0).toFixed(2)}</span>
        <span className="w-full text-xs text-slate-400">{s.strategy}{when(s) && `, ${at(when(s)!)}`}</span></button></li>)}</ul>}</>;
  const parts = one && ([["Prices", one.quant_score], ["Headlines", one.sentiment_score], ["News overlay", one.news_overlay], ["Economy", one.macro_overlay], ["Knowledge graph", one.kg_formula_contribution]] as const).filter(([, v]) => v != null);
  return <Split list={list} title={one ? label(what(one)) : "Signal"} onClose={() => open(null)} open={id && (!data ? <Loading /> : !one ? <p className="text-sm text-slate-300">This signal is not among the last 200.</p> : (
    <div className="space-y-6 text-sm"><p className="-mt-2 text-slate-300">{one.strategy} said {one.direction === "sell" ? "sell" : "buy"} with a score of {(one.score ?? 0).toFixed(2)}{one.regime && ` while the market was ${one.regime.replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase()}`}.</p>
      {one.contradiction_blocked && <p className="text-amber-300">Blocked: the knowledge graph holds a contradiction to it.</p>}
      {!!parts?.length && <section><h3 className="mb-1 font-medium text-slate-100">Made up of</h3><dl>{parts.map(([k, v]) => <div key={k} className="flex justify-between border-b border-slate-800 py-2"><dt className="text-slate-400"><Term>{k}</Term></dt><dd className="tabular-nums text-slate-100">{v!.toFixed(3)}</dd></div>)}</dl></section>}
      {!!one.graph_path?.length && <section><h3 className="mb-1 font-medium text-slate-100">Reasoning in the knowledge graph</h3><ol className="list-decimal pl-5 text-slate-300">{one.graph_path.map((g, i) => <li key={i} className="py-0.5">{g}</li>)}</ol></section>}
      <div className="flex gap-2">{parseOcc(what(one)) ? <Link className={`${button} py-2`} to={positionUrl([{ symbol: what(one), quantity: one.direction === "sell" ? -1 : 1 }])}>Look at the option</Link>
        : <button className={button} onClick={() => order({ symbol: what(one), side: one.direction === "sell" ? "sell" : "buy", signalId: one.signal_id, note: `From the signal of ${one.strategy}.` })}>Order it</button>}
        {one.strategy && <Link className={`${button} py-2`} to={sectionUrl("controls", "strategies", one.strategy)}>Its record</Link>}</div></div>))} />;
}
