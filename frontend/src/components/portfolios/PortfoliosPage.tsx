import { Reason, enough } from "@/components/orders/Reason";
import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import clsx from "clsx";
import { AdminKeyBox } from "@/components/AdminKeyBox";
import ErrorBoundary from "@/components/ErrorBoundary";
import { Block, Term } from "@/components/info/Info";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { share } from "@/components/backtest/BacktestsPage";
import { button, primary, usd } from "@/components/options/query";
import { stateOf } from "@/components/orders/OrderView";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { portfoliosApi, type PortfolioLine, type PortfolioSent, type PortfolioView } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { AnswerView, METHODS } from "./AnswerView";
import { Builder } from "./Builder";

const VIEWS = [["mix", "Mix"], ["orders", "Orders"], ["history", "Versions"]] as const;
const at = (s: string) => new Date(s).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const th = "px-2 py-1.5 text-right font-normal", td = "px-2 py-2.5 text-right tabular-nums";

/** Invest, Portfolios: the mixes a person built; one opens on the right with its mix, its orders and its versions. */
export default function PortfoliosPage() {
  const { levels, go } = useDrillDown("portfolios"), { search } = useLocation(), id = levels[0];
  const { data, error, refresh } = usePolling(portfoliosApi.list, 60_000), one = data?.find(p => String(p.id) === id);
  useCrumbLabel(id ? sectionUrl("portfolios", id) : null, id === "new" ? "New portfolio" : one?.name ?? null);
  if (error && !data) return <Failed what="The portfolios could not be read" error={error} />;
  if (!data) return <Loading />;
  const picked = (new URLSearchParams(search).get("names") ?? "").split(",").filter(Boolean);
  const open = id === "new" ? <ErrorBoundary name="The new portfolio"><Builder key={search} from={{ names: picked }} saved={n => { refresh(); go(String(n)); }} cancel={() => go()} /></ErrorBoundary>
    : id ? <ErrorBoundary name="This portfolio"><One key={id} id={Number(id)} view={levels[1]} go={go} changed={refresh} /></ErrorBoundary> : null;
  const list = <>
    <div className="mb-4 flex items-center justify-between gap-3"><h1 className="text-xl font-semibold text-slate-100">Portfolios</h1><Link className={clsx(primary, "inline-flex items-center")} to={sectionUrl("portfolios", "new")}>New portfolio</Link></div>
    {!data.length ? <p className="max-w-2xl text-sm text-slate-300">You have built none yet. Pick names in <Link className="text-brand-400 hover:underline" to={sectionUrl("assets")}>Assets</Link> or start here: the platform divides your amount for the least risk or for equal risk, and shows what it can lose.</p>
      : open ? <ul className="text-sm">{data.map(p => <li key={p.id}><button onClick={() => go(String(p.id))} aria-current={String(p.id) === id} className={clsx("w-full border-b border-slate-800 px-2 py-2.5 text-left hover:bg-slate-900", String(p.id) === id && "bg-slate-800")}><span className="block font-medium text-slate-100">{p.name}</span><span className="text-slate-400">{METHODS[p.method][0]}, {usd(p.amount)}</span></button></li>)}</ul>
        : <Table rows={data} go={go} />}</>;
  return <Split wide list={list} title={id === "new" ? "New portfolio" : one?.name ?? "Portfolio"} onClose={() => go()} open={open} />;
}

function Table({ rows, go }: { rows: PortfolioLine[]; go: (...p: string[]) => void }) {
  return <div className="overflow-x-auto"><table className="w-full text-sm"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">Portfolio</th><th scope="col" className="px-2 py-1.5 text-left font-normal">Method</th><th scope="col" className={th}>Names</th><th scope="col" className={th}><Term>Amount</Term></th><th scope="col" className={th}><Term>Volatility</Term></th><th scope="col" className={th}><Term>Held now</Term></th><th scope="col" className={th}><Term>Drift</Term></th></tr></thead>
    <tbody>{rows.map(p => <tr key={p.id} onClick={() => go(String(p.id))} className="cursor-pointer border-b border-slate-800 hover:bg-slate-900"><td className="px-2 py-2.5"><button className="font-medium text-slate-100 hover:underline">{p.name}</button><span className="block text-xs text-slate-400">Version {p.version}, {at(p.at)}</span></td><td className="px-2 py-2.5 text-slate-300">{METHODS[p.method][0]}</td>
      <td className={td}>{p.names}</td><td className={td}>{usd(p.amount)}</td><td className={td}>{p.volatility == null ? "" : share(p.volatility, 1)}</td><td className={td}>{share(p.held)}</td><td className={clsx(td, p.apart > 0.05 && "text-amber-300")}>{share(p.apart, 1)}</td></tr>)}</tbody></table></div>;
}

function One({ id, view, go, changed }: { id: number; view?: string; go: (...p: string[]) => void; changed: () => void }) {
  const { data: p, error, refresh } = usePolling(() => portfoliosApi.one(id), 60_000, [id]), [sure, setSure] = useState(false);
  if (error && !p) return <Failed what="This portfolio could not be read" error={error} />;
  if (!p) return <Loading />;
  if (view === "edit") return <Builder name={p.name} from={p.request} id={id} saved={() => { refresh(); changed(); go(String(id)); }} cancel={() => go(String(id))} />;
  const here = VIEWS.find(v => v[0] === view)?.[0] ?? "mix";
  return (
    <div className="space-y-5 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-3"><p className="text-slate-300">{METHODS[p.answer.method][0]} over {usd(p.answer.amount)}. Version {p.version}, {at(p.at)}.</p>
        <span className="flex gap-2"><button className={button} onClick={() => go(String(id), "edit")}>Change</button>{sure ? <><button className={button} onClick={() => void portfoliosApi.close(id).then(() => { changed(); go(); })}>Yes, take it off the list</button><button className={button} onClick={() => setSure(false)}>Keep it</button></> : <button className={button} onClick={() => setSure(true)}>Remove</button>}</span></div>
      {sure && <p className="text-slate-300">What is held stays held, and its orders stay on record.</p>}
      <div role="tablist" aria-label="Portfolio" className="flex gap-5 border-b border-slate-600">{VIEWS.map(([v, l]) => <button key={v} role="tab" aria-selected={here === v} onClick={() => (v === "mix" ? go(String(id)) : go(String(id), v))} className={clsx("min-h-[40px] border-b-2", here === v ? "border-brand-400 text-slate-100" : "border-transparent text-slate-300 hover:text-slate-100")}>{l}</button>)}</div>
      {here === "mix" ? <><p className={p.drift.apart > 0.05 ? "text-amber-300" : "text-slate-300"}>{p.drift.held < 0.001 ? "Nothing of it is held yet." : `${share(p.drift.apart, 1)} of the amount would have to be traded to match it again.`} <button className="text-brand-400 hover:underline" onClick={() => go(String(id), "orders")}>See the orders</button></p><AnswerView a={p.answer} drift={p.drift} /></>
        : here === "orders" ? <Orders p={p} id={id} done={() => { refresh(); changed(); }} /> : <ul>{p.versions.map(v => <li key={v.version} className="flex justify-between border-b border-slate-800 py-2.5"><span className="text-slate-100">Version {v.version}{v.version === p.version && ", in use"}</span><span className="text-slate-300">{METHODS[v.method][0]}, {at(v.at)}</span></li>)}</ul>}
    </div>);
}

function Orders({ p, id, done }: { p: PortfolioView; id: number; done: () => void }) {
  const { data, error, refresh } = usePolling(() => portfoliosApi.orders(id, p.version), 120_000, [id, p.version]);
  const [busy, setBusy] = useState(false), [why, setWhy] = useState(""), [fault, setFault] = useState<string>(), [sent, setSent] = useState<PortfolioSent>();
  const send = async () => { setBusy(true); setFault(undefined); try { setSent(await portfoliosApi.propose(id, p.version, why)); done(); refresh(); } catch (e) { setFault((e as Error).message); } finally { setBusy(false); } };
  return (
    <div className="grid items-start gap-5 2xl:grid-cols-2">
      <Block title="Orders it takes now" action={<AdminKeyBox />}>{error && !data ? <p role="alert" className="text-red-400">{error}</p> : !data ? <p className="text-slate-300">Reading prices…</p> : !data.orders.length ? <p className="text-slate-300">None: what is held matches the portfolio.</p> : <>
        <div className="overflow-x-auto"><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">Order</th><th scope="col" className={th}><Term>Price</Term></th><th scope="col" className={th}><Term>Value</Term></th><th scope="col" className={th}><Term>Expected cost</Term></th></tr></thead>
          <tbody>{data.orders.map(o => <tr key={o.symbol} className="border-b border-slate-800"><td className="px-2 py-2 text-slate-100">{o.side === "buy" ? "Buy" : "Sell"} {o.quantity.toLocaleString("en-US", { maximumFractionDigits: 6 })} {o.symbol}</td><td className={td}>{o.price.toFixed(2)}</td><td className={td}>{usd(o.dollars, 2)}</td><td className={td}>{usd(o.cost, 2)}</td></tr>)}</tbody></table></div>
        <p className="mt-3 text-slate-300">Sales of {usd(data.sales)} first, then purchases of {usd(data.buys)}; about {usd(data.cost, 2)} in costs. The risk check decides on each order when you send them. What you hold of these names counts towards the portfolio, also if you bought it for another reason. What the agent holds for itself is not touched. Paper money, unless real trading was switched on.</p>
        {fault && <p role="alert" className="mt-2 text-red-400">{fault}</p>}
        <div className="mt-3 max-w-xl"><Reason value={why} onChange={setWhy} /></div>
        <button className={clsx(primary, "mt-3")} disabled={busy || !enough(why)} onClick={() => void send()}>{busy ? "Sending…" : `Send ${data.orders.length} ${data.orders.length === 1 ? "order" : "orders"}`}</button></>}
        {sent && sent.orders.length > 0 && <div role="status" className="mt-4 border-t border-slate-600 pt-3">{sent.refused.length ? <><p className="text-amber-300">{sent.refused.length} of {sent.orders.length} did not pass:</p><ul className="mt-1">{sent.refused.map(o => <li key={o.symbol}><span className="text-slate-100">{o.symbol}</span>: {o.reason}</li>)}</ul></> : <p className="text-emerald-400">All {sent.orders.length} were taken.</p>}
          <p className="mt-2 text-slate-300">With them, {share(sent.after.held)} of the amount is invested and the mix is {share(sent.after.apart, 1)} away from what you chose.</p></div>}</Block>
      <Block title="Sent before">{!p.proposals.length ? <p className="text-slate-300">Nothing was sent yet.</p> : p.proposals.map(x => <details key={x.id} open={x === p.proposals[0]} className="border-b border-slate-800 py-2"><summary className="cursor-pointer text-slate-100">{at(x.at)}, version {x.version}: {x.orders.length} {x.orders.length === 1 ? "order" : "orders"}</summary>
        <ul className="mt-1">{x.orders.map(o => <li key={o.client_order_id} className="flex flex-wrap justify-between gap-x-3 py-1"><Link className="text-brand-400 hover:underline" to={sectionUrl("orders", "all", o.client_order_id)}>{o.side === "buy" ? "Buy" : "Sell"} {o.quantity} {o.symbol}</Link><span className={stateOf(o.state).cls}>{stateOf(o.state).label}{o.avg_fill_price ? ` at ${o.avg_fill_price.toFixed(2)}` : ""}</span>{o.reason && o.state.includes("reject") && <span className="w-full text-xs text-slate-400">{o.reason}</span>}</li>)}</ul></details>)}</Block>
    </div>);
}
