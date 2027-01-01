import { Term } from "@/components/info/Info";
import { Link } from "react-router-dom";
import { CheckCircle2, CircleMinus, Clock, MessageCircle, XCircle } from "lucide-react";
import ChatRuns from "@/components/ChatRuns";
import ErrorBoundary from "@/components/ErrorBoundary";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { operateApi, type AgentInTeam, type AgentSaid, type AnswerStatus } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

const SAYS: Record<AnswerStatus, { label: string; cls: string; Icon: typeof Clock }> = {
  ok: { label: "Spoke", cls: "text-emerald-500", Icon: CheckCircle2 }, "nothing to say": { label: "Nothing to say", cls: "text-slate-400", Icon: CircleMinus },
  failed: { label: "Failed", cls: "text-red-400", Icon: XCircle }, late: { label: "Too late", cls: "text-amber-300", Icon: Clock },
};
const time = (s: string | number) => new Date(typeof s === "number" ? s * 1000 : s).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const span = (s: number) => (s < 120 ? `${s} seconds` : s < 7200 ? `${Math.round(s / 60)} minutes` : s < 172_800 ? `${Math.round(s / 3600)} hours` : `${Math.round(s / 86_400)} days`);
const WORDS: Record<string, string> = { worth: "in the account", confidence: "sure", articles: "headlines of the last day", new: "new headlines", feeds_down: "feeds without an answer", not_read: "not read by the model", events: "events ahead", strategies_failed: "strategies failed",
  tickers: "names", ensemble: "bets weighed", resolved: "old forecasts scored", recorded: "forecasts stored", approved: "sized", rejected: "left out" };
const words = (k: string) => WORDS[k] ?? k.replace(/_/g, " ");
const figure = (v: number, unit: string) => unit === "probability" ? `${Math.round(100 * v)}%` : unit === "USD" ? v.toLocaleString("en-US", { style: "currency", currency: "USD" }) : v.toLocaleString("en-US");
const found = (s: AgentSaid) => s.why ?? (Object.entries(s.content).filter(([, v]) => v).map(([k, v]) => `${figure(v, s.units[k])} ${words(k)}`).join(", ") || "Found nothing");
const LEVEL = ["gives advice only", "needs your approval for each order", "orders alone up to a limit", "orders alone"];

/** Operate, Agents: who spoke in the last cycle, who was silent, who failed, and what happens without each. */
export default function TeamPage() {
  const { levels, go } = useDrillDown("agentwork");
  const { data, error } = usePolling(operateApi.team, 30_000);
  const id = levels[0], one = data?.find(a => a.name === id);
  useCrumbLabel(id ? sectionUrl("agentwork", id) : null, id === "chat" ? "Chat" : one?.title);
  if (error && !data) return <Failed what="The agents could not be read" error={error} />;
  if (!data) return <Loading />;
  const bad = data.filter(a => a.last && ["failed", "late"].includes(a.last.said.status));
  const row = (a: AgentInTeam) => {
    const s = a.last?.said, k = s && SAYS[s.status];
    return (
      <li key={a.name} className="border-t border-slate-600"><button onClick={() => go(a.name)} aria-current={a === one} className={`flex w-full items-start gap-3 px-2 py-2.5 text-left text-sm hover:bg-slate-800 ${a === one ? "bg-slate-800" : ""}`}>
        {k ? <k.Icon size={18} className={`mt-0.5 shrink-0 ${k.cls}`} aria-label={k.label} /> : <CircleMinus size={18} className="mt-0.5 shrink-0 text-slate-500" aria-label="Did not run" />}
        <span className="min-w-0 flex-1"><span className="block font-medium text-slate-100">{a.title}</span><span className="block break-words text-slate-300">{s ? found(s) : "Did not run in the last 7 days"}</span></span>
        <span className="shrink-0 text-right text-slate-400">{a.last && time(a.last.at)}{((a.counts.failed ?? 0) + (a.counts.late ?? 0)) > 0 && <span className="block">{(a.counts.failed ?? 0) + (a.counts.late ?? 0)} of {Object.values(a.counts).reduce((x, y) => x + y, 0)} times missing</span>}</span>
      </button></li>);
  };
  const list = (
    <>
      <h1 className="text-xl font-semibold text-slate-100">{bad.length ? `${bad.length} ${bad.length === 1 ? "agent did" : "agents did"} not answer` : data.some(a => a.last) ? "All agents answered" : "Agents"}</h1>
      <p className="mt-1 text-sm text-slate-300">What each agent said the last time it was asked. <Link className="text-brand-400 hover:underline" to="/operate/cycles">See whole cycles</Link></p>
      <ul className="mt-4">{data.map(row)}
        <li className="border-t border-slate-600"><button onClick={() => go("chat")} aria-current={id === "chat"} className={`flex w-full items-start gap-3 px-2 py-2.5 text-left text-sm hover:bg-slate-800 ${id === "chat" ? "bg-slate-800" : ""}`}>
          <MessageCircle size={18} className="mt-0.5 shrink-0 text-slate-400" aria-hidden /><span className="min-w-0 flex-1"><span className="block font-medium text-slate-100">Chat</span><span className="block text-slate-300">Your questions, what it looked up, and what it may spend</span></span></button></li></ul>
    </>);
  return <Split list={list} title={id === "chat" ? "Chat" : one?.title ?? "Agent"} onClose={() => go()} open={id && (id === "chat" ? <ErrorBoundary name="The chat"><ChatRuns /></ErrorBoundary> : one ? <ErrorBoundary name="This agent"><Agent key={id} name={id} /></ErrorBoundary> : <p className="text-sm text-slate-300">There is no such agent.</p>)} />;
}

function Agent({ name }: { name: string }) {
  const { data: a, error } = usePolling(() => operateApi.agent(name), 30_000, [name]);
  if (error && !a) return <Failed what="The agent could not be read" error={error} />;
  if (!a) return <Loading />;
  const facts: [string, React.ReactNode][] = [["Reads", a.inputs], ["Reports", Object.entries(a.outputs).map(([k, u]) => `${words(k)} (${u})`).join(", ")], ["Uses", a.tools], ["May", a.rights], ["Time it gets", span(a.limit_s)], ["Its answer holds", span(a.valid_s)],
    ...(a.level != null ? [["Orders", <>{LEVEL[a.level]}. <Link className="text-brand-400 hover:underline" to={sectionUrl("controls", "agents", a.level_name)}>Change</Link></>] as [string, React.ReactNode]] : [])];
  return (
    <div className="space-y-6 text-sm">
      <p className="text-base text-slate-100">{a.purpose}</p>
      <p className="rounded-lg border border-slate-600 px-3 py-2 text-slate-200"><span className="font-medium text-slate-100">Without it: </span>{a.without}</p>
      <dl className="grid grid-cols-[8rem_1fr] gap-y-1.5">{facts.map(([k, v]) => <div key={k} className="contents"><dt className="text-slate-400"><Term>{k}</Term></dt><dd className="text-slate-100">{v}</dd></div>)}</dl>
      <section><h3 className="font-medium text-slate-100">What it said, last 7 days</h3>
        {a.messages.length ? <ol className="mt-1">{a.messages.map(m => { const k = SAYS[m.said.status]; return (
          <li key={m.cycle_id} className="border-t border-slate-600 py-2"><Link to={sectionUrl("cycles", m.cycle_id.replace(/-/g, ""))} className="group block">
            <span className="flex justify-between gap-3"><span className="text-slate-100 group-hover:underline">{k.label}</span><span className="tabular-nums text-slate-400">{time(m.at)}{m.said.took_s != null && `, ${m.said.took_s < 1 ? "under 1" : Math.round(m.said.took_s)} s`}</span></span>
            <span className="block break-words text-slate-300">{found(m.said)}</span></Link></li>); })}</ol> : <p className="mt-1 text-slate-300">Nothing yet.</p>}
        {a.messages[0] && <p className="mt-2 text-xs text-slate-400">Version {a.messages[0].said.version}, data of {time(a.messages[0].said.data_at)}.</p>}</section>
    </div>);
}
