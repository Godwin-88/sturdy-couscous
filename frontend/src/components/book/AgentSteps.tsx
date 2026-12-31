import { Link } from "react-router-dom";
import { Failed, Loading } from "@/components/OperatePages";
import { usePolling } from "@/hooks/usePolling";
import { researchApi } from "@/lib/api";

/** Operate, Agent steps: how often each step of a cycle ran in 30 days, and how often it finished. */
export function AgentSteps() {
  const { data, error } = usePolling(() => researchApi.agentPerformance(30), 60_000);
  if (error && !data) return <Failed what="The record of the cycles could not be read" error={error} />;
  if (!data) return <Loading />;
  const s = data.summary, n = (v: number | null, d = 0) => (v == null ? "Not known" : Number(v).toFixed(d));
  return (
    <div className="mx-auto max-w-4xl px-4 py-6 text-sm">
      <h1 className="text-xl font-semibold text-slate-100">Agent steps</h1>
      {!s.total_cycles ? <p className="mt-4 text-slate-300">No cycle was recorded in the last 30 days.</p> : <>
        <p className="mt-2 text-slate-300">{n(s.total_cycles)} cycles in 30 days, {n(s.avg_duration_s, 1)} seconds each on average. {n(s.cycles_with_signals)} had signals. <Link className="text-brand-400 hover:underline" to="/operate/cycles">Open a cycle</Link></p>
        <table className="mt-5 w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">Step</th><th scope="col" className="px-2 text-right font-normal">Ran</th><th scope="col" className="px-2 text-right font-normal">Did not finish</th></tr></thead>
          <tbody>{data.agent_breakdown.map(a => { const bad = a.appearances - a.successes; return (
            <tr key={a.agent_name} className="border-b border-slate-800"><td className="px-2 py-2 text-slate-100">{(a.agent_name ?? "Unnamed").replace(/_/g, " ")}</td><td className="px-2 text-right tabular-nums text-slate-300">{a.appearances}</td>
              <td className={`px-2 text-right tabular-nums ${bad ? "text-red-400" : "text-slate-400"}`}>{bad}</td></tr>); })}</tbody></table></>}
    </div>
  );
}
