import { AlertTriangle } from "lucide-react";

/** Risk data could not be read. Shown instead of numbers: a risk screen never draws defaults. */
export default function RiskUnavailable({ error, onRetry }: { error: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="rounded-xl border border-red-800 bg-red-950/40 p-4 space-y-2">
      <div className="flex items-center gap-2 text-sm font-semibold text-red-300">
        <AlertTriangle size={14} /> Risk data unavailable
      </div>
      <p className="text-xs text-red-200/80 font-mono break-words">{error}</p>
      <p className="text-[11px] text-slate-400">
        No exposure, drawdown or limit figures are shown until the ledger can be read.
      </p>
      {onRetry && (
        <button onClick={onRetry} className="text-xs px-2 py-1 rounded border border-red-700 text-red-200 hover:bg-red-900/40">
          Retry
        </button>
      )}
    </div>
  );
}

export function RiskWarnings({ warnings, haltReason }: { warnings?: string[]; haltReason?: string | null }) {
  if (!haltReason && !(warnings && warnings.length)) return null;
  return (
    <div className="space-y-1">
      {haltReason && <div className="text-[11px] text-red-300 font-mono">kill switch: {haltReason}</div>}
      {(warnings ?? []).map((w) => (
        <div key={w} className="text-[11px] text-amber-300/90">{w}</div>
      ))}
    </div>
  );
}
