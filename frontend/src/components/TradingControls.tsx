/**
 * Trading Controls — the operator's view of the single pre-trade gate.
 *
 * Each subview is a place in the menu (lib/nav.ts): approvals under Invest; limits, order checks, large
 * moves and the trading switch under Protect; signals under Research; agents and preferences under Settings.
 * Opening an item keeps its list on the left: /invest/approvals/<id>, /research/signals/<name>, ...
 */
import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import clsx from "clsx";
import { AlertOctagon, CheckCircle2, ChevronRight, KeyRound, RefreshCw, ShieldCheck, XCircle } from "lucide-react";
import {
  tradingAdminKey, tradingApi,
  type AgentAutonomy, type CalibrationReport, type ExpiryReport, type OwnerSetting, type PositionExtremes, type DecisionReplay, type PromotionDecision, type StrategySummary, type TradingControlsState, type TradingOrder, type TradingOrderHistory,
} from "@/lib/api";
import { useCrumbLabel, useDrillDown, useSubview } from "@/hooks/useDrillDown";
import { sectionUrl } from "@/lib/nav";

const SUBS = ["overview", "approvals", "orders", "strategies", "limits", "settings", "extremes", "agents"] as const;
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
        {sub === "approvals" && <Split open={!!entity}
          list={<OrderList load={tradingApi.approvals} empty="No orders are waiting for approval." onOpen={open} openId={entity} />}
          detail={entity && <OrderDetail key={entity} coid={entity} base="approvals" />} />}
        {sub === "orders" && <Split open={!!entity} list={<OrderAudit onOpen={open} openId={entity} />}
          detail={entity && <OrderDetail key={entity} coid={entity} base="orders" />} />}
        {sub === "strategies" && <Split open={!!entity} list={<Strategies onOpen={open} openId={entity} />}
          detail={entity && <StrategyDetail key={entity} name={entity} />} />}
        {sub === "agents" && <Split open={!!entity} list={<Agents onOpen={open} openId={entity} />}
          detail={entity && <AgentDetail key={entity} name={entity} onDone={() => go("agents")} />} />}
        {sub === "overview" && <Split list={<Overview onOpen={(s) => go(s)} />} />}
        {sub === "limits" && <Split list={<Limits />} />}
        {sub === "settings" && <Split list={<Settings />} />}
        {sub === "extremes" && <Split list={<Extremes />} />}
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

export function AdminKeyBox() {
  const [key, setKey] = useState(tradingAdminKey.get());
  const [editing, setEditing] = useState(false);
  return (
    <div className="ml-auto flex items-center gap-2 text-[11px] font-mono">
      <KeyRound size={12} className={key ? "text-emerald-400" : "text-slate-500"} />
      {editing ? (
        <>
          <input type="password" autoFocus value={key} onChange={e => setKey(e.target.value)} placeholder="admin key"
            aria-label="Admin key"
            className="w-40 px-2 py-1 rounded bg-slate-800 border border-slate-700 text-slate-200" />
          <button className="px-2 py-1 rounded border border-slate-700 text-slate-300 hover:bg-slate-800"
            onClick={() => { tradingAdminKey.set(key); setEditing(false); }}>Save</button>
        </>
      ) : (
        <button className="text-slate-400 hover:text-slate-200" onClick={() => setEditing(true)}>
          {key ? "admin key set (this session)" : "set admin key to make changes"}
        </button>
      )}
    </div>
  );
}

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
      await tradingApi.setKillSwitch(!ks.on, ks.on ? undefined : reason);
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
            {!ks.on && (
              <input value={reason} onChange={e => setReason(e.target.value)} placeholder="reason (required to halt)"
                aria-label="Halt reason"
                className="w-full px-2 py-1.5 rounded bg-slate-800 border border-slate-700 text-xs text-slate-200 font-mono" />
            )}
            <button onClick={toggle} disabled={busy || (!ks.on && !reason.trim())}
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
const STATES = ["", "proposed", "advisory", "pending_approval", "accepted", "submitted", "partially_filled", "filled",
  "unknown", "risk_rejected", "declined", "expired", "cancelled", "broker_rejected", "submit_failed"];

function OrderAudit({ onOpen, openId }: { onOpen: (coid: string) => void; openId?: string }) {
  const [state, setState] = useState("");
  return (
    <div className="space-y-3">
      <label className="flex items-center gap-2 text-xs font-mono text-slate-400">
        State
        <select value={state} onChange={e => setState(e.target.value)}
          className="px-2 py-1 rounded bg-slate-800 border border-slate-700 text-slate-200">
          {STATES.map(s => <option key={s} value={s}>{s || "all"}</option>)}
        </select>
      </label>
      <OrderList key={state} load={() => tradingApi.orders(state || undefined)} empty="No orders." onOpen={onOpen} openId={openId} />
    </div>
  );
}

function OrderList({ load, empty, onOpen, openId }: { load: () => Promise<TradingOrder[]>; empty: string; onOpen: (coid: string) => void; openId?: string }) {
  const { data, error, loading } = useLoad<TradingOrder[]>(load, []);
  if (loading) return <div className="text-xs text-slate-500 animate-pulse">Loading…</div>;
  if (error) return <ErrorLine error={error} />;
  if (!data?.length) return <div className="text-xs text-slate-500 font-mono">{empty}</div>;
  if (openId) return <NarrowList openId={openId} onOpen={onOpen} rows={data.map(o => ({
    id: o.client_order_id, title: `${o.side} ${fmtNum(o.quantity)} ${o.symbol}`, meta: <><StateBadge state={o.state} />{fmtTime(o.created_at)}</> }))} />;
  return (
    <table className="w-full text-xs font-mono">
      <thead className="text-slate-500 text-left">
        <tr><th className="py-1">Order</th><th>Agent</th><th>Symbol</th><th>Side</th><th className="text-right">Qty</th><th>State</th><th>Created</th><th /></tr>
      </thead>
      <tbody className="divide-y divide-slate-800">
        {data.map(o => (
          <tr key={o.client_order_id} onClick={() => onOpen(o.client_order_id)} tabIndex={0}
            onKeyDown={e => { if (e.key === "Enter") onOpen(o.client_order_id); }}
            className="cursor-pointer hover:bg-slate-800/60 text-slate-300">
            <td className="py-1.5 text-slate-400">{o.client_order_id}</td>
            <td>{o.agent_name}</td><td>{o.symbol}</td><td>{o.side}</td>
            <td className="text-right">{fmtNum(o.quantity)}</td>
            <td><StateBadge state={o.state} /></td>
            <td className="text-slate-500">{fmtTime(o.created_at)}</td>
            <td><ChevronRight size={12} className="text-slate-600" /></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// ── One order ───────────────────────────────────────────────────────────────

function OrderDetail({ coid, base }: { coid: string; base: "approvals" | "orders" }) {
  const { data, error, loading, reload } = useLoad<TradingOrderHistory>(() => tradingApi.order(coid), [coid]);
  const o = data?.order;
  useCrumbLabel(sectionUrl("controls", base, coid), o ? `${o.side} ${fmtNum(o.quantity)} ${o.symbol}` : null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [replays, setReplays] = useState<Record<number, DecisionReplay | string>>({});

  const act = async (fn: typeof tradingApi.approve) => {
    setBusy(true); setErr(null);
    try { await fn(coid, note || undefined); reload(); } catch (e) { setErr(String((e as Error).message)); } finally { setBusy(false); }
  };
  const replay = (id: number) =>
    tradingApi.replay(id).then(r => setReplays(p => ({ ...p, [id]: r })))
      .catch(e => setReplays(p => ({ ...p, [id]: String(e.message ?? e) })));

  if (loading) return <div className="text-xs text-slate-500 animate-pulse">Loading…</div>;
  if (error || !data || !o) return <ErrorLine error={error ?? "order not found"} />;

  return (
    <div className="space-y-4" data-testid="order-detail">
      <Card title="Order">
        <dl className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs font-mono">
          {([
            ["Client order id", o.client_order_id], ["State", <StateBadge key="s" state={o.state} />],
            ["Agent", o.agent_name], ["Cycle", o.cycle_id ?? "—"],
            ["Instrument", `${o.symbol} (${o.asset_class})`], ["Side / qty", `${o.side} ${fmtNum(o.quantity)}`],
            ["Type", o.order_type + (o.limit_price ? ` @ ${fmtNum(o.limit_price)}` : "")], ["Venue / mode", `${o.venue} / ${o.mode}`],
            ["Filled", `${fmtNum(o.filled_qty)} @ ${fmtNum(o.avg_fill_price)}`], ["Fees", fmtNum(o.fees)],
            ["Broker id", o.broker_order_id ?? "—"], ["Reason", o.reason ?? "—"],
          ] as [string, ReactNode][]).map(([k, v]) => (
            <div key={k}><dt className="text-slate-500">{k}</dt><dd className="text-slate-200 break-all">{v}</dd></div>
          ))}
        </dl>
        {o.state === "pending_approval" && (
          <div className="flex items-center gap-2 pt-2 border-t border-slate-800">
            <input value={note} onChange={e => setNote(e.target.value)} placeholder="note (optional)" aria-label="Approval note"
              className="flex-1 px-2 py-1.5 rounded bg-slate-800 border border-slate-700 text-xs text-slate-200 font-mono" />
            <button disabled={busy} onClick={() => act(tradingApi.approve)}
              className="flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-mono border border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/10 disabled:opacity-40">
              <CheckCircle2 size={12} /> Approve (re-runs the gate)
            </button>
            <button disabled={busy} onClick={() => act(tradingApi.decline)}
              className="flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-mono border border-red-500/40 text-red-300 hover:bg-red-500/10 disabled:opacity-40">
              <XCircle size={12} /> Decline
            </button>
          </div>
        )}
        <ErrorLine error={err} />
      </Card>

      {o.payload?.rationale && (
        <Card title="Why this order (agency)">
          <p className="text-xs font-mono text-slate-300 leading-relaxed">{o.payload.rationale}</p>
          {o.payload.components && o.payload.components.length > 0 && (
            <table className="w-full text-xs font-mono">
              <thead className="text-slate-500 text-left">
                <tr><th className="py-1">Source</th><th className="text-right">Score</th><th className="text-right">Weight (IC)</th>
                  <th className="text-right">n_eff</th><th>Status</th></tr>
              </thead>
              <tbody>{o.payload.components.map(c => (
                <tr key={c.source} className="text-slate-300">
                  <td className="py-0.5">{c.source}</td><td className="text-right">{c.score.toFixed(2)}</td>
                  <td className="text-right">{c.weight.toFixed(3)}</td><td className="text-right">{c.n_eff.toFixed(0)}</td>
                  <td>{c.status}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
          <div className="text-[10px] font-mono text-slate-500">
            Confidence {pct(o.payload.confidence)} · P(win) {fmtNum(o.payload.win_prob)} · agreement {fmtNum(o.payload.agreement)} · {fmtNum(o.payload.evidence?.n)} independent past bets
          </div>
        </Card>
      )}

      <Card title="Risk decisions (Rust gate)">
        {data.risk_decisions.length === 0 ? <div className="text-xs text-slate-500 font-mono">None.</div> : (
          <ul className="space-y-2">
            {data.risk_decisions.map(d => {
              const r = replays[d.id];
              return (
                <li key={d.id} className="text-xs font-mono">
                  <div className="flex items-center gap-2">
                    {d.approved ? <CheckCircle2 size={12} className="text-emerald-400" /> : <XCircle size={12} className="text-red-400" />}
                    <span className="text-slate-300">#{d.id} {d.approved ? "approved" : "rejected"}</span>
                    <span className="text-slate-500 truncate">{d.reason}</span>
                    <span className="text-slate-600">{d.engine_version} · {fmtTime(d.created_at)}</span>
                    <button onClick={() => replay(d.id)} className="ml-auto px-2 py-0.5 rounded border border-slate-700 text-slate-400 hover:text-slate-200">Replay</button>
                  </div>
                  {typeof r === "string" && <ErrorLine error={r} />}
                  {r && typeof r !== "string" && (
                    <div className="mt-1 ml-5 space-y-0.5">
                      <div className={r.identical ? "text-emerald-400" : "text-red-400"}>
                        {r.identical ? "Replay identical: the decision is reproducible." : "Replay differs from the recorded decision."}
                      </div>
                      {r.replayed.checks.map(c => (
                        <div key={c.name} className={c.passed ? "text-slate-500" : "text-red-300"}>
                          {c.passed ? "✓" : "✗"} {c.name}: {c.detail}
                        </div>
                      ))}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="State history">
          <ol className="space-y-1 text-xs font-mono">
            {data.events.map(e => (
              <li key={e.id} className="flex gap-2">
                <span className="text-slate-500 w-40 shrink-0">{fmtTime(e.created_at)}</span>
                <span className="text-slate-400">{e.from_state ?? "∅"}</span><span className="text-slate-600">→</span>
                <StateBadge state={e.to_state} />
              </li>
            ))}
          </ol>
        </Card>
        <Card title="Fills">
          {data.fills.length === 0 ? <div className="text-xs text-slate-500 font-mono">No fills.</div> : (
            <table className="w-full text-xs font-mono">
              <thead className="text-slate-500 text-left"><tr><th>Fill</th><th className="text-right">Qty</th><th className="text-right">Price</th><th className="text-right">Fee</th><th>Time</th></tr></thead>
              <tbody>{data.fills.map(f => (
                <tr key={f.id} className="text-slate-300"><td>{f.fill_id}</td><td className="text-right">{fmtNum(f.quantity)}</td>
                  <td className="text-right">{fmtNum(f.price)}</td><td className="text-right">{fmtNum(f.fee)}</td><td className="text-slate-500">{fmtTime(f.filled_at)}</td></tr>
              ))}</tbody>
            </table>
          )}
        </Card>
      </div>
    </div>
  );
}

// ── Limits ──────────────────────────────────────────────────────────────────

function Limits() {
  const { data, error, reload } = useLoad<TradingControlsState>(tradingApi.controls, []);
  const [edit, setEdit] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const [why, setWhy] = useState("");
  if (error) return <ErrorLine error={error} />;
  if (!data) return <div className="text-xs text-slate-500 animate-pulse">Loading…</div>;
  const numeric = Object.entries(data.risk_limits).filter(([, v]) => typeof v === "number");

  const save = async () => {
    setErr(null);
    // The server stores the override set as given (it replaces, not merges), so
    // send the existing overrides with the edits on top; otherwise saving one
    // limit would silently drop every other override.
    const overrides: Record<string, unknown> = { ...data.risk_limit_overrides };
    for (const [k, v] of Object.entries(edit)) {
      const n = Number(v);
      if (v.trim() === "" || !Number.isFinite(n)) { setErr(`${k}: not a number`); return; }
      if (k in data.risk_limit_overrides || n !== data.risk_limits[k]) overrides[k] = n;
    }
    try { await tradingApi.setLimits(overrides, why); setEdit({}); setWhy(""); reload(); } catch (e) { setErr(String((e as Error).message)); }
  };

  return (
    <Card title="Effective risk limits (engine defaults + overrides)"
      action={Object.keys(edit).length > 0 && (
        <div className="flex gap-2">
          <input aria-label="Reason for the change" value={why} onChange={e => setWhy(e.target.value)} placeholder="reason (required)"
            className="w-56 px-2 py-1 rounded bg-slate-800 border border-slate-700 text-xs text-slate-200" />
          <button onClick={save} disabled={why.trim().length < 3}
            className="px-3 py-1 rounded-lg text-xs font-mono border border-brand-500/40 text-brand-300 hover:bg-brand-500/10 disabled:opacity-40">
            Save {Object.keys(edit).length} change(s)
          </button>
        </div>
      )}>
      <ErrorLine error={err} />
      <table className="w-full text-xs font-mono">
        <thead className="text-slate-500 text-left"><tr><th className="py-1">Limit</th><th className="text-right">Value</th><th>Source</th></tr></thead>
        <tbody className="divide-y divide-slate-800">
          {numeric.map(([k, v]) => (
            <tr key={k} className="text-slate-300">
              <td className="py-1">{k}</td>
              <td className="text-right">
                <input aria-label={k} value={edit[k] ?? String(v)} onChange={e => setEdit(p => ({ ...p, [k]: e.target.value }))}
                  className="w-32 text-right px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-200" />
              </td>
              <td className={k in data.risk_limit_overrides ? "text-amber-300 pl-3" : "text-slate-500 pl-3"}>
                {k in data.risk_limit_overrides ? "override" : "default"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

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
        <thead className="text-slate-500 text-left"><tr><th className="py-1">Setting</th><th>Value</th><th>Default</th><th>Last change</th><th /></tr></thead>
        <tbody className="divide-y divide-slate-800">
          {data.map(s => (
            <tr key={s.name} className="text-slate-300 align-top">
              <td className="py-1.5">{s.title}{!s.in_use && <div className="text-[10px] text-slate-500">stored, not used until step {s.from_step}</div>}</td>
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

function Extremes() {
  const ex = useLoad<PositionExtremes>(tradingApi.extremes, []);
  const due = useLoad<ExpiryReport>(tradingApi.expiry, []);
  const names = Object.entries(ex.data?.underlyings ?? {});
  return (
    <div className="space-y-4">
      <Card title="After a very large move: shares held, and profit or loss at expiry">
        <ErrorLine error={ex.error} />
        {ex.data && names.length === 0 && <div className="text-xs text-slate-500 font-mono">No positions.</div>}
        {names.length > 0 && (
          <table className="w-full text-xs font-mono">
            <thead className="text-slate-500 text-left"><tr><th className="py-1">Name</th><th className="text-right">Shares if far up</th><th className="text-right">Shares if far down</th>
              <th className="text-right">Price halves</th><th className="text-right">Price doubles</th></tr></thead>
            <tbody className="divide-y divide-slate-800">
              {names.map(([n, e]) => (
                <tr key={n} className="text-slate-300">
                  <td className="py-1">{n}</td>
                  <td className={clsx("text-right", e.up < 0 && "text-red-400")}>{fmtNum(e.up)}{e.up < 0 && " (unlimited loss)"}</td>
                  <td className="text-right">{fmtNum(e.down)}</td>
                  <td className="text-right">{fmtNum(e.pnl_half)}</td>
                  <td className="text-right">{fmtNum(e.pnl_double)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card title="Option contracts by expiry and strike">
        {ex.data && ex.data.options.length === 0 && <div className="text-xs text-slate-500 font-mono">No options held.</div>}
        {ex.data && ex.data.options.length > 0 && (
          <table className="w-full text-xs font-mono">
            <thead className="text-slate-500 text-left"><tr><th className="py-1">Contract</th><th>Expiry</th><th className="text-right">Sessions left</th>
              <th className="text-right">Strike</th><th className="text-right">Strike, in standard deviations</th><th className="text-right">Contracts</th></tr></thead>
            <tbody className="divide-y divide-slate-800">
              {[...ex.data.options].sort((a, b) => a.sessions - b.sessions || a.strike - b.strike).map(o => (
                <tr key={o.symbol} className="text-slate-300">
                  <td className="py-1">{o.symbol}</td><td>{o.expiry}</td>
                  <td className="text-right">{o.sessions < 0 ? "expired" : o.sessions}</td>
                  <td className="text-right">{fmtNum(o.strike)}</td>
                  <td className="text-right">{o.strike_in_sd == null ? "unknown" : o.strike_in_sd.toFixed(1)}</td>
                  <td className="text-right">{fmtNum(o.contracts)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card title="Short options in their last week">
        <ErrorLine error={due.error} />
        {due.data && !due.data.alerts.length && !due.data.awaiting.length && <div className="text-xs text-slate-500 font-mono">None.</div>}
        <ul className="space-y-1 text-xs font-mono text-slate-300">
          {due.data?.alerts.map(a => (
            <li key={a.symbol}>{a.symbol}: {a.sessions} session(s) left; an ordinary day can cost {a.day_loss_share == null ? "an unknown share" : pct(a.day_loss_share)} of the premium left.</li>
          ))}
          {due.data?.proposals.map(p => (
            <li key={`${p.underlying}${p.expiry}`} className="text-amber-300">
              Consider closing {p.legs.map(l => `${l.side} ${l.quantity} ${l.symbol}`).join(", ")}: {p.reason}.
            </li>
          ))}
          {due.data?.awaiting.map(a => (
            <li key={a.symbol} className="text-amber-300">{a.symbol} has expired: up to {fmtNum(a.possible_shares)} {a.underlying} shares may arrive.</li>
          ))}
        </ul>
      </Card>
    </div>
  );
}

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
  const [err, setErr] = useState<string | null>(null);
  const lv = level ?? current?.autonomy_level ?? 0;

  const save = async () => {
    setErr(null);
    try {
      await tradingApi.setAutonomy(name, lv, lv === 2 ? Number(cap || current?.max_auto_notional || 0) || null : null);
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
        <button onClick={save} className="px-3 py-1.5 rounded-lg text-xs font-mono border border-brand-500/40 text-brand-300 hover:bg-brand-500/10">Save</button>
      </div>
      <ErrorLine error={err} />
    </Card>
  );
}

// ── Strategies (agency) ─────────────────────────────────────────────────────

const pct = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(1)}%`);

function StatusBadge({ status }: { status: string }) {
  const color = status === "live" ? "text-emerald-400 border-emerald-500/30"
    : status === "paper" ? "text-brand-300 border-brand-500/30" : "text-slate-400 border-slate-600";
  return <span className={clsx("px-1.5 py-0.5 rounded border text-[10px] font-mono", color)}>{status}</span>;
}

function Strategies({ onOpen, openId }: { onOpen: (name: string) => void; openId?: string }) {
  const st = useLoad<StrategySummary[]>(tradingApi.strategies, []);
  const cal = useLoad<CalibrationReport>(tradingApi.calibration, []);
  if (openId) return <NarrowList openId={openId} onOpen={onOpen} rows={(st.data ?? []).filter(s => s.strategy !== "ensemble").map(s => ({
    id: s.strategy, title: s.strategy, meta: `${s.status}, chance of skill ${pct(s.skill.prob_positive)}` }))} />;
  return (
    <div className="space-y-4">
      <Card title="Signal sources: measured skill and deflated Sharpe">
        <ErrorLine error={st.error} />
        {st.data && st.data.length === 0 && <div className="text-xs text-slate-500 font-mono">No scored forecasts yet.</div>}
        {st.data && st.data.length > 0 && (
          <table className="w-full text-xs font-mono">
            <thead className="text-slate-500 text-left">
              <tr><th className="py-1">Source</th><th>Status</th><th className="text-right">Obs</th><th className="text-right">IC (post)</th>
                <th className="text-right">P(skill)</th><th className="text-right">Weight</th><th className="text-right">Sharpe</th><th className="text-right">PSR</th>
                <th className="text-right">DSR</th><th /></tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {st.data.map(s => (
                <tr key={s.strategy} tabIndex={0} onClick={() => s.strategy !== "ensemble" && onOpen(s.strategy)}
                  onKeyDown={e => { if (e.key === "Enter" && s.strategy !== "ensemble") onOpen(s.strategy); }}
                  className={clsx("text-slate-300", s.strategy !== "ensemble" && "cursor-pointer hover:bg-slate-800/60")}>
                  <td className="py-1.5">{s.strategy}</td>
                  <td>{s.status === "n/a" ? <span className="text-slate-600">—</span> : <StatusBadge status={s.status} />}</td>
                  <td className="text-right">{s.observations}</td>
                  <td className="text-right">{s.skill.ic_post.toFixed(3)}</td>
                  <td className="text-right">{pct(s.skill.prob_positive)}</td>
                  <td className="text-right">{s.skill.weight.toFixed(3)}</td>
                  <td className="text-right">{s.sharpe == null ? "—" : s.sharpe.toFixed(3)}</td>
                  <td className="text-right">{pct(s.psr)}</td>
                  <td className="text-right">{pct(s.dsr)}</td>
                  <td>{s.strategy !== "ensemble" && <ChevronRight size={12} className="text-slate-600" />}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {st.data && st.data[0] && (
          <div className="text-[10px] font-mono text-slate-500">
            Obs counts independent holding periods. A source has weight 0 until P(skill) reaches 95%. Deflated over {st.data[0].n_trials} trial(s): every source ever scored plus every logged hypothesis test.
          </div>
        )}
      </Card>
      <Card title="Calibration of sizing probabilities (ensemble)">
        <ErrorLine error={cal.error} />
        {cal.data && cal.data.report.n === 0 && <div className="text-xs text-slate-500 font-mono">No resolved ensemble bets yet. Nothing is traded until a source has proven an edge.</div>}
        {cal.data && cal.data.report.n > 0 && (
          <div className="space-y-2 text-xs font-mono">
            <div className="text-slate-300">
              Brier {fmtNum(cal.data.report.brier)} = reliability {fmtNum(cal.data.report.reliability)} − resolution {fmtNum(cal.data.report.resolution)} + uncertainty {fmtNum(cal.data.report.uncertainty)} · ECE {fmtNum(cal.data.report.ece)} · n {cal.data.report.n}
            </div>
            <table className="w-full">
              <thead className="text-slate-500 text-left"><tr><th>Forecast bin</th><th className="text-right">n</th><th className="text-right">Mean P(win)</th><th className="text-right">Observed</th></tr></thead>
              <tbody>{cal.data.report.bins?.map(b => (
                <tr key={b.lo} className="text-slate-300"><td>{b.lo.toFixed(1)}–{b.hi.toFixed(1)}</td><td className="text-right">{b.n}</td>
                  <td className="text-right">{pct(b.mean_forecast)}</td><td className="text-right">{pct(b.observed)}</td></tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

function StrategyDetail({ name }: { name: string }) {
  const st = useLoad<StrategySummary[]>(tradingApi.strategies, [name]);
  const s = st.data?.find(x => x.strategy === name);
  const [decision, setDecision] = useState<PromotionDecision | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const order = ["shadow", "paper", "live"] as const;

  const request = async (to: typeof order[number]) => {
    setBusy(true); setErr(null); setDecision(null);
    try { setDecision(await tradingApi.promote(name, to)); st.reload(); }
    catch (e) { setErr(String((e as Error).message)); }
    finally { setBusy(false); }
  };

  if (st.error) return <ErrorLine error={st.error} />;
  if (!st.data) return <div className="text-xs text-slate-500 animate-pulse">Loading…</div>;
  if (!s) return <ErrorLine error={`no scored forecasts for ${name}`} />;
  const idx = order.indexOf(s.status as typeof order[number]);

  return (
    <div className="space-y-4">
      <Card title={`Strategy ${name}`}>
        <dl className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs font-mono">
          {([
            ["Status", <StatusBadge key="s" status={s.status} />], ["Independent bets", s.observations],
            ["IC (sample)", s.skill.ic_hat.toFixed(3)], ["IC (posterior)", `${s.skill.ic_post.toFixed(3)} ± ${Number.isFinite(s.skill.se) ? s.skill.se.toFixed(3) : "∞"}`],
            ["Effective n", s.skill.n_eff.toFixed(1)], ["P(skill)", pct(s.skill.prob_positive)], ["Sharpe / forecast", s.sharpe == null ? "—" : s.sharpe.toFixed(3)],
            ["PSR (SR > 0)", pct(s.psr)], ["Deflated Sharpe", pct(s.dsr)],
            ["Min track record", s.min_track_record == null ? "—" : s.min_track_record.toFixed(0)], ["Trials deflated over", s.n_trials],
          ] as [string, ReactNode][]).map(([k, v]) => (
            <div key={k}><dt className="text-slate-500">{k}</dt><dd className="text-slate-200">{v}</dd></div>
          ))}
        </dl>
        <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-800">
          {idx < 2 && (
            <button disabled={busy} onClick={() => request(order[idx + 1])}
              className="px-3 py-1.5 rounded-lg text-xs font-mono border border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/10 disabled:opacity-40">
              Request promotion to {order[idx + 1]}
            </button>
          )}
          {idx > 0 && (
            <button disabled={busy} onClick={() => request(order[idx - 1])}
              className="px-3 py-1.5 rounded-lg text-xs font-mono border border-amber-500/40 text-amber-300 hover:bg-amber-500/10 disabled:opacity-40">
              Demote to {order[idx - 1]}
            </button>
          )}
          <span className="text-[10px] font-mono text-slate-500">Promotion is decided by the engine (PSR / DSR, purged folds, track-record length); demotion always passes.</span>
        </div>
        <ErrorLine error={err} />
      </Card>
      {decision && (
        <Card title={`Decision #${decision.decision_id}: ${decision.approved ? "approved" : "rejected"}`}>
          <div className={clsx("text-xs font-mono", decision.approved ? "text-emerald-400" : "text-red-400")}>{decision.reason}</div>
          <ul className="space-y-0.5 text-xs font-mono">
            {decision.checks.map(c => (
              <li key={c.name} className={c.passed ? "text-slate-400" : "text-red-300"}>
                {c.passed ? "✓" : "✗"} {c.name}: {c.detail} (value {fmtNum(c.value)}, limit {fmtNum(c.limit)})
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
