import { useEffect, useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import clsx from "clsx";
import { Check, CircleHelp, X } from "lucide-react";
import { Block, Stat, Term } from "@/components/info/Info";
import { Failed, Loading } from "@/components/OperatePages";
import { button, primary, usd } from "@/components/options/query";
import { LineChart } from "@/components/options/LineChart";
import { useCrumbLabel } from "@/hooks/useDrillDown";
import { backtestApi, type Run, type RunDays, type RunPart, type RunResult, type RunTrade } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { date, pct, share, TONE } from "./BacktestsPage";

const VIEWS = [{ id: "result", label: "Result" }, { id: "luck", label: "Is it luck?" }, { id: "trades", label: "Trades" }, { id: "money", label: "Where the money came from" }, { id: "checks", label: "Checks and limits" }] as const;
const REGIME: Record<string, string> = { LowVolatility: "Calm", HighVolatility: "Nervous", Crisis: "Crisis", Unknown: "Not known" };
const PARAM: Record<string, string> = { kelly: "Kelly share", position_cap: "Largest position", band: "No-trade band", threshold: "Weakest score", cost: "Costs, times" };
export const values = (p: Record<string, number>) => Object.entries(p).map(([k, v]) => `${PARAM[k] ?? k} ${+v.toFixed(4)}`).join(", ") || "As the agent trades now";
const sr = (v: number | null, e?: number | null) => (v == null ? "Too short" : `${v.toFixed(2)}${e != null ? ` ± ${e.toFixed(2)}` : ""}`);

/** Loads once and again when `key` changes; a finished test does not change any more. */
function useOnce<T>(load: () => Promise<T>, key: unknown) {
  const [data, setData] = useState<T>(), [error, setError] = useState<string>();
  useEffect(() => { let on = true; setError(undefined); load().then(d => on && setData(d), e => on && setError(String((e as Error).message ?? e))); return () => { on = false; }; }, [key]);  // eslint-disable-line react-hooks/exhaustive-deps
  return { data, error };
}

export function RunView({ id, view, line, go, changed }: { id: string; view?: string; line?: Run; go: (...p: string[]) => void; changed: () => void }) {
  const { data, error } = useOnce(() => backtestApi.run(id), line?.state ?? id), v = VIEWS.find(x => x.id === view)?.id ?? "result";
  const days = useOnce(() => (line?.state === "done" || data?.state === "done" ? backtestApi.days(id) : Promise.resolve(undefined)), `${line?.state}${data?.state}`);
  const [busy, setBusy] = useState<string>();
  useCrumbLabel(sectionUrl("backtest", id), data?.name ?? line?.name);
  if (error && !data) return <Failed what="This test could not be read" error={error} />;
  if (!data) return <Loading />;
  const run = { ...data, ...line }, r = data.result;
  const act = async (f: () => Promise<unknown>, back = false) => { try { await f(); changed(); if (back) go(); } catch (e) { setBusy((e as Error).message); } };
  const tools = (
    <div className="flex flex-wrap gap-2">
      <Link className={clsx(button, "inline-flex items-center")} to={`${sectionUrl("backtest", "new")}?from=${id}`}>Change and run again</Link>
      {(run.state === "running" || run.state === "waiting") && <button className={button} onClick={() => act(() => backtestApi.stop(id))}>Stop</button>}
      {r && <button className={button} onClick={() => act(async () => { const a = document.createElement("a"), out = await backtestApi.export(id); a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 2)], { type: "application/json" })); a.download = `graphalpha-test-${id.slice(0, 8)}.json`; a.click(); URL.revokeObjectURL(a.href); })}>Record for others</button>}
      {run.state !== "running" && run.state !== "waiting" && !r?.opened && <button className={button} onClick={() => act(() => backtestApi.remove(id), true)}>Remove</button>}
    </div>);
  return (
    <div className="space-y-5">
      <p className="-mt-2 text-sm text-slate-300">{date(run.start_date)} to {date(run.end_date)}, {run.spec.names.length} {run.spec.names.length === 1 ? "name" : "names"}, {usd(run.spec.capital)}{run.spec.only?.length ? `, only ${run.spec.only.join(" and ")}` : ", all signals of the platform"}</p>
      {tools}{busy && <p role="alert" className="text-sm text-red-400">{busy}</p>}
      {!r ? <Waiting run={run} /> : <>
        <div className="rounded-lg border border-slate-600 bg-slate-900 p-4"><p className={clsx("text-lg font-semibold", TONE[r.verdict.tone])}>{r.verdict.word}</p><p className="mt-1 text-sm text-slate-200">{r.verdict.says}</p>
          {Object.keys(r.trusted).length > 0 && <p className="mt-2 text-sm text-amber-300">The signals were trusted from the start. This shows what would happen if they work, and says nothing on whether they do.</p>}</div>
        <div role="tablist" aria-label="Views of the test" className="flex overflow-x-auto border-b border-slate-600">{VIEWS.map(t => <button key={t.id} role="tab" aria-selected={t.id === v} onClick={() => go(id, t.id)}
          className={clsx("whitespace-nowrap border-b-2 px-3 py-2 text-sm", t.id === v ? "border-brand-400 text-slate-100" : "border-transparent text-slate-400 hover:text-slate-200")}>{t.label}</button>)}</div>
        {v === "result" ? <Result run={run} r={r} days={days.data} error={days.error} /> : v === "luck" ? <Luck id={id} r={r} run={run} /> : v === "trades" ? <Trades id={id} /> : v === "money" ? <Money r={r} days={days.data} /> : <Checks r={r} />}
      </>}
    </div>);
}

function Waiting({ run }: { run: Run }) {
  if (run.state === "failed" || run.state === "stopped") return <p role="alert" className={clsx("text-sm", run.state === "failed" ? "text-red-400" : "text-slate-300")}>{run.state === "failed" ? "It ended without a result: " : "Stopped. "}{run.state === "failed" && run.error}</p>;
  return (
    <div className="text-sm text-slate-200" aria-live="polite">
      <div className="h-2 rounded bg-slate-800" role="progressbar" aria-valuenow={Math.round(100 * run.progress)} aria-valuemin={0} aria-valuemax={100} aria-label="Progress"><div className="h-2 rounded bg-brand-500 transition-[width]" style={{ width: `${100 * run.progress}%` }} /></div>
      <p className="mt-2">{run.state === "waiting" ? "It waits for the test before it, or for its worker to start." : `${Math.round(100 * run.progress)}% done${run.message ? `: ${run.message}` : ""}.`} You can leave this page; the test goes on.</p>
    </div>);
}

const row = "border-b border-slate-800", right = "py-2 pl-4 text-right tabular-nums";
/** A plain table: the first column is text, the others are figures. */
function Rows({ head, rows }: { head: string[]; rows: { key: string; cells: ReactNode[]; on?: boolean }[] }) {
  return <div className="overflow-x-auto"><table className="w-full text-sm"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600">{head.map((h, i) => <th key={h} scope="col" className={clsx("py-1.5 font-normal", i ? "pl-4 text-right" : "text-left")}><Word>{h}</Word></th>)}</tr></thead>
    <tbody>{rows.map(r => <tr key={r.key} className={clsx(row, r.on && "bg-slate-800")}>{r.cells.map((c, i) => <td key={i} className={i ? right : "py-2 text-slate-100"}>{c}</td>)}</tr>)}</tbody></table></div>;
}
const Word = ({ children }: { children: string }) => <Term>{children}</Term>;
const Cards = ({ children }: { children: ReactNode }) => <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">{children}</div>;

function Result({ run, r, days, error }: { run: Run; r: RunResult; days?: RunDays; error?: string }) {
  const c = r.record, d = days?.columns, n = d?.day.length ?? 0, x = d?.day.map((_, i) => i) ?? [], when = (i: number) => (d?.day[Math.round(i)] ? date(d.day[Math.round(i)]) : "");
  const short = (i: number) => (d?.day[Math.round(i)] ? new Date(`${d.day[Math.round(i)]}T12:00:00Z`).toLocaleDateString("en-GB", { month: "short", year: "2-digit", timeZone: "UTC" }) : "");
  const part = (p: RunPart, name = p.name) => ({ key: p.name, cells: [name, p.days, pct(p.total), pct(p.market)] });
  return (
    <div className="space-y-5">
      <Cards>
        <Stat label="Total return" value={pct(c.total_return)} tone={c.total_return < 0 ? "bad" : undefined} note={c.annual_return == null ? "Under one year" : `${pct(c.annual_return)} a year`} />
        <Stat label="Against holding SPY" value={pct(c.total_return - r.market.total_return)} note={`SPY ${pct(r.market.total_return)}`} />
        <Stat label="Sharpe ratio" value={sr(c.sharpe)} note={c.sharpe == null ? `${c.n} of at least 60 days` : `± ${(c.sharpe_error ?? 0).toFixed(2)}; SPY ${sr(r.market.sharpe)}`} />
        <Stat label="Expected live" value={sr(r.expected)} note="Sharpe ratio, half of the test" />
        <Stat label="Worst fall" value={pct(-c.drawdown.depth)} note={c.drawdown.trough ? `SPY ${pct(-r.market.drawdown.depth)}` : undefined} />
        <Stat label="Time under water" value={`${c.drawdown.longest} days`} note={c.drawdown.recovered ? "Recovered" : "Not recovered at the end"} />
      </Cards>
      <Block title="Growth of the money">
        {error ? <p role="alert" className="text-red-400">{error}</p> : !d || n < 2 ? <p className="text-slate-300">{n ? "One day only." : "Loading…"}</p> : <>
          <LineChart x={x} rest={n - 1} height={300} fmt={v => usd(v)} fmtX={i => (Number.isInteger(i) ? when(i) : short(i))} label={`Worth of the test, of SPY and of bills from ${when(0)} to ${when(n - 1)}`} base={days!.capital}
            lines={[{ name: "This test", y: d.worth, hue: 0 }, { name: "SPY", y: d.benchmark, hue: 1 }, { name: "Three-month bills", y: d.bills, hue: 2, dash: true }]} />
          <p className="mt-2 text-xs text-slate-400">After all costs. SPY with its dividends. {run.summary && run.summary.variants > 1 && `The chosen one of ${run.summary.variants} variants.`}</p></>}
      </Block>
      {d && n > 1 && <Block title="Share of the book that was invested"><LineChart x={x} rest={n - 1} height={150} fmt={v => `${Math.round(v)}%`} fmtX={i => (Number.isInteger(i) ? when(i) : short(i))} label="Holdings, bought plus sold short, as a share of the worth" base={0} lines={[{ name: "Invested", y: d.invested.map((v, i) => 100 * v / d.worth[i]), hue: 0 }]} /></Block>}
      {r.sources.length > 0 && <Block title="How far each signal came">
        <Rows head={["Signal", "Past bets", "P(skill)", "Skill", "Halved and stopped at"]} rows={[...r.sources].sort((a, b) => b.chance - a.chance).map(x => ({ key: x.source, on: x.weight > 0, cells: [
          <Link className="hover:underline" to={sectionUrl("controls", "strategies", x.source)}>{x.source.replace(/_/g, " ")}</Link>, x.bets, share(x.chance), x.ic.toFixed(3), r.plans[x.source] ? `${share(r.plans[x.source].halve_at, 1)}, ${share(r.plans[x.source].stop_at, 1)}` : "Too few bets"] }))} />
        <p className="mt-3 text-slate-300">A signal gets money from 95% on. Its figures come from its forecasts in this test, whether or not they were traded.</p></Block>}
      <div className="grid gap-5 xl:grid-cols-3">
        <Block title="By year"><Rows head={["Year", "Days", "This test", "SPY"]} rows={r.years.map(p => part(p))} /></Block>
        <Block title="By market state"><Rows head={["State", "Days", "This test", "SPY"]} rows={r.regimes.map(p => part(p, REGIME[p.name] ?? p.name))} /></Block>
        <Block title="Day by day"><dl>{([["Days in profit", share(c.hit_rate)], ["Average gain", pct(c.average_win, 2)], ["Average loss", pct(c.average_loss == null ? null : -Math.abs(c.average_loss), 2)], ["Worst day", pct(c.worst, 2)],
          ["Longest losing run", `${c.longest_losing_run} days${c.longest_losing_run_by_luck == null ? "" : `; luck gives ${c.longest_losing_run_by_luck.toFixed(0)}`}`], ["Skew", c.skew == null ? "Too short" : c.skew.toFixed(2)], ["Volatility", share(c.annual_vol, 1)]] as [string, string][])
          .map(([k, v]) => <div key={k} className={clsx("flex justify-between gap-4 py-2", row)}><dt className="text-slate-400"><Word>{k}</Word></dt><dd className="text-right tabular-nums text-slate-100">{v}</dd></div>)}</dl></Block>
      </div>
    </div>);
}

function Luck({ id, r, run }: { id: string; r: RunResult; run: Run }) {
  const s = r.search, k = r.chosen, nav = useNavigate(), shut = r.locked, look = shut.opened?.result;
  const good = r.verdict.tone === "good";
  return (
    <div className="space-y-5">
      <Cards>
        <Stat label="Chance it is luck" value={r.luck ? share(r.luck.p_value, 1) : "Too short"} tone={r.luck ? (r.luck.p_value < 0.05 ? "good" : "warn") : undefined} note="Below 5% is wanted" />
        <Stat label="Deflated Sharpe" value={s ? share(s.dsr) : "Too short"} tone={s ? (s.dsr >= 0.95 ? "good" : "warn") : undefined} note="Above 95% is wanted" />
        <Stat label="Luck" value={s ? s.luck.toFixed(2) : "Too short"} note={s ? `This test has ${s.sharpe[k].toFixed(2)}` : undefined} />
        <Stat label="Attempts" value={s?.trials ?? r.variants.length} note={`${r.seen.earlier} before this test`} />
        <Stat label="Years needed" value={s ? s.years_needed.toFixed(1) : "Not known"} note={s ? `${s.years.toFixed(1)} are here` : undefined} tone={s && s.years < s.years_needed ? "warn" : undefined} />
        <Stat label="Overfit share" value={s?.overfit == null ? "One variant" : share(s.overfit)} note="Below 30% is wanted" tone={s?.overfit != null ? (s.overfit <= 0.3 ? "good" : "warn") : undefined} />
      </Cards>
      <div className="grid gap-5 xl:grid-cols-2">
        <Block title="What was tried">
          <Rows head={["Variant", "Sharpe ratio", "Total return", "Worst fall", "Trades"]} rows={r.variants.map((v, i) => ({ key: String(i), on: i === k && r.variants.length > 1, cells: [<>{values(v.params)}{i === k && r.variants.length > 1 && <span className="ml-2 text-xs text-slate-300">chosen</span>}</>, sr(v.sharpe), pct(v.total), pct(-v.fall), v.trades] }))} />
          <p className="mt-3 text-slate-300">{r.variants.length > 1 ? "The chosen one lies in the middle of the good ones, not at the single best point." : "One variant. To see whether the result hangs on one number, run it again with several values."}</p>
        </Block>
        <Block title="Locked days">
          {look ? <><p className="text-slate-200">Opened on {date(shut.opened!.at)}: {date(shut.first)} to {date(shut.last)}.</p>
            <div className="mt-3"><Rows head={["Part", "Days", "Sharpe ratio", "Total return", "Worst fall"]} rows={([["Before them", look.before], ["On them", look.closed]] as const).flatMap(([n, p]) => (p ? [{ key: n, cells: [n, p.days, sr(p.sharpe, p.sharpe_error), pct(p.total), pct(-p.fall)] }] : []))} /></div>
            <p className="mt-3 text-slate-300">These signals have used their one look. Only days that come after can test them again.</p></>
            : <><p className="text-slate-200">{date(shut.first)} to {date(shut.last)} have not been looked at. They can be opened once for these signals, with the final choice of numbers.</p>
              <p className={clsx("mt-3", good ? "text-slate-300" : "text-amber-300")}>{good ? "It passed every check before them, so this is the moment." : "This test has not passed its checks. Opening them now wastes the only look."}</p>
              <button className={clsx(good ? primary : button, "mt-3")} onClick={() => nav(`${sectionUrl("backtest", "new")}?from=${id}&closed`)}>Use the one look</button></>}
        </Block>
      </div>
      <div className="grid gap-5 xl:grid-cols-2">
        <Block title="What it may lose before it is stopped">
          {r.loss_plan ? <><Rows head={["Time", "Usual worst fall", "Worst fall in a bad case", "Usual time under water"]} rows={r.loss_plan.map(p => ({ key: String(p.years), cells: [`${p.years} ${p.years === 1 ? "year" : "years"}`, pct(-p.loss_median), pct(-p.loss_p90), `${Math.round(p.under_median * 252)} days`] }))} />
            <p className="mt-3 text-slate-300">From 1,000 histories drawn from these days. A strategy that works as tested is halved at its usual worst fall and stopped at the bad case: one in ten would be stopped wrongly.</p></>
            : <p className="text-slate-300">A loss plan needs at least one year of days with trades.</p>}
        </Block>
        <Block title="Does it hang on a few days?">
          {r.tails ? <Rows head={["Days", "Sum of daily returns"]} rows={[["All", r.tails.total], ["Without the best days", r.tails.without_best], ["Without the worst days", r.tails.without_worst]].map(([n, v]) => ({ key: String(n), cells: [n, pct(v as number)] }))} />
            : <p className="text-slate-300">Too few days to say.</p>}
          {r.luck && <p className="mt-3 text-slate-300">The same positions on shuffled markets end between {usd(run.spec.capital * r.luck.end_low)} and {usd(run.spec.capital * r.luck.end_high)} nine times out of ten.</p>}
        </Block>
      </div>
    </div>);
}

const STATES: Record<string, string> = { filled: "Filled", cancelled: "Partly filled", risk_rejected: "Refused by the risk check", submit_failed: "Not filled", broker_rejected: "Refused by the broker" };
function Trades({ id }: { id: string }) {
  const { data, error } = useOnce(() => backtestApi.orders(id), id), [name, setName] = useState(""), [open, setOpen] = useState<number>(), [most, setMost] = useState(100);
  if (error) return <Failed what="The orders could not be read" error={error} />;
  if (!data) return <Loading />;
  if (!data.length) return <p className="text-sm text-slate-300">There was no order.</p>;
  const names = [...new Set(data.map(o => o.symbol))].sort(), rows = data.filter(o => !name || o.symbol === name), refused = rows.filter(o => !o.filled).length;
  return (
    <Block title="Trades" action={<select aria-label="Name" value={name} onChange={e => setName(e.target.value)} className="h-9 rounded-lg border border-slate-600 bg-slate-950 px-2 text-sm text-slate-100"><option value="">All names</option>{names.map(n => <option key={n}>{n}</option>)}</select>}>
      <p className="mb-3 text-slate-300">{rows.length - refused} filled{refused > 0 && `, ${refused} not filled`}. Open one to see why it was made.</p>
      <div className="overflow-x-auto"><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="py-1.5 text-left font-normal">Day</th><th scope="col" className="pl-4 text-left font-normal">Order</th>
        {["Price", "Costs"].map(h => <th key={h} scope="col" className="pl-4 text-right font-normal"><Term>{h}</Term></th>)}<th scope="col" className="pl-4 text-left font-normal">Outcome</th></tr></thead>
        <tbody>{rows.slice(0, most).map(o => <Trade key={o.n} o={o} open={open === o.n} toggle={() => setOpen(open === o.n ? undefined : o.n)} />)}</tbody></table></div>
      {rows.length > most && <button className={clsx(button, "mt-3")} onClick={() => setMost(most + 500)}>Show more</button>}
    </Block>);
}
function Trade({ o, open, toggle }: { o: RunTrade; open: boolean; toggle: () => void }) {
  return <>
    <tr className={clsx(row, open && "bg-slate-800")}><td className="whitespace-nowrap py-2 text-slate-300">{date(o.day)}</td>
      <td className="pl-4"><button aria-expanded={open} onClick={toggle} className="text-left text-slate-100 hover:underline">{o.side === "buy" ? "Buy" : "Sell"} {(o.filled || o.quantity).toLocaleString("en-US", { maximumFractionDigits: 2 })} {o.symbol}</button></td>
      <td className={right}>{o.price ? usd(o.price, 2) : ""}</td><td className={right}>{o.cost ? usd(o.cost, 2) : ""}</td><td className={clsx("pl-4", o.filled ? "text-slate-300" : "text-amber-300")}>{STATES[o.state] ?? o.state.replace(/_/g, " ")}</td></tr>
    {open && <tr className="border-b border-slate-800 bg-slate-800"><td colSpan={5} className="px-3 pb-3 text-slate-200">
      {o.reason && <p className="text-amber-300">{o.reason}</p>}{o.why && <p className="max-w-prose">{o.why}</p>}
      <p className="mt-1 text-slate-300">{o.reference ? `Decided at ${usd(o.reference, 2)}, ` : ""}{o.opened ? `opened at ${usd(o.opened, 2)}` : ""}{o.price ? `, filled at ${usd(o.price, 2)}` : ""}.</p></td></tr>}</>;
}

function Money({ r, days }: { r: RunResult; days?: RunDays }) {
  const big = Math.max(1e-9, ...r.names.map(n => Math.abs(n.gain))), worth = days?.columns.worth, mean = worth?.length ? worth.reduce((a, b) => a + b, 0) / worth.length : null;
  return (
    <div className="space-y-5">
      <Cards>
        <Stat label="Gain" value={usd(r.gain, 0)} tone={r.gain < 0 ? "bad" : undefined} note="After all costs" /><Stat label="Costs" value={usd(r.cash.costs, 2)} note="Spread, impact and fees" />
        <Stat label="Turnover" value={mean && r.record.years ? `${(r.cash.traded / mean / r.record.years).toFixed(1)} × a year` : "Not known"} note={`${usd(r.cash.traded)} traded`} />
        <Stat label="Cash interest" value={usd(r.cash.interest, 2)} /><Stat label="Dividends" value={usd(r.cash.dividends, 2)} /><Stat label="Trades" value={r.variants[r.chosen].trades} />
      </Cards>
      <Block title="Gain by name">
        {!r.names.length ? <p className="text-slate-300">Nothing was held. The whole result is interest on cash.</p> : <ul>{r.names.map(n => (
          <li key={n.symbol} className={clsx("grid grid-cols-[6rem_1fr_7rem] items-center gap-3 py-2", row)}><span className="text-slate-100">{n.symbol}</span>
            <span className="relative h-3" aria-hidden="true"><span className="absolute inset-y-0 left-1/2 w-px bg-slate-600" /><span className={clsx("absolute inset-y-0 rounded-sm", n.gain < 0 ? "bg-red-400" : "bg-emerald-400")} style={{ width: `${50 * Math.abs(n.gain) / big}%`, ...(n.gain < 0 ? { right: "50%" } : { left: "50%" }) }} /></span>
            <span className="text-right tabular-nums text-slate-100">{n.gain > 0 && "+"}{usd(n.gain, 0)}</span></li>))}
          <li className="grid grid-cols-[6rem_1fr_7rem] gap-3 py-2"><span className="text-slate-400">Interest and borrowing</span><span /><span className="text-right tabular-nums text-slate-100">{usd(r.cash.other, 0)}</span></li></ul>}
        <p className="mt-3 text-xs text-slate-400">Dividends and costs are part of each name. Every day's change of the book was explained to the cent.</p>
      </Block>
    </div>);
}

const QUESTION: Record<string, string> = { book: "Does the book add up?", trades: "Were there enough trades?", luck: "Is it better than chance?", attempts: "Is it better than the luck of many attempts?", years: "Is the record long enough?",
  overfit: "Does the best variant stay good?", neighbours: "Do its neighbours work as well?", refused: "Was the search allowed?", "best days": "Does it live without its best days?", halted: "Did it run to the end?" };
function Checks({ r }: { r: RunResult }) {
  const quiet = Object.entries(r.silence).filter(([, [n]]) => n > 0);
  return (
    <div className="grid gap-5 xl:grid-cols-2">
      <Block title="Checks"><ul>{r.checks.map((c, i) => (
        <li key={i} className={clsx("flex gap-3 py-2.5", row)}>{c.passed ? <Check size={18} className="shrink-0 text-emerald-400" aria-label="Passed" /> : c.passed === false ? <X size={18} className="shrink-0 text-red-400" aria-label="Against it" /> : <CircleHelp size={18} className="shrink-0 text-slate-400" aria-label="Cannot be asked" />}
          <span className="min-w-0"><span className="block text-slate-100">{QUESTION[c.name] ?? c.name}</span><span className="text-slate-300">{c.says.replace(/^./, x => x.toUpperCase())}.</span></span></li>))}</ul></Block>
      <div className="space-y-5">
        <Block title="What this test cannot know"><ul className="list-disc space-y-2 pl-4 text-slate-200">{r.assumptions.map(a => <li key={a}>{a}</li>)}</ul>{r.note && <p className="mt-3 text-slate-300">{r.note}</p>}</Block>
        {quiet.length > 0 && <Block title="Signals that were silent"><Rows head={["Signal", "Days silent", "Days asked"]} rows={quiet.map(([n, [a, b]]) => ({ key: n, cells: [n, a, b] }))} /></Block>}
        <p className="text-xs text-slate-400">Engine {r.engine}.</p>
      </div>
    </div>);
}
