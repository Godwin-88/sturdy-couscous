import { useState } from "react";
import { Link } from "react-router-dom";
import clsx from "clsx";
import { AdminKeyBox } from "@/components/AdminKeyBox";
import { Block, Stat, Term } from "@/components/info/Info";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { expiryName, occName, parseOcc, primary, signed, usd } from "@/components/options/query";
import { stateOf } from "@/components/orders/OrderView";
import { date, pct, share } from "@/components/backtest/BacktestsPage";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi, type DayDetail, type DayParts, type JournalGroup, type JournalOrder, type JournalView } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

const PART: [keyof Omit<DayParts, "pnl" | "why">, string][] = [["delta", "Direction"], ["gamma", "Size of the move"], ["vega", "Volatility change"], ["theta", "Passing time"], ["income", "Dividends and interest"], ["trades", "Trades of the day"], ["costs", "Costs"], ["unexplained", "Not explained"]];
const link = "text-brand-400 hover:underline", head = "px-2 py-1.5 text-right font-normal", cell = "whitespace-nowrap px-2 py-2.5 text-right tabular-nums";
const tone = (v: number | null) => (v == null || Math.abs(v) < 0.005 ? "text-slate-300" : v > 0 ? "text-emerald-400" : "text-red-400");
const money = (v: number | null, d = 0) => (v == null ? "Not available" : Math.abs(v) < 0.005 ? "$0" : usd(v, Math.abs(v) < 100 ? 2 : d));
const name = (s: string) => { const o = parseOcc(s); return o ? `${o.underlying} ${occName(o)}, ${expiryName(o.expiry)}` : s || "Cash"; };
const Tabs = ({ at, go }: { at: string; go: (v: string | null) => void }) => <div role="tablist" aria-label="Days" className="mb-5 mt-2 flex gap-5 border-b border-slate-600">{[["days", "Days"], ["journal", "Journal"]].map(([id, label]) =>
  <button key={id} role="tab" aria-selected={at === id} onClick={() => go(id === "days" ? null : id)} className={`min-h-[40px] border-b-2 text-sm ${at === id ? "border-brand-400 text-slate-100" : "border-transparent text-slate-300 hover:text-slate-100"}`}>{label}</button>)}</div>;

/** Results, Days: why each day made or lost money, and what each order was expected to bring and brought. */
export default function DaysPage() {
  const { levels, go } = useDrillDown("days");
  return levels[0] === "journal" ? <Journal id={levels[1]} go={go} /> : <Days day={levels[0]} go={go} />;
}

type Go = ReturnType<typeof useDrillDown>["go"];

function Days({ day, go }: { day?: string; go: Go }) {
  const { data, error } = usePolling(tradingApi.days, 60_000);
  useCrumbLabel(day ? sectionUrl("days", day) : null, day && date(day));
  if (error && !data) return <Failed what="The days could not be read" error={error} />;
  if (!data) return <Loading />;
  const rows = data.days, told = rows.filter(d => !d.first);
  const shown = day ? [] : PART.filter(([k]) => ["delta", "gamma", "vega", "theta", "costs", "unexplained"].includes(k));
  const list = <>
    <h1 className="text-xl font-semibold text-slate-100">Days</h1><Tabs at="days" go={v => go(v)} />
    {!rows.length ? <p className="max-w-2xl text-sm text-slate-300">No day is written down yet. The book is recorded in the last minutes of each session, and the first result follows a session later. <Link className={link} to={sectionUrl("holdings")}>See what is held</Link></p> : <div className="overflow-x-auto"><table className="w-full text-sm">
      <thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">Day</th><th scope="col" className={head}><Term>Result of the day</Term></th>{shown.map(([k, l]) => <th key={k} scope="col" className={head}><Term>{l}</Term></th>)}</tr></thead>
      <tbody>{rows.map(d => <tr key={d.session} aria-current={d.session === day} className={clsx("border-b border-slate-800 hover:bg-slate-800/60", d.session === day && "bg-slate-800")}>
        <td className="px-2 py-2.5"><button className="text-left text-slate-100 hover:underline" onClick={() => go(d.session)}>{date(d.session)}</button>{(d.large || d.notes > 0) && <span className="block text-xs text-slate-400">{[d.large && "large move", d.notes > 0 && `${d.notes} ${d.notes === 1 ? "note" : "notes"}`].filter(Boolean).join(", ")}</span>}</td>
        {d.first ? <td colSpan={shown.length + 1} className="px-2 text-right text-slate-400">The record begins</td> : <><td className={clsx(cell, "font-medium", tone(d.pnl))}>{money(d.pnl)}</td>{shown.map(([k]) => <td key={k} className={clsx(cell, d[k] == null ? "text-amber-300" : "text-slate-200")}>{money(d[k])}</td>)}</>}</tr>)}</tbody></table></div>}
    {!day && told.length > 1 && <p className="mt-3 text-sm text-slate-300">{told.length} days together: <span className={clsx("tabular-nums", tone(told.reduce((a, d) => a + d.pnl, 0)))}>{money(told.reduce((a, d) => a + d.pnl, 0))}</span>.</p>}</>;
  return <Split wide list={list} title={day ? date(day) : undefined} onClose={() => go()} open={day && <Day key={day} day={day} />} />;
}

function Day({ day }: { day: string }) {
  const { data: d, error, refresh } = usePolling(() => tradingApi.day(day), 60_000, [day]);
  if (error && !d) return <Failed what="This day could not be read" error={error} />;
  if (!d) return <Loading />;
  const t = d.total, main = t.why ? null : [...PART].filter(([k]) => k !== "unexplained").sort((a, b) => Math.abs(t[b[0]]!) - Math.abs(t[a[0]]!))[0];
  return <div className="space-y-5 text-sm">
    {!d.rows.length ? <p className="text-slate-300">{d.no_price.length ? `No price for ${d.no_price.map(name).join(", ")} at the end of this day. Its result is counted with the next day that has one.` : d.check.why === "the first day of the record" ? "The record begins with this day, so there is nothing to compare it with." : "Nothing was held and nothing was traded."}</p> : <>
      <p className="max-w-3xl text-base text-slate-100">The book {t.pnl < 0 ? "lost" : "made"} {money(Math.abs(t.pnl))}{main && Math.abs(t[main[0]]!) > 0.005 ? `, most of it ${t[main[0]]! < 0 === t.pnl < 0 ? "from" : "against"} ${main[1].toLowerCase()} (${money(t[main[0]])}).` : "."}</p>
      <div className="grid gap-5 2xl:grid-cols-2">
        <Block title="Why">{t.why ? <p className="text-amber-300">The split is {t.why}.</p> : <Parts p={t} />}
          <p className="mt-3 text-xs text-slate-400">{d.check.ledger == null ? `Not compared with the ledger: ${d.check.why}.` : d.check.adds_up ? `Adds up to the ledger to the cent: ${usd(d.check.ledger, 2)} since ${date(d.check.since!)}.` : `The ledger says ${usd(d.check.ledger, 2)}: ${usd(d.check.gap!, 2)} belongs to holdings without a price or to an earlier day.`}</p></Block>
        <Notes d={d} done={refresh} /></div>
      <Block title="By holding"><div className="overflow-x-auto"><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">Holding</th><th scope="col" className={head}>Result</th>{PART.map(([k, l]) => <th key={k} scope="col" className={head}>{l}</th>)}</tr></thead>
        <tbody>{d.rows.map(r => <tr key={r.symbol} className="border-b border-slate-800"><td className="px-2 py-2.5 text-slate-100">{name(r.symbol)}{r.since && r.since !== d.check.since && r.symbol && <span className="block text-xs text-slate-400">since {date(r.since)}</span>}</td><td className={clsx(cell, "font-medium", tone(r.pnl))}>{money(r.pnl)}</td>
          {r.why ? <td colSpan={PART.length} className="px-2 text-right text-amber-300">Split not available: {r.why}</td> : PART.map(([k]) => <td key={k} className={cell}>{money(r[k])}</td>)}</tr>)}</tbody></table></div></Block>
      {d.rows.some(r => r.large && r.exact) && <Block title="Large moves, priced again"><p className="mb-3 max-w-3xl text-slate-300">On a day like this the four causes above are only an approximation. Here each option is priced again with time, price and volatility changed in every order. Nothing is left over.</p>
        <table className="w-full max-w-3xl"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">Option</th>{["Price", "Volatility", "Time", "Quote against model"].map(x => <th key={x} scope="col" className={head}>{x}</th>)}</tr></thead>
          <tbody>{d.rows.filter(r => r.large && r.exact).map(r => <tr key={r.symbol} className="border-b border-slate-800"><td className="px-2 py-2.5 text-slate-100">{name(r.symbol)}</td>{(["price", "volatility", "time", "quotes"] as const).map(k => <td key={k} className={clsx(cell, tone(r.exact![k]))}>{money(r.exact![k])}</td>)}</tr>)}</tbody></table></Block>}</>}
    {d.orders.length > 0 && <Block title="Orders of this day"><ul>{d.orders.map(o => <li key={o.client_order_id} className="border-b border-slate-800 py-2.5"><Link className="text-slate-100 hover:underline" to={sectionUrl("days", "journal", o.client_order_id)}>{o.side === "buy" ? "Buy" : "Sell"} {name(o.symbol)}</Link>
      <span className="ml-2 text-slate-300">{stateOf(o.state).label}{o.quantity ? `, ${o.quantity} at ${usd(o.price ?? 0, 2)}` : ""}, {o.agent_name === "manual" ? "by you" : o.source ?? o.agent_name}</span>{o.rationale && <span className="mt-0.5 block text-slate-400">{o.rationale}</span>}</li>)}</ul></Block>}
  </div>;
}

/** One bar for each cause, left of the middle for a loss. */
function Parts({ p }: { p: DayParts }) {
  const most = Math.max(1e-9, ...PART.map(([k]) => Math.abs(p[k] ?? 0)));
  return <dl>{PART.map(([k, l]) => { const v = p[k] ?? 0, w = 50 * Math.abs(v) / most;
    return <div key={k} className="grid grid-cols-[10.5rem_1fr_6rem] items-center gap-3 border-b border-slate-800 py-2"><dt className="text-slate-300"><Term>{l}</Term></dt>
      <dd aria-hidden className="relative h-3"><span className="absolute left-1/2 top-[-3px] h-[18px] w-px bg-slate-600" /><span className={clsx("absolute h-3 rounded-sm", v < 0 ? "bg-red-400" : "bg-emerald-400")} style={{ width: `${w}%`, left: v < 0 ? `${50 - w}%` : "50%" }} /></dd><dd className={clsx("text-right tabular-nums", tone(v))}>{money(v)}</dd></div>; })}</dl>;
}

function Notes({ d, done }: { d: DayDetail; done: () => void }) {
  const [text, setText] = useState(""), [busy, setBusy] = useState(false), [error, setError] = useState<string>();
  const save = async (e: React.FormEvent) => { e.preventDefault(); setBusy(true); setError(undefined);
    try { await tradingApi.dayNote(d.session, text); setText(""); done(); } catch (x) { setError((x as Error).message); } finally { setBusy(false); } };
  return <Block title="Your notes">{d.notes.length ? <ul className="mb-3">{d.notes.map(n => <li key={n.id} className="border-b border-slate-800 py-2"><p className="whitespace-pre-wrap text-slate-100">{n.note}</p><p className="text-xs text-slate-400">{new Date(n.written_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}</p></li>)}</ul> : <p className="mb-3 text-slate-300">What did you see, and what would you do again?</p>}
    <form onSubmit={save} className="space-y-2"><label className="sr-only" htmlFor="note">Note</label><textarea id="note" value={text} onChange={e => setText(e.target.value)} maxLength={4000} rows={3} className="w-full rounded-lg border border-slate-600 bg-slate-950 px-3 py-2 text-slate-100" />
      <div className="flex items-center gap-3"><button className={primary} disabled={busy || !text.trim()}>{busy ? "Saving…" : "Save note"}</button><AdminKeyBox /></div>{error && <p role="alert" className="text-red-400">Not saved: {error}</p>}</form></Block>;
}

// ── Journal ──────────────────────────────────────────────────────────────────
function Journal({ id, go }: { id?: string; go: Go }) {
  const { data: j, error } = usePolling(tradingApi.journal, 60_000);
  useCrumbLabel(sectionUrl("days", "journal"), "Journal");
  const one = j?.orders.find(o => o.client_order_id === id);
  useCrumbLabel(id ? sectionUrl("days", "journal", id) : null, one && `${one.side === "buy" ? "Buy" : "Sell"} ${name(one.symbol)}`);
  if (error && !j) return <Failed what="The journal could not be read" error={error} />;
  if (!j) return <Loading />;
  const list = <><h1 className="text-xl font-semibold text-slate-100">Days</h1><Tabs at="journal" go={v => go(v)} />
    {!id && <Summary j={j} />}
    {!j.orders.length ? <p className="text-sm text-slate-300">No order has been asked for yet. Each one gets a line here, also those that are refused.</p> : <div className="overflow-x-auto"><table className="w-full text-sm"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">Order</th>{!id && <><th scope="col" className="px-2 text-left font-normal">Status</th><th scope="col" className={head}><Term>Expected</Term></th></>}<th scope="col" className={head}><Term>Realised</Term></th></tr></thead>
      <tbody>{j.orders.map(o => <tr key={o.client_order_id} className={clsx("border-b border-slate-800 hover:bg-slate-800/60", o === one && "bg-slate-800")}><td className="px-2 py-2.5"><button onClick={() => go("journal", o.client_order_id)} className="text-left text-slate-100 hover:underline">{o.side === "buy" ? "Buy" : "Sell"} {name(o.symbol)}</button><span className="block text-xs text-slate-400">{date(o.written_at.slice(0, 10))}, {o.agent_name === "manual" ? "by you" : o.agent_name}</span></td>
        {!id && <><td className={clsx("px-2", stateOf(o.state).cls)}>{stateOf(o.state).label}</td><td className={cell}>{o.expected != null ? money(o.expected) : o.expected_edge != null ? pct(o.expected_edge, 2) : "–"}</td></>}<td className={clsx(cell, tone(o.result))}>{o.result != null ? money(o.result) : o.thesis === "bet" ? "Open" : "–"}</td></tr>)}</tbody></table></div>}</>;
  return <Split wide list={list} title={one ? `${one.side === "buy" ? "Buy" : "Sell"} ${name(one.symbol)}` : "Order"} onClose={() => go("journal")} open={id && (one ? <Entry o={one} /> : <p className="text-sm text-slate-300">This order is not among the last {j.orders.length}.</p>)} />;
}

const Group = ({ g, empty }: { g?: JournalGroup; empty: string }) => !g ? <p className="text-slate-300">{empty}</p> : <dl>{([["Orders ended", String(g.n)], ["Realised", money(g.result)], ["Expected", g.expected == null ? "Not stated" : money(g.expected)], ["Result per dollar", g.mean == null ? "–" : `${pct(g.mean, 2)}${g.error == null ? "" : ` ± ${(100 * g.error).toFixed(2)}%`}`],
  ["Won", `${share(g.won)}${g.said == null ? "" : `; ${share(g.said)} was forecast`}`], ["Forecast error", g.miss == null ? "Not stated" : share(g.miss, 2)]] as [string, string][]).map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="text-slate-400"><Term>{k}</Term></dt><dd className="text-right tabular-nums text-slate-100">{v}</dd></div>)}</dl>;

function Summary({ j }: { j: JournalView }) {
  const p = j.premium;
  return <div className="mb-6 space-y-5 text-sm">
    {j.checks.filter(c => c.propose).map(c => <p key={c.underlying + c.expiry} role="status" className="text-amber-300">{c.underlying} options of {expiryName(c.expiry)}: {money(c.edge)} is left to earn, and closing costs {money(c.closing)}. <Link className={link} to={sectionUrl("options")}>Look at them</Link></p>)}
    <div className="grid gap-5 lg:grid-cols-3"><Block title="Taken"><Group g={j.groups.taken} empty="No bet has reached its end yet." /></Block><Block title="Refused or declined"><Group g={j.groups.not_taken} empty="No refused bet has reached its end yet. Each is scored as if it had been taken." /></Block>
      <Block title="Selling dear volatility"><Stat label="Weight" value={p.weight > 0 ? share(p.weight, 1) : "None yet"} note={p.n ? `${p.n} results, ${p.months.toFixed(0)} separate months` : "No month has ended yet"} /><p className="mt-3 text-slate-300">{p.mean == null ? "Each evening's option prices are a forecast: volatility above ours should pay its seller. The first result comes a month after the first evening." : `On average it brought ${signed(100 * p.mean, 1)} volatility points after costs.`}</p></Block></div>
  </div>;
}

function Entry({ o }: { o: JournalOrder }) {
  const v = o.volatility, rows: [string, string][] = [["Status", stateOf(o.state).label], ["Kind", o.thesis ?? "Not stated"], ["Quantity", `${o.filled || o.quantity}${o.filled ? "" : ", not traded"}`], ["Chance of winning", o.win_prob == null ? "Not stated" : share(o.win_prob)],
    ["Expected edge", o.expected_edge == null ? "Not stated" : `${pct(o.expected_edge, 2)} after costs`], ["Expected cost", o.expected_cost == null ? "Not stated" : share(o.expected_cost, 2)], ...(v?.implied != null ? [["Implied volatility", share(v.implied, 1)] as [string, string]] : []), ...(v?.forecast != null ? [["Our volatility", share(v.forecast, 1)] as [string, string]] : []), ["It ends", o.ends_when]];
  return <div className="space-y-5 text-sm">{o.reason && <p className="text-slate-200">{o.reason}</p>}
    {o.result != null && <p className="text-base text-slate-100">{o.taken ? "It brought" : "It would have brought"} <span className={tone(o.result)}>{money(o.result)}</span>{o.expected != null && `; ${money(o.expected)} was expected`}. {o.taken ? "" : o.result < 0 ? "Leaving it saved that much this time." : "Leaving it cost that much this time."}</p>}
    <dl>{rows.map(([k, x]) => <div key={k} className="grid grid-cols-[11rem_1fr] gap-4 border-b border-slate-800 py-2"><dt className="text-slate-400">{k}</dt><dd className="text-slate-100">{x}</dd></div>)}
      {o.entry != null && <div className="grid grid-cols-[11rem_1fr] gap-4 border-b border-slate-800 py-2"><dt className="text-slate-400">From and to</dt><dd className="tabular-nums text-slate-100">{usd(o.entry, 2)} to {usd(o.exit!, 2)} on {date(o.until!)}</dd></div>}</dl>
    <Link className={link} to={sectionUrl("orders", o.client_order_id)}>Open the order</Link></div>;
}
