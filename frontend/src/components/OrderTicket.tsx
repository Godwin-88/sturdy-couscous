import { Term } from "@/components/info/Info";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import clsx from "clsx";
import { X } from "lucide-react";
import { signalsApi } from "@/lib/api";
import { Reason, enough } from "@/components/orders/Reason";
import { button, field, primary, usd } from "@/components/options/query";
import { sectionUrl } from "@/lib/nav";

export interface Ticket { symbol: string; side?: "buy" | "sell"; quantity?: number; signalId?: string | null; note?: string | null; reason?: string }
type Preview = NonNullable<Awaited<ReturnType<typeof signalsApi.placeOrder>>["risk_preview"]>;
type Sent = Awaited<ReturnType<typeof signalsApi.placeOrder>>;

const SAID: Record<string, string> = { accepted: "The broker has it. It is not filled yet.", partially_filled: "Partly filled; the rest is still open.", pending_approval: "It waits for your approval.",
  unknown: "The broker did not confirm it. The platform asks again by itself; do not send it twice." };

/** One share or coin order: fill in, check, send. Options are built on the Options page. The risk check decides at sending. */
export default function OrderTicket({ of, onClose, onSent }: { of: Ticket; onClose: () => void; onSent?: (r: Sent) => void }) {
  const [symbol, setSymbol] = useState(of.symbol), [side, setSide] = useState(of.side ?? "buy"), [amount, setAmount] = useState(String(of.quantity ?? "")), [limit, setLimit] = useState("");
  const [kind, setKind] = useState<"market" | "limit">("market"), [seen, setSeen] = useState<{ token: string; p: Preview }>(), [sent, setSent] = useState<Sent>(), [busy, setBusy] = useState(false), [error, setError] = useState<string>(), [why, setWhy] = useState(of.reason ?? "");
  const box = useRef<HTMLDialogElement>(null), nav = useNavigate(), qty = Number(amount), price = Number(limit);
  useEffect(() => { box.current?.showModal(); }, []);
  const ready = symbol.trim() !== "" && qty > 0 && (kind === "market" || price > 0) && enough(why);
  const change = <T,>(f: (v: T) => void) => (v: T) => { f(v); setSeen(undefined); setError(undefined); };
  const order = { ticker: symbol.trim().toUpperCase(), direction: side, quantity: qty, order_type: kind, limit_price: kind === "limit" ? price : null, venue: "alpaca", signal_id: of.signalId ?? null };
  const run = async (f: () => Promise<void>) => { setBusy(true); setError(undefined); try { await f(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } };
  const check = () => run(async () => { const r = await signalsApi.placeOrder({ ...order, preview: true }); if (!r.proposal_token || !r.risk_preview) throw new Error("The order could not be checked."); setSeen({ token: r.proposal_token, p: r.risk_preview }); });
  const send = () => run(async () => { const token = seen!.token; setSeen(undefined); const r = await signalsApi.placeOrder({ ...order, reason: why, proposal_token: token }); setSent(r); onSent?.(r); });
  const pick = (on: boolean) => clsx("flex-1 rounded-md py-1.5 text-sm", on ? "bg-brand-600 font-medium text-white" : "text-slate-300 hover:bg-slate-800");

  return (
    <dialog ref={box} onClose={onClose} aria-label="Order" className="w-full max-w-md rounded-xl border border-slate-600 bg-slate-950 p-5 text-sm text-slate-200 backdrop:bg-black/60">
      <div className="mb-4 flex items-center justify-between"><h2 className="text-lg font-semibold text-slate-100">{sent ? "Order sent" : `${side === "buy" ? "Buy" : "Sell"} ${of.symbol || "an asset"}`}</h2>
        <button onClick={() => box.current?.close()} aria-label="Close" className="rounded p-1 text-slate-300 hover:bg-slate-700"><X size={18} /></button></div>
      {sent ? <div className="space-y-4">
        <p className="text-slate-100">{sent.fill_price ? `${sent.direction === "buy" ? "Bought" : "Sold"} ${sent.filled_qty} ${sent.ticker} at ${sent.fill_price}${sent.mode === "simulated" ? " in the simulation" : ""}.` : SAID[sent.status] ?? sent.status}</p>
        <div className="flex gap-2">{sent.client_order_id && <button className={primary} onClick={() => nav(sectionUrl("orders", "all", sent.client_order_id))}>Open the order</button>}<button className={button} onClick={() => box.current?.close()}>Close</button></div>
      </div> : <form className="space-y-4" onSubmit={e => { e.preventDefault(); if (ready && !busy) void (seen ? send() : check()); }}>
        <div role="group" aria-label="Side" className="flex gap-1 rounded-lg border border-slate-600 p-1">{(["buy", "sell"] as const).map(s => <button type="button" key={s} aria-pressed={side === s} className={pick(side === s)} onClick={() => change(setSide)(s)}>{s === "buy" ? "Buy" : "Sell"}</button>)}</div>
        {!of.symbol && <label className="block"><span className="mb-1 block text-slate-300">Symbol</span><input autoFocus className={`${field} w-full`} value={symbol} onChange={e => change(setSymbol)(e.target.value)} placeholder="SPY or BTC/USD" /></label>}
        <label className="block"><span className="mb-1 block text-slate-300">How many</span><input autoFocus={!!of.symbol} className={`${field} w-full`} type="number" min="0" step="any" inputMode="decimal" value={amount} onChange={e => change(setAmount)(e.target.value)} /></label>
        <div role="group" aria-label="Price" className="flex gap-1 rounded-lg border border-slate-600 p-1"><button type="button" aria-pressed={kind === "market"} className={pick(kind === "market")} onClick={() => change(setKind)("market")}>Market price</button>
          <button type="button" aria-pressed={kind === "limit"} className={pick(kind === "limit")} onClick={() => change(setKind)("limit")}>My price</button></div>
        {kind === "limit" && <label className="block"><span className="mb-1 block text-slate-300">{side === "buy" ? "Pay at most, each" : "Take at least, each"}</span><input className={`${field} w-full`} type="number" min="0" step="any" value={limit} onChange={e => change(setLimit)(e.target.value)} /></label>}
        <Reason value={why} onChange={setWhy} />
        {of.note && <p className="text-slate-400">{of.note}</p>}
        {seen && <dl>{([["Price", `${seen.p.ref_price.toLocaleString("en-US", { maximumFractionDigits: 6 })}${kind === "limit" ? "" : seen.p.price_at ? " now" : " at the last close"}`], ["Value", usd(seen.p.estimated_notional_usd ?? 0, 2)], ["Expected cost", usd(seen.p.estimated_fee_usd ?? 0, 2)]] as const)
          .map(([k, v]) => <div key={k} className="flex justify-between border-b border-slate-800 py-2"><dt className="text-slate-400"><Term>{k}</Term></dt><dd className="tabular-nums text-slate-100">{v}</dd></div>)}
          <p className="mt-2 text-xs text-slate-400">The risk check decides when you send it. Paper money, unless real trading was switched on.</p></dl>}
        {error && <p role="alert" className="text-red-400">{error}</p>}
        <div className="flex gap-2"><button type="submit" disabled={!ready || busy} className={primary}>{busy ? "One moment…" : seen ? `Send: ${side} ${amount} ${order.ticker}` : "Check the order"}</button><button type="button" className={button} onClick={() => box.current?.close()}>Cancel</button></div>
      </form>}
    </dialog>
  );
}
