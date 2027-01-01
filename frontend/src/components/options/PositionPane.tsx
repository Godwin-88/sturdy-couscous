import OpenInWorkspace from "@/components/workspace/OpenInWorkspace";
import { Reason, enough } from "@/components/orders/Reason";
import { Term } from "@/components/info/Info";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import clsx from "clsx";
import { AlertTriangle, Minus, Plus, X } from "lucide-react";
import { optionsApi, type OptionPlaceRequest, type OptionPosition } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { LineChart } from "./LineChart";
import { button, expiryName, field, type Leg, occName, type Opt, parseOcc, primary, sets, signed, usd, writeLegs } from "./query";

const SHOW = [["profit", "Profit"], ["delta", "Delta"], ["gamma", "Gamma"], ["theta", "Theta"], ["vega", "Vega"]] as const;
type Show = (typeof SHOW)[number][0];
const DIGITS = { delta: 0, gamma: 2, theta: 1, vega: 1 };
const WHAT = { delta: "Shares of the underlying it moves like", gamma: "Change of delta when the underlying rises $1", theta: "Dollars per day that pass", vega: "Dollars for one point more volatility" };

/** The position being built: legs, what it can win and lose, then the order. */
export function PositionPane({ q }: { q: Opt }) {
  const key = writeLegs(q.legs), n = sets(q.legs);
  const [spread, setSpread] = useState("");
  const [got, setGot] = useState<{ key: string; p?: OptionPosition; error?: string }>();
  useEffect(() => {
    let live = true;
    const load = () => optionsApi.position(q.legs, spread.trim() && +spread >= 0 ? +spread / 100 : undefined).then(p => live && setGot({ key, p }), e => live && setGot({ key, error: (e as Error).message }));
    void load(); const t = window.setInterval(() => { if (!document.hidden) void load(); }, 20_000);
    return () => { live = false; window.clearInterval(t); };
  }, [key, spread]);  // eslint-disable-line react-hooks/exhaustive-deps
  const p = got?.p, stale = got?.key !== key;
  const scale = (to: number) => q.setLegs(q.legs.map(l => ({ ...l, quantity: (l.quantity / n) * to })));

  return (
    <div className="space-y-5 text-sm text-slate-200">
      <ul>{q.legs.map(l => {
        const o = parseOcc(l.symbol)!, r = p?.legs.find(x => x.symbol === l.symbol);
        return (
          <li key={l.symbol} className="flex items-center gap-2 border-b border-slate-700 py-1.5">
            <span className="w-20 shrink-0 font-medium">{l.quantity > 0 ? "Buy" : "Sell"} {Math.abs(l.quantity)}</span>
            <span className="min-w-0 flex-1">{occName(o)}<span className="block text-xs text-slate-400">{expiryName(o.expiry)}{r && !stale ? `, bid ${r.bid.toFixed(2)}, ask ${r.ask.toFixed(2)}` : ""}</span></span>
            <OpenInWorkspace symbol={occName(o)} contracts={[l.symbol]} />
            <button aria-label={`One less ${occName(o)}`} onClick={() => q.add(l.symbol, l.quantity > 0 ? -1 : 1)} className="rounded p-1 text-slate-300 hover:bg-slate-700"><Minus size={14} /></button>
            <button aria-label={`One more ${occName(o)}`} onClick={() => q.add(l.symbol, l.quantity > 0 ? 1 : -1)} className="rounded p-1 text-slate-300 hover:bg-slate-700"><Plus size={14} /></button>
            <button aria-label={`Take out ${occName(o)}`} onClick={() => q.setLegs(q.legs.filter(x => x !== l))} className="rounded p-1 text-slate-300 hover:bg-slate-700"><X size={14} /></button>
          </li>); })}</ul>
      <OpenInWorkspace symbol="this position" contracts={q.legs.map(l => l.symbol)} text="Price and Greeks over time" className="text-brand-400 hover:underline" />
      {q.legs.length > 1 && <div className="flex items-center gap-2"><span className="text-slate-300">Number of these</span>
        <button aria-label="One fewer" disabled={n <= 1} onClick={() => scale(n - 1)} className={`${button} px-2`}><Minus size={14} /></button><span className="w-8 text-center tabular-nums">{n}</span>
        <button aria-label="One more" onClick={() => scale(n + 1)} className={`${button} px-2`}><Plus size={14} /></button></div>}
      {!got ? <p className="text-slate-400">Working it out…</p> : got.error && !stale ? <p role="alert" className="text-amber-300">It cannot be weighed: {got.error}</p>
        : p && <div className={clsx("space-y-5", stale && "opacity-40")}><Result p={p} />{p.default.length > 0 && <Failure p={p} spread={spread} set={setSpread} />}<Drawing p={p} />{!stale && <Order key={key} legs={q.legs} p={p} />}</div>}
    </div>
  );
}

function Result({ p }: { p: OptionPosition }) {
  const row = (label: string, value: string, title?: string) => <div title={title} className="flex justify-between gap-2 border-b border-slate-700 py-1.5"><dt className="text-slate-400"><Term>{label}</Term></dt><dd className="text-right tabular-nums text-slate-100">{value}</dd></div>;
  const limit = (v: number | null, none: string) => (p.note ? "No single figure" : v === null ? none : usd(v));
  return (
    <div>
      <dl>
        {row(p.cash_now < 0 ? "You pay now" : "You receive now", usd(Math.abs(p.cash_now), 2), "Bought at the ask, sold at the bid, with fees")}
        {row("Most you can lose", limit(p.max_loss, "Unlimited"), "At the first expiry, after the cost of getting in")}
        {p.max_loss === null && p.stress_loss !== null && row("Loss if the price doubles or goes to 0", usd(p.stress_loss))}
        {row("Most you can win", limit(p.max_profit, "Unlimited"), "At the first expiry, after the cost of getting in")}
        {p.break_evens.length > 0 && row("No win, no loss at", p.break_evens.map(b => `${b.toFixed(2)} (${signed(100 * (b / p.spot - 1), 1)}%)`).join(" and "))}
        {row("Cost of getting in and out", usd(p.round_trip, 2), "The spread of every contract twice, and the fees")}
        {(["delta", "gamma", "theta", "vega"] as const).map(g => <span key={g} className="contents">{row(g[0].toUpperCase() + g.slice(1), signed(p.greeks[g], DIGITS[g]), WHAT[g])}</span>)}
      </dl>
      {p.note && <p className="mt-2 text-xs text-slate-400">The legs end on different days, so there is no single result. The drawing stops at the first expiry.</p>}
      {p.warnings.map(w => <p key={w} className="mt-2 flex gap-2 text-amber-300"><AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden />{w.replace(/^\S+/, s => { const o = parseOcc(s); return o ? `The ${occName(o)} you sell` : s; })}.</p>)}
    </div>
  );
}

/** A put of one company is worth at least what its failure would pay. */
function Failure({ p, spread, set }: { p: OptionPosition; spread: string; set: (v: string) => void }) {
  return <div><label className="flex items-center justify-between gap-3 text-slate-400"><Term>Credit spread</Term><span><input inputMode="decimal" value={spread} onChange={e => set(e.target.value.replace(/[^\d.]/g, ""))} placeholder="not known" className={`${field} w-24 text-right`} /> % a year</span></label>
    {p.default.map(d => { const o = parseOcc(d.symbol)!; return <p key={d.symbol} className={clsx("mt-1 text-xs", d.checked && !d.holds ? "text-amber-300" : "text-slate-400")}>{occName(o)}: {d.says}.</p>; })}</div>;
}

function Drawing({ p }: { p: OptionPosition }) {
  const [show, setShow] = useState<Show>("profit");
  const { spots, lines, greeks } = p.chart;
  const when = (d: number, last: boolean) => (d === 0 ? "Today" : last ? "At expiry" : `In ${d} days`);
  return (
    <div>
      <div role="group" aria-label="What to draw" className="mb-1 flex">{SHOW.map(([k, label]) => <button key={k} aria-pressed={k === show} onClick={() => setShow(k)}
        className={clsx("border-b-2 px-2.5 py-1 text-xs", k === show ? "border-brand-400 text-slate-100" : "border-transparent text-slate-400 hover:text-slate-200")}>{label}</button>)}</div>
      <LineChart x={spots} base={0} rest={p.spot} fmtX={v => v.toFixed(v < 20 ? 2 : 0)} marks={[{ x: p.spot, label: `Now ${p.spot.toFixed(2)}` }]}
        fmt={show === "profit" ? v => usd(v) : v => signed(v, DIGITS[show])}
        lines={show === "profit" ? lines.map((l, i) => ({ name: when(l.days, i === lines.length - 1), y: l.profit, hue: i })) : [{ name: show, y: greeks[show], hue: 0 }]}
        label={show === "profit" ? `Profit by price of ${p.underlying}, today, half-way and at expiry` : `${show} by price of ${p.underlying}, today`} />
      <p className="mt-1 text-xs text-slate-400">{show === "profit" ? `Profit at each price of ${p.underlying}, after the cost of getting in, at today’s volatility.` : `${WHAT[show]}, at each price of ${p.underlying} today.`}</p>
    </div>
  );
}

type Preview = { proposal_token: string; mode: string; risk_preview: { est_max_loss_pct_nav: number | null } };
function Order({ legs, p }: { legs: Leg[]; p: OptionPosition }) {
  const [kind, setKind] = useState<"market" | "limit">("market");
  const [limit, setLimit] = useState("");
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<Preview>();
  const [done, setDone] = useState<{ ok: boolean; text: string }>();
  const n = sets(legs), single = legs.length === 1;
  const body = (): OptionPlaceRequest => ({
    contract_symbol: legs[0].symbol, qty: single ? Math.abs(legs[0].quantity) : n, side: legs[0].quantity > 0 ? "buy" : "sell", position_intent: legs[0].quantity > 0 ? "buy_to_open" : "sell_to_open",
    order_type: kind, limit_price: kind === "limit" ? Number(limit) : null, order_class: single ? "simple" : "mleg", label: "manual",
    ...(single ? {} : { legs: legs.map(l => ({ symbol: l.symbol, side: l.quantity > 0 ? "buy" as const : "sell" as const, qty: Math.abs(l.quantity) / n, position_intent: l.quantity > 0 ? "buy_to_open" as const : "sell_to_open" as const })) }),
  });
  const act = async (f: () => Promise<void>) => { setBusy(true); setDone(undefined); try { await f(); } catch (e) { setDone({ ok: false, text: (e as Error).message }); setPreview(undefined); } finally { setBusy(false); } };
  const review = () => act(async () => { setPreview(await optionsApi.place({ ...body(), preview: true }) as unknown as Preview); });
  const send = () => act(async () => {
    const r = await optionsApi.place({ ...body(), reason: why, proposal_token: preview!.proposal_token });
    setPreview(undefined); setDone({ ok: true, text: r.status === "filled" ? `Filled${r.filled_avg_price ? ` at ${r.filled_avg_price}` : ""}.` : r.status === "pending_approval" ? "It waits for your approval." : "Sent. It is being worked at the broker." });
  });
  const okLimit = kind === "market" || (Number(limit) > 0 && Number.isFinite(Number(limit)));
  if (done?.ok) return <p role="status" className="text-emerald-400">{done.text} <Link to={sectionUrl("orders")} className="text-brand-400 hover:underline">See your orders</Link></p>;
  return (
    <div className="border-t border-slate-600 pt-4">
      {!preview ? <>
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Kind of order" value={kind} onChange={e => setKind(e.target.value as typeof kind)} className={field} disabled={!single}><option value="market">Work the price</option><option value="limit">Limit</option></select>
          {kind === "limit" && <input aria-label="Limit price per share" placeholder="Per share" inputMode="decimal" value={limit} onChange={e => setLimit(e.target.value)} className={`${field} w-28`} />}
          <button className={primary} disabled={busy || !okLimit} onClick={() => void review()}>{busy ? "Checking…" : "Review order"}</button></div>
        <p className="mt-2 text-xs text-slate-400">{kind === "market" ? "Starts at the midpoint and moves to the far side in small steps, never beyond it." : "Waits at your price until the end of the day."}</p>
      </> : <div className="rounded-lg border border-slate-600 p-3">
        <p className="font-medium text-slate-100">{legs.map(l => `${l.quantity > 0 ? "Buy" : "Sell"} ${Math.abs(l.quantity)} × ${p.underlying} ${occName(parseOcc(l.symbol)!)} ${expiryName(parseOcc(l.symbol)!.expiry)}`).join("; ")}</p>
        <p className="mt-1 text-slate-300">{p.note ? "" : p.max_loss === null ? "The loss has no limit. " : `You can lose up to ${usd(p.max_loss)}${preview.risk_preview.est_max_loss_pct_nav ? `, ${preview.risk_preview.est_max_loss_pct_nav.toFixed(1)}% of the account` : ""}. `}The risk check decides when you send it.</p>
        <div className="mt-3"><Reason value={why} onChange={setWhy} /></div>
        <div className="mt-3 flex gap-2"><button className={primary} disabled={busy || !enough(why)} onClick={() => void send()}>{busy ? "Sending…" : preview.mode === "live" ? "Send, with real money" : "Send paper order"}</button><button className={button} disabled={busy} onClick={() => setPreview(undefined)}>Change it</button></div></div>}
      {done && <p role="alert" className="mt-3 text-red-400">Not sent: {done.text}</p>}
    </div>
  );
}
