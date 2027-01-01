import { Term } from "@/components/info/Info";
import { useState, type ReactNode } from "react";
import clsx from "clsx";
import { Check, X } from "lucide-react";
import { AdminKeyBox } from "@/components/AdminKeyBox";
import { Failed, Loading } from "@/components/OperatePages";
import { label } from "@/components/book/BookPage";
import { button, field, primary, usd } from "@/components/options/query";
import { useCrumbLabel } from "@/hooks/useDrillDown";
import { useLocation, useNavigate } from "react-router-dom";
import { OrderLife } from "./OrderLife";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi, type DecisionReplay, type TradingOrder } from "@/lib/api";

export const STATE: Record<string, { label: string; cls: string }> = {
  proposed: { label: "Being checked", cls: "text-slate-300" }, risk_rejected: { label: "Refused by the risk check", cls: "text-red-400" },
  advisory: { label: "Advice only", cls: "text-slate-300" }, pending_approval: { label: "Waits for you", cls: "text-amber-300" }, declined: { label: "Declined", cls: "text-slate-300" }, expired: { label: "Expired", cls: "text-slate-300" },
  accepted: { label: "Passed the risk check", cls: "text-slate-200" }, submitted: { label: "At the broker", cls: "text-slate-100" }, unknown: { label: "Not confirmed by the broker", cls: "text-amber-300" },
  partially_filled: { label: "Partly filled", cls: "text-slate-100" }, filled: { label: "Filled", cls: "text-emerald-400" }, cancelled: { label: "Cancelled", cls: "text-slate-300" },
  broker_rejected: { label: "Refused by the broker", cls: "text-red-400" }, submit_failed: { label: "Not sent", cls: "text-red-400" },
};
export const stateOf = (s: string) => STATE[s] ?? { label: s.replace(/_/g, " "), cls: "text-slate-300" };
export const at = (s: string) => new Date(s).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
export const num = (v: number, d = 6) => Number(v).toLocaleString("en-US", { maximumFractionDigits: d });
export const says = (o: TradingOrder) => `${o.side === "buy" ? "Buy" : "Sell"} ${num(o.quantity)} ${label(o.symbol)}`;
const by = (a: string) => (a === "manual" ? "You" : a.replace(/_/g, " ").replace(/^./, c => c.toUpperCase()));
const NAMES: Record<string, string> = { scenario: "Largest loss in a sudden move", correlation_stress: "If holdings stop moving as usual", vega_by_maturity: "If volatility changes by one point", option_loss: "All options go wrong",
  var_budget: "Loss on a bad day", concentration: "Share in one name", gross_exposure: "Size of all holdings", drawdown_breaker: "Loss from the highest value", daily_loss_breaker: "Loss today", quote_fresh: "Age of the price",
  spread: "Gap between bid and ask", order_notional: "Size of the order", position_notional: "Size of the position", exit_days: "Time to sell it", order_rate: "Orders in a minute" };
export const CHECK = (n: string) => NAMES[n] ?? n.replace(/_/g, " ").replace(/^./, c => c.toUpperCase()).replace("Var ", "Value at risk ");

const Part = ({ title, children }: { title: string; children: ReactNode }) => <section><h3 className="mb-1.5 font-medium text-slate-100">{title}</h3>{children}</section>;
const Facts = ({ rows }: { rows: [string, ReactNode][] }) => <dl>{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="shrink-0 text-slate-400"><Term>{k}</Term></dt><dd className="min-w-0 break-words text-right tabular-nums text-slate-100">{v}</dd></div>)}</dl>;

/** The life of one order: what it was, why, what the risk check said, what the broker did; and the decision when it waits for one. */
export function OrderView({ id, path, changed }: { id: string; path: string; changed: () => void }) {
  const { data, error, refresh } = usePolling(() => tradingApi.order(id), 15_000, [id]);
  const o = data?.order, nav = useNavigate(), { pathname, search } = useLocation(), other = new URLSearchParams(search).get("with");
  const choose = (x: string | null) => { const q = new URLSearchParams(search); if (x) q.set("with", x); else q.delete("with"); nav(`${pathname}${q.size ? `?${q}` : ""}`, { replace: !!other && !!x }); };
  useCrumbLabel(path, o ? says(o) : null);
  if (error && !data) return <Failed what="The order could not be read" error={error} />;
  if (!data || !o) return <Loading />;
  const p = o.payload, value = o.avg_fill_price && o.filled_qty ? o.avg_fill_price * o.filled_qty * (o.asset_class === "option" ? 100 : 1) : null;
  const checks = data.risk_decisions[data.risk_decisions.length - 1];
  return (
    <div className="space-y-6 text-sm">
      <p className={`-mt-2 ${stateOf(o.state).cls}`}>{stateOf(o.state).label}{o.reason && <span className="text-slate-300">: {o.reason}</span>}</p>
      {o.state === "pending_approval" && o.sealed ? <Estimate id={id} done={() => { refresh(); changed(); }} /> : o.state === "pending_approval" && <Decide id={id} done={() => { refresh(); changed(); }} />}
      <Facts rows={[
        ["Asked by", by(o.agent_name)], ["Price wanted", o.limit_price ? `${o.side === "buy" ? "At most" : "At least"} ${num(o.limit_price)}` : "Market price"],
        ["Filled", o.filled_qty ? `${num(o.filled_qty)} at ${num(o.avg_fill_price ?? 0)}` : "Nothing yet"], ...(value ? [["Value", usd(value, 2)] as [string, ReactNode]] : []), ...(o.filled_qty ? [["Fees", usd(o.fees, 2)] as [string, ReactNode]] : []),
        ["Broker", `${o.venue.replace(/^./, c => c.toUpperCase())}, ${o.mode === "live" ? "real money" : "paper money"}`],
      ]} />
      {p?.rationale && <Part title="Why"><p className="max-w-prose leading-relaxed text-slate-300">{p.rationale}</p>
        {!!p.components?.length && <table className="mt-3 w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="py-1.5 text-left font-normal">Signal</th><th scope="col" className="text-right font-normal">Says</th><th scope="col" className="text-right font-normal"><Term>Weight</Term></th><th scope="col" className="text-right font-normal"><Term>Past bets</Term></th></tr></thead>
          <tbody>{p.components.map(c => <tr key={c.source} className="border-b border-slate-800"><td className="py-2 text-slate-100">{c.source.replace(/_/g, " ")}</td><td className="text-right tabular-nums">{c.score.toFixed(2)}</td><td className="text-right tabular-nums">{c.weight.toFixed(3)}</td><td className="text-right tabular-nums">{c.n_eff.toFixed(0)}</td></tr>)}</tbody></table>}</Part>}
      <Part title="From order to fill"><OrderLife of={data} /></Part>
      <Compare id={id} other={other} choose={choose} />
      {checks && <Part title="Risk check"><Checks key={checks.id} id={checks.id} approved={checks.approved} when={checks.created_at} /></Part>}
      {data.events.length > 0 && <Part title="Where it stood"><ol>{data.events.map(e => <li key={e.id} className="flex justify-between gap-4 border-b border-slate-800 py-2"><span className={stateOf(e.to_state).cls}>{stateOf(e.to_state).label}</span><span className="tabular-nums text-slate-400">{at(e.created_at)}</span></li>)}</ol></Part>}
      {data.fills.length > 1 && <Part title="Fills"><ul>{data.fills.map(f => <li key={f.id} className="flex justify-between border-b border-slate-800 py-2 tabular-nums"><span className="text-slate-100">{num(f.quantity)} at {num(f.price)}</span><span className="text-slate-400">{at(f.filled_at)}</span></li>)}</ul></Part>}
      <p className="break-all text-xs text-slate-400">Our number {o.client_order_id}{o.broker_order_id && `, the broker's ${o.broker_order_id}`}{o.cycle_id && `, cycle ${o.cycle_id}`}</p>
    </div>
  );
}

/** The same picture of another order, so that a slow or refused one can be held against one that went well. */
function Compare({ id, other, choose }: { id: string; other: string | null; choose: (x: string | null) => void }) {
  const [open, setOpen] = useState(false);
  const { data: list } = usePolling(() => (open || other ? tradingApi.orders(undefined, 100) : Promise.resolve([])), 60_000, [open, !!other]);
  const { data, error } = usePolling(() => (other ? tradingApi.order(other) : Promise.resolve(null)), 60_000, [other]);
  if (!open && !other) return <button className="text-brand-400 hover:underline" onClick={() => setOpen(true)}>Compare with another order</button>;
  return (
    <Part title="Compared with">
      <div className="mb-3 flex gap-2"><select aria-label="Other order" className={`${field} min-w-0 flex-1`} value={other ?? ""} onChange={e => choose(e.target.value || null)}>
        <option value="">Choose an order</option>{(list ?? []).filter(x => x.client_order_id !== id).map(x => <option key={x.client_order_id} value={x.client_order_id}>{says(x)}, {stateOf(x.state).label.toLowerCase()}, {at(x.created_at)}</option>)}</select>
        <button className={button} onClick={() => { setOpen(false); choose(null); }}>Close</button></div>
      {other && (error && !data ? <p role="alert" className="text-red-400">It could not be read: {error}</p> : data?.order ? <OrderLife of={data} /> : <p className="text-slate-400">Loading…</p>)}
    </Part>
  );
}

/** The person's own chance first: whoever has seen a number stays near it. */
function Estimate({ id, done }: { id: string; done: () => void }) {
  const [text, setText] = useState(""), [busy, setBusy] = useState(false), [error, setError] = useState<string>();
  const n = Number(text), good = text.trim() !== "" && n >= 0 && n <= 100;
  const save = async (e: React.FormEvent) => { e.preventDefault(); if (!good) return; setBusy(true); setError(undefined); try { await tradingApi.estimate(id, n / 100); done(); } catch (x) { setError((x as Error).message); } finally { setBusy(false); } };
  return (
    <form onSubmit={save} className="space-y-3 rounded-lg border border-amber-500/40 p-3">
      <p className="text-slate-100">First your own view: how likely is it that this trade makes money after costs?</p>
      <div className="flex flex-wrap items-center gap-2"><label className="flex items-center gap-2"><span className="text-slate-300"><Term>Your estimate</Term></span><input autoFocus className={`${field} w-20 text-right`} inputMode="decimal" value={text} onChange={e => setText(e.target.value)} />%</label>
        <button className={primary} disabled={busy || !good}>{busy ? "Saving…" : "Save and show the platform's view"}</button><AdminKeyBox /></div>
      <p className="text-xs text-slate-400">The platform's chance, its reasons and the checks stay closed until then. Your number is kept and compared with what happens.</p>
      {error && <p role="alert" className="text-red-400">{error}</p>}
    </form>
  );
}

function Decide({ id, done }: { id: string; done: () => void }) {
  const [note, setNote] = useState(""), [busy, setBusy] = useState(false), [error, setError] = useState<string>();
  const act = async (f: typeof tradingApi.approve) => { setBusy(true); setError(undefined); try { await f(id, note || undefined); done(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } };
  return (
    <div className="space-y-3 rounded-lg border border-amber-500/40 p-3">
      <div className="flex"><AdminKeyBox /></div>
      <label className="block"><span className="mb-1 block text-slate-300">Note <span className="text-xs text-slate-400">Needed to decline: its result is counted as your decision.</span></span><input className={`${field} w-full`} value={note} onChange={e => setNote(e.target.value)} /></label>
      <div className="flex gap-2"><button className={primary} disabled={busy} onClick={() => void act(tradingApi.approve)}>Approve</button><button className={button} disabled={busy || note.trim().length < 3} onClick={() => void act(tradingApi.decline)}>Decline</button></div>
      <p className="text-xs text-slate-400">Approving runs the risk check once more with today's prices.</p>
      {error && <p role="alert" className="text-red-400">{error}</p>}
    </div>
  );
}

/** Every check with its figures, worked out again from the stored request: the answer must be the same as then. */
function Checks({ id, approved, when }: { id: number; approved: boolean; when: string }) {
  const { data: r, error } = usePolling<DecisionReplay>(() => tradingApi.replay(id), 3_600_000, [id]);
  const [all, setAll] = useState(false);
  if (error && !r) return <p role="alert" className="text-red-400">The decision of {at(when)} could not be worked out again: {error}</p>;
  if (!r) return <p className="text-slate-400">Working the decision out again…</p>;
  const list = [...r.recorded.checks].sort((a, b) => Number(a.passed) - Number(b.passed)), failed = list.filter(c => !c.passed).length, shown = all ? list : list.slice(0, Math.max(failed, 4));
  return (
    <>
      <p className="text-slate-300">{approved ? "Passed" : "Refused"} on {at(when)}, {list.length} checks. {r.identical ? "Worked out again now, it gives the same answer." : <span className="text-red-400">Worked out again now, it gives a different answer. Look at this before you trade.</span>}</p>
      <ul className="mt-2">{shown.map(c => <li key={c.name} className="flex gap-2 border-b border-slate-800 py-2">{c.passed ? <Check size={16} className="mt-0.5 shrink-0 text-emerald-500" aria-label="Passed" /> : <X size={16} className="mt-0.5 shrink-0 text-red-400" aria-label="Failed" />}
        <div className="min-w-0"><div className={clsx(c.passed ? "text-slate-100" : "text-red-300")}>{CHECK(c.name)}</div><div className="break-words text-slate-400">{c.detail}</div></div></li>)}</ul>
      {list.length > shown.length && <button className="mt-2 text-brand-400 hover:underline" onClick={() => setAll(true)}>Show all {list.length} checks</button>}
    </>
  );
}
