/**
 * Trading Controls — the operator's view of the single pre-trade gate.
 *
 * Each subview is a place in the menu (lib/nav.ts): approvals under Invest; limits, order checks, large
 * moves and the trading switch under Protect; signals under Research; agents and preferences under Settings.
 * Opening an item keeps its list on the left: /invest/approvals/<id>, /research/signals/<name>, ...
 */
import { Term } from "@/components/info/Info";
import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import clsx from "clsx";
import { AlertOctagon, CheckCircle2, ChevronRight, KeyRound, RefreshCw, ShieldCheck, XCircle } from "lucide-react";
import {
  tradingAdminKey, tradingApi,
  type AgentAutonomy, type CalibrationReport, type ExpiryReport, type OwnerSetting, type PositionExtremes, type DecisionReplay, type PromotionDecision, type StrategySummary, type TradingControlsState, type TradingOrder, type TradingOrderHistory,
} from "@/lib/api";
import LimitsPage from "@/components/LimitsPage";
import SignalsPage from "@/components/signals/SignalsPage";
import { AdminKeyBox } from "@/components/AdminKeyBox";
import { Orders } from "@/components/orders/OrdersPage";
import { useCrumbLabel, useDrillDown, useSubview } from "@/hooks/useDrillDown";
import { sectionUrl } from "@/lib/nav";

const SUBS = ["overview", "approvals", "orders", "strategies", "limits", "settings", "agents"] as const;
type Sub = typeof SUBS[number];

const fmtNum = (v: unknown) => (v == null ? "—" : typeof v === "number" ? v.toLocaleString(undefined, { maximumFractionDigits: 6 }) : String(v));
const fmtTime = (s?: string | null) => (s ? new Date(s).toLocaleString() : "—");

function useLoad<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const load = useCallback(() => {
    setLoading(true);
    fn().then(d => { setData(d); setError(null); })
      .catch(e => setError(String(e?.message ?? e)))
      .finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { load(); }, [load]);
  return { data, error, loading, reload: load };
}

export default function TradingControls() {
  const [sub] = useSubview<Sub>("controls", SUBS, "overview");
  const { entity, go } = useDrillDown("controls");
  const open = (id: string) => go(sub, id);

  return (
    <div className="h-full flex flex-col" data-testid="trading-controls">
      <div className="flex-1 min-h-0">
        {sub === "approvals" && <Orders key="approvals" id={entity} open={id => go("approvals", id)} base={["controls", "approvals"]} load={tradingApi.approvals} none="No order waits for you."
          bar={<h1 className="mb-3 text-xl font-semibold text-slate-100">Approvals</h1>} />}
        {sub === "orders" && <Orders key="orders" id={entity} open={id => go("orders", id)} base={["controls", "orders"]} load={() => tradingApi.orders(undefined, 300)} none="No order was checked yet."
          bar={<><h1 className="text-xl font-semibold text-slate-100">Order checks</h1><p className="mb-3 mt-1 text-sm text-slate-300">What the risk check said about every order, with its figures. Each decision can be worked out again at any time.</p></>} />}
        {sub === "strategies" && <SignalsPage />}
        {sub === "agents" && <Split open={!!entity} list={<Agents onOpen={open} openId={entity} />}
          detail={entity && <AgentDetail key={entity} name={entity} onDone={() => go("agents")} />} />}
        {sub === "overview" && <Split list={<Overview onOpen={(s) => go(s)} />} />}
        {sub === "limits" && <LimitsPage />}
        {sub === "settings" && <Split list={<Settings />} />}
      </div>
    </div>
  );
}

/** List on the left, the open item on the right. On a narrow screen the open item takes the page. */
function Split({ list, detail, open }: { list: ReactNode; detail?: ReactNode; open?: boolean }) {
  return (
    <div className={clsx("h-full grid grid-rows-[minmax(0,1fr)]", open && "lg:grid-cols-[300px_minmax(0,1fr)]")}>
      <div className={clsx("min-h-0 overflow-y-auto", open ? "hidden lg:block border-r border-slate-600 p-2" : "p-4 space-y-3")}>
        {!open && <div className="flex"><AdminKeyBox /></div>}
        {list}
      </div>
      {open && <div className="min-h-0 overflow-y-auto p-4 space-y-3"><div className="flex"><AdminKeyBox /></div>{detail}</div>}
    </div>
  );
}

/** The list beside an open item: same rows, only what tells them apart. */
function NarrowList({ rows, openId, onOpen }: { rows: { id: string; title: string; meta: ReactNode }[]; openId: string; onOpen: (id: string) => void }) {
  return (
    <ul className="space-y-0.5">
      {rows.map(r => (
        <li key={r.id}>
          <button onClick={() => onOpen(r.id)} aria-current={r.id === openId ? "true" : undefined}
            className={clsx("w-full rounded-lg px-3 py-2 text-left", r.id === openId ? "bg-brand-600/20" : "hover:bg-slate-800")}>
            <div className="truncate text-[13px] text-slate-100">{r.title}</div>
            <div className="mt-0.5 flex items-center gap-2 text-[12px] text-slate-400">{r.meta}</div>
          </button>
        </li>
      ))}
    </ul>
  );
}

// ── Shared bits ──────────────────────────────────────────────────────────────


function Card({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <section className="rounded-xl border border-slate-700 bg-slate-900 p-4 space-y-3">
      <header className="flex items-center justify-between">
        <h3 className="text-[10px] uppercase tracking-wider text-slate-500 font-semibold">{title}</h3>
        {action}
      </header>
      {children}
    </section>
  );
}

function ErrorLine({ error }: { error: string | null }) {
  return error ? <div role="alert" className="text-xs font-mono text-red-400">{error}</div> : null;
}

function StateBadge({ state }: { state: string }) {
  const color = ["filled"].includes(state) ? "text-emerald-400 border-emerald-500/30"
    : ["risk_rejected", "broker_rejected", "declined", "submit_failed", "cancelled", "expired"].includes(state) ? "text-red-400 border-red-500/30"
    : state === "pending_approval" || state === "unknown" ? "text-amber-300 border-amber-500/30"
    : "text-slate-300 border-slate-600";
  return <span className={clsx("px-1.5 py-0.5 rounded border text-[10px] font-mono", color)}>{state}</span>;
}

// ── Overview ────────────────────────────────────────────────────────────────

function Overview({ onOpen }: { onOpen: (sub: Sub) => void }) {
  const ctl = useLoad<TradingControlsState>(tradingApi.controls, []);
  const pend = useLoad<TradingOrder[]>(tradingApi.approvals, []);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const ks = ctl.data?.kill_switch;

  const toggle = async () => {
    if (!ks) return;
    setBusy(true); setErr(null);
    try {
      await tradingApi.setKillSwitch(!ks.on, reason);
      setReason("");
      ctl.reload();
    } catch (e) { setErr(String((e as Error).message)); } finally { setBusy(false); }
  };

  const drill = [
    { sub: "approvals" as Sub, label: "Pending approvals", value: pend.data ? String(pend.data.length) : "…" },
    { sub: "orders" as Sub, label: "Order audit", value: "→" },
    { sub: "limits" as Sub, label: "Overridden limits", value: ctl.data ? String(Object.keys(ctl.data.risk_limit_overrides).length) : "…" },
    { sub: "agents" as Sub, label: "Agents configured", value: ctl.data ? String(ctl.data.autonomy.length) : "…" },
  ];

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="Kill switch" action={<button aria-label="Refresh" onClick={ctl.reload}><RefreshCw size={12} className="text-slate-500" /></button>}>
        <ErrorLine error={ctl.error} />
        {ks && (
          <div className="space-y-3">
            <div className={clsx("flex items-center gap-2 text-sm font-mono", ks.on ? "text-red-400" : "text-emerald-400")}>
              {ks.on ? <AlertOctagon size={16} /> : <ShieldCheck size={16} />}
              {ks.on ? "TRADING HALTED" : "Trading enabled"}
            </div>
            {ks.on && <div className="text-xs text-slate-400 font-mono">{ks.reason} — {ks.changed_by}, {fmtTime(ks.changed_at)}</div>}
            {(
              <input value={reason} onChange={e => setReason(e.target.value)} placeholder={ks.on ? "Why is it safe to trade again?" : "reason (required to halt)"}
                aria-label="Halt reason"
                className="w-full px-2 py-1.5 rounded bg-slate-800 border border-slate-700 text-xs text-slate-200 font-mono" />
            )}
            <button onClick={toggle} disabled={busy || reason.trim().length < (ks.on ? 3 : 1)}
              className={clsx("px-3 py-1.5 rounded-lg text-xs font-mono border disabled:opacity-40",
                ks.on ? "border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/10" : "border-red-500/40 text-red-300 hover:bg-red-500/10")}>
              {ks.on ? "Resume trading" : "Halt all trading"}
            </button>
            <ErrorLine error={err} />
          </div>
        )}
      </Card>
      {!!ctl.data?.brokers?.length && (
        <Card title="Checked against the broker">
          <ul className="divide-y divide-slate-800 text-xs">
            {ctl.data.brokers.map(b => (
              <li key={b.venue} className="py-2">
                <span className="text-slate-200">{b.venue}</span>{" "}
                {b.problem
                  ? <span className="text-red-400">{b.problem}. Orders that add risk are refused; exits pass.</span>
                  : <span className="text-slate-400">agrees, last checked {fmtTime(b.compared_at)}</span>}
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Card title="Drill into">
        <ul className="divide-y divide-slate-800">
          {drill.map(d => (
            <li key={d.sub}>
              <button onClick={() => onOpen(d.sub)}
                className="w-full flex items-center justify-between py-2 text-xs font-mono text-slate-300 hover:text-brand-400">
                <span>{d.label}</span>
                <span className="flex items-center gap-1 text-slate-400">{d.value}<ChevronRight size={12} /></span>
              </button>
            </li>
          ))}
        </ul>
        {ctl.data && <div className="text-[10px] font-mono text-slate-500">Risk engine: {ctl.data.engine.name} {ctl.data.engine.version}</div>}
      </Card>
    </div>
  );
}

// ── Order lists ──────────────────────────────────────────────────────────────

// The OMS states (agent/trading/oms.py TRANSITIONS / TERMINAL).



// ── One order ───────────────────────────────────────────────────────────────


// ── Limits ──────────────────────────────────────────────────────────────────

// ── Owner settings ──────────────────────────────────────────────────────────

function Settings() {
  const { data, error, reload } = useLoad<OwnerSetting[]>(tradingApi.settings, []);
  const [edit, setEdit] = useState<{ name: string; value: string } | null>(null);
  const [why, setWhy] = useState("");
  const [err, setErr] = useState<string | null>(null);
  if (error) return <ErrorLine error={error} />;
  if (!data) return <div className="text-xs text-slate-500 animate-pulse">Loading…</div>;
  const show = (v: OwnerSetting["value"]) => (typeof v === "boolean" ? (v ? "yes" : "no") : fmtNum(v));

  const save = async (s: OwnerSetting) => {
    if (!edit) return;
    const value = typeof s.default === "boolean" ? edit.value === "true" : Number(edit.value);
    if (typeof value === "number" && (edit.value.trim() === "" || !Number.isFinite(value))) { setErr(`${s.title}: not a number`); return; }
    try { await tradingApi.setSetting(s.name, value, why); setEdit(null); setWhy(""); setErr(null); reload(); }
    catch (e) { setErr(String((e as Error).message)); }
  };

  return (
    <Card title="Owner settings: only your admin key can change these">
      <ErrorLine error={err} />
      <table className="w-full text-xs font-mono">
        <thead className="text-slate-500 text-left"><tr><th className="py-1">Setting</th><th><Term>Value</Term></th><th>Default</th><th>Last change</th><th /></tr></thead>
        <tbody className="divide-y divide-slate-800">
          {data.map(s => (
            <tr key={s.name} className="text-slate-300 align-top">
              <td className="py-1.5">{s.title}{!s.in_use && <div className="text-[10px] text-slate-500">stored, not used until {s.from_step > 14 ? "a signal of the 200 stocks is proven" : `step ${s.from_step}`}</div>}</td>
              <td>
                {edit?.name !== s.name ? show(s.value) : typeof s.default === "boolean" ? (
                  <select aria-label={s.title} value={edit.value} onChange={e => setEdit({ name: s.name, value: e.target.value })}
                    className="px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700"><option value="true">yes</option><option value="false">no</option></select>
                ) : (
                  <input aria-label={s.title} value={edit.value} onChange={e => setEdit({ name: s.name, value: e.target.value })}
                    className="w-24 px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700" />
                )}
              </td>
              <td className="text-slate-500">{show(s.default)}</td>
              <td className="text-slate-500">{s.changed_at ? `${fmtTime(s.changed_at)}, ${s.changed_by}: ${s.reason}` : "never"}</td>
              <td className="text-right space-x-2">
                {edit?.name === s.name ? (
                  <>
                    <input aria-label="Reason for the change" value={why} onChange={e => setWhy(e.target.value)} placeholder="reason (required)"
                      className="w-44 px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700" />
                    <button disabled={!why.trim()} onClick={() => save(s)} className="text-brand-300 disabled:opacity-40">Save</button>
                    <button onClick={() => setEdit(null)} className="text-slate-400">Cancel</button>
                  </>
                ) : <button onClick={() => { setEdit({ name: s.name, value: String(s.value) }); setErr(null); }} className="text-slate-400 hover:text-slate-200">Change</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

// ── Extremes and expiry ─────────────────────────────────────────────────────

// ── Agents ──────────────────────────────────────────────────────────────────

const LEVELS: Record<number, string> = { 0: "L0 advisory", 1: "L1 approval", 2: "L2 auto ≤ limit", 3: "L3 auto" };

function Agents({ onOpen, openId }: { onOpen: (name: string) => void; openId?: string }) {
  const { data, error } = useLoad<TradingControlsState>(tradingApi.controls, []);
  if (error) return <ErrorLine error={error} />;
  if (!data) return <div className="text-xs text-slate-500 animate-pulse">Loading…</div>;
  if (openId) return <NarrowList openId={openId} onOpen={onOpen} rows={data.autonomy.map(a => ({
    id: a.agent_name, title: a.agent_name, meta: LEVELS[a.autonomy_level] }))} />;
  return (
    <Card title="Agent autonomy (unknown agents are L0)">
      <ul className="divide-y divide-slate-800">
        {data.autonomy.map(a => (
          <li key={a.agent_name}>
            <button onClick={() => onOpen(a.agent_name)}
              className="w-full flex items-center justify-between py-2 text-xs font-mono text-slate-300 hover:text-brand-400">
              <span>{a.agent_name}</span>
              <span className="flex items-center gap-2 text-slate-400">
                {LEVELS[a.autonomy_level]}{a.max_auto_notional ? ` (${fmtNum(a.max_auto_notional)})` : ""}
                {!a.enabled && <span className="text-red-400">disabled</span>}
                <ChevronRight size={12} />
              </span>
            </button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function AgentDetail({ name, onDone }: { name: string; onDone: () => void }) {
  const { data, error } = useLoad<TradingControlsState>(tradingApi.controls, []);
  const current: AgentAutonomy | undefined = data?.autonomy.find(a => a.agent_name === name);
  const [level, setLevel] = useState<number | null>(null);
  const [cap, setCap] = useState("");
  const [why, setWhy] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const lv = level ?? current?.autonomy_level ?? 0;

  const save = async () => {
    setErr(null);
    try {
      await tradingApi.setAutonomy(name, lv, lv === 2 ? Number(cap || current?.max_auto_notional || 0) || null : null, why);
      onDone();
    } catch (e) { setErr(String((e as Error).message)); }
  };

  if (error) return <ErrorLine error={error} />;
  return (
    <Card title={`Autonomy for ${name}`}>
      <div className="text-xs font-mono text-slate-400">
        Current: {current ? `${LEVELS[current.autonomy_level]} · set by ${current.changed_by}, ${fmtTime(current.changed_at)}` : "not configured (L0 advisory)"}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {[0, 1, 2, 3].map(l => (
          <button key={l} onClick={() => setLevel(l)} aria-pressed={lv === l}
            className={clsx("px-3 py-1.5 rounded-lg text-xs font-mono border",
              lv === l ? "border-brand-500/40 text-brand-300 bg-brand-500/10" : "border-slate-700 text-slate-400 hover:text-slate-200")}>
            {LEVELS[l]}
          </button>
        ))}
        {lv === 2 && (
          <input value={cap} onChange={e => setCap(e.target.value)} placeholder={String(current?.max_auto_notional ?? "max auto notional")}
            aria-label="Max auto notional"
            className="w-40 px-2 py-1.5 rounded bg-slate-800 border border-slate-700 text-xs text-slate-200 font-mono" />
        )}
        <input value={why} onChange={e => setWhy(e.target.value)} placeholder="Why do you change it?" aria-label="Reason"
          className="min-w-[14rem] flex-1 px-2 py-1.5 rounded bg-slate-800 border border-slate-700 text-xs text-slate-200" />
        <button onClick={save} disabled={why.trim().length < 3} className="px-3 py-1.5 rounded-lg text-xs font-mono border border-brand-500/40 text-brand-300 hover:bg-brand-500/10 disabled:opacity-40">Save</button>
      </div>
      <ErrorLine error={err} />
    </Card>
  );
}

