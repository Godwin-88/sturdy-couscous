import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CheckCircle2 } from "lucide-react";
import { AdminKeyBox } from "@/components/AdminKeyBox";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { operateApi, type CaseRow } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

const time = (s: string) => new Date(s).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const NAME: Record<string, string> = {
  risk_model: "Risk figure", expiry: "Option expiry", kill_switch: "Trading switch", backup: "Backups", disk: "Disk", agent: "Agent", broker: "Broker",
  cycles: "Cycles", quotes: "Quotes", comparison: "Comparison with the broker", answers: "Answers of the broker", fills: "Fills", strategy: "Loss plan", replay: "Live against backtest", unexplained: "Result of a day", edge_gone: "Option position",
};

/** Operate, Cases: what went wrong stays here until a person has looked and says why it can be closed. */
export default function CasesPage() {
  const { levels, go } = useDrillDown("cases");
  const { data, error, refresh } = usePolling(operateApi.cases, 30_000);
  const id = levels[0], one = data?.find(c => String(c.id) === id);
  useCrumbLabel(id ? sectionUrl("cases", id) : null, one?.what);
  if (error && !data) return <Failed what="The cases could not be read" error={error} />;
  if (!data) return <Loading />;
  const open = data.filter(c => !c.closed_at), past = data.filter(c => c.closed_at);
  const row = (c: CaseRow) => (
    <li key={c.id} className="border-t border-slate-600">
      <button onClick={() => go(String(c.id))} aria-current={c === one} className={`flex w-full items-start gap-3 px-2 py-2.5 text-left text-sm hover:bg-slate-800 ${c === one ? "bg-slate-800" : ""}`}>
        {c.closed_at ? <CheckCircle2 size={18} className="shrink-0 text-slate-400" aria-label="Closed" /> : <AlertTriangle size={18} className={`shrink-0 ${c.urgent ? "text-red-400" : "text-amber-300"}`} aria-label={c.urgent ? "Urgent" : "Attention"} />}
        <span className="min-w-0 flex-1"><span className="block break-words text-slate-100">{c.what}</span><span className="text-slate-400">{NAME[c.kind] ?? c.kind}{c.times > 1 && `, came back ${c.times - 1} ${c.times === 2 ? "time" : "times"}`}{c.closed_at && `. Closed: ${c.reason}`}</span></span>
        <span className="shrink-0 text-slate-400">{time(c.closed_at ?? c.opened_at)}</span>
      </button>
    </li>);
  const list = (
    <>
      <h1 className="text-xl font-semibold text-slate-100">{open.length ? `${open.length} open ${open.length === 1 ? "case" : "cases"}` : "No open cases"}</h1>
      <p className="mt-1 text-sm text-slate-300">An alarm ends by itself when its cause is gone. Its case stays until you close it.</p>
      <ul className="mt-4">{open.map(row)}</ul>
      {past.length > 0 && <><h2 className="mt-8 text-base font-semibold text-slate-100">Closed</h2><ul className="mt-2">{past.map(row)}</ul></>}
    </>);
  return <Split list={list} title="Case" onClose={() => go()} open={id && (one ? <Case key={id} c={one} done={refresh} /> : <p className="text-sm text-slate-300">There is no such case.</p>)} />;
}

function Case({ c, done }: { c: CaseRow; done: () => void }) {
  const [reason, setReason] = useState(""), [busy, setBusy] = useState(false), [error, setError] = useState<string | null>(null);
  const raised = Number(c.evidence.charge ?? 1) > 1;
  const close = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setError(null);
    try { await operateApi.closeCase(c.id, reason); done(); } catch (x) { setError(String((x as Error).message ?? x)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-5 text-sm text-slate-200">
      <p className="text-base text-slate-100">{c.what}</p>
      <dl className="grid grid-cols-[9rem_1fr] gap-y-1.5"><dt className="text-slate-400">First seen</dt><dd>{time(c.opened_at)}</dd><dt className="text-slate-400">Last seen</dt><dd>{time(c.seen_at)}</dd>
        {c.times > 1 && <><dt className="text-slate-400">Came back</dt><dd>{c.times - 1} {c.times === 2 ? "time" : "times"}</dd></>}
        {typeof c.evidence.done === "string" && <><dt className="text-slate-400">Done already</dt><dd>{c.evidence.done}</dd></>}
        {c.closed_at && <><dt className="text-slate-400">Closed</dt><dd>{time(c.closed_at)} by {c.closed_by}</dd><dt className="text-slate-400">Reason</dt><dd>{c.reason}</dd></>}</dl>
      <Link to={c.link} className="inline-block rounded-lg border border-slate-600 px-3 py-2 text-slate-100 hover:bg-slate-800">Open the page that shows it</Link>
      {!c.closed_at && <form onSubmit={close} className="space-y-3 border-t border-slate-600 pt-4">
        <label className="block font-medium text-slate-100" htmlFor="why">Why can it be closed?</label>
        {raised && <p className="text-amber-300">Closing it also ends the higher charge on new orders.</p>}
        <textarea id="why" rows={3} value={reason} onChange={e => setReason(e.target.value)} className="w-full rounded-lg border border-slate-600 bg-slate-900 px-3 py-2 text-slate-100" />
        {error && <p role="alert" className="text-red-400">{error}</p>}
        <div className="flex items-center gap-4"><button disabled={busy || reason.trim().length < 5} className="rounded-lg bg-brand-600 px-3 py-2 font-medium text-white hover:bg-brand-500 disabled:opacity-50">{busy ? "Closing" : "Close the case"}</button><AdminKeyBox /></div>
      </form>}
    </div>);
}
