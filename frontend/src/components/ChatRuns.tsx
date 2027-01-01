import { useState } from "react";
import { Link } from "react-router-dom";
import { Failed, Loading } from "@/components/OperatePages";
import { Stat, Term } from "@/components/info/Info";
import { usePolling } from "@/hooks/usePolling";
import { operateApi, type ChatRun } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

const ENDED: Record<string, string> = { answer: "Answered", step_budget: "Answered after its last step", time: "Out of time", stopped: "Stopped by you", "daily limit": "Limit of the day", "not available": "The model did not answer" };
export const TOOL: Record<string, string> = { graphrag: "pages of theory", market_data: "prices", option_chain: "options", news_sentiment: "news", strategy_matrix: "strategies by market state", suggestions: "suggested structures", hedge_state: "hedge", portfolio: "your account", calc: "a calculation", prefill_order: "a draft order" };
const count = (n: number) => n.toLocaleString("en-US"), usd = (v: number | null) => (v == null ? "Not known" : v.toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: v < 1 ? 4 : 2 }));
const pct = (v: number) => `${Math.round(100 * v)}%`, seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

/** What the chat was asked, what it did for each answer, and what it may spend. */
export default function ChatRuns() {
  const { data: d, error } = usePolling(operateApi.chat, 15_000);
  const [open, setOpen] = useState<string>();
  if (error && !d) return <Failed what="The chat's record could not be read" error={error} />;
  if (!d) return <Loading />;
  const t = d.test;
  return (
    <div className="space-y-5 text-sm">
      <p className="text-base text-slate-100">{d.model ? `Answers your questions with ${d.model}${d.second ? `; if it fails, with ${d.second}` : ""}. It never sends an order.` : "No AI model is set up, so the chat shows data without explaining it."}{" "}
        {!d.model && <Link className="text-brand-400 hover:underline" to={sectionUrl("settings")}>Set one up</Link>}</p>
      <div className="grid grid-cols-2 gap-3">
        <Stat label="Questions in 24 hours" value={`${d.today.runs} of ${d.today.runs_limit}`} tone={d.over ? "bad" : undefined} note={<Link className="text-brand-400 hover:underline" to={sectionUrl("controls", "settings")}>Change the limit</Link>} />
        <Stat label="Text read and written" value={count(d.today.tokens_in + d.today.tokens_out)} note={`${count(d.today.tokens_in)} read, ${count(d.today.tokens_out)} written`} />
        <Stat label="Spent" value={usd(d.today.usd)} note={d.today.usd == null ? "Enter your model's prices in Preferences" : d.today.usd_limit ? `of ${usd(d.today.usd_limit)}` : "No limit in dollars"} />
        <Stat label="Passed the tests" value={t ? `${t.passed} of ${t.cases}` : "Not tested"} tone={t?.live ? "good" : "warn"} note={t ? `Between ${pct(t.low)} and ${pct(t.high)}${t.hostile_failed ? `; ${t.hostile_failed} hostile failed` : ""}` : "It drafts no orders until then"} />
      </div>
      {d.model && !t?.live && <p className="text-slate-300">Run the tests with <code className="break-all font-mono text-xs text-slate-100">docker compose exec api python -m evals.fe_agent_eval --keep</code>. They ask the model about 300 questions, at your cost.</p>}
      <section><h3 className="font-medium text-slate-100">Last questions</h3>
        {d.runs.length ? <ol className="mt-1">{d.runs.map(r => <Run key={r.id} r={r} open={open === r.id} flip={() => setOpen(open === r.id ? undefined : r.id)} />)}</ol> : <p className="mt-1 text-slate-300">Nothing was asked yet.</p>}</section>
    </div>);
}

function Run({ r, open, flip }: { r: ChatRun; open: boolean; flip: () => void }) {
  return (
    <li className="border-t border-slate-600">
      <button onClick={flip} aria-expanded={open} className="flex w-full items-start justify-between gap-3 py-2.5 text-left hover:bg-slate-800">
        <span className="min-w-0"><span className="block break-words text-slate-100">{r.question}</span><span className={r.answered ? "text-slate-400" : "text-amber-300"}>{ENDED[r.stop_reason] ?? r.stop_reason.replace(/_/g, " ")}</span></span>
        <span className="shrink-0 text-right tabular-nums text-slate-400">{new Date(r.at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}<span className="block">{seconds(r.duration_ms)}</span></span></button>
      {open && <div className="space-y-3 pb-3">
        <dl className="grid grid-cols-[11rem_1fr] gap-y-1.5">
          <dt className="text-slate-400"><Term>Numbers confirmed</Term></dt><dd className="text-slate-100">{r.numbers ? `${r.numbers - r.unconfirmed} of ${r.numbers}` : "No numbers in it"}</dd>
          <dt className="text-slate-400"><Term>Text read and written</Term></dt><dd className="tabular-nums text-slate-100">{count(r.tokens_in)} read, {count(r.tokens_out)} written</dd>
          <dt className="text-slate-400"><Term>Spent</Term></dt><dd className="tabular-nums text-slate-100">{usd(r.cost)}</dd></dl>
        <div className="grid gap-4 sm:grid-cols-2">
          <div><h4 className="text-slate-400">Looked up</h4>{r.steps.length ? <ol>{r.steps.map((s, i) => <li key={i} className={s.ok ? "text-slate-200" : "text-amber-300"}>{TOOL[s.tool] ?? s.tool.replace(/_/g, " ")}{s.ok ? "" : ", no result"} <span className="text-slate-400">{seconds(s.ms)}</span></li>)}</ol> : <p className="text-slate-300">Nothing</p>}</div>
          <div><h4 className="text-slate-400">Asked</h4>{r.attempts.length ? <ol>{r.attempts.map((a, i) => <li key={i} className={`break-words ${a.error ? "text-amber-300" : "text-slate-200"}`}>{a.model}{a.error ? `, ${a.error}` : ""} <span className="text-slate-400">{seconds(a.ms)}</span></li>)}</ol> : <p className="text-slate-300">No model</p>}</div>
        </div></div>}
    </li>);
}
