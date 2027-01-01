import { Term } from "@/components/info/Info";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import clsx from "clsx";
import ErrorBoundary from "@/components/ErrorBoundary";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { expiryName, positionUrl, signed, usd } from "@/components/options/query";
import { parts } from "@/components/workspace/ChartView";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi, type Book, type BookRisk, type GridCell, type RiskRecord } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import BookPage, { label, pct } from "./BookPage";
import { CauseView } from "./CauseView";
import { FloorView } from "./FloorView";
import { PlanView } from "./PlanView";
import { RiskHead } from "./RiskHead";
import { tail } from "@/components/results/PerformancePage";

const { lin, T, INK, DIM, FOOT } = parts;
const th = "px-2 py-1.5 text-right font-normal", first = "px-2 py-1.5 text-left font-normal", td = "px-2 py-2 text-right tabular-nums";
const link = "text-brand-400 hover:underline";
const date = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const loss = (v: number) => usd(Math.abs(v) < 0.5 ? 0 : -v);
const say = (what: string) => what.replace(/-(?=\d)/g, "−");
const near0 = (v: number) => (Math.abs(v) < 0.05 ? 0 : v);
const tone = (profit: number) => (profit > 0.5 ? "text-emerald-400" : profit < -0.5 ? "text-red-400" : "text-slate-300");

/** Protect, Risk: how much can I lose? Now, after a large move, on options, and whether the figure was right before. */
export default function RiskPage() {
  const { levels } = useDrillDown("risk");
  if (levels[0] === "causes") return <CauseView />;
  if (levels[0] === "moves") return <Moves />;
  if (levels[0] === "options") return <Options />;
  if (levels[0] === "insurance") return <FloorView />;
  if (levels[0] === "tails") return <Large />;
  if (levels[0] === "plan") return <PlanView />;
  if (levels[0] === "record") return <Record />;
  return <BookPage section="risk" />;
}

/** Why there is nothing to show, or null. */
function Missing({ b }: { b: Book }) {
  if (!b.positions.length) return <p className="text-sm text-slate-300">Nothing is held, so nothing can be lost. <Link className={link} to={sectionUrl("assets")}>Find something to buy</Link></p>;
  if (b.risk) return null;
  return <div role="status" className="text-sm text-amber-300">The risk cannot be measured now:<ul className="list-disc pl-5">{b.unknown.map(u => <li key={u}>{u.replace(/^[^:]+/, label)}</li>)}</ul></div>;
}

// ── Large moves ──────────────────────────────────────────────────────────────

const rowName = (c: GridCell) => c.move.pct !== undefined ? `${c.move.pct > 0 ? "+" : "−"}${Math.round(Math.abs(100 * c.move.pct))}%`
  : !c.move.sd ? "No change" : `${c.move.sd > 0 ? "+" : "−"}${Math.abs(c.move.sd)} usual ${Math.abs(c.move.sd) === 1 ? "day" : "days"}`;
const place = (c: GridCell) => c.move.pct !== undefined ? Math.sign(c.move.pct) * 10 : c.move.sd ?? 0;

function Grid({ r, worth }: { r: BookRisk; worth: number | null }) {
  const [days, setDays] = useState(1);
  const cells = r.grid.filter(([c]) => c.days === days);
  const rows = [...new Set(cells.map(([c]) => place(c)))].sort((a, b) => b - a), cols = [...new Set(cells.map(([c]) => c.points))].sort((a, b) => a - b);
  const most = Math.max(1, ...r.grid.map(([, l]) => Math.abs(l)));
  const at = (p: number, v: number) => cells.find(([c]) => place(c) === p && c.points === v)!;
  const worst = cells.reduce((a, x) => (x[1] > a[1] ? x : a), cells[0]);
  return (
    <section aria-labelledby="together">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
        <h2 id="together" className="font-medium text-slate-100"><Term>If everything moves together</Term></h2>
        <div className="flex gap-1" role="group" aria-label="When">{([[0, "At once"], [1, "One day later"]] as const).map(([d, n]) => <button key={d} aria-pressed={days === d} onClick={() => setDays(d)}
          className={clsx("min-h-[36px] rounded px-3 text-sm", days === d ? "bg-slate-700 text-slate-100" : "text-slate-300 hover:bg-slate-800")}>{n}</button>)}</div>
      </div>
      <div className="overflow-x-auto"><table className="w-full min-w-[30rem] border-separate border-spacing-[2px] text-sm">
        <thead className="text-xs text-slate-400"><tr><th scope="col" className={first}><Term>Price</Term></th>{cols.map(v => <th key={v} scope="col" className={th}>{v === 0 ? "Volatility unchanged" : `${v > 0 ? "+" : "−"}${Math.abs(v)} points`}</th>)}</tr></thead>
        <tbody>{rows.map(p => <tr key={p}><th scope="row" className="whitespace-nowrap px-2 py-1.5 text-left font-normal text-slate-300">{rowName(at(p, cols[0])[0])}</th>
          {cols.map(v => { const x = at(p, v), worstOne = x === worst && x[1] > 0.5;
            return <td key={v} className={clsx("rounded px-2 py-1.5 text-right tabular-nums text-slate-100", worstOne && "outline outline-2 outline-red-400")} title={worth ? `${pct(-x[1] / worth, 2)} of the account` : undefined}
              style={{ background: `color-mix(in oklab, ${x[1] > 0 ? "var(--chart-5)" : "var(--chart-1)"} ${Math.round(45 * Math.sqrt(Math.min(1, Math.abs(x[1]) / most)))}%, transparent)` }}>{loss(x[1])}</td>; })}</tr>)}</tbody></table></div>
      <p className="mt-2 max-w-3xl text-xs text-slate-400">A usual day is one standard deviation of each name's own daily move. Points are for volatility 30 days ahead; shorter options move more, longer ones less. The outlined cell is the worst. Every option is priced again in each cell.</p>
    </section>
  );
}

function Moves() {
  const { levels, go } = useDrillDown("risk");
  const { data: b, error } = usePolling(tradingApi.book, 30_000);
  const id = levels[1];
  if (error && !b) return <Failed what="The holdings could not be read" error={error} />;
  if (!b) return <Loading />;
  const r = b.risk, names = r ? Object.entries(r.alone).sort((x, y) => y[1].loss - x[1].loss) : [];
  const list = (
    <div className="space-y-8 text-sm"><RiskHead view="moves" />
      {r ? <><Grid r={r} worth={b.worth} />
        <section aria-labelledby="alone"><h2 id="alone" className="mb-1 font-medium text-slate-100"><Term>If one name moves alone</Term></h2>
          <p className="mb-2 text-slate-300">Tested for 20% either way; a single company also for 30% and for losing half its price.</p>
          <table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className={first}>Name</th><th scope="col" className={first}><Term>Its worst case</Term></th><th scope="col" className={th}>Result</th><th scope="col" className={th}><Term>Of account</Term></th></tr></thead>
            <tbody>{names.map(([u, w]) => <tr key={u} onClick={() => go("moves", u)} className={clsx("cursor-pointer border-b border-slate-800 hover:bg-slate-900", u === id && "bg-slate-800")}>
              <td className="px-2 py-2"><button aria-current={u === id} className="font-medium text-slate-100 hover:underline">{u}</button></td><td className="px-2 py-2 text-slate-300">{w.loss > 0.5 ? say(w.what.replace(`${u} `, "")) : "No loss in any case"}</td>
              <td className={clsx(td, tone(-w.loss))}>{loss(w.loss)}</td><td className={`${td} text-slate-300`}>{b.worth ? pct(w.loss / b.worth) : "Not known"}</td></tr>)}</tbody></table></section></> : <Missing b={b} />}
    </div>);
  return <Split list={list} title={id} onClose={() => go("moves")} open={id && r && (r.alone[id] ? <ErrorBoundary name="This name"><Name u={id} b={b} r={r} /></ErrorBoundary> : <p className="text-sm text-slate-300">Nothing is held on {id} now.</p>)} />;
}

function Facts({ rows }: { rows: [string, React.ReactNode][] }) {
  return <dl>{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="text-slate-400"><Term>{k}</Term></dt><dd className="text-right tabular-nums text-slate-100">{v}</dd></div>)}</dl>;
}

function Name({ u, b, r }: { u: string; b: Book; r: BookRisk }) {
  const x = b.extremes[u], held = b.positions.filter(p => p.underlying === u);
  const shares = (n: number) => `${n.toLocaleString()} shares`;
  return (
    <div className="space-y-6 text-sm">
      <Facts rows={[["Its worst case on the grid", <span className={tone(-r.alone[u].loss)}>{loss(r.alone[u].loss)}</span>], ["When", say(r.alone[u].what)], ["A usual day", `${pct(r.daily_vol[u], 2)} either way`],
        ...(b.names[u] != null ? [["Moves like", `${pct(b.names[u])} of the account`] as [string, React.ReactNode]] : [])]} />
      {x && <section><h3 className="mb-1 font-medium text-slate-100">Held to the end of the options</h3>
        <Facts rows={[["Its price halves", x.pnl_half == null ? "Not known" : <span className={tone(x.pnl_half)}>{usd(x.pnl_half)}</span>], ["Its price doubles", x.pnl_double == null ? "Not known" : <span className={tone(x.pnl_double)}>{usd(x.pnl_double)}</span>],
          ["Left after a very large rise", shares(x.up)], ["Left after a very large fall", shares(x.down)]]} />
        {x.up < 0 && <p className="mt-2 text-amber-300">The loss has no limit when the price rises.</p>}</section>}
      <section><h3 className="mb-1 font-medium text-slate-100">What is held</h3>
        <ul>{held.map(p => <li key={p.symbol} className="flex justify-between border-b border-slate-800 py-2"><Link className={link} to={sectionUrl("risk", p.symbol)}>{label(p.symbol)}</Link><span className="tabular-nums text-slate-300">{signed(p.quantity, Number.isInteger(p.quantity) ? 0 : 4)}</span></li>)}</ul></section>
      {r.stability[u] && <Link className={`${link} inline-block`} to={sectionUrl("risk", "options", u)}>How its options change with time and volatility</Link>}
    </div>);
}

// ── Options ──────────────────────────────────────────────────────────────────

const BUCKETS = ["Up to 30 days", "30 to 60", "60 to 90", "90 to 180", "180 to 365", "Over a year"];

function Options() {
  const { levels, go } = useDrillDown("risk");
  const { data: b, error } = usePolling(tradingApi.book, 30_000);
  const { data: due, error: dueError } = usePolling(tradingApi.expiry, 60_000);
  const id = levels[1];
  if (error && !b) return <Failed what="The holdings could not be read" error={error} />;
  if (!b) return <Loading />;
  const r = b.risk, held = b.positions.filter(p => p.kind === "option").sort((x, y) => (x.sessions ?? 0) - (y.sessions ?? 0));
  const most = Math.max(1e-9, ...(r?.vega_buckets ?? []).map(Math.abs));
  const decide = due ? due.proposals.length + due.assignments.length + due.awaiting.length + due.alerts.length : 0;
  const list = (
    <div className="space-y-8 text-sm"><RiskHead view="options" />
      {dueError && !due && <p role="alert" className="text-red-400">What is close to expiry could not be read: {dueError}</p>}
      {decide > 0 && due && <section aria-labelledby="decide"><h2 id="decide" className="mb-1 font-medium text-slate-100">For you to decide</h2><ul>
        {due.proposals.map(p => <li key={p.underlying + p.expiry} className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 py-2.5"><span className="text-amber-300">{p.underlying}, {expiryName(p.expiry)}: a sold option {p.reason}.</span>
          <Link className="rounded-lg border border-slate-600 px-3 py-2 text-slate-100 hover:bg-slate-800" to={positionUrl(p.legs.map(l => ({ symbol: l.symbol, quantity: l.side === "buy" ? l.quantity : -l.quantity })))}>Look at closing it</Link></li>)}
        {due.assignments.map(a => <li key={`as${a.symbol}`} className="border-b border-slate-800 py-2.5 text-amber-300">{a.unknown ? `${label(a.symbol)}: not known whether the buyer will take the shares before a dividend (${a.unknown}).`
          : `${label(a.symbol)}: the buyer may take the shares before ${date(a.ex_date!)}. You would owe the dividend, ${usd(a.owed ?? 0)}${a.announced ? "" : ", expected but not announced"}.`}</li>)}
        {due.awaiting.map(a => <li key={a.symbol} className="border-b border-slate-800 py-2.5 text-amber-300">{label(a.symbol)} has expired: {signed(a.possible_shares, 0)} {a.underlying} shares may arrive.</li>)}
        {due.alerts.map(a => <li key={a.symbol} className="border-b border-slate-800 py-2.5 text-slate-300">{label(a.symbol)}: {a.sessions} trading {a.sessions === 1 ? "day" : "days"} left. A usual day can cost {a.day_loss_share == null ? "a share that is not known" : pct(a.day_loss_share, 0)} of the premium still to be earned.</li>)}</ul></section>}
      {!held.length ? <p className="text-slate-300">No options are held. <Link className={link} to={sectionUrl("options")}>Look at options</Link></p> : !r ? <Missing b={b} /> : <>
        <Facts rows={[["The most all options can lose by expiry", r.option_loss == null ? "Not known" : usd(r.option_loss)],
          ["A simulated bad day, volatility moving too", r.simulated ? `${usd(Math.max(r.simulated.var, r.simulated.es))} ± ${usd(2 * r.simulated.var_se)}` : "Not known"],
          ["A usual day's change from volatility alone", usd(r.vega_risk, r.vega_risk < 100 ? 2 : 0)]]} />
        <section aria-labelledby="vega"><h2 id="vega" className="mb-1 font-medium text-slate-100"><Term>Vega by time to expiry</Term></h2><p className="mb-3 text-slate-300">What one point of volatility brings or costs in each part of the future. Short and long maturities do not move together, so they do not cancel.</p>
          <ul className="space-y-1.5">{r.vega_buckets.map((v, i) => <li key={BUCKETS[i]} className="grid grid-cols-[7.5rem_1fr_5rem] items-center gap-3"><span className="text-slate-300">{BUCKETS[i]}</span>
            <span className="relative h-3" aria-hidden="true"><span className="absolute left-1/2 top-[-2px] h-4 w-px bg-slate-500" />{Math.abs(v) > 0.005 && <span className={clsx("absolute h-3", v > 0 ? "left-1/2 rounded-r" : "right-1/2 rounded-l")} style={{ width: `${50 * Math.abs(v) / most}%`, minWidth: 2, background: v > 0 ? "var(--chart-1)" : "var(--chart-5)" }} />}</span>
            <span className="text-right tabular-nums text-slate-100">{usd(v, 2)}</span></li>)}</ul></section>
        <section aria-labelledby="names"><h2 id="names" className="mb-1 font-medium text-slate-100"><Term>By name</Term></h2>
          <table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className={first}>Name</th><th scope="col" className={th}>Extra result after a fall</th><th scope="col" className={th}><Term>After a rise</Term></th><th scope="col" className={th}>Hedge holds</th></tr></thead>
            <tbody>{Object.entries(r.stability).map(([u, s]) => { const g = r.gamma[u]?.[0] ?? [0, 0, 0, 0], opposite = g[1] * g[2] < 0;
              return <tr key={u} onClick={() => go("options", u)} className={clsx("cursor-pointer border-b border-slate-800 hover:bg-slate-900", u === id && "bg-slate-800")}><td className="px-2 py-2"><button aria-current={u === id} className="font-medium text-slate-100 hover:underline">{u}</button></td>
                <td className={clsx(td, tone(g[1]))}>{usd(g[1], 2)}</td><td className={clsx(td, tone(g[2]))}>{usd(g[2], 2)}</td><td className={`${td} text-slate-300`}>{s.flips ? "Not in high volatility" : opposite ? "On one side only" : "Yes"}</td></tr>; })}</tbody></table>
          <p className="mt-2 text-xs text-slate-400">Extra result: what a move of 1% brings beyond delta, with volatility moving as it usually does on such a day. Negative means each further move hurts more.</p></section>
        <section aria-labelledby="contracts"><h2 id="contracts" className="mb-1 font-medium text-slate-100"><Term>Contracts by expiry</Term></h2><ul>{held.map(p => <li key={p.symbol} className="flex justify-between gap-3 border-b border-slate-800 py-2"><Link className={link} to={sectionUrl("risk", p.symbol)}>{label(p.symbol)}</Link>
          <span className="tabular-nums text-slate-300">{signed(p.quantity, 0)}; {p.sessions == null ? "" : p.sessions < 0 ? "expired" : `${p.sessions} trading days left`}</span></li>)}</ul></section></>}
    </div>);
  return <Split list={list} title={id} onClose={() => go("options")} open={id && r && (r.stability[id] ? <ErrorBoundary name="This name"><Stability u={id} s={r.stability[id]} gamma={r.gamma[id]} /></ErrorBoundary> : <p className="text-sm text-slate-300">No options are held on {id} now.</p>)} />;
}

function Stability({ u, s, gamma }: { u: string; s: BookRisk["stability"][string]; gamma?: [number[], number] }) {
  const when = (d: number, last: boolean) => d === 0 ? "Now" : d === 1 ? "Tomorrow" : last ? "After the next expiry" : `In ${Math.round(d)} days`;
  return (
    <div className="space-y-6 text-sm">
      <section><h3 className="mb-1 font-medium text-slate-100">Hedged today, then left alone</h3><p className="mb-2 text-slate-300">A hedge wears off as time passes, even when {u} does not move.</p>
        <table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className={first}>When</th><th scope="col" className={th}>Shares to trade to be hedged again</th><th scope="col" className={th}><Term>Worst result of a large move</Term></th></tr></thead>
          <tbody>{s.later.map(([d, delta, worst], i) => <tr key={d} className="border-b border-slate-800"><td className="px-2 py-2 text-slate-300">{when(d, i === s.later.length - 1)}</td><td className={`${td} text-slate-100`}>{signed(near0(-delta), 1)}</td><td className={clsx(td, tone(-worst))}>{loss(worst)}</td></tr>)}</tbody></table></section>
      <section><h3 className="mb-1 font-medium text-slate-100">If volatility changes</h3>
        <Facts rows={[["Delta after 5 points less", `${signed(s.delta_vol[0], 1)} shares`], ["Delta after 5 points more", `${signed(s.delta_vol[1], 1)} shares`], ["Vega now", usd(s.vega, 2)], ["Vega after 50 points more", usd(s.vega_far, 2)]]} />
        {s.flips && <p className="mt-2 text-amber-300">The position changes sides when volatility is very high: what gains from it now would lose from it then.</p>}</section>
      {gamma && <section><h3 className="mb-1 font-medium text-slate-100"><Term>Extra result of a 1% move</Term></h3>
        <Facts rows={[["After a fall of two usual days", usd(gamma[0][0], 2)], ["After a fall of one", usd(gamma[0][1], 2)], ["After a rise of one", usd(gamma[0][2], 2)], ["After a rise of two", usd(gamma[0][3], 2)], ["As usually reported", usd(gamma[1], 2)]]} /></section>}
      <Link className={`${link} inline-block`} to={sectionUrl("options", u, "hedge")}>Hedge {u}</Link>
    </div>);
}

// ── Track record ─────────────────────────────────────────────────────────────

const VERDICT: Record<RiskRecord["score"]["verdict"], string> = {
  short: "Not enough days to judge: a year of trading days is needed.", ok: "The figure holds so far. One year cannot prove it.",
  watch: "Losses beat the figure more often than they should. Keep an eye on it.", bad: "The figure was too low. New orders are charged half as much risk again until you close the case.",
};

function Chart({ rows, at, pick }: { rows: RiskRecord["rows"]; at: number; pick: (i: number) => void }) {
  const box = useRef<HTMLDivElement>(null), [w, setW] = useState(0);
  useEffect(() => { const el = box.current!, ro = new ResizeObserver(() => setW(Math.floor(el.clientWidth))); ro.observe(el); return () => ro.disconnect(); }, []);
  const h = 220, n = rows.length, top = 1.1 * Math.max(...rows.flatMap(r => [r.var, r.es, Math.abs(r.loss ?? 0)])), x = lin(0, n, 0, w), y = lin(-top, top, h, 0), bar = Math.max(1, Math.min(20, w / n - 2));
  const line = rows.map((r, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(-r.var).toFixed(1)}H${x(i + 1).toFixed(1)}`).join("");
  return (
    <div ref={box} className="border border-slate-600 bg-[var(--chart-bg)]" style={{ height: h + FOOT + 2 }}>
      {w > 100 && <svg width={w} height={h + FOOT} role="img" aria-label="Result of each day against the loss expected on a bad day" style={{ touchAction: "pan-y" }}
        onPointerMove={e => pick(Math.max(0, Math.min(n - 1, Math.floor(((e.clientX - e.currentTarget.getBoundingClientRect().left) / w) * n))))}>
        <line x1={0} x2={w} y1={y(0)} y2={y(0)} stroke={DIM} />
        {rows.map((r, i) => { const v = -(r.loss ?? 0), broke = r.loss != null && r.loss > r.var;
          return r.loss != null && <rect key={r.session} x={x(i + 0.5) - bar / 2} width={bar} y={Math.min(y(0), y(v))} height={Math.max(1, Math.abs(y(v) - y(0)))} fill={broke ? "var(--chart-5)" : "var(--chart-1)"} opacity={i === at ? 1 : 0.8} />; })}
        <path d={line} fill="none" stroke={INK} strokeWidth={2} />
        {[0, n - 1].filter((v, i, a) => a.indexOf(v) === i).map(i => <T key={i} x={i ? w - 40 : 40} y={h + FOOT / 2 + 2} a="middle">{rows[i].session}</T>)}
      </svg>}
    </div>);
}

/** How heavy the tails are: of each holding, and of all of them together (plan TFR6). */
function Large() {
  const { data: d, error } = usePolling(tradingApi.tails, 300_000);
  if (error && !d) return <Failed what="The large days could not be read" error={error} />;
  if (!d) return <Loading />;
  const rows = [...(d.book && d.rows.length > 1 ? [d.book] : []), ...d.rows];
  const list = (
    <div className="space-y-6 text-sm"><RiskHead view="tails" />
      <p className="max-w-3xl text-slate-300">A few days make most of the risk. The lower the tail index, the worse the days that have not come yet; 3 is usual for shares, and a normal curve would have far more.</p>
      {!rows.length ? <p className="text-slate-300">{d.options ? "Only options are held. Their large days are under Large moves." : "No share or coin is held."}</p> : <div className="overflow-x-auto"><table className="w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className={first}>Holding</th>
        {["Days known", "Tail index of losses", "Tail index of gains", "Worst or best day", "Share of the largest day", "Bad days against the limit day", "Total return", "Without the best days", "Without the worst days"].map(h => <th key={h} scope="col" className={th}><Word>{h}</Word></th>)}</tr></thead>
        <tbody>{rows.map(r => <tr key={r.name} className="border-b border-slate-800 text-slate-200"><td className="px-2 py-2 text-slate-100">{r === d.book ? r.name : <Link className="hover:underline" to={sectionUrl("assets", r.name)}>{r.name}</Link>}</td>
          <td className={td}>{r.n}</td><td className={td}>{tail(r.falls)}</td><td className={td}>{tail(r.rises)}</td><td className={td}>{pct(r.largest_day)}</td><td className={td}>{pct(r.largest_day_share)}</td><td className={td}>{r.es_over_var.toFixed(2)}</td><td className={td}>{pct(r.total, 0)}</td><td className={td}>{pct(r.without_best, 0)}</td><td className={td}>{pct(r.without_worst, 0)}</td></tr>)}</tbody></table></div>}
      <p className="text-xs text-slate-400">Up to ten years of days. "3, assumed" stands where fewer than 40 large days are known.{d.options > 0 && " Options are not in it."}{d.lost.length > 0 && ` Too little is known of ${d.lost.join(", ")}.`}</p>
    </div>);
  return <Split list={list} onClose={() => undefined} />;
}
const Word = ({ children }: { children: string }) => <Term>{children}</Term>;

function Record() {
  const { data: d, error } = usePolling(tradingApi.riskRecord, 60_000);
  const [at, setAt] = useState<number | null>(null);
  useCrumbLabel(null, null);
  if (error && !d) return <Failed what="The track record could not be read" error={error} />;
  if (!d) return <Loading />;
  const s = d.score, i = Math.min(at ?? d.rows.length - 1, d.rows.length - 1), r = d.rows[i];
  const list = (
    <div className="space-y-6 text-sm"><RiskHead view="record" />
      <p className="max-w-3xl text-slate-300">Before each session the platform writes down how much the holdings could lose on a bad day, and afterwards what happened. Losses larger than the figure should come on about 1 day in 100.</p>
      {!r ? <p className="text-slate-300">Nothing is written down yet. The first figure comes after the next close, if something is held then.</p> : <>
        <p className={clsx("text-base", s.verdict === "bad" ? "text-red-400" : s.verdict === "watch" ? "text-amber-300" : "text-slate-100")} role="status">{VERDICT[s.verdict]} {d.case && <Link className={`${link} text-sm`} to={sectionUrl("cases", String(d.case))}>Open the case</Link>}</p>
        <div><p className="mb-2 flex flex-wrap gap-x-5 tabular-nums text-slate-200"><span>{date(r.session)}</span><span>Bad day: {loss(r.var)}</span><span>{r.loss == null ? "Result not known yet" : `Result: ${usd(-r.loss)}`}{r.traded ? ", with trades in between" : ""}</span></p>
          <Chart rows={d.rows} at={i} pick={setAt} />
          <p className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-slate-300"><span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: "var(--chart-1)" }} />Result of the day</span><span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: "var(--chart-5)" }} />Lost more than expected</span><span className="flex items-center gap-1.5"><span className="h-0.5 w-4" style={{ background: INK }} />Loss on a bad day</span></p></div>
        <Facts rows={[["Days scored", s.n], ["Losses larger than the figure, last 250 days", s.breaks], ...(d.not_scored ? [["Days without a known result", d.not_scored] as [string, React.ReactNode]] : []),
          ...(s.n >= 250 ? ([["How often (Kupiec, should be under 3.84)", s.coverage_lr.toFixed(2)], ["Whether they come in groups (Christoffersen, under 3.84)", s.cluster_lr.toFixed(2)], ["How large they are (Acerbi and Szekely, above −0.70)", s.z2.toFixed(2).replace("-", "−")]] as [string, React.ReactNode][]) : [])]} />
        <details><summary className="cursor-pointer text-slate-300">All days as a table</summary><table className="mt-2 w-full"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className={first}>Day</th><th scope="col" className={th}><Term>Loss on a bad day</Term></th><th scope="col" className={th}>Result</th></tr></thead>
          <tbody>{[...d.rows].reverse().map(x => <tr key={x.session} className="border-b border-slate-800"><td className="px-2 py-1.5 text-slate-300">{date(x.session)}</td><td className={`${td} text-slate-300`}>{loss(x.var)}</td><td className={clsx(td, x.loss != null && tone(-x.loss))}>{x.loss == null ? "Not known" : usd(-x.loss)}</td></tr>)}</tbody></table></details></>}
    </div>);
  return <Split list={list} onClose={() => undefined} />;
}
