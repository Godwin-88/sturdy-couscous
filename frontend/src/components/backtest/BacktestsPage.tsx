import { Link, useLocation } from "react-router-dom";
import clsx from "clsx";
import ErrorBoundary from "@/components/ErrorBoundary";
import { Term } from "@/components/info/Info";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { primary } from "@/components/options/query";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { backtestApi, type Run } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { NewRun } from "./NewRun";
import { RunView } from "./RunView";

export const pct = (v: number | null | undefined, d = 1) => (v == null ? "Not known" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${(100 * Math.abs(v)).toFixed(d)}%`);
export const share = (v: number | null | undefined, d = 0) => (v == null ? "Not known" : `${(100 * v).toFixed(d)}%`);
export const date = (s: string) => new Date(`${s.slice(0, 10)}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
export const TONE = { good: "text-emerald-400", warn: "text-amber-300", bad: "text-red-400", plain: "text-slate-300" } as const;
const STATE = { waiting: "Waiting", running: "Running", failed: "Failed", stopped: "Stopped", done: "Done" } as const;
export const standing = (r: Run) => (r.summary ? { word: r.summary.verdict.word, cls: TONE[r.summary.verdict.tone] }
  : r.state === "running" ? { word: `Running, ${Math.round(100 * r.progress)}%`, cls: "text-slate-100" } : { word: STATE[r.state], cls: r.state === "failed" ? "text-red-400" : "text-slate-300" });

/** Research, Backtests: the list of tests, one test with its views, and a new test made from nothing or from an old one. */
export default function BacktestsPage() {
  const { levels, go } = useDrillDown("backtest"), { search } = useLocation(), id = levels[0];
  const { data, error, refresh } = usePolling(backtestApi.runs, 5_000);
  useCrumbLabel(id === "new" ? sectionUrl("backtest", "new") : null, "New test");
  if (error && !data) return <Failed what="The tests could not be read" error={error} />;
  if (!data) return <Loading />;
  const open = id === "new" ? <ErrorBoundary name="The new test"><NewRun key={search} from={data.runs.find(r => r.run_id === new URLSearchParams(search).get("from"))} closed={new URLSearchParams(search).has("closed")} idea={new URLSearchParams(search).get("idea") ?? undefined} names={new URLSearchParams(search).get("names")?.split(",")} made={x => { refresh(); go(x); }} /></ErrorBoundary>
    : id ? <ErrorBoundary name="This test"><RunView key={id} id={id} view={levels[1]} line={data.runs.find(r => r.run_id === id)} go={go} changed={refresh} /></ErrorBoundary> : null;
  const one = data.runs.find(r => r.run_id === id);
  const head = (
    <div className="mb-4">
      <div className="flex items-center justify-between gap-3"><h1 className="text-xl font-semibold text-slate-100">Backtests</h1><Link className={clsx(primary, "inline-flex items-center")} to={sectionUrl("backtest", "new")}>New test</Link></div>
      {!open && <p className="mt-1 max-w-3xl text-sm text-slate-300">The program that trades now, run on old prices with costs, its risk check and its orders. {data.attempts > 0 && <>{data.attempts} {data.attempts === 1 ? "variant was" : "variants were"} tried so far, and each one makes the best result less surprising.</>}</p>}
    </div>);
  const list = <>{head}{!data.runs.length ? <p className="text-sm text-slate-300">No test was made yet. Start with the names the agent may trade and see whether any signal earns its place.</p> : open ? <Narrow runs={data.runs} id={id} go={go} /> : <Table runs={data.runs} go={go} />}</>;
  return <Split wide list={list} title={id === "new" ? "New test" : one?.name ?? "Test"} onClose={() => go()} open={open} />;
}

function Narrow({ runs, id, go }: { runs: Run[]; id: string; go: (...p: string[]) => void }) {
  return (
    <ul className="text-sm">{runs.map(r => { const s = standing(r); return (
      <li key={r.run_id}><button onClick={() => go(r.run_id)} aria-current={r.run_id === id} className={clsx("w-full border-b border-slate-800 px-2 py-2.5 text-left hover:bg-slate-900", r.run_id === id && "bg-slate-800")}>
        <span className="block break-words font-medium text-slate-100">{r.name}</span>
        <span className="flex justify-between gap-2"><span className={s.cls}>{s.word}</span>{r.summary && <span className="tabular-nums text-slate-300">{pct(r.summary.total)}</span>}</span></button></li>); })}</ul>);
}

const th = "py-2 pr-4 text-left font-normal", num = "py-2.5 pl-4 text-right tabular-nums";
function Table({ runs, go }: { runs: Run[]; go: (...p: string[]) => void }) {
  return (
    <div className="overflow-x-auto"><table className="w-full text-sm">
      <thead className="text-xs text-slate-400"><tr className="border-b border-slate-600">
        <th scope="col" className={th}>Test</th><th scope="col" className={th}>Days tested</th><th scope="col" className={th}>Verdict</th>
        {["Total return", "Against holding SPY", "Sharpe ratio", "Worst fall", "Trades"].map(h => <th key={h} scope="col" className="py-2 pl-4 text-right font-normal"><Term>{h}</Term></th>)}</tr></thead>
      <tbody>{runs.map(r => { const s = standing(r), x = r.summary; return (
        <tr key={r.run_id} onClick={() => go(r.run_id)} className="cursor-pointer border-b border-slate-800 hover:bg-slate-900">
          <td className="py-2.5 pr-4"><Link to={sectionUrl("backtest", r.run_id)} onClick={e => e.stopPropagation()} className="font-medium text-slate-100 hover:underline">{r.name}</Link>{x?.trusted && <span className="block text-xs text-amber-300">Signals trusted from the start</span>}</td>
          <td className="py-2.5 pr-4 text-slate-300">{date(r.start_date)} to {date(r.end_date)}</td><td className={clsx("py-2.5 pr-4", s.cls)}>{s.word}</td>
          <td className={num}>{x ? pct(x.total) : ""}</td><td className={num}>{x ? pct(x.total - x.market) : ""}</td>
          <td className={num}>{x ? (x.sharpe == null ? "Too short" : `${x.sharpe.toFixed(2)} ± ${(x.sharpe_error ?? 0).toFixed(2)}`) : ""}</td><td className={num}>{x ? pct(-x.fall) : ""}</td><td className={num}>{x?.trades ?? ""}</td></tr>); })}</tbody>
    </table></div>);
}
