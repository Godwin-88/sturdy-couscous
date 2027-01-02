import { useState } from "react";
import { Link } from "react-router-dom";
import clsx from "clsx";
import { Check } from "lucide-react";
import { Block, Term } from "@/components/info/Info";
import { Failed, Loading } from "@/components/OperatePages";
import { date, TONE } from "@/components/backtest/BacktestsPage";
import { button, field, occName, parseOcc, primary, usd } from "@/components/options/query";
import { stateOf } from "@/components/orders/OrderView";
import OrderTicket, { type Ticket } from "@/components/OrderTicket";
import OpenInWorkspace from "@/components/workspace/OpenInWorkspace";
import { usePolling } from "@/hooks/usePolling";
import { ideasApi, type IdeaEnd, type IdeaOne } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { placeOf, said } from "./next";

export const END: Record<IdeaEnd, string> = { right: "Right", wrong: "Wrong", unclear: "Unclear", dropped: "Given up" };
export const VIEW = { up: "rises", down: "falls", other: "other" } as const;
const named = (s: string) => { const o = parseOcc(s); return o ? `${o.underlying} ${occName(o)}` : s; };
const count = (n: number) => n.toLocaleString("en-US", { maximumFractionDigits: 6 });
const link = "text-brand-400 hover:underline", line = "border-b border-slate-800 py-2.5";

/** One idea: what to do next, how far it is, and everything that belongs to it. */
export function IdeaView({ id, edit, changed }: { id: string; edit: () => void; changed: () => void }) {
  const { data: i, error, refresh } = usePolling(() => ideasApi.one(id), 15_000, [id]);
  const [ticket, setTicket] = useState<Ticket>(), [trouble, setTrouble] = useState<string>(), [giveUp, setGiveUp] = useState(false);
  if (error && !i) return <Failed what="The idea could not be read" error={error} />;
  if (!i) return <Loading />;
  const act = async (f: () => Promise<unknown>) => { setTrouble(undefined); try { await f(); } catch (e) { setTrouble(said(e)); } refresh(); changed(); };
  const buy = () => setTicket({ symbol: i.symbol, side: i.view === "down" ? "sell" : "buy", reason: i.claim.slice(0, 500) });
  const held = i.book.held.length === 1 && !parseOcc(i.book.held[0].symbol) ? i.book.held[0] : undefined;
  const out = () => held && setTicket({ symbol: held.symbol, side: held.quantity > 0 ? "sell" : "buy", quantity: Math.abs(held.quantity), reason: i.next.do === "sell" ? i.next.why.slice(0, 500) : "" });
  const n = i.next, place = placeOf(i), free = !i.closed && !i.book.held.length, tested = i.tests.some(t => !t.before && t.state === "done");
  const stages: [string, boolean][] = [["Written", true], ["Tested", tested], ["Traded", i.book.traded], ["Ended", i.book.final || i.closed?.end === "dropped"], ["Learned", !!i.closed]];
  return (
    <div className="space-y-5 pb-16 text-sm" data-testid="idea">
      <ol className="flex flex-wrap gap-x-5 gap-y-1" aria-label="How far it is">{stages.map(([name, ok]) => <li key={name} className={clsx("flex items-center gap-1.5", ok ? "text-slate-100" : "text-slate-400")}>{ok ? <Check size={15} className="text-emerald-400" aria-label="done" /> : <span aria-hidden className="h-3 w-3 rounded-full border border-slate-500" />}{name}</li>)}</ol>

      {!i.closed && <section className={clsx("rounded-xl border p-4", n.wait ? "border-slate-600" : "border-brand-500")} data-testid="next-step">
        <p className="text-xs text-slate-400"><Term>Next step</Term></p>
        <p className="mt-1 text-lg font-semibold text-slate-100">{n.what}</p><p className="mt-1 max-w-prose text-slate-300">{n.why}</p>
        <div className="mt-3 flex flex-wrap gap-2">
          {n.do === "decide" && <button className={primary} onClick={buy}>Trade it</button>}
          {n.do === "sell" && (held ? <button className={primary} onClick={out}>{held.quantity > 0 ? "Sell" : "Buy back"} {named(held.symbol)}</button> : <Link className={clsx(primary, "inline-flex items-center")} to={sectionUrl("holdings")}>Open your holdings</Link>)}
          {n.do === "refused" && <button className={primary} onClick={buy}>Try another order</button>}
          {place.to && <Link className={clsx(n.do === "refused" || n.wait ? button : primary, "inline-flex items-center")} to={place.to}>{place.label}</Link>}
          {free && ["decide", "refused", "test", "see_test"].includes(n.do) && !giveUp && <button className={button} onClick={() => setGiveUp(true)}>Give it up</button>}
        </div>
        {n.do === "close" && <Close i={i} ends={["right", "wrong", "unclear"]} act={act} />}
        {giveUp && free && n.do !== "close" && <Close i={i} ends={tested ? ["dropped", "wrong", "unclear"] : ["dropped"]} act={act} cancel={() => setGiveUp(false)} />}
      </section>}
      {trouble && <p role="alert" className="text-red-400">{trouble}</p>}
      {i.closed && <Block title="What you learned"><p className="font-medium text-slate-100">{END[i.closed.end]}{i.closed.result != null && `, ${usd(i.closed.result, 2)}`}, {date(i.closed.at)}</p><p className="mt-1 max-w-prose whitespace-pre-wrap text-slate-300">{i.closed.lesson}</p></Block>}

      <div className="grid items-start gap-5 2xl:grid-cols-2">
        <Block title="What you expect" action={<span className="flex gap-4"><OpenInWorkspace symbol={i.symbol} text="Charts" className={link} />{!i.fixed && <button className={link} onClick={edit}>Change</button>}</span>}>
          <dl className="space-y-3">{([["Claim", i.claim], ["Why", i.why], ["Wrong if", i.refute], ["Time", `${i.sessions} trading days${i.days != null ? `, ${i.days} passed` : ""}`],
            ...(i.stop ? [["Out as wrong at", usd(i.stop, 2)]] : []), ...(i.target ? [["Out as done at", usd(i.target, 2)]] : []), ...(i.price != null ? [["Last close", usd(i.price, 2)]] : [])] as [string, string][])
            .map(([k, v]) => <div key={k} className="grid grid-cols-[7.5rem_minmax(0,1fr)] gap-3"><dt className="text-slate-400">{k}</dt><dd className="whitespace-pre-wrap break-words text-slate-100">{v}</dd></div>)}</dl>
          <p className="mt-3 text-xs text-slate-400">Written {new Date(i.written_at).toLocaleString()}.{i.fixed && " It stands as it is."}</p>
        </Block>
        <div className="space-y-5">
          <Block title="Result of this idea">{i.book.result == null ? <p className="text-slate-300">{i.book.traded ? `Not known: ${i.book.why}.` : "Nothing was traded yet."}</p>
            : <p><span className={clsx("text-2xl font-semibold tabular-nums", i.book.result > 0.005 ? "text-emerald-400" : i.book.result < -0.005 ? "text-red-400" : "text-slate-100")}>{usd(i.book.result, 2)}</span> <span className="text-slate-400">{i.book.final ? "after fees" : "if it ended now, after fees"}</span></p>}</Block>
          <Block title="Tests of this idea">
            {!i.tests.length && <p className="text-slate-300">No test yet.</p>}
            <ul>{i.tests.map(t => <li key={t.id} className={line}><Link className="text-slate-100 hover:underline" to={sectionUrl("backtest", t.id)}>{t.name}</Link> <span className={t.verdict ? TONE[t.verdict.tone] : "text-slate-300"}>{t.verdict?.word ?? t.state}</span>{t.before && <span className="block text-xs text-slate-400">Made before the idea, so it proves nothing for it</span>}</li>)}</ul>
            {!i.closed && <Linker label="Link a test" of={i.candidates.tests.map(t => [t.id, `${t.name}${t.before ? ", older than the idea" : ""}`])} pick={ref => act(() => ideasApi.link(id, "test", ref))} />}
          </Block>
          <Block title="Orders of this idea" action={!i.closed && <button className={link} onClick={i.book.held.length && held ? out : buy}>{i.book.held.length && held ? "End the position" : "New order"}</button>}>
            {!i.orders.length && <p className="text-slate-300">No order yet.</p>}
            <ul>{i.orders.map(o => <li key={o.id} className={line}><Link className="text-slate-100 hover:underline" to={sectionUrl("orders", "all", o.id)}>{o.side === "buy" ? "Buy" : "Sell"} {count(o.quantity)} {named(o.symbol)}</Link> <span className={stateOf(o.state).cls}>{stateOf(o.state).label}</span>{o.filled > 0 && o.price != null && <span className="text-slate-300"> at {usd(o.price, 2)}</span>}</li>)}</ul>
            {!i.closed && <Linker label="Link an order" of={i.candidates.orders.map(o => [o.id, `${o.side} ${count(o.quantity)} ${named(o.symbol)}, ${stateOf(o.state).label.toLowerCase()}, ${new Date(o.created_at).toLocaleString()}`])} pick={ref => act(() => ideasApi.link(id, "order", ref))} />}
          </Block>
        </div>
      </div>
      <Notes i={i} act={act} />
      {ticket && <OrderTicket of={ticket} onClose={() => setTicket(undefined)} onSent={r => { const ref = r.client_order_id; if (ref) void act(() => ideasApi.link(id, "order", ref)); }} />}
    </div>
  );
}

type Act = (f: () => Promise<unknown>) => Promise<void>;

function Linker({ label, of, pick }: { label: string; of: [string, string][]; pick: (ref: string) => void }) {
  if (!of.length) return null;
  return <select aria-label={label} value="" onChange={e => e.target.value && pick(e.target.value)} className={clsx(field, "mt-3 w-full")}><option value="">{label}…</option>{of.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>;
}

/** The end of an idea: was it right, and what stays. */
function Close({ i, ends, act, cancel }: { i: IdeaOne; ends: IdeaEnd[]; act: Act; cancel?: () => void }) {
  const [end, setEnd] = useState<IdeaEnd | undefined>(ends.length === 1 ? ends[0] : undefined), [text, setText] = useState(""), [busy, setBusy] = useState(false);
  return <form className="mt-4 space-y-3 border-t border-slate-700 pt-4" onSubmit={async e => { e.preventDefault(); if (!end) return; setBusy(true); await act(() => ideasApi.close(i.id, end, text)); setBusy(false); }}>
    {ends.length > 1 && <div role="group" aria-label="Was the idea right?" className="flex flex-wrap gap-2">{ends.map(x => <button key={x} type="button" aria-pressed={end === x} onClick={() => setEnd(x)} className={end === x ? primary : button}>{END[x]}</button>)}</div>}
    <div><div className="mb-1 flex items-center text-slate-300"><Term id="What you learned"><label htmlFor="idea-lesson">What you learned</label></Term></div><textarea id="idea-lesson" rows={3} maxLength={2000} className={clsx(field, "h-auto w-full py-2")} value={text} onChange={e => setText(e.target.value)} /></div>
    <div className="flex gap-2"><button type="submit" className={primary} disabled={!end || busy || text.trim().length < 3}>Finish the idea</button>{cancel && <button type="button" className={button} onClick={cancel}>Cancel</button>}</div>
  </form>;
}

function Notes({ i, act }: { i: IdeaOne; act: Act }) {
  const [text, setText] = useState("");
  if (i.closed && !i.notes.length) return null;
  return <Block title="Your notes">
    <ul>{i.notes.map(n => <li key={n.id} className={line}><span className="block text-xs text-slate-400">{new Date(n.at).toLocaleString()}</span><span className="whitespace-pre-wrap text-slate-200">{n.text}</span></li>)}</ul>
    {!i.closed && <form className="mt-3 flex gap-2" onSubmit={async e => { e.preventDefault(); await act(async () => { await ideasApi.note(i.id, text); setText(""); }); }}><input aria-label="New note" className={clsx(field, "min-w-0 flex-1")} value={text} maxLength={2000} onChange={e => setText(e.target.value)} placeholder="What you saw, thought or changed your mind about" /><button className={button} disabled={text.trim().length < 3}>Add</button></form>}
  </Block>;
}
