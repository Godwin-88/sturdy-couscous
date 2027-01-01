import { Reason, enough } from "@/components/orders/Reason";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import clsx from "clsx";
import { Block, Stat, Term } from "@/components/info/Info";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { primary, button, field, signed, usd } from "@/components/options/query";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { eventsApi, type EventOffer, type EventRecord, type EventStatus } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { setScreenContext } from "@/lib/screenContext";

const EXPLORER = "https://shannon-explorer.somnia.network";
const VIEWS = [["markets", "Open now"], ["record", "Track record"], ["fills", "At the exchange"]] as const;
type View = (typeof VIEWS)[number][0];
/** Addresses of the page before it was reworked. */
const OLD: Record<string, View> = { candidates: "markets", positions: "fills" };
const pc = (v: number | null | undefined, d = 0) => (v == null ? "Not known" : `${(100 * v).toFixed(d)}%`);
const cents = (v: number | null) => (v == null ? "No offer" : `${(100 * v).toFixed(1)}¢`);
const clock = (s: number | string) => new Date(typeof s === "number" ? s * 1000 : s).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const day = (s: string) => new Date(s).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const head = "px-2 py-1.5 text-right font-normal", cell = "whitespace-nowrap px-2 py-2.5 text-right tabular-nums";
const question = (asset: string, strike: number, ends: number | string) => `${asset} above ${usd(strike, strike < 1000 ? 2 : 0)} at ${clock(ends)}`;
const word = { up: "Yes", down: "No" } as const;

/** Invest, Event contracts: what each is worth to us, whether that has proved right, and what happened at the exchange. */
export default function DreamDEXPanel() {
  const { levels, go } = useDrillDown("dreamdex");
  const first = levels[0], view: View = OLD[first] ?? (VIEWS.some(v => v[0] === first) ? (first as View) : "markets");
  const status = usePolling(eventsApi.status, 30_000);
  useCrumbLabel(view === "markets" ? null : sectionUrl("dreamdex", view), VIEWS.find(v => v[0] === view)![1]);
  useEffect(() => { setScreenContext("dreamdex", { screen: "dreamdex", extra: { ...status.data } }); }, [status.data]);
  const s = status.data;
  const top = <><h1 className="text-xl font-semibold text-slate-100">Event contracts</h1>
    <p className="mt-1 text-sm text-slate-300">Each pays one dollar or nothing. {!s ? "" : !s.enabled ? <>The exchange is off. <Link className="text-brand-400 hover:underline" to={sectionUrl("settings")}>Switch it on</Link></> : !s.relay_reachable ? "The exchange cannot be reached now." : s.dry_run ? "Practice only: nothing is sent to the exchange." : "Connected to the test network."}{s?.gates?.freeze && <span className="text-red-400"> Orders are stopped for event contracts.</span>}</p>
    <div role="tablist" aria-label="Event contracts" className="mb-5 mt-3 flex gap-5 overflow-x-auto border-b border-slate-600">{VIEWS.map(([id, label]) => <button key={id} role="tab" aria-selected={view === id} onClick={() => go(id === "markets" ? null : id)}
      className={`min-h-[40px] shrink-0 border-b-2 text-sm ${view === id ? "border-brand-400 text-slate-100" : "border-transparent text-slate-300 hover:text-slate-100"}`}>{label}</button>)}</div></>;
  if (view === "record") return <Split list={<>{top}<Proof /></>} onClose={() => undefined} />;
  if (view === "fills") return <Split list={<>{top}<Exchange s={s} /></>} onClose={() => undefined} />;
  return <Markets top={top} id={levels[1]} go={go} />;
}

function Markets({ top, id, go }: { top: React.ReactNode; id?: string; go: ReturnType<typeof useDrillDown>["go"] }) {
  const { data: d, error } = usePolling(eventsApi.offers, 20_000);
  const one = d?.offers.find(o => o.market_id === id);
  useCrumbLabel(id ? sectionUrl("dreamdex", "markets", id) : null, one && question(one.asset, one.strike, one.closes));
  const list = <>{top}{error && !d ? <Failed what="The open contracts could not be read" error={error} /> : !d ? <Loading /> : <>
    {!d.offers.length ? <p className="text-sm text-slate-300">{d.skipped.length ? `No open contract can be valued: ${d.skipped[0].reason}.` : "No contract is open now."}</p> : <div className="overflow-x-auto"><table className="w-full text-sm"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600">
      <th scope="col" className="px-2 py-1.5 text-left font-normal">Question</th><th scope="col" className={head}><Term>Our chance</Term></th>{!id && <><th scope="col" className={head}>Yes costs</th><th scope="col" className={head}>No costs</th><th scope="col" className={head}><Term>Edge after costs</Term></th><th scope="col" className={head}><Term>To take</Term></th></>}</tr></thead>
      <tbody>{d.offers.map(o => <tr key={o.market_id} className={clsx("border-b border-slate-800 hover:bg-slate-800/60", o === one && "bg-slate-800")}><td className="px-2 py-2.5"><button onClick={() => go("markets", o.market_id)} className="text-left text-slate-100 hover:underline">{question(o.asset, o.strike, o.closes)}</button><span className="block text-xs text-slate-400">{o.asset} is at {usd(o.spot, o.spot < 1000 ? 2 : 0)}, {Math.max(0, Math.round(o.seconds / 60))} min left</span></td>
        <td className={cell}>{pc(o.fair)}</td>{!id && <><td className={cell}>{cents(o.up_ask)}</td><td className={cell}>{cents(o.down_ask)}</td><td className={clsx(cell, (o.edge ?? 0) > 0 ? "text-emerald-400" : "text-slate-300")}>{o.edge == null ? "–" : `${signed(100 * o.edge, 1)}¢`}</td><td className={cell}>{o.contracts > 0 ? `${o.contracts} ${word[o.side!]}` : "None"}</td></>}</tr>)}</tbody></table></div>}
    {d.offers.length > 0 && d.skipped.length > 0 && <p className="mt-3 text-sm text-slate-400">{d.skipped.length} more without a value: {d.skipped[0].reason}.</p>}</>}</>;
  return <Split list={list} title={one ? question(one.asset, one.strike, one.closes) : "Contract"} onClose={() => go()} open={id && d && (one ? <Offer key={id} o={one} /> : <p className="text-sm text-slate-300">This contract is no longer open. <Link className="text-brand-400 hover:underline" to={sectionUrl("dreamdex", "record")}>See how it ended</Link></p>)} />;
}

function Offer({ o }: { o: EventOffer }) {
  const [side, setSide] = useState<"up" | "down">(o.side ?? "up"), [qty, setQty] = useState(String(Math.max(o.contracts, 1))), [sure, setSure] = useState(false), [busy, setBusy] = useState(false);
  const [done, setDone] = useState<{ ok: boolean; text: string }>(), [why, setWhy] = useState("");
  const ask = side === "up" ? o.up_ask : o.down_ask, n = Math.floor(Number(qty)), good = Number.isFinite(n) && n >= 1 && ask != null;
  const send = async () => { setBusy(true); setDone(undefined);
    try { const r = await eventsApi.order(o.market_id, side, n, why); setDone(r.ok ? { ok: true, text: r.state === "filled" ? `Filled${r.estPrice ? ` at ${cents(r.estPrice)}` : ""}.` : "Sent." } : { ok: false, text: r.reason ?? r.state }); } catch (e) { setDone({ ok: false, text: (e as Error).message }); } finally { setBusy(false); setSure(false); } };
  const row = (label: string, v: string) => <div className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="text-slate-400"><Term>{label}</Term></dt><dd className="text-right tabular-nums text-slate-100">{v}</dd></div>;
  return <div className="space-y-5 text-sm">
    <p className="text-base text-slate-100">{o.contracts > 0 ? `The rule takes ${o.contracts} ${word[o.side!]} for ${usd(o.stake, 2)}.` : `The rule takes none: ${o.reason}.`}</p>
    <dl>{row("Our chance", `${pc(o.fair, 1)} yes`)}{row("Price now", usd(o.spot, 2))}{row("Volatility", `${pc(o.sigma)} ± ${pc(o.sigma_error)}`)}{row("Distance of the strike", `${o.deviations.toFixed(1)} standard deviations`)}{row("Edge after costs", o.edge == null ? "No offer" : `${signed(100 * o.edge, 1)}¢ on ${word[o.side!]}`)}{row("Error of our prices", o.band == null ? "Not known yet" : `${(100 * o.band).toFixed(1)}¢`)}{row("Both sides together", o.pair == null ? "No offer" : o.pair > 0 ? `${(100 * o.pair).toFixed(1)}¢ without risk` : `cost ${(100 * -o.pair).toFixed(1)}¢ too much`)}</dl>
    {done?.ok ? <p role="status" className="text-emerald-400">{done.text} <Link className="text-brand-400 hover:underline" to={sectionUrl("orders")}>See your orders</Link></p> : <div className="space-y-3 border-t border-slate-600 pt-4">
      <div role="group" aria-label="Side" className="flex gap-2">{(["up", "down"] as const).map(s => <button key={s} aria-pressed={side === s} onClick={() => { setSide(s); setSure(false); }} className={clsx(button, side === s && "border-brand-400 bg-slate-800")}>{word[s]}, {cents(s === "up" ? o.up_ask : o.down_ask)}</button>)}
        <label className="ml-auto flex items-center gap-2 text-slate-300">Contracts<input inputMode="numeric" value={qty} onChange={e => { setQty(e.target.value.replace(/\D/g, "")); setSure(false); }} className={`${field} w-20 text-right`} /></label></div>
      {good && <p className="text-slate-300">You pay {usd(n * ask!, 2)} and get {usd(n, 0)} or nothing.</p>}
      {done && <p role="alert" className="text-red-400">Not ordered: {done.text}</p>}
      {sure && <Reason value={why} onChange={setWhy} />}
      {sure ? <div className="flex gap-2"><button className={primary} disabled={busy || !enough(why)} onClick={() => void send()}>{busy ? "Sending…" : `Buy ${n} ${word[side]} for ${usd(n * ask!, 2)}`}</button><button className={button} onClick={() => setSure(false)}>Back</button></div>
        : <button className={primary} disabled={!good} onClick={() => setSure(true)}>Review order</button>}</div>}
  </div>;
}

function Proof() {
  const { data: d, error } = usePolling<EventRecord>(eventsApi.record, 60_000);
  if (error && !d) return <Failed what="The record could not be read" error={error} />;
  if (!d) return <Loading />;
  const r = d.record;
  return <div className="space-y-5 text-sm">
    <p className="max-w-3xl text-base text-slate-100">{r.on ? "The record proves the rule: it may propose contracts." : `The rule proposes nothing yet: ${r.why}.`}</p>
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4"><Stat label="Separate windows" value={String(r.windows)} note={`${r.recent} in the last 30 days, ${r.needed} needed`} /><Stat label="Bets won" value={r.bets ? `${r.wins} of ${r.bets}` : "None yet"} note={r.bets ? `The prices paid say ${r.expected_wins.toFixed(1)}` : undefined} />
      <Stat label="Chance it is luck" id="luck of the bets" value={pc(r.luck, 1)} note="5% is the most" /><Stat label="Result per contract" value={r.mean == null ? "None yet" : `${signed(100 * r.mean, 1)}¢`} note="After costs" /></div>
    {r.buckets.length > 0 && <Block title="Were our chances right?"><table className="w-full max-w-2xl"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">We said</th><th scope="col" className={head}>Windows</th><th scope="col" className={head}>On average</th><th scope="col" className={head}>It came</th><th scope="col" className={head}><Term>Error of our prices</Term></th></tr></thead>
      <tbody>{r.buckets.map(b => <tr key={b.from} className="border-b border-slate-800"><td className="px-2 py-2.5 text-slate-100">{pc(b.from)} to {pc(b.to)}</td><td className={cell}>{b.windows}</td><td className={cell}>{pc(b.said)}</td><td className={cell}>{pc(b.came)}</td><td className={cell}>{b.band == null ? "Too few" : `${(100 * b.band).toFixed(1)}¢`}</td></tr>)}</tbody></table></Block>}
    <Block title="What we said about each">{!d.forecasts.length ? <p className="text-slate-300">Nothing yet. Each open contract is written down once, before its end, and scored with the price at its end.</p> : <div className="overflow-x-auto"><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">Question</th><th scope="col" className={head}><Term>Our chance</Term></th><th scope="col" className={head}>The rule's side</th><th scope="col" className={head}>Price at the end</th><th scope="col" className={head}>Result</th></tr></thead>
      <tbody>{d.forecasts.map(f => <tr key={f.market_id} className="border-b border-slate-800"><td className="px-2 py-2.5 text-slate-100">{f.asset} above {usd(f.strike, f.strike < 1000 ? 2 : 0)}<span className="block text-xs text-slate-400">{day(f.closes_at)}</span></td><td className={cell}>{pc(f.fair)}</td><td className={cell}>{f.bought ? `${word[f.bought]} at ${cents(f.paid)}` : "None"}</td><td className={cell}>{f.price == null ? "Open" : usd(f.price, 2)}</td><td className={clsx(cell, (f.result ?? 0) > 0 ? "text-emerald-400" : (f.result ?? 0) < 0 ? "text-red-400" : "text-slate-300")}>{f.result == null ? "–" : `${signed(100 * f.result, 1)}¢`}</td></tr>)}</tbody></table></div>}</Block>
  </div>;
}

function Exchange({ s }: { s: EventStatus | null }) {
  const { data: d, error, refresh } = usePolling(eventsApi.fills, 30_000);
  const [note, setNote] = useState<{ ok: boolean; text: string }>(), [busy, setBusy] = useState(false);
  const claim = async () => { setBusy(true); setNote(undefined); try { const r = await eventsApi.claim(); setNote({ ok: true, text: r.results?.length ? `${r.results.length} collected.` : "There was nothing to collect." }); refresh(); } catch (e) { setNote({ ok: false, text: (e as Error).message }); } finally { setBusy(false); } };
  return <div className="space-y-5 text-sm">
    <div className="flex flex-wrap items-center gap-4"><button className={button} disabled={busy || !s?.relay_reachable} onClick={() => void claim()}>{busy ? "Collecting…" : "Collect winnings"}</button>
      <span className="text-slate-300">{s?.claimable ? `${s.claimable} ended contracts can be collected.` : "No ended contract waits."}{s?.balances?.tusdc != null && ` Balance: ${s.balances.tusdc.toLocaleString("en-US", { maximumFractionDigits: 2 })} tUSDC.`}</span>{note && <span role="status" className={note.ok ? "text-emerald-400" : "text-red-400"}>{note.ok ? note.text : `Not collected: ${note.text}`}</span>}</div>
    {error && !d ? <Failed what="The exchange's list could not be read" error={error} /> : !d ? <Loading /> : !d.fills.length ? <p className="text-slate-300">The exchange has no order of ours.</p> : <ul>{d.fills.map((f, i) => { const tx = f.txHash ?? f.tx_hash, bad = f.state === "rejected" || f.state === "reverted", when = f.ts ?? f.timestamp;
      return <li key={i} className="border-b border-slate-800 py-2.5"><span className="text-slate-100">{f.qty} {f.side === "up" ? "Yes" : "No"}, {f.symbol ?? f.marketSymbol ?? f.marketId ?? f.market_id}</span><span className={clsx("ml-2", bad ? "text-red-400" : "text-slate-300")}>{bad ? `Refused: ${f.reason ?? "no reason given"}` : `${f.state ?? "filled"}${f.fillPrice != null ? ` at ${cents(f.fillPrice)}` : ""}, ${f.confirmations ?? 0} confirmations`}</span>
        {(f.reorg_detected || f.reorgDetected) && <span className="ml-2 text-amber-300">The chain took this back once: check it.</span>}<span className="block text-xs text-slate-400">{when && clock(when)}{tx && !tx.startsWith("stub_") ? <a className="ml-2 text-brand-400 hover:underline" href={`${EXPLORER}/tx/${tx}`} target="_blank" rel="noreferrer">See it on the chain</a> : " Practice, not sent"}</span></li>; })}</ul>}
  </div>;
}
