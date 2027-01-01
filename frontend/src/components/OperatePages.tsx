import { Term } from "@/components/info/Info";
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import clsx from "clsx";
import { AlertTriangle, CheckCircle2, CircleHelp, PanelLeftClose, PanelLeftOpen, X, XCircle } from "lucide-react";
import AgentLog from "@/components/AgentLog";
import { AdminKeyBox } from "@/components/AdminKeyBox";
import { operateApi, type AlarmRow, type HealthPart, type PlatformPromise, type PriceIssue, type SystemEvent } from "@/lib/api";
import { usePolling } from "@/hooks/usePolling";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { sectionUrl } from "@/lib/nav";

const time = (s?: string | null) => (s ? new Date(s).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "");
const took = (ms: number | null) => (ms === null ? "" : ms < 1000 ? `${Math.round(ms)} ms` : ms < 90_000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms / 60_000)} min`);
const words = (s: string) => s.replace(/_/g, " ");
const STEP: Record<string, string> = {
  cycle: "Cycle", valuation: "Value the book", regime: "Market regime", news: "News", macro: "Economic calendar", graph_signals: "Graph signals", signals: "Signals",
  weighing: "Weigh the signals", sizing: "Size the orders", order: "Order", quotes: "Get quotes", gate: "Risk check", broker: "Send to the broker", fill: "Book the fill",
  comparison: "Compare with the broker", market_data: "Load prices", approval: "Your approval", request: "Request", research: "Research", database: "Database",
};
const step = (s: string) => STEP[s] ?? words(s);
/** A cause as one level of the address. */
const causeKey = (c: { name: string; outcome: string; cause: string | null }) => [c.name, c.outcome, c.cause ?? ""].join("|");
const OUTCOME: Record<SystemEvent["outcome"], { label: string; cls: string }> = {
  ok: { label: "Done", cls: "text-emerald-400" }, refused: { label: "Refused", cls: "text-amber-300" },
  failed: { label: "Failed", cls: "text-red-400" }, unknown: { label: "Not known", cls: "text-amber-300" },
};

function State({ ok }: { ok: boolean | null }) {
  if (ok === null) return <CircleHelp size={18} className="shrink-0 text-slate-400" aria-label="Not known" />;
  return ok ? <CheckCircle2 size={18} className="shrink-0 text-emerald-500" aria-label="Working" /> : <XCircle size={18} className="shrink-0 text-red-400" aria-label="Not working" />;
}

const WIDE = "ga-list-hidden";
/** The list stays on the left while one entry is open on the right; it can be put away. On a phone the open entry takes the page. */
export function Split({ list, open, onClose, title, wide }: { list: ReactNode; open?: ReactNode; onClose: () => void; title?: string; wide?: boolean }) {
  const [alone, setAlone] = useState(() => { try { return localStorage.getItem(WIDE) === "1"; } catch { return false; } });
  const fold = (v: boolean) => { setAlone(v); try { localStorage.setItem(WIDE, v ? "1" : "0"); } catch { /* for this visit */ } };
  return (
    <div className="flex h-full">
      <div className={clsx("h-full overflow-y-auto px-4 py-6", !open ? "flex-1" : alone ? "hidden" : wide ? "hidden w-80 shrink-0 lg:block" : "hidden flex-1 lg:block")}><div className={clsx("mx-auto", open ? "max-w-4xl" : "max-w-6xl")}>{list}</div></div>
      {open && (
        <section aria-label={title} className={clsx("h-full w-full overflow-y-auto border-l border-slate-600 px-4 py-6", alone || wide ? "min-w-0 flex-1" : "lg:w-[46%]")}>
          <div className={clsx(alone && !wide && "mx-auto max-w-4xl")}>
            <div className="mb-3 flex items-start justify-between gap-3">
              <h2 className="text-lg font-semibold text-slate-100">{title}</h2>
              <span className="flex shrink-0 gap-1">
                <button onClick={() => fold(!alone)} aria-pressed={alone} aria-label={alone ? "Show the list" : "Hide the list"} title={alone ? "Show the list" : "Hide the list"} className="hidden rounded p-1 text-slate-300 hover:bg-slate-700 lg:block">{alone ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}</button>
                <button onClick={onClose} aria-label="Close" className="rounded p-1 text-slate-300 hover:bg-slate-700"><X size={18} /></button></span>
            </div>
            {open}
          </div>
        </section>
      )}
    </div>
  );
}

export const Failed = ({ what, error }: { what: string; error: string }) => <p role="alert" className="p-6 text-sm text-red-400">{what}: {error}</p>;
export const Loading = () => <p className="p-6 text-sm text-slate-300">Loading…</p>;

// ── Health ───────────────────────────────────────────────────────────────────

function Part({ p }: { p: HealthPart }) {
  return (
    <li className="flex items-start gap-3 border-t border-slate-600 py-2.5 text-sm">
      <State ok={p.ok} />
      <span className="w-40 shrink-0 font-medium text-slate-100">{p.link ? <Link className="hover:underline" to={p.link}>{p.name}</Link> : p.name}</span>
      <span className="min-w-0 break-words text-slate-300">{p.says}</span>
    </li>
  );
}

function PromiseRow({ p }: { p: PlatformPromise }) {
  const used = p.allowed > 0 ? Math.min(p.failed / p.allowed, 1) : p.failed ? 1 : 0;
  const bad = p.level !== null || !p.release_ok;
  return (
    <tr className="border-t border-slate-600 align-top text-slate-200">
      <td className="py-2.5 pr-3"><Link className="hover:underline" to={p.link}>{p.what}</Link>
        {p.cause && p.failed > 0 && <div className="text-slate-400">Mostly: {p.cause}</div>}</td>
      <td className="py-2.5 pr-3 tabular-nums">{p.kept !== null ? `${(p.kept * 100).toFixed(1)}% of ${p.events}` : p.events ? `${p.events - p.failed} of ${p.events}` : "Nothing yet"}</td>
      <td className="py-2.5 pr-3 tabular-nums">{(p.target * 100).toFixed(1)}%</td>
      <td className="w-40 py-2.5">{p.events === 0 ? <span className="text-slate-400">None</span> : <>
        <div className="h-1.5 rounded bg-slate-700" role="img" aria-label={`${Math.round(used * 100)}% of the allowed failures are used`}>
          <div className={`h-1.5 rounded ${bad ? "bg-red-500" : "bg-brand-500"}`} style={{ width: `${used * 100}%` }} />
        </div>
        <div className="mt-1 text-xs text-slate-400">{p.failed} failed, {Math.floor(p.allowed)} allowed</div></>}
      </td>
    </tr>
  );
}

/** Operate, Health: every part, the five promises, and what went wrong, counted by cause. */
export function HealthPage() {
  const { levels, go } = useDrillDown("health");
  const { data, error } = usePolling(operateApi.health, 30_000);
  const causes = usePolling(() => operateApi.causes(24), 30_000);
  const [name, outcome, ...text] = levels[0]?.split("|") ?? [];
  const title = name ? `${step(name)}: ${(OUTCOME[outcome as SystemEvent["outcome"]]?.label ?? outcome ?? "").toLowerCase()}` : undefined;
  useCrumbLabel(levels[0] ? sectionUrl("health", levels[0]) : null, title);
  if (error && !data) return <Failed what="The platform does not answer" error={error} />;
  if (!data) return <Loading />;
  const down = data.parts.filter(p => p.ok === false);
  const list = (
    <>
      <h1 className="text-xl font-semibold text-slate-100">{down.length ? `${down.length} ${down.length === 1 ? "part needs" : "parts need"} attention` : "Every part is working"}</h1>
      <ul className="mt-4">{[...data.parts].sort((a, b) => Number(a.ok ?? 0.5) - Number(b.ok ?? 0.5)).map(p => <Part key={p.id} p={p} />)}</ul>

      <h2 className="mt-8 text-base font-semibold text-slate-100"><Term>What the platform promises</Term></h2>
      <p className="mt-1 text-sm text-slate-400">Market hours of the last 21 sessions. A percentage appears from 100 events on.</p>
      {data.promises ? (
        <table className="mt-3 w-full text-sm"><thead className="text-left text-slate-400"><tr>
          <th className="py-2 font-normal">Promise</th><th className="font-normal">Kept</th><th className="font-normal">Goal</th><th className="font-normal"><Term>Failures used</Term></th></tr></thead>
          <tbody>{data.promises.map(p => <PromiseRow key={p.code} p={p} />)}</tbody></table>
      ) : <p className="mt-3 text-sm text-slate-300">Not known without the database.</p>}

      <h2 className="mt-8 text-base font-semibold text-slate-100"><Term>What went wrong in the last 24 hours</Term></h2>
      {causes.data && !causes.data.length && <p className="mt-2 text-sm text-slate-300">Nothing.</p>}
      {causes.error && !causes.data && <p className="mt-2 text-sm text-red-400">Could not be read: {causes.error}</p>}
      <ul className="mt-2">
        {(causes.data ?? []).map(c => (
          <li key={causeKey(c)} className="border-t border-slate-600">
            <button onClick={() => go(causeKey(c))} className="flex w-full items-baseline gap-3 py-2.5 text-left text-sm hover:bg-slate-800">
              <span className="w-12 shrink-0 text-right font-medium tabular-nums text-slate-100">{c.n}×</span>
              <span className="w-40 shrink-0 text-slate-200">{step(c.name)}</span>
              <span className="min-w-0 flex-1 break-words text-slate-300">{c.cause ?? OUTCOME[c.outcome].label}</span>
              <span className="shrink-0 text-slate-400">{time(c.last)}</span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
  return <Split list={list} onClose={() => go()} title={title}
    open={name ? <Events key={levels[0]} name={name} outcome={outcome} cause={text.join("|")} /> : undefined} />;
}

function Events({ name, outcome, cause }: { name: string; outcome?: string; cause?: string }) {
  const { data, error } = usePolling(() => operateApi.events({ name, outcome, cause }), 30_000);
  if (error && !data) return <Failed what="Could not be read" error={error} />;
  if (!data) return <Loading />;
  if (!data.length) return <p className="text-sm text-slate-300">Nothing in the last 24 hours.</p>;
  return <ul>{data.map(e => (
    <li key={e.id} className="border-t border-slate-600 py-2.5 text-sm">
      <div className="flex justify-between gap-3 text-slate-400"><span>{time(e.at)}</span><Link className="text-brand-400 hover:underline" to={sectionUrl("cycles", e.trace_id)}>All steps</Link></div>
      <div className="mt-1 break-words text-slate-200">{e.reason ?? OUTCOME[e.outcome].label}</div>
      <Facts e={e} />
    </li>))}</ul>;
}

function Facts({ e }: { e: SystemEvent }) {
  const facts = Object.entries(e.body).filter(([k]) => !["step", "tick"].includes(k));
  if (!facts.length) return null;
  return <dl className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-slate-400">
    {facts.map(([k, v]) => <div key={k} className="flex min-w-0 gap-1"><dt>{words(k)}</dt>
      <dd className="min-w-0 break-all text-slate-300">{Array.isArray(v) ? v.join(", ") || "none" : typeof v === "number" ? Number(v.toPrecision(8)).toString() : String(v)}</dd></div>)}</dl>;
}

// ── Cycles ───────────────────────────────────────────────────────────────────

/** Operate, Cycles: each run of the agent, and its steps in order. */
export function CyclesPage() {
  const { levels, go } = useDrillDown("cycles");
  const [live, setLive] = useState(false);
  const { data, error } = usePolling(() => operateApi.events({ name: "cycle", hours: 24 * 7, limit: 300 }), 30_000);
  const trace = levels[0];
  useCrumbLabel(trace ? sectionUrl("cycles", trace) : null, trace ? "Steps" : null);
  const list = (
    <>
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-xl font-semibold text-slate-100">Cycles</h1>
        <button onClick={() => setLive(!live)} aria-pressed={live} className="rounded-lg border border-slate-600 px-3 py-1.5 text-sm text-slate-200 hover:bg-slate-800">{live ? "Show the list" : "Show live messages"}</button>
      </div>
      {live ? <div className="mt-4 h-[70vh]"><AgentLog /></div> : error && !data ? <Failed what="The cycles could not be read" error={error} /> : !data ? <Loading />
        : !data.length ? <p className="mt-4 text-sm text-slate-300">No cycle was recorded in the last 7 days. The agent runs one every 5 minutes; see <Link className="text-brand-400 hover:underline" to="/operate/health">Health</Link>.</p>
          : <ul className="mt-4">{data.map(e => (
            <li key={e.id} className="border-t border-slate-600">
              <button onClick={() => go(e.trace_id)} aria-current={trace === e.trace_id} className={`flex w-full flex-wrap items-baseline gap-x-4 gap-y-1 px-2 py-2.5 text-left text-sm hover:bg-slate-800 ${trace === e.trace_id ? "bg-slate-800" : ""}`}>
                <span className="w-40 shrink-0 text-slate-200">{time(e.at)}</span>
                <span className={`w-20 shrink-0 ${OUTCOME[e.outcome].cls}`}>{OUTCOME[e.outcome].label}</span>
                <span className="w-16 shrink-0 tabular-nums text-slate-400">{took(e.duration_ms)}</span>
                <span className="min-w-0 flex-1 break-words text-slate-300">{e.reason ?? `${e.body.signals ?? 0} signals, ${e.body.orders ?? 0} orders`}</span>
              </button>
            </li>))}</ul>}
    </>
  );
  return <Split list={list} open={trace ? <Steps key={trace} trace={trace} /> : undefined} title="Steps" onClose={() => go()} />;
}

function Steps({ trace }: { trace: string }) {
  const { data, error } = usePolling(() => operateApi.trace(trace), 60_000);
  if (error && !data) return <Failed what="The steps could not be read" error={error} />;
  if (!data) return <Loading />;
  const start = Math.min(...data.map(e => +new Date(e.at)));
  const total = Math.max(...data.map(e => +new Date(e.at) + (e.duration_ms ?? 0))) - start || 1;
  const by = new Map(data.map(e => [e.span_id, e]));
  const depth = (e: SystemEvent, n = 0): number => { const p = e.parent_id ? by.get(e.parent_id) : undefined; return p && n < 8 ? depth(p, n + 1) + 1 : 0; };
  return <ol>{data.map(e => (
    <li key={e.id} className="border-t border-slate-600 py-2 text-sm" style={{ paddingLeft: depth(e) * 14 }}>
      <div className="flex items-baseline gap-3">
        <span className="min-w-0 flex-1 font-medium text-slate-100">{step(e.name)}{e.body.symbol ? ` ${e.body.symbol}` : ""}</span>
        <span className={OUTCOME[e.outcome].cls}>{OUTCOME[e.outcome].label}</span>
        <span className="w-16 text-right tabular-nums text-slate-400">{took(e.duration_ms)}</span>
      </div>
      <div className="mt-1 h-1 rounded bg-slate-700" aria-hidden><div className="h-1 rounded bg-brand-500"
        style={{ marginLeft: `${((+new Date(e.at) - start) / total) * 100}%`, width: `max(2px, ${((e.duration_ms ?? 0) / total) * 100}%)` }} /></div>
      {e.reason && <div className="mt-1 break-words text-slate-300">{e.reason}</div>}
      <Facts e={e} />
    </li>))}</ol>;
}

// ── Prices ───────────────────────────────────────────────────────────────────

const around = (day: string, days: number) => new Date(+new Date(`${day}T12:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
const issueKey = (i: PriceIssue) => [i.symbol, i.session, i.source, i.kind].join("|");
const ISSUE: Record<PriceIssue["kind"], { label: string; means: string }> = {
  held: { label: "Held back", means: "This price is not used until a second source or the next session confirms it, or you do. Until then the platform takes no new risk in this name." },
  bad_bar: { label: "Refused", means: "This day cannot be right, so it is left out. It is read again within a week." },
  sources_differ: { label: "Sources differ", means: "Two sources are more than 0.5% apart on this day. The first one is used." },
};

/** Operate, Prices: which stored prices need a look, and what the store holds. */
export function PricesPage() {
  const { levels, go } = useDrillDown("prices");
  const { data, error, refresh } = usePolling(operateApi.prices, 60_000);
  const open = data?.issues.find(i => issueKey(i) === levels[0]);
  const title = open ? `${open.symbol}, ${open.session}` : levels[0] ? "Price" : undefined;
  useCrumbLabel(levels[0] ? sectionUrl("prices", levels[0]) : null, title);
  if (error && !data) return <Failed what="The prices could not be read" error={error} />;
  if (!data) return <Loading />;
  const n = data.issues.length;
  const list = (
    <>
      <h1 className="text-xl font-semibold text-slate-100">{n ? `${n} ${n === 1 ? "price needs" : "prices need"} a look` : "No price needs a look"}</h1>
      <ul className="mt-4">{data.issues.map(i => (
        <li key={issueKey(i)} className="border-t border-slate-600">
          <button onClick={() => go(issueKey(i))} aria-current={levels[0] === issueKey(i)} className={`flex w-full flex-wrap items-baseline gap-x-4 gap-y-1 px-2 py-2.5 text-left text-sm hover:bg-slate-800 ${levels[0] === issueKey(i) ? "bg-slate-800" : ""}`}>
            <span className="w-20 shrink-0 font-medium text-slate-100">{i.symbol}</span>
            <span className="w-24 shrink-0 tabular-nums text-slate-300">{i.session}</span>
            <span className="w-28 shrink-0 text-amber-300">{ISSUE[i.kind].label}</span>
            <span className="min-w-0 flex-1 break-words text-slate-300">{i.detail}</span>
          </button>
        </li>))}</ul>
      <h2 className="mt-8 text-base font-semibold text-slate-100">What is stored</h2>
      {data.names.length ? <table className="mt-2 w-full text-sm"><thead className="text-left text-slate-400"><tr>
        <th className="py-2 font-normal">Name</th><th className="font-normal">Source</th><th className="font-normal">From</th><th className="font-normal">To</th><th className="text-right font-normal">Days</th></tr></thead>
        <tbody>{data.names.map(r => <tr key={r.symbol + r.source} className="border-t border-slate-600 text-slate-200">
          <td className="py-2">{r.symbol}</td><td className="capitalize">{r.source}</td><td className="tabular-nums">{r.first}</td><td className="tabular-nums">{r.last}</td><td className="text-right tabular-nums">{r.days.toLocaleString()}</td></tr>)}</tbody></table>
        : <p className="mt-2 text-sm text-slate-300">Nothing yet. A name's prices are stored the first time it is looked at.</p>}
    </>
  );
  return <Split list={list} title={title} onClose={() => go()}
    open={levels[0] ? open ? <PriceDetail key={levels[0]} i={open} done={() => { refresh(); go(); }} /> : <p className="text-sm text-slate-300">This price no longer needs a look.</p> : undefined} />;
}

function PriceDetail({ i, done }: { i: PriceIssue; done: () => void }) {
  const [reason, setReason] = useState("");
  const [state, setState] = useState<{ busy?: boolean; error?: string }>({});
  const confirm = async () => {
    setState({ busy: true });
    try { await operateApi.confirmPrice(i.symbol, i.session, reason); done(); } catch (e) { setState({ error: (e as Error).message }); }
  };
  return (
    <div className="space-y-4 text-sm text-slate-200">
      <p>{i.symbol} {i.detail}.</p>
      <p className="text-slate-300">{ISSUE[i.kind].means}</p>
      <Link to={`/research/market?series=${encodeURIComponent(`px:${i.symbol}:Close`)}&start=${around(i.session, -90)}&end=${around(i.session, 30)}`} className="text-brand-400 hover:underline">Look at the chart</Link>
      {i.kind === "held" && (
        <form className="space-y-3 border-t border-slate-600 pt-4" onSubmit={e => { e.preventDefault(); void confirm(); }}>
          <label className="block"><span className="text-slate-300">Why is this price right?</span>
            <input value={reason} onChange={e => setReason(e.target.value)} maxLength={300} placeholder="Results came out below forecasts"
              className="mt-1 w-full rounded-lg border border-slate-600 bg-slate-950 px-3 py-2 text-slate-100" /></label>
          <div className="flex flex-wrap items-center gap-3">
            <button disabled={state.busy || reason.trim().length < 3} className="rounded-lg bg-brand-600 px-3 py-2 font-medium text-white hover:bg-brand-500 disabled:opacity-50">Use this price</button>
            <AdminKeyBox />
          </div>
          {state.error && <p role="alert" className="text-red-400">Not saved: {state.error}</p>}
        </form>)}
    </div>
  );
}

// ── Alarms ───────────────────────────────────────────────────────────────────

const told = (a: AlarmRow) => a.messages ? "You were told by e-mail" : a.last_message?.error ? `You were not told: ${a.last_message.error}` : "Not told yet";
const KIND: Record<string, string> = { alarm: "First message", again: "Reminder", over: "It is over" };

/** Operate, Alarms: what is wrong, what was, and whether the owner was told. */
export function AlarmsPage() {
  const { levels, go } = useDrillDown("alarms");
  const { data, error } = usePolling(operateApi.alarms, 30_000);
  const id = levels[0];
  const open = data?.alarms.filter(a => !a.closed_at) ?? [], past = data?.alarms.filter(a => a.closed_at) ?? [];
  if (error && !data) return <Failed what="The alarms could not be read" error={error} />;
  if (!data) return <Loading />;
  const row = (a: AlarmRow) => (
    <li key={a.id} className="border-t border-slate-600">
      <button onClick={() => go(String(a.id))} aria-current={id === String(a.id)} className={`flex w-full items-start gap-3 px-2 py-2.5 text-left text-sm hover:bg-slate-800 ${id === String(a.id) ? "bg-slate-800" : ""}`}>
        {a.closed_at ? <CheckCircle2 size={18} className="shrink-0 text-slate-400" aria-label="Over" /> : <AlertTriangle size={18} className={`shrink-0 ${a.urgent ? "text-red-400" : "text-amber-300"}`} aria-label={a.urgent ? "Urgent" : "Attention"} />}
        <span className="min-w-0 flex-1"><span className="block break-words text-slate-100">{a.what}</span><span className="text-slate-400">{told(a)}</span></span>
        <span className="shrink-0 text-slate-400">{time(a.opened_at)}</span>
      </button>
    </li>);
  const list = (
    <>
      <h1 className="text-xl font-semibold text-slate-100">{open.length ? `${open.length} open ${open.length === 1 ? "alarm" : "alarms"}` : "No open alarms"}</h1>
      {!data.email && <p className="mt-3 rounded-lg border border-amber-500/50 bg-amber-500/10 px-3 py-2 text-sm text-slate-100">Alarms only show here, because no e-mail account is set up. <Link className="underline" to="/settings/connections/alerts/email">Set it up</Link></p>}
      <ul className="mt-4">{open.map(row)}</ul>
      <p className="mt-4 text-sm text-slate-400">{data.last_well ? data.last_well.sent ? `The last daily "all is well" was sent on ${time(data.last_well.at)}.` : `The last daily "all is well" was not sent: ${data.last_well.error}.`
        : "A daily \"all is well\" is sent after each session. If it does not come, look here."}</p>
      {past.length > 0 && <><h2 className="mt-8 text-base font-semibold text-slate-100">Earlier</h2><ul className="mt-2">{past.map(row)}</ul></>}
    </>
  );
  return <Split list={list} open={id ? <Alarm key={id} id={id} /> : undefined} title="Alarm" onClose={() => go()} />;
}

function Alarm({ id }: { id: string }) {
  const { data: a, error } = usePolling(() => operateApi.alarm(id), 30_000);
  useCrumbLabel(a ? sectionUrl("alarms", id) : null, a?.what);
  if (error && !a) return <Failed what="The alarm could not be read" error={error} />;
  if (!a) return <Loading />;
  return (
    <div className="space-y-4 text-sm text-slate-200">
      <p className="text-base text-slate-100">{a.what}</p>
      {a.done && <p>{a.done}</p>}
      <dl className="grid grid-cols-[8rem_1fr] gap-y-1.5"><dt className="text-slate-400">Since</dt><dd>{time(a.opened_at)}</dd>
        <dt className="text-slate-400">Over</dt><dd>{a.closed_at ? time(a.closed_at) : "Not yet"}</dd>
        <dt className="text-slate-400">Kind</dt><dd>{a.urgent ? "Urgent" : "Attention"}</dd></dl>
      <Link to={a.link} className="inline-block rounded-lg bg-brand-600 px-3 py-2 font-medium text-white hover:bg-brand-500">Open the page that shows it</Link>
      <div><h3 className="font-medium text-slate-100">Messages</h3>
        {a.messages.length ? <ul>{a.messages.map((m, i) => <li key={i} className="flex justify-between gap-3 border-t border-slate-600 py-2"><span>{KIND[m.kind] ?? m.kind}: {m.sent ? "sent" : m.error}</span><span className="text-slate-400">{time(m.at)}</span></li>)}</ul>
          : <p className="mt-1 text-slate-300">None yet.</p>}</div>
    </div>
  );
}
