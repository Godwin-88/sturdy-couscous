import OpenInWorkspace from "@/components/workspace/OpenInWorkspace";
import { useState } from "react";
import { Term } from "@/components/info/Info";
import { usePolling } from "@/hooks/usePolling";
import { optionsApi } from "@/lib/api";
import { button, expiryName, occName, type Opt, parseOcc, primary, signed, usd } from "./query";

const n = (v: number | null | undefined, d: number) => (v == null ? "Not known" : signed(v, d));

/** What is held on this name, how it moves, and the share trade that takes its direction out. */
export function Hedge({ q }: { q: Opt }) {
  const { data, error, refresh } = usePolling(() => optionsApi.hedge.state(q.name!), 30_000, [q.name]);
  const [ask, setAsk] = useState(false), [busy, setBusy] = useState(false), [said, setSaid] = useState<{ ok: boolean; text: string }>();
  if (error && !data) return <p role="alert" className="p-4 text-sm text-red-400">Not known: {error}</p>;
  if (!data) return <p className="p-4 text-sm text-slate-300">Reading the broker…</p>;
  const h = data.hedge_state, held = h.positions.filter(p => p.underlying === q.name), line = h.hedges?.find(x => x.symbol === q.name), order = h.proposal;
  const total = (k: "delta" | "gamma" | "theta" | "vega") => (held.some(p => p[k] == null) ? null : held.reduce((a, p) => a + p[k]!, 0));
  const send = async () => {
    setBusy(true);
    try { const r = await optionsApi.hedge.rebalance(q.name!, true); setSaid({ ok: r.status === "executed", text: r.status === "executed" ? "Sent." : r.message ?? r.status.replace(/_/g, " ") }); refresh(); }
    catch (e) { setSaid({ ok: false, text: (e as Error).message }); } finally { setBusy(false); setAsk(false); }
  };
  if (!held.length) return <p className="p-4 text-sm text-slate-300">You hold nothing on {q.name}. Build a position from the chain, and its risk and hedge appear here.</p>;
  return (
    <div className="space-y-5 px-4 py-3 text-sm">
      <table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className="px-2 py-1.5 text-left font-normal">Held</th>{["Delta", "Gamma", "Theta", "Vega"].map(x => <th key={x} scope="col" className="px-2 text-right font-normal">{x}</th>)}</tr></thead>
        <tbody>{held.map(p => { const o = parseOcc(p.symbol);
          return <tr key={p.symbol} className="border-b border-slate-800"><td className="px-2 py-2 text-slate-100">{signed(p.qty, 0)} {o ? `${occName(o)}, ${expiryName(o.expiry)}` : "shares"}{o && <OpenInWorkspace symbol={occName(o)} contracts={[p.symbol]} className="ml-1 align-middle text-slate-400 hover:text-slate-100" />}{p.problem && <span className="block text-xs text-amber-300">{p.problem}</span>}</td>
            <td className="px-2 text-right tabular-nums">{n(p.delta, 1)}</td><td className="px-2 text-right tabular-nums">{n(p.gamma, 2)}</td><td className="px-2 text-right tabular-nums">{n(p.theta, 1)}</td><td className="px-2 text-right tabular-nums">{n(p.vega, 1)}</td></tr>; })}
          <tr className="font-medium text-slate-100"><td className="px-2 py-2">Together</td><td className="px-2 text-right tabular-nums">{n(total("delta"), 1)}</td><td className="px-2 text-right tabular-nums">{n(total("gamma"), 2)}</td><td className="px-2 text-right tabular-nums">{n(total("theta"), 1)}</td><td className="px-2 text-right tabular-nums">{n(total("vega"), 1)}</td></tr></tbody></table>
      <div><h3 className="mb-1 font-medium text-slate-100">Hedge</h3>
        <p className="mb-1 text-slate-400"><Term>Hedge band</Term>: <span className="tabular-nums text-slate-100">{line?.band == null ? "Not known" : `${line.band.toFixed(0)} shares`}</span>{line?.bands && <span>; {line.bands[0].toFixed(0)} if you accept more risk, {line.bands[2].toFixed(0)} if less</span>}</p>
        <p className="text-slate-300">{line?.net_delta == null ? `No hedge can be worked out: ${line?.reason ?? h.reason}.` : order ? `It moves like ${signed(line.net_delta, 0)} shares. ${order.side === "buy" ? "Buying" : "Selling"} ${order.qty} shares brings it back to the edge of the band. That costs about ${usd(line.cost ?? 0, 2)} and takes ${usd(line.risk_removed ?? 0)} of ordinary daily risk away.` : `It moves like ${signed(line.net_delta, 0)} shares. ${line.reason.replace(/^./, c => c.toUpperCase())}.`}</p>
        {line?.skew && <p className="mt-1 text-slate-400">{line.skew.on ? "The delta allows for volatility that moves with the price." : `Plain delta: ${line.skew.why}.`}</p>}
        {order && (ask ? <div className="mt-2 flex gap-2"><button className={primary} disabled={busy} onClick={() => void send()}>{busy ? "Sending…" : `${order.side === "buy" ? "Buy" : "Sell"} ${order.qty} ${order.symbol}`}</button><button className={button} onClick={() => setAsk(false)}>Not now</button></div>
          : <button className={`${button} mt-2`} onClick={() => setAsk(true)}>Hedge it</button>)}
        {said && <p role={said.ok ? "status" : "alert"} className={`mt-2 ${said.ok ? "text-emerald-400" : "text-red-400"}`}>{said.ok ? "" : "Not sent: "}{said.text}</p>}</div>
    </div>
  );
}
