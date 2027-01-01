import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import clsx from "clsx";
import { Check, X } from "lucide-react";
import { AdminKeyBox } from "@/components/AdminKeyBox";
import ErrorBoundary from "@/components/ErrorBoundary";
import { Block, Stat, Term } from "@/components/info/Info";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { Breadth, RELATIVE, Relative, SourceCard, VolatilityCards, sourceName } from "@/components/signals/Evidence";
import { LineChart } from "@/components/options/LineChart";
import { button, field, primary } from "@/components/options/query";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { backtestApi, tradingApi, type LossPlanView, type RunOptions, type PromotionDecision, type StrategySummary } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

const pc = (v: number | null | undefined, d = 1) => (v == null ? "Not known" : `${(100 * v).toFixed(d)}%`);
const signed = (v: number | null | undefined, d = 1) => (v == null ? "Not known" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${(100 * Math.abs(v)).toFixed(d)}%`);
const STAGE = { shadow: "Only scored", paper: "Paper money", live: "Real money", "n/a": "" } as const;
const ORDER = ["shadow", "paper", "live"] as const;
const name = (s: string) => s.replace(/_/g, " ");
/** Above 1 is good, below 0.5 a warning; a record that sells insurance, or one large loss, is not judged by it at all (Taleb; Sinclair). */
const rare = (s: StrategySummary) => s.sells_options || (s.record?.worst_over_average_win ?? 0) > 5;
const least = (s: StrategySummary) => (rare(s) ? 250 : 60);
const word = (s: StrategySummary) => (s.plan?.size === 0 ? { w: "Stopped by its plan", c: "text-red-400" } : s.plan?.size === 0.5 ? { w: "Halved by its plan", c: "text-amber-300" }
  : s.skill.weight > 0 ? { w: "Proven, has weight", c: "text-emerald-400" } : { w: "Not proven, no money", c: "text-slate-300" });

/** Research, Signals: every source with its record, its stage and its loss plan. */
export default function SignalsPage() {
  const { entity, go } = useDrillDown("controls"), open = (id?: string) => (id ? go("strategies", id) : go("strategies"));
  const { data, error, refresh } = usePolling(tradingApi.strategies, 30_000), one = data?.find(s => s.strategy === entity);
  const { data: known } = usePolling(backtestApi.options, 600_000), info = known?.strategies.find(s => s.name === entity);
  const { data: proof } = usePolling(tradingApi.evidence, 300_000), card = proof?.sources?.find(x => x.source === entity && x.kind === "own");
  useCrumbLabel(entity ? sectionUrl("controls", "strategies", entity) : null, entity ? sourceName(entity) : null);
  if (error && !data) return <Failed what="The signals could not be read" error={error} />;
  if (!data) return <Loading />;
  const rows = data.filter(s => s.strategy !== "ensemble").sort((a, b) => b.skill.weight - a.skill.weight || b.skill.prob_positive - a.skill.prob_positive || a.strategy.localeCompare(b.strategy));
  const unscored = (known?.strategies ?? []).filter(k => k.speaks && !rows.some(r => r.strategy === k.name));
  const proven = rows.filter(s => s.skill.weight > 0).length;
  const list = <>
    <h1 className="text-xl font-semibold text-slate-100">Signals</h1>
    {!entity && <p className="mb-4 mt-1 max-w-3xl text-sm text-slate-300">{rows.length ? `${proven || "None"} of ${rows.length} ${proven === 1 ? "has" : "have"} proved a skill. A signal gets money only after that, and its loss plan says when it loses it again.` : "No forecast was scored yet. The agent scores each one when its holding period is over, and a signal gets money only after it has proved a skill."}</p>}
    {entity ? <ul className="mt-3 text-sm">{rows.length + unscored.length === 0 && <li className="px-2 py-2.5 text-slate-300">None yet.</li>}{rows.map(s => <li key={s.strategy}><button onClick={() => open(s.strategy)} aria-current={s.strategy === entity} className={clsx("w-full border-b border-slate-800 px-2 py-2.5 text-left hover:bg-slate-900", s.strategy === entity && "bg-slate-800")}>
      <span className="block break-words font-medium text-slate-100">{name(s.strategy)}</span><span className={word(s).c}>{word(s).w}</span></button></li>)}
      {unscored.map(k => <li key={k.name}><button onClick={() => open(k.name)} aria-current={k.name === entity} className={clsx("w-full border-b border-slate-800 px-2 py-2.5 text-left hover:bg-slate-900", k.name === entity && "bg-slate-800")}><span className="block break-words font-medium text-slate-100">{k.name}</span><span className="text-slate-400">Not scored yet</span></button></li>)}
      {Object.entries(RELATIVE).map(([k, v]) => <li key={k}><button onClick={() => open(k)} aria-current={k === entity} className={clsx("w-full border-b border-slate-800 px-2 py-2.5 text-left hover:bg-slate-900", k === entity && "bg-slate-800")}><span className="block break-words font-medium text-slate-100">{v.name}</span><span className="text-slate-400">On 200 stocks, no orders</span></button></li>)}</ul>
      : <>{rows.length > 0 && <div className="overflow-x-auto"><table className="w-full text-sm"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600">
        <th scope="col" className="py-2 text-left font-normal">Signal</th><th scope="col" className="pl-4 text-left font-normal">Standing</th><th scope="col" className="pl-4 text-left font-normal"><Term>Stage</Term></th>
        {["Past bets", "P(skill)", "Weight", "Sharpe ratio", "Loss plan"].map(h => <th key={h} scope="col" className="pl-4 text-right font-normal"><Word>{h}</Word></th>)}</tr></thead>
        <tbody>{rows.map(s => <tr key={s.strategy} onClick={() => open(s.strategy)} className="cursor-pointer border-b border-slate-800 hover:bg-slate-900">
          <td className="py-2.5"><Link to={sectionUrl("controls", "strategies", s.strategy)} onClick={e => e.stopPropagation()} className="font-medium text-slate-100 hover:underline">{name(s.strategy)}</Link></td>
          <td className={clsx("pl-4", word(s).c)}>{word(s).w}</td><td className="pl-4 text-slate-300">{STAGE[s.status]}</td>
          <td className={fig}>{s.observations}</td><td className={fig}>{pc(s.skill.prob_positive, 0)}</td><td className={fig}>{s.skill.weight.toFixed(3)}</td>
          <td className={fig}>{rare(s) ? "Not shown" : s.record?.sharpe == null ? "Too short" : `${s.record.sharpe.toFixed(2)} ± ${(s.record.sharpe_error ?? 0).toFixed(2)}`}</td>
          <td className={fig}>{s.plan?.stop_at == null ? "None" : `${pc(s.plan.fall)} of ${pc(s.plan.stop_at)}`}</td></tr>)}</tbody></table></div>}
        {unscored.length > 0 && <div className={clsx(rows.length > 0 && "mt-6")}><Block title="Not scored yet"><ul>{unscored.map(k => <li key={k.name} className="border-b border-slate-800 last:border-0"><Link to={sectionUrl("controls", "strategies", k.name)} className="grid gap-x-6 gap-y-0.5 py-2.5 hover:bg-slate-800 md:grid-cols-[16rem_1fr_6rem]">
          <span className="font-medium text-slate-100">{k.name}</span><span className="text-slate-300">{k.says}</span><span className="text-slate-400 md:text-right">{k.target}</span></Link></li>)}</ul></Block></div>}
        {proof && <div className="mt-6 space-y-5"><ErrorBoundary name="The evidence"><Breadth report={proof} open={open} /><VolatilityCards report={proof} /></ErrorBoundary></div>}
        {rows.length > 0 && <div className="mt-6"><Calibration /></div>}</>}
  </>;
  return <Split wide list={list} title={entity ? sourceName(entity) : undefined} onClose={() => open()} open={entity && (RELATIVE[entity] ? (proof ? <ErrorBoundary name="This signal"><Relative key={entity} source={entity} report={proof} /></ErrorBoundary> : <Loading />) : one ? <ErrorBoundary name="This signal"><Signal key={entity} s={one} info={info} proof={card && <SourceCard s={card} needs={proof?.needs ?? 0.95} />} changed={refresh} /></ErrorBoundary> : info ? <New k={info} /> : <p className="text-sm text-slate-300">There is no signal with this name.</p>)} />;
}
const fig = "py-2.5 pl-4 text-right tabular-nums";
const Word = ({ children }: { children: string }) => <Term>{children}</Term>;

type Known = RunOptions["strategies"][number];
const MARKET: Record<string, string> = { LowVolatility: "calm", HighVolatility: "nervous", Crisis: "crisis", SystemicStress: "stress", Trending: "trending", MeanReverting: "sideways", Recovery: "recovering", Neutral: "neutral" };
const About = ({ k }: { k: Known }) => <p className="text-sm text-slate-300">{k.says}{k.target && <> Trades {k.target}.</>}{k.regimes.length > 0 && <> Active in {k.regimes.map(r => MARKET[r] ?? r).join(", ")} markets.</>}</p>;
function New({ k }: { k: Known }) {
  const { data } = usePolling(() => tradingApi.lossPlan(k.name), 60_000, [k.name]), t = data?.tests ?? [];
  return <div className="space-y-5"><About k={k} /><Block title="Its record"><p className="text-slate-300">None of its forecasts is old enough to be scored. Each one is compared with the price after its holding period, close to close and after costs.</p>
    {t.length > 0 && <><p className="mt-3 text-slate-200">What tests over the past say:</p><ul>{t.map(x => <li key={x.run_id}><Link className="text-brand-400 hover:underline" to={sectionUrl("backtest", x.run_id)}>{x.name}</Link>, {x.plan.bets} bets</li>)}</ul></>}
    <Link className={clsx(primary, "mt-4 inline-flex items-center")} to={sectionUrl("backtest", "new")}>Test it on the past</Link></Block></div>;
}

function Signal({ s, info, proof, changed }: { s: StrategySummary; info?: Known; proof?: ReactNode; changed: () => void }) {
  const { data: plan, error, refresh } = usePolling(() => tradingApi.lossPlan(s.strategy), 60_000, [s.strategy]), r = s.record, w = word(s), few = s.observations < least(s);
  const again = () => { refresh(); changed(); };
  return (
    <div className="space-y-5">
      {info && <About k={info} />}
      <div className="rounded-lg border border-slate-600 bg-slate-900 p-4"><p className={clsx("text-lg font-semibold", w.c)}>{w.w}</p>
        <p className="mt-1 text-sm text-slate-200">{s.plan && s.plan.size < 1 ? `${s.plan.says.replace(/^./, c => c.toUpperCase())}.` : s.skill.weight > 0 ? `Its record leaves ${pc(1 - s.skill.prob_positive)} chance that it has no skill.` : `Its record gives ${pc(s.skill.prob_positive, 0)} chance of skill, and 95% is needed. Until then it is scored without money.`}</p></div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Stat label="Past bets" value={s.observations} note={few ? `${least(s)} are needed for a ratio` : "Separate holding periods"} tone={few ? "warn" : undefined} />
        <Stat label="P(skill)" value={pc(s.skill.prob_positive, 0)} note={`Skill ${s.skill.ic_post.toFixed(3)}`} />
        {!rare(s) && <Stat label="Sharpe ratio" value={r?.sharpe == null ? "Too short" : r.sharpe.toFixed(2)} note={r?.sharpe == null ? undefined : `± ${(r.sharpe_error ?? 0).toFixed(2)}`} />}
        {rare(s) && <Stat label="Skew" value={r?.skew == null ? "Too short" : r.skew.toFixed(2)} note="Rare large losses" />}
        <Stat label="Deflated Sharpe" value={few ? "Too short" : pc(s.dsr, 0)} note={`Over ${s.n_trials} attempts`} />
        <Stat label="Worst fall" value={r ? signed(-r.drawdown.depth) : "Not known"} note="Of its own bets" />
        <Stat label="Worst day" id="worst bet" value={signed(r?.worst)} note={r?.worst_over_average_win != null ? `${r.worst_over_average_win.toFixed(1)} average gains` : undefined} />
      </div>
      {proof}
      <Block title="Its bets, one after another">
        {!plan ? <p className="text-slate-300">{error ?? "Loading…"}</p> : plan.returns.length < 2 ? <p className="text-slate-300">There are fewer than two bets in its present stage.</p> : <Curve plan={plan} />}
      </Block>
      <div className="grid gap-5 xl:grid-cols-2">
        <Block title="Loss plan">{plan ? <Plan key={plan.plan?.id ?? 0} s={s} p={plan} done={again} /> : <p className="text-slate-300">{error ?? "Loading…"}</p>}</Block>
        <Block title="Stage"><Stage s={s} done={again} /></Block>
      </div>
      {r && <Block title="Bet by bet"><dl className="grid gap-x-8 md:grid-cols-2">{([["Average gain", signed(r.average_win, 2)], ["Average loss", signed(r.average_loss == null ? null : -Math.abs(r.average_loss), 2)], ["Won", pc(r.hit_rate, 0)],
        ["Longest losing run", `${r.longest_losing_run}${r.longest_losing_run_by_luck == null ? "" : `; luck gives ${r.longest_losing_run_by_luck.toFixed(0)}`}`], ["Skew", r.skew == null ? "Too short" : r.skew.toFixed(2)], ["Growth a year", r.annual_return == null ? "Under one year" : signed(r.annual_return)]] as [string, string][])
        .map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="text-slate-400"><Word>{k}</Word></dt><dd className="tabular-nums text-slate-100">{v}</dd></div>)}</dl>
        <p className="mt-3 text-xs text-slate-400">Each bet with the same stake, after costs, one for each holding period.</p></Block>}
    </div>);
}

function Curve({ plan }: { plan: LossPlanView }) {
  let level = 1, top = 1;
  const y = [1, ...plan.returns.map(r => (level *= 1 + r))], stop = plan.plan ? y.map(v => (top = Math.max(top, v)) * (1 - plan.plan!.stop_at)) : null;
  return <><LineChart x={y.map((_, i) => i)} rest={y.length - 1} height={240} base={100} fmt={v => v.toFixed(0)} fmtX={i => (i === 0 ? "Start" : `Bet ${Math.round(i)}`)} label="Worth of 100 after each bet"
    lines={[{ name: "Worth of 100", y: y.map(v => 100 * v), hue: 0 }, ...(stop ? [{ name: "Stopped below", y: stop.map(v => 100 * v), hue: 1, dash: true }] : [])]} />
    {plan.since && <p className="mt-2 text-xs text-slate-400">Since {new Date(plan.since).toLocaleDateString()}, when its present stage began.</p>}</>;
}

function Plan({ s, p, done }: { s: StrategySummary; p: LossPlanView; done: () => void }) {
  const now = p.plan, best = p.tests[0]?.plan, [edit, setEdit] = useState(false), [from, setFrom] = useState(""), pick = p.tests.find(t => t.run_id === from);
  const [halve, setHalve] = useState(now ? String(+(100 * now.halve_at).toFixed(1)) : best ? String(+(100 * best.halve_at).toFixed(1)) : ""), [stop, setStop] = useState(now ? String(+(100 * now.stop_at).toFixed(1)) : best ? String(+(100 * best.stop_at).toFixed(1)) : "");
  const [why, setWhy] = useState(""), [busy, setBusy] = useState(false), [error, setError] = useState<string>();
  const take = (id: string) => { setFrom(id); const t = p.tests.find(x => x.run_id === id); if (t) { setHalve(String(+(100 * t.plan.halve_at).toFixed(1))); setStop(String(+(100 * t.plan.stop_at).toFixed(1))); } };
  const save = async (e: React.FormEvent) => { e.preventDefault(); setBusy(true); setError(undefined); try { await tradingApi.putLossPlan(s.strategy, { halve_at: Number(halve) / 100, stop_at: Number(stop) / 100, reason: why, run_id: from || undefined }); done(); } catch (x) { setError((x as Error).message); } finally { setBusy(false); } };
  return (
    <div className="space-y-4">
      {now ? <><div><div className="mb-1 flex justify-between text-slate-300"><span>Fallen {pc(p.fall)} now</span><span>Stopped at {pc(now.stop_at)}</span></div>
        <div className="relative h-3 rounded bg-slate-800" role="img" aria-label={`Fallen ${pc(p.fall)}; halved at ${pc(now.halve_at)}, stopped at ${pc(now.stop_at)}`}><div className={clsx("h-3 rounded", p.size === 1 ? "bg-brand-500" : p.size ? "bg-amber-400" : "bg-red-400")} style={{ width: `${Math.min(100, 100 * p.fall / now.stop_at)}%` }} /><span className="absolute inset-y-0 w-0.5 bg-slate-100" style={{ left: `${100 * now.halve_at / now.stop_at}%` }} /></div>
        <p className="mt-1 text-xs text-slate-400">The mark is at {pc(now.halve_at)}, where it is halved.</p></div>
        <p className="text-slate-300">Written on {new Date(now.at).toLocaleDateString()}: {now.reason}</p></>
        : <p className="text-slate-200">It has none, so it can trade with paper money only. Write down now how far it may fall; in a loss nobody decides well.</p>}
      {!edit ? <button className={button} onClick={() => setEdit(true)}>{now ? "Change the plan" : "Write a plan"}</button> : (
        <form onSubmit={save} className="space-y-3 border-t border-slate-600 pt-4">
          {p.tests.length > 0 ? <div><label className="mb-1 block text-slate-300" htmlFor="lp-from">Take it from a test</label><select id="lp-from" className={clsx(field, "w-full")} value={from} onChange={e => take(e.target.value)}><option value="">My own figures</option>{p.tests.map(t => <option key={t.run_id} value={t.run_id}>{t.name}: {pc(t.plan.halve_at)} and {pc(t.plan.stop_at)}</option>)}</select>
            {pick && <p className="mt-1 text-xs text-slate-400">From 1,000 histories of {pick.plan.bets} bets, over 3 years. {pick.trusted && "The test trusted its signals, but the bets are the real forecasts."}</p>}</div>
            : <p className="text-slate-300">No test has enough of its bets to suggest figures. <Link className="text-brand-400 hover:underline" to={sectionUrl("backtest", "new")}>Make one</Link>.</p>}
          <div className="grid grid-cols-2 gap-3"><div><label className="mb-1 block text-slate-300" htmlFor="lp-halve">Halve it at a fall of, in %</label><input id="lp-halve" inputMode="decimal" className={clsx(field, "w-full")} value={halve} onChange={e => setHalve(e.target.value)} /></div>
            <div><label className="mb-1 block text-slate-300" htmlFor="lp-stop">Stop it at a fall of, in %</label><input id="lp-stop" inputMode="decimal" className={clsx(field, "w-full")} value={stop} onChange={e => setStop(e.target.value)} /></div></div>
          <div><label className="mb-1 block text-slate-300" htmlFor="lp-why">Why these</label><input id="lp-why" className={clsx(field, "w-full")} value={why} onChange={e => setWhy(e.target.value)} /></div>
          {error && <p role="alert" className="text-red-400">{error}</p>}
          <div className="flex flex-wrap items-center gap-3"><button className={primary} disabled={busy || why.trim().length < 5 || !(Number(halve) > 0 && Number(halve) < Number(stop))}>{busy ? "Saving" : "Save the plan"}</button><button type="button" className={button} onClick={() => setEdit(false)}>Cancel</button><AdminKeyBox /></div>
        </form>)}
      {p.history.length > 1 && <details><summary className="cursor-pointer text-slate-300">Earlier plans</summary><ul className="mt-2">{p.history.slice(1).map(h => <li key={h.id} className="border-b border-slate-800 py-1.5 text-slate-300">{new Date(h.at).toLocaleDateString()}: {pc(h.halve_at)} and {pc(h.stop_at)}. {h.reason}</li>)}</ul></details>}
    </div>);
}

function Stage({ s, done }: { s: StrategySummary; done: () => void }) {
  const at = ORDER.indexOf(s.status as typeof ORDER[number]), [d, setD] = useState<PromotionDecision>(), [busy, setBusy] = useState(false), [error, setError] = useState<string>();
  const ask = async (to: typeof ORDER[number]) => { setBusy(true); setError(undefined); setD(undefined); try { setD(await tradingApi.promote(s.strategy, to)); done(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } };
  const does: Record<typeof ORDER[number], ReactNode> = { shadow: "Its forecasts are scored and nothing is bought.", paper: "It may move paper money once its skill is proven.", live: "It may move real money, if real trading is switched on." };
  return (
    <div className="space-y-4">
      <ol>{ORDER.map((o, i) => <li key={o} aria-current={i === at ? "step" : undefined} className={clsx("border-l-2 py-1.5 pl-3", i === at ? "border-brand-400" : "border-slate-700")}><span className={i === at ? "font-medium text-slate-100" : "text-slate-400"}>{STAGE[o]}</span>{i === at && <span className="block text-slate-300">{does[o]}</span>}</li>)}</ol>
      <div className="flex flex-wrap items-center gap-3">{at < 2 && <button className={button} disabled={busy} onClick={() => ask(ORDER[at + 1])}>Ask for {STAGE[ORDER[at + 1]].toLowerCase()}</button>}{at > 0 && <button className={button} disabled={busy} onClick={() => ask(ORDER[at - 1])}>Move back to {STAGE[ORDER[at - 1]].toLowerCase()}</button>}<AdminKeyBox /></div>
      <p className="text-xs text-slate-400">The engine decides on a step up, from the record and the number of attempts. A step back is always allowed.</p>
      {error && <p role="alert" className="text-red-400">{error}</p>}
      {d && <div aria-live="polite"><p className={d.approved ? "text-emerald-400" : "text-amber-300"}>{d.approved ? "Granted" : "Refused"}: {d.reason}</p><ul className="mt-2">{d.checks.map(c => <li key={c.name} className="flex gap-2 py-1 text-slate-300">{c.passed ? <Check size={16} className="mt-0.5 shrink-0 text-emerald-400" aria-label="Passed" /> : <X size={16} className="mt-0.5 shrink-0 text-red-400" aria-label="Not passed" />}<span>{c.name.replace(/_/g, " ")}: {c.detail}</span></li>)}</ul></div>}
    </div>);
}

/** Do the chances that size the bets come true? */
function Calibration() {
  const { data, error } = usePolling(tradingApi.calibration, 300_000), r = data?.report;
  return (
    <Block title="Do the chances come true?">
      {error ? <p role="alert" className="text-red-400">{error}</p> : !r ? <p className="text-slate-300">Loading…</p> : !r.n ? <p className="text-slate-300">No bet was decided yet, so there is nothing to compare.</p> : <>
        <div className="overflow-x-auto"><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600">{["Forecast bin", "Bets", "Mean P(win)", "Observed"].map((h, i) => <th key={h} scope="col" className={clsx("py-1.5 font-normal", i ? "text-right" : "text-left")}><Word>{h}</Word></th>)}</tr></thead>
          <tbody>{r.bins?.map(b => <tr key={b.lo} className="border-b border-slate-800"><td className="py-2 text-slate-100">{pc(b.lo, 0)} to {pc(b.hi, 0)}</td><td className={fig}>{b.n}</td><td className={fig}>{pc(b.mean_forecast)}</td><td className={fig}>{pc(b.observed)}</td></tr>)}</tbody></table></div>
        <p className="mt-3 text-slate-300">On average the chance was off by {pc(r.ece)} over {r.n} bets.</p></>}
    </Block>);
}
