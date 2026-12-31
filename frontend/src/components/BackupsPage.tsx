import { AlertTriangle, CheckCircle2 } from "lucide-react";
import { tradingApi } from "@/lib/api";
import { usePolling } from "@/hooks/usePolling";

const NAMES: Record<string, string> = { backup: "Backup", restore_test: "Restore test", restore: "Restore" };

/** Operate, Backups: could the platform be brought back, and what is wrong with the copies. */
export default function BackupsPage() {
  const { data, error } = usePolling(tradingApi.backups, 60_000);
  if (error && !data) return <p role="alert" className="p-6 text-sm text-red-400">The state of the backups is not known: {error}</p>;
  if (!data) return <p className="p-6 text-sm text-slate-300">Loading…</p>;
  const ok = data.alarms.length === 0;
  return (
    <div className="mx-auto h-full max-w-3xl overflow-y-auto px-4 py-6">
      <h1 className="flex items-center gap-2 text-xl font-semibold text-slate-100">
        {ok ? <CheckCircle2 className="text-emerald-500" size={20} /> : <AlertTriangle className="text-red-400" size={20} />}
        {ok ? "The platform can be restored" : "The backups need attention"}
      </h1>
      {!ok && <ul className="mt-3 list-disc space-y-1 pl-6 text-sm text-slate-200">{data.alarms.map(a => <li key={a}>{a}</li>)}</ul>}
      <table className="mt-6 w-full text-sm">
        <thead className="text-left text-slate-400"><tr><th className="py-2 font-normal">What</th><th className="font-normal">Last run</th><th className="font-normal">Result</th><th className="font-normal">Last good one</th></tr></thead>
        <tbody>
          {Object.values(data.runs).map(r => (
            <tr key={r.kind} className="border-t border-slate-600 text-slate-200">
              <td className="py-2">{NAMES[r.kind] ?? r.kind.replace(/_/g, " ")}</td>
              <td>{r.finished_at ? new Date(r.finished_at).toLocaleString() : "Running"}</td>
              <td>{r.ok ? "Good" : "Failed"}</td>
              <td>{r.last_good ? new Date(r.last_good).toLocaleString() : "None yet"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-6 text-sm text-slate-400">Where the copies are: {data.copies}.</p>
    </div>
  );
}
