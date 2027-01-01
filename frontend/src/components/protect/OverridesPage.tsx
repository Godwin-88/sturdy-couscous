import { Link } from "react-router-dom";
import clsx from "clsx";
import { Block, Stat, Term } from "@/components/info/Info";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { expiryName, occName, parseOcc, usd } from "@/components/options/query";
import { stateOf } from "@/components/orders/OrderView";
import { date, pct, share } from "@/components/backtest/BacktestsPage";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi, type Override, type OverridesReport, type Run } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

const KIND: Record<string, string> = { own_bet: "Your own trade", own_exit: "Your own sale", declined: "You declined", agent: "Rights of an agent", limits: "Risk limits changed", setting: "Setting changed", stop: "Trading stopped", start: "Trading started again" };
const link = "text-brand-400 hover:underline", head = "px-2 py-1.5 text-right font-normal", cell = "whitespace-nowrap px-2 py-2.5 text-right tabular-nums";
const tone = (v: number | null) => (v == null || Math.abs(v) < 0.005 ? "text-slate-300" : v > 0 ? "text-emerald-400" : "text-red-400");
const money = (v: number) => (Math.abs(v) < 0.005 ? "$0" : usd(v, Math.abs(v) < 100 ? 2 : 0));
const month = (m: string) => new Date(`${m}-15T12:00:00`).toLocaleDateString([], { month: "long", year: "numeric" });
const name = (s: string | null) => { const o = s ? parseOcc(s) : null; return o ? `${o.underlying} ${occName(o)}, ${expiryName(o.expiry)}` : s ?? ""; };
const title = (r: Override) => (r.kind === "agent" ? `${r.detail.agent?.replace(/_/g, " ")}: level ${r.detail.from} to ${r.detail.to}` : `${r.side === "buy" ? "Buy" : "Sell"} ${name(r.symbol)}`);
const waits = (r: Override) => (r.kind === "agent" ? "Not scored" : r.kind !== "declined" && !r.filled ? "Not traded" : "Open");

/** Protect, Overrides: what you decided against the platform, why, and whether it was better than leaving it alone. */
export default function OverridesPage() {
  const { levels, go } = useDrillDown("overrides");
  const { data: d, error } = usePolling(tradingApi.overrides, 60_000), one = d?.rows.find(r => String(r.id) === levels[0]);
  useCrumbLabel(levels[0] ? sectionUrl("overrides", levels[0]) : null, one && title(one));
  if (error && !d) return <Failed what="Your decisions could not be read" error={error} />;
  if (!d) return <Loading />;
  const open = !!levels[0];
  const list = <><h1 className="mb-4 text-xl font-semibold text-slate-100">Overrides</h1>
    {!open && <Summary d={d} />}
    {!d.rows.length ? <p className="max-w-2xl text-sm text-slate-300">You have not overruled the platform yet. Each trade of your own, each bet you decline and each change of an agent's rights is written here with your reason, and scored later.</p> : <div className="overflow-x-auto"><table className="w-full text-sm"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600">
      <th scope="col" className="px-2 py-1.5 text-left font-normal">Decision</th>{!open && <th scope="col" className="px-2 py-1.5 text-left font-normal">Your reason</th>}<th scope="col" className={head}><Term>Against leaving it</Term></th></tr></thead>
      <tbody>{d.rows.map(r => <tr key={r.id} className={clsx("border-b border-slate-800 align-top hover:bg-slate-800/60", r === one && "bg-slate-800")}><td className="px-2 py-2.5"><button onClick={() => go(String(r.id))} className="text-left text-slate-100 hover:underline">{title(r)}</button><span className="block text-xs text-slate-400">{KIND[r.kind]}, {date(r.made_at.slice(0, 10))}</span></td>
        {!open && <td className="max-w-md px-2 py-2.5 text-slate-300">{r.reason}</td>}<td className={clsx(cell, tone(r.effect))}>{r.effect == null ? waits(r) : money(r.effect)}</td></tr>)}</tbody></table></div>}</>;
  return <Split wide list={list} title={one ? title(one) : "Decision"} onClose={() => go()} open={open && (one ? <One r={one} /> : <p className="text-sm text-slate-300">This decision is not among the last {d.rows.length}.</p>)} />;
}

function Summary({ d }: { d: OverridesReport }) {
  const t = d.total, sure = t.mean != null && t.error != null && Math.abs(t.mean) > 2 * t.error, e = d.estimates;
  return <div className="mb-6 space-y-5 text-sm">
    {d.loss > d.loss_limit && <p role="status" className="text-amber-300">The book lost {share(d.loss, 1)} within the last {d.hours} hours. Until {d.hours} hours after the loss no risk limit can be raised. Lowering one is always possible. <Link className={link} to={sectionUrl("controls", "limits")}>See the limits</Link></p>}
    <p className="max-w-3xl text-base text-slate-100">{!t.scored ? "None of your decisions has a result yet. Each is scored at the end of its time." : <>Your {t.scored === 1 ? "decision" : `${t.scored} decisions`} with a result brought <span className={tone(t.effect)}>{money(t.effect)}</span> against leaving the platform alone. {sure ? (t.mean! > 0 ? "That is more than luck usually gives." : "That is worse than bad luck usually explains.") : "That is within what luck gives."}</>}</p>
    <div className="grid gap-5 lg:grid-cols-3">
      <Block title="Result per override">{t.mean == null ? <p className="text-slate-300">None yet.</p> : <Stat label="Per dollar decided on" value={pct(t.mean, 2)} note={t.error == null ? "One result only" : `± ${(100 * t.error).toFixed(2)}%`} />}</Block>
      <Block title="Runs of wins and losses"><RunLine who="You" r={d.runs.yours} /><RunLine who="The platform" r={d.runs.platform} /></Block>
      <Block title="Whose forecast is better?">{!e ? <p className="text-slate-300">Before you approve a bet you write down your own chance. The comparison starts with the first result.</p> : <><p className="text-slate-100">{e.yours < e.platform ? "Yours" : e.yours > e.platform ? "The platform's" : "Neither"}, over {e.n} {e.n === 1 ? "bet" : "bets"}{e.n < 30 ? ". Too few to say." : "."}</p>
        <dl className="mt-2">{([["You said", e.said, e.yours], ["The platform said", e.platform_said, e.platform]] as const).map(([k, s, b]) => <div key={k} className="flex justify-between border-b border-slate-800 py-2"><dt className="text-slate-400">{k}</dt><dd className="tabular-nums text-slate-100">{share(s)}, error {b.toFixed(3)}</dd></div>)}<div className="flex justify-between py-2"><dt className="text-slate-400">It came</dt><dd className="tabular-nums text-slate-100">{share(e.won)}</dd></div></dl></>}</Block></div>
    {d.months.length > 0 && <Block title="Each month"><table className="w-full max-w-3xl"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">Month</th>{["Made", "With a result", "Better than leaving it", "Together"].map(h => <th key={h} scope="col" className={head}>{h}</th>)}</tr></thead>
      <tbody>{d.months.map(m => <tr key={m.month + m.kind} className="border-b border-slate-800"><td className="px-2 py-2.5 text-slate-100">{month(m.month)}<span className="block text-xs text-slate-400">{KIND[m.kind]}</span></td><td className={cell}>{m.made}</td><td className={cell}>{m.scored}</td><td className={cell}>{m.scored ? m.better : "–"}</td><td className={clsx(cell, tone(m.effect))}>{m.scored ? money(m.effect) : "–"}</td></tr>)}</tbody></table></Block>}
    {d.other.length > 0 && <details className="rounded-lg border border-slate-700 p-3"><summary className="cursor-pointer text-slate-200">Changes of limits, settings and the trading switch: {d.other.length}, without a score</summary>
      <ul className="mt-2">{d.other.map((o, i) => <li key={i} className="flex flex-wrap justify-between gap-x-4 border-b border-slate-800 py-2"><span className="min-w-0 text-slate-100">{KIND[o.kind]}{o.reason && <span className="text-slate-300">: {o.reason}</span>}</span><span className="text-slate-400">{date(o.at.slice(0, 10))}</span></li>)}</ul></details>}
  </div>;
}

const RunLine = ({ who, r }: { who: string; r: Run | null }) => <p className="border-b border-slate-800 py-2 text-slate-300">{!r ? `${who}: too few results.` : <>{who}: <span className="text-slate-100">{r.length} {r.wins ? (r.length === 1 ? "win" : "wins") : (r.length === 1 ? "loss" : "losses")} in a row</span>. In {r.of} bets that win {share(r.rate)} of the time, luck alone gives a run this long in {share(r.chance)} of cases.</>}</p>;

function One({ r }: { r: Override }) {
  const rows: [string, React.ReactNode][] = [["Kind", KIND[r.kind]], ["Written", new Date(r.made_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })], ...(r.state ? [["Status", stateOf(r.state).label] as [string, React.ReactNode]] : []), ...(r.until ? [["Scored on", date(r.until)] as [string, React.ReactNode]] : [])];
  return <div className="space-y-5 text-sm"><p className="text-base text-slate-100">{r.reason}</p>
    {r.effect != null ? <p className="text-slate-200">{r.kind === "declined" ? "The bet you declined would have brought" : r.kind === "own_exit" ? "Against keeping it, the sale brought" : "It brought"} <span className={tone(r.kind === "declined" ? -r.effect : r.effect)}>{money(r.kind === "declined" ? -r.effect : r.effect)}</span>. {r.effect > 0 ? "Your decision was the better one this time." : "Leaving it alone would have been better this time."} One result says little.</p>
      : <p className="text-slate-300">{r.kind === "agent" ? "A change of rights has no result of its own: see what the agent does with it." : waits(r) === "Not traded" ? "Nothing was traded, so there is nothing to score." : `The result comes ${r.horizon_days ? `${r.horizon_days} sessions after the decision` : "at expiry"}.`}</p>}
    <dl>{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="text-slate-400">{k}</dt><dd className="text-right text-slate-100">{v}</dd></div>)}</dl>
    {r.client_order_id && <Link className={link} to={sectionUrl("orders", "all", r.client_order_id)}>Open the order</Link>}</div>;
}
