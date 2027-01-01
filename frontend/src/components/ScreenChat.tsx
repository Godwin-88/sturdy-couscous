import { useState, useRef, useEffect, useCallback, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import clsx from "clsx";
import { X, Brain, Send, Loader2, BookOpen, FileText, ChevronDown, Trash2, Square, CheckCircle2, XCircle, ShieldAlert, ExternalLink, Bot, ShieldCheck } from "lucide-react";
import { fromAgent, positionUrl } from "@/components/options/query";
import { chatApi, type ChatMessage, type ChatContext, type OrderDraft, type FeStep, type FeNews, type ChatSource } from "@/lib/api";
import { TOOL } from "@/components/ChatRuns";
import Markdown from "@/components/Markdown";
import TraceGraph, { type TraceNode, type TraceEdge } from "@/components/TraceGraph";
import { getScreenContext, screenContextLabel, setScreenContext } from "@/lib/screenContext";
import { useWebSocket } from "@/hooks/useWebSocket";
import { WS_BASE, webmcpApi } from "@/lib/api";

interface ToolInvocation {
  type?: string;
  tool?: string;
  name?: string;
  input?: Record<string, unknown>;
  output?: unknown;
  at?: string;
  proposal_token?: string;
}

interface AgentEvent {
  type: string;
  [k: string]: unknown;
}

function eventText(ev: ToolInvocation): string {
  const tool = String(ev.tool ?? ev.name ?? "unknown_tool");
  const input = ev.input ? `\n  input: ${JSON.stringify(ev.input)}` : "";
  const out = ev.output ? `\n  output: ${JSON.stringify(ev.output).slice(0, 600)}` : "";
  return `tool_invocation · ${tool}${input}${out}`;
}



/** Build a source citation graph (book -> chapter -> section -> concept/formula/strategy). */
function sourceGraph(srcs: ChatSource[] | undefined): { nodes: TraceNode[]; edges: TraceEdge[] } {
  const nodes: TraceNode[] = [];
  const edges: TraceEdge[] = [];
  if (!srcs) return { nodes, edges };
  srcs.forEach((s, i) => {
    const rootId = `root_${i}`;
    if (s.book) {
      nodes.push({ id: `b_${i}`, label: s.book, kind: "book" });
      edges.push({ from: rootId, to: `b_${i}` });
    }
    if (s.chapter) {
      const id = `c_${i}`;
      nodes.push({ id, label: s.chapter, kind: "chapter" });
      edges.push({ from: s.book ? `b_${i}` : rootId, to: id });
    }
    if (s.section) {
      const id = `sec_${i}`;
      nodes.push({ id, label: s.section, kind: "section" });
      edges.push({ from: s.chapter ? `c_${i}` : (s.book ? `b_${i}` : rootId), to: id });
    }
    if (s.concept) {
      const id = `concept_${i}`;
      nodes.push({ id, label: s.concept, kind: "concept" });
      edges.push({ from: s.section ? `sec_${i}` : (s.chapter ? `c_${i}` : (s.book ? `b_${i}` : rootId)), to: id });
    }
    if (s.formula) {
      const id = `formula_${i}`;
      nodes.push({ id, label: s.formula, kind: "formula" });
      edges.push({ from: s.concept ? `concept_${i}` : (s.section ? `sec_${i}` : rootId), to: id });
    }
    if (s.strategy) {
      const id = `strategy_${i}`;
      nodes.push({ id, label: s.strategy, kind: "strategy" });
      edges.push({ from: s.concept ? `concept_${i}` : (s.section ? `sec_${i}` : rootId), to: id });
    }
    if (!s.book && !s.chapter && !s.section && !s.concept && !s.formula && !s.strategy) {
      nodes.push({ id: rootId, label: "source", kind: "section" });
    }
  });
  return { nodes, edges };
}

/**
 * Financial Engineer chat — a right slide-over available on every screen.
 * On open, calls GET /chat/context/{screen} (live screen data + Hybrid GraphRAG
 * context) and auto-generates the "break down this screen" answer. One component
 * mounted globally with zero edits to the 20+ screen pages.
 */
export default function ScreenChat({ screen, small }: { screen: string; small?: boolean }) {
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [context, setContext] = useState<ChatContext | null>(null);
  const [err, setErr] = useState<string>("");
  const [showSources, setShowSources] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const run = useRef<string | null>(null);
  const newRun = () => (run.current = crypto.randomUUID?.() ?? "10000000-1000-4000-8000-100000000000".replace(/[018]/g, c => (Number(c) ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (Number(c) / 4)))).toString(16)));
  const stop = () => { if (run.current) void chatApi.stop(run.current).catch(() => setErr("It could not be stopped. It ends by itself after 60 seconds.")); };
  const [showAgentActivity, setShowAgentActivity] = useState(false);
  const { messages: wsMessages } = useWebSocket<AgentEvent>(`${WS_BASE}/ws/events`);
  const invocations = useMemo(
    () => (wsMessages ?? []).filter((m) => (m.type ?? "").toString().toLowerCase().includes("tool")).slice(0, 40) as ToolInvocation[],
    [wsMessages]
  );
  const [approving, setApproving] = useState(false);
  const [why, setWhy] = useState("");
  const [approveMsg, setApproveMsg] = useState<string | null>(null);
  const [approveErr, setApproveErr] = useState<string | null>(null);

  const approveAgentOrder = async (ev: ToolInvocation) => {
    const input = ev.input as Record<string, unknown> | undefined;
    if (!ev.proposal_token && !(ev.output as Record<string, unknown>)?.proposal_token) {

      setApproveErr("No proposal_token on this event — can't approve directly.");
      return;
    }
    const token = ev.proposal_token ?? (ev.output as Record<string, unknown>)?.proposal_token;
    const ticker = String(input?.ticker ?? "");
    const direction = (input?.direction ?? "buy") as "buy" | "sell";
    const quantity = Number(input?.quantity ?? 1);
    setApproving(true);
    setApproveMsg(null);
    setApproveErr(null);
    try {
      const res = await webmcpApi.submitOrder({
        ticker,
        direction,
        quantity,
        proposal_token: String(token),
        reason: why,
        venue: (input?.venue as string) ?? "alpaca",
      });
      setApproveMsg(`Order ${res.order_id} ${res.status} @ ${res.venue}.`);
    } catch (e) {
      setApproveErr(e instanceof Error ? e.message : String(e));
    } finally {
      setApproving(false);
    }
  };

  // One place weighs and orders options: the workspace. The chat only fills it in.
  const reviewInOptions = (d: OrderDraft) => navigate(positionUrl(fromAgent(d.legs ?? [])));

  const loadContext = useCallback(async (screenId: string) => {
    try {
      const pg = getScreenContext(screenId) ?? {};
      const ctx = await chatApi.context(screenId, pg);
      setContext(ctx);
      return ctx;
    } catch (e) {
      setErr(`Context unavailable: ${e instanceof Error ? e.message : String(e)}`);
      return null;
    }
  }, []);

  useEffect(() => {
    if (!open || messages.length > 0) return;
    let cancelled = false;
    setBusy(true);
    setErr("");
    (async () => {
      const ctx = await loadContext(screen);
      if (cancelled) return;
      if (ctx) {
        try {
          const pg = getScreenContext(screen) ?? {};
          const resp = await chatApi.ask(screen, "", [], pg, undefined, newRun());
          if (!cancelled) {
            setMessages([
              { role: "user", content: `(auto) Break down the ${screen} screen as a financial engineer` },
              { role: "assistant", content: resp.answer, sources: resp.sources, suggestions: resp.suggestions, steps: resp.steps, news: resp.news, pages: resp.pages, order_drafts: resp.order_drafts },
            ]);
          }
        } catch (e) {
          setErr(`Auto breakdown failed: ${e instanceof Error ? e.message : String(e)}`);
        }
      }
      if (!cancelled) setBusy(false);
    })();
    return () => { cancelled = true; };
  }, [open, screen, loadContext, messages.length]);

  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight;
  }, [messages]);

  const send = async (text: string) => {
    const q = text.trim();
    if (!q || busy) return;
    setInput("");
    setBusy(true);
    setErr("");
    const history = messages.map((m) => ({ role: m.role, content: m.content }));
    setMessages((prev) => [...prev, { role: "user", content: q }]);
    try {
      const pg = getScreenContext(screen) ?? {};
      const resp = await chatApi.ask(screen, q, history, pg, undefined, newRun());
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: resp.answer, sources: resp.sources, suggestions: resp.suggestions, steps: resp.steps, news: resp.news, pages: resp.pages, order_drafts: resp.order_drafts },
      ]);
    } catch (e) {
      setErr(`Ask failed: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy(false);
    }
  };

  const clearHistory = async () => {
    try { await chatApi.clearHistory(screen); } catch { /* ignore */ }
    setMessages([]);
    setContext(null);
  };

  const sourceCount = messages.reduce((acc, m) => acc + (m.sources?.length ?? 0), 0);

  return (
    <>
      {!open && <button
        onClick={() => setOpen(true)}
        title="Financial Engineer (screen-aware chat)"
        className={clsx(
          "fixed z-[60] flex items-center gap-2 rounded-full border transition-colors",
          small ? "bottom-0.5 right-2 px-2.5 py-0.5" : "bottom-4 right-4 px-3.5 py-2.5 shadow-lg",
          "bg-brand-600 hover:bg-brand-500 border-brand-400/40 text-white",
        )}
      >
        <Brain size={16} />
        <span className="text-xs font-semibold">Financial Engineer</span>
        {sourceCount > 0 && <span className="text-[10px] font-mono text-brand-200">{sourceCount}</span>}
      </button>}

      {open && (
        <div className="fixed inset-y-0 right-0 z-[55] flex w-[340px] max-w-[80vw] flex-col border-l border-slate-700 bg-slate-900 shadow-2xl">
          <div className="flex items-center gap-2 px-3 py-2.5 border-b border-slate-700 bg-slate-950/50">
            <Brain size={15} className="text-brand-400" />
            <div className="flex-1 min-w-0">
              <div className="text-xs font-semibold text-slate-200 uppercase tracking-wider">Financial Engineer</div>
              <div className="text-[10px] font-mono text-slate-500">screen: {screen}</div>
              {screenContextLabel(getScreenContext(screen)) && (
                <div className="text-[10px] font-mono text-brand-300 truncate mt-0.5">
                  Analyzing: {screenContextLabel(getScreenContext(screen))}
                </div>
              )}
            </div>
            <button onClick={clearHistory} title="Clear history" className="p-1.5 rounded hover:bg-slate-800 text-slate-400 hover:text-slate-200">
              <Trash2 size={13} />
            </button>
            <button onClick={() => setOpen(false)} aria-label="Close" className="p-1.5 rounded hover:bg-slate-800 text-slate-400 hover:text-slate-200">
              <X size={14} />
            </button>
          </div>

          {messages.length > 0 && (
            <div className="flex items-center gap-2 px-3 py-1.5 border-b border-slate-700/70 bg-slate-900">
              <button
                onClick={() => setShowSources((s) => !s)}
                className={clsx(
                  "flex items-center gap-1 text-[10px] font-mono px-2 py-1 rounded border",
                  showSources ? "bg-brand-600/20 border-brand-500/40 text-brand-300" : "bg-slate-800 border-slate-600 text-slate-400",
                )}
              >
                <BookOpen size={11} /> Sources ({sourceCount})
                <ChevronDown size={10} />
              </button>
              {err && <span className="text-[10px] text-brand-400 font-mono">{err}</span>}
            </div>
          )}

          {/* WebMCP agent activity — merged into the one chat (single-bot UX) */}
          <div className="border-b border-slate-700/70 bg-slate-900">
            <button onClick={() => setShowAgentActivity((s) => !s)}
              className="flex items-center gap-1.5 w-full px-3 py-1.5 text-[10px] font-mono text-slate-400 hover:text-slate-200">
              <Bot size={11} className="text-emerald-400" /> WebMCP agent activity
              <span className="ml-auto flex items-center gap-1">
                {approving && <Loader2 size={10} className="animate-spin" />}
                {invocations.length} event(s)
                <ChevronDown size={10} />
              </span>
            </button>
            {showAgentActivity && (
              <div className="px-3 pb-2 space-y-1.5 max-h-[30vh] overflow-y-auto">
                {invocations.length === 0 && (
                  <div className="text-[10px] text-slate-500 font-mono py-1">
                    No WebMCP tool invocations yet — when an LLM agent drives GraphAlpha, its calls + proposed orders appear here for human approval.

                  </div>
                )}
                {invocations.map((ev, i) => {
                  const out = ev.output as Record<string, unknown> | undefined;
                  const hasToken = Boolean(ev.proposal_token ?? out?.proposal_token);
                  return (
                    <div key={i} className={clsx("rounded border border-slate-700 bg-slate-800/60 p-1.5",
                      hasToken ? "border-brand-700/60" : "")}>
                      <TraceGraph
                        title="WebMCP invocation"
                        nodes={[
                          { id: `a_${i}`, label: "agent", kind: "tool" },
                          { id: `t_${i}`, label: String(ev.tool ?? ev.name ?? "tool"), kind: "ok" },
                          { id: hasToken ? `d_${i}` : `o_${i}`, label: hasToken ? "order-draft" : "output", kind: hasToken ? "draft" : "output" },
                        ]}
                        edges={[{ from: `a_${i}`, to: `t_${i}` }, { from: `t_${i}`, to: hasToken ? `d_${i}` : `o_${i}` }]}
                      />
                      <details className="text-[9px] font-mono text-slate-500">
                        <summary className="cursor-pointer">raw</summary>
                        <pre className="whitespace-pre-wrap break-all mt-1 max-h-24 overflow-y-auto">{eventText(ev)}</pre>
                      </details>
                      {approveMsg && <div className="text-[9px] text-emerald-300 mt-1">{approveMsg}</div>}
                      {approveErr && <div className="text-[9px] text-brand-300 mt-1">{approveErr}</div>}
                      {hasToken && (
                        <>
<input value={why} onChange={e => setWhy(e.target.value)} placeholder="Why do you place it?" aria-label="Reason" className="mt-1.5 w-full rounded border border-slate-600 bg-slate-950 px-2 py-1 text-xs text-slate-100" />
<button onClick={() => approveAgentOrder(ev)} disabled={approving || why.trim().length < 3}
                          className="mt-1.5 flex items-center gap-1 px-1.5 py-0.5 rounded bg-brand-600/30 border border-brand-500/40 text-[9px] font-bold text-brand-300 hover:bg-brand-600/50 disabled:opacity-50">
                          {approving ? <Loader2 size={9} className="animate-spin" /> : <ShieldCheck size={9} />} Approve & execute (paper)
                        </button>
</>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          <div ref={listRef} className="flex-1 overflow-y-auto px-3 py-3 space-y-3 min-h-0">
            {messages.length === 0 && busy && (
              <div className="flex items-center gap-2 text-xs text-slate-400 font-mono justify-center py-8">
                <Loader2 size={14} className="animate-spin" /> Assembling graph context…
              </div>
            )}
            {messages.map((m, i) => (
              <div key={i} className={clsx("space-y-1", m.role === "user" ? "text-right" : "text-left")}>
                <div className={clsx(
                  "inline-block max-w-[90%] rounded-lg px-3 py-2 text-xs",
                  m.role === "user" ? "bg-brand-600/30 border border-brand-500/30 text-slate-100 whitespace-pre-wrap" : "bg-slate-800 border border-slate-700 text-slate-200",
                )}>
                  {m.role === "user" ? m.content : <Markdown text={m.content} />}
                </div>

                {m.role === "assistant" && m.sources && m.sources.length > 0 && (
                  <div className="text-left mt-1.5">
                    <button
                      onClick={() => setShowSources((v) => !v)}
                      className="flex items-center gap-1 text-[10px] font-mono text-brand-300 hover:text-brand-200"
                    >
                      <BookOpen size={10} /> Sources ({m.sources.length})
                      <ChevronDown size={10} className={clsx("transition-transform", showSources ? "rotate-180" : "")} />
                    </button>
                    {showSources && (
                      <div className="mt-1.5">
                        <TraceGraph nodes={sourceGraph(m.sources).nodes} edges={sourceGraph(m.sources).edges} title="Source trace" />
                      </div>
                    )}
                  </div>
                )}

                {m.role === "assistant" && m.pages && m.pages.length > 0 && (
                  <details className="mt-2 text-xs text-slate-300"><summary className="cursor-pointer text-slate-300">Pages that may fit ({m.pages.length})</summary>
                    <ul className="mt-1 space-y-1.5">{m.pages.map(p => <li key={p.id}><span className="text-slate-100">{p.kind === "principle" ? p.text : p.id}</span>{p.book && <span className="block text-slate-400">{[p.book, p.place].filter(Boolean).join(", ")}</span>}</li>)}</ul></details>)}
                {m.role === "assistant" && m.steps && m.steps.length > 0 && (
                  <p className="mt-2 text-left text-xs text-slate-400">Looked up {m.steps.map((st, sj) => <span key={sj} className={st.ok ? "text-slate-300" : "text-amber-300"}>{sj > 0 && ", "}{TOOL[st.tool] ?? st.tool.replace(/_/g, " ")}{st.ok ? "" : " (no result)"}</span>)}</p>
                )}

                {m.role === "assistant" && m.news && m.news.length > 0 && (
                  <div className="text-left mt-2">
                    <div className="flex flex-wrap gap-1.5">
                      {m.news.slice(0, 6).map((n, nj) => (
                        <span key={nj} className={clsx(
                          "text-[10px] font-mono px-1.5 py-0.5 rounded border",
                          (n.sentiment ?? 0) > 0 ? "bg-emerald-950/40 border-emerald-800 text-emerald-300"
                            : (n.sentiment ?? 0) < 0 ? "bg-red-950/40 border-red-800 text-red-300"
                            : "bg-slate-800 border-slate-700 text-slate-400")}>
                          {n.headline.length > 70 ? `${n.headline.slice(0, 70)}…` : n.headline}
                          {n.sentiment != null && <> ({n.sentiment > 0 ? "+" : ""}{n.sentiment})</>}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {m.role === "assistant" && m.order_drafts && m.order_drafts.length > 0 && m.order_drafts.map((d, di) => {
                  return (
                    <div key={di} className="text-left mt-2 rounded-lg border border-brand-800/70 bg-slate-900 overflow-hidden">
                      <div className="flex items-center gap-1.5 px-2 py-1.5 bg-brand-950/40 border-b border-brand-800/60">
                        <ShieldAlert size={11} className="text-brand-400" />
                        <span className="text-[10px] font-mono text-brand-300 uppercase tracking-widest">Proposed trade — human approval required</span>
                      </div>
                      <div className="p-2 space-y-1 text-[10px] font-mono text-slate-300">
                        <div className="flex items-center gap-1.5">
                          <span className="text-slate-400">strategy</span><b className="text-slate-100">{d.strategy ?? "—"}</b>
                          <span className="text-slate-500">·</span><span>{d.regime ?? ""}</span>
                        </div>
                        {d.graph_path && d.graph_path.length > 0 && (
                          <TraceGraph
                            title="KG reasoning trace"
                            nodes={d.graph_path.map((gp, gi) => ({ id: `gp_${gi}`, label: gp, kind: (gi % 2 === 0 ? "concept" : "strategy") }))}
                            edges={d.graph_path.slice(1).map((_, gi) => ({ from: `gp_${gi}`, to: `gp_${gi + 1}` }))}
                          />
                        )}
                        {d.legs?.map((l, li) => (
                          <div key={li} className="text-slate-400">
                            <span className={l.side === "sell" ? "text-red-300" : "text-emerald-300"}>{l.side ?? "buy"}</span>{" "}
                            <span className="text-slate-200">{l.symbol ?? ""}</span>{" "}
                            {l.strike != null && <> · {l.strike}</>} · {l.contracts ?? 1} contracts
                          </div>
                        ))}
                        <div className="flex flex-wrap gap-x-3 gap-y-0.5 pt-0.5 text-slate-400">
                          {d.est_premium != null && <span>premium <b className="text-slate-100">{d.est_premium}</b></span>}
                          {d.max_profit != null && <span>maxP <b className="text-emerald-300">{d.max_profit}</b></span>}
                          {d.max_loss != null && <span>maxL <b className="text-red-300">{d.max_loss}</b></span>}
                          {d.max_losspct_nav != null && <span>maxL%NAV <b className="text-red-300">{d.max_losspct_nav.toFixed(2)}%</b></span>}
                          {d.expected_edge != null && <span>expected after costs <b className="text-slate-100">${d.expected_edge.toFixed(0)}</b></span>}
                          {d.worth_it === false && <span className="text-amber-300">not worth it{d.why_not && `: ${d.why_not}`}</span>}
                        </div>
                      </div>
                      <div className="flex gap-1.5 px-2 pb-2">
                        <button
                          onClick={() => reviewInOptions(d)}
                          className="flex items-center gap-1 px-2 py-1 rounded bg-slate-800 border border-slate-600 text-[10px] text-slate-200 hover:bg-slate-700">
                          <ExternalLink size={10} /> Review in Options
                        </button>
                      </div>
                    </div>
                  );
                })}

                {m.role === "assistant" && m.suggestions && m.suggestions.length > 0 && !showSources && (
                  <div className="flex flex-wrap gap-1.5 mt-1.5 text-left">
                    {m.suggestions.slice(0, 3).map((sg, k) => (
                      <button
                        key={k}
                        onClick={() => send(sg)}
                        disabled={busy}
                        className="text-[10px] font-mono px-2 py-1 rounded bg-slate-800 border border-slate-600 text-slate-300 hover:bg-slate-700 hover:border-slate-500"
                      >
                        {sg}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}
            {messages.length > 0 && busy && (
              <div className="flex items-center gap-2 text-[10px] text-slate-500 font-mono justify-center">
                <Loader2 size={12} className="animate-spin" /> thinking…
              </div>
            )}
          </div>

          <div className="border-t border-slate-700 p-2.5 flex gap-2">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") send(input); }}
              placeholder="Ask as a financial engineer…"
              disabled={busy}
              className="flex-1 min-w-0 rounded-lg bg-slate-800 border border-slate-600 px-3 py-2 text-xs font-mono text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-brand-500"
            />
            {busy ? <button type="button" onClick={stop} data-testid="chat-stop" className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-slate-500 px-3 py-2 text-xs text-slate-100 hover:bg-slate-800"><Square size={12} aria-hidden /> Stop</button> : <button
              onClick={() => send(input)}
              disabled={busy || !input.trim()}
              className="px-3 py-2 rounded-lg bg-brand-600 text-white disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <Send size={14} />
            </button>}
          </div>
        </div>
      )}
    </>
  );
}
