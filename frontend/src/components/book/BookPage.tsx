import OpenInWorkspace from "@/components/workspace/OpenInWorkspace";
import { Term } from "@/components/info/Info";
import { useState } from "react";
import { Link } from "react-router-dom";
import clsx from "clsx";
import ErrorBoundary from "@/components/ErrorBoundary";
import OrderTicket from "@/components/OrderTicket";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { expiryName, occName, parseOcc, positionUrl, signed, usd } from "@/components/options/query";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi, type Book, type BookPosition } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { RiskHead } from "./RiskHead";

export const pct = (v: number, d = 1) => `${v < 0 ? "−" : ""}${Math.abs(100 * v).toFixed(d)}%`;
const share = (v: number | null) => (v == null ? "Not known" : pct(v));
const tone = (v: number) => (v > 0 ? "text-emerald-400" : v < 0 ? "text-red-400" : "text-slate-300");
/** What a person calls it: "650 put, 12 Feb 27" or the symbol. */
export const label = (symbol: string) => { const o = parseOcc(symbol); return o ? `${o.underlying} ${occName(o)}, ${expiryName(o.expiry)}` : symbol; };
const count = (p: BookPosition) => `${signed(p.quantity, Number.isInteger(p.quantity) ? 0 : 4)} ${p.kind === "option" ? (Math.abs(p.quantity) === 1 ? "contract" : "contracts") : p.kind === "crypto" ? "" : p.kind === "event" ? "contracts" : Math.abs(p.quantity) === 1 ? "share" : "shares"}`.trim();

const LIMITS: Record<Book["limits"][number]["id"], { name: string; says: (b: Book) => string }> = {
  drawdown: { name: "Loss from the highest value", says: () => "At the limit, trading stops by itself." },
  day: { name: "Loss today", says: () => "At the limit, trading stops by itself." },
  var: { name: "Loss on a bad day", says: b => (b.var == null ? "Not known, see below." : `About ${usd(b.var)} on the worst day in ${Math.round(1 / (1 - b.confidence))}. It can be more.${b.charge > 1 ? ` Raised by ${Math.round(100 * (b.charge - 1))}% because past figures were too low.` : ""}`) },
  scenario: { name: "Largest loss in a sudden move", says: b => b.risk ? `${usd(b.risk.worst.loss)}: ${b.risk.worst.what.replace(/-(?=\d)/g, "−")}.` : b.positions.length ? "Not known, see below." : "Nothing is held." },
  correlation: { name: "If holdings stop moving as usual", says: b => b.risk ? `${usd(b.risk.failing[0])} if all fall together, ${usd(b.risk.failing[1])} if hedges stop working.` : b.positions.length ? "Not known, see below." : "Nothing is held." },
  vega: { name: "If volatility changes by one point", says: b => b.risk ? `${usd(b.risk.weighted_vega, 2)}, measured in points of 3-month volatility.` : b.positions.length ? "Not known, see below." : "Nothing is held." },
  options: { name: "All options go wrong", says: b => b.risk ? b.risk.option_loss == null ? "Not known: an option has no price." : `The most the options can lose by their expiry: ${usd(b.risk.option_loss)}.` : b.positions.length ? "Not known, see below." : "Nothing is held." },
  gross: { name: "Size of all holdings", says: b => `${usd(b.gross)} in all; ${usd(b.net)} after setting sold against bought.` },
};

const PRICED: Partial<Record<Book["limits"][number]["id"], string>> = { var: "var", gross: "gross" };
function Limits({ b }: { b: Book }) {
  const plan = usePolling(tradingApi.plan, 300_000).data;
  return (
    <ul className="grid gap-x-10 gap-y-5 sm:grid-cols-2">{b.limits.map(l => {
      const used = l.used == null ? null : l.used / l.limit, near = used != null && used >= 0.8;
      return (
        <li key={l.id} className="text-sm">
          <div className="flex items-baseline justify-between gap-3"><h3 className="font-medium text-slate-100"><Term>{LIMITS[l.id].name}</Term></h3>
            <span className="tabular-nums text-slate-100">{share(l.used)} <span className="text-slate-400">of {pct(l.limit, l.limit < 0.01 ? 1 : 0)}</span></span></div>
          <div className="mt-1.5 h-1.5 rounded bg-slate-700" role="img" aria-label={used == null ? "Not known" : `${Math.round(100 * used)}% of the limit is used`}>
            {used != null && <div className={clsx("h-1.5 rounded", used >= 1 ? "bg-red-500" : near ? "bg-amber-400" : "bg-brand-500")} style={{ width: `${100 * Math.min(used, 1)}%` }} />}</div>
          <p className="mt-1 text-xs text-slate-400">{near && <span className="text-amber-300">{used! >= 1 ? "Over the limit. " : "Close to the limit. "}</span>}{LIMITS[l.id].says(b)}{(() => { const x = plan?.limits.find(y => y.limit === PRICED[l.id]); return x && x.a_year > 0 ? <> One tenth looser, the agents expect {usd(x.a_year)} more a year; information only.</> : null; })()}</p>
        </li>);
    })}</ul>
  );
}

const th = "px-2 py-1.5 text-right font-normal", first = "px-2 py-1.5 text-left font-normal", td = "px-2 py-2 text-right tabular-nums";

/** Invest, Holdings: what I own. Protect, Risk: the same holdings by what they can cost. One holding opens on the right. */
export default function BookPage({ section }: { section: "holdings" | "risk" }) {
  const { levels, go } = useDrillDown(section);
  const { data: b, error, refresh } = usePolling(tradingApi.book, 30_000);
  const id = levels[0], risk = section === "risk";
  useCrumbLabel(id ? sectionUrl(section, id) : null, id ? label(id) : null);
  if (error && !b) return <Failed what="The holdings could not be read" error={error} />;
  if (!b) return <Loading />;
  const one = b.positions.find(p => p.symbol === id);
  const list = (
    <div className="text-sm">
      {risk && <RiskHead view="now" />}
      <div className="mb-5 flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        {!risk && <h1 className="text-xl font-semibold text-slate-100">Holdings</h1>}
        <span className="text-slate-300">{b.worth == null ? <span className="text-amber-300">The value of the account is not known now, so no new risk is taken.</span>
          : <>Worth <b className="font-medium tabular-nums text-slate-100">{usd(b.worth, 2)}</b>, of which <span className="tabular-nums">{usd(b.cash, 2)}</span> is cash</>}</span>
      </div>
      {b.stopped && <p role="status" className="mb-5 rounded-lg border border-amber-500/40 px-3 py-2 text-amber-300">Trading is off: {b.stopped}. <Link className="underline" to="/protect/switch">Trading switch</Link></p>}
      {risk && <section aria-label="Limits" className="mb-8"><Limits b={b} />
        <p className="mt-4"><Link className="text-brand-400 hover:underline" to="/protect/limits">Change the limits</Link></p></section>}
      {b.unknown.length > 0 && <div role="status" className="mb-5 text-amber-300">The risk of these cannot be measured:<ul className="list-disc pl-5">{b.unknown.map(u => <li key={u}>{u.replace(/^[^:]+/, label)}</li>)}</ul></div>}
      {risk && Object.entries(b.names).filter(([, v]) => v > b.largest_name).map(([u, v]) => <p key={u} role="status" className="mb-3 text-amber-300">Everything on {u} together moves like {pct(v)} of the account. Above {pct(b.largest_name, 0)}, no order that adds to it passes.</p>)}
      {!b.positions.length ? <p className="text-slate-300">Nothing is held. <Link className="text-brand-400 hover:underline" to={sectionUrl("assets")}>Find something to buy</Link></p> : (
        <div className="overflow-x-auto"><table className="w-full">
          <thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th scope="col" className={first}>Holding</th><th scope="col" className={th}><Term>Value</Term></th><th scope="col" className={th}><Term>Of account</Term></th>
            {risk ? <><th scope="col" className={th}><Term>Moves like</Term></th><th scope="col" className={`${th} hidden sm:table-cell`}><Term>If its price halves</Term></th></> : <><th scope="col" className={`${th} hidden sm:table-cell`}><Term>Price</Term></th><th scope="col" className={th}><Term>Gain</Term></th></>}</tr></thead>
          <tbody>{b.positions.map((p, i) => { const x = b.extremes[p.underlying], again = b.positions.findIndex(o => o.underlying === p.underlying) !== i;
            return (
              <tr key={p.symbol} onClick={() => go(p.symbol)} className={clsx("cursor-pointer border-b border-slate-800 hover:bg-slate-900", p.symbol === id && "bg-slate-800")}>
                <td className="px-2 py-2"><button aria-current={p.symbol === id} className="text-left font-medium text-slate-100 hover:underline">{label(p.symbol)}</button><div className="text-xs text-slate-400">{count(p)}</div></td>
                <td className={`${td} text-slate-100`}>{usd(p.value)}</td>
                <td className={`${td} text-slate-300`}>{share(p.share)}</td>
                {risk ? <><td className={`${td} text-slate-300`}>{p.moves_like == null ? (p.kind === "event" ? "" : "Not known") : usd(p.moves_like)}</td>
                  <td className={clsx(td, "hidden sm:table-cell", !again && x?.pnl_half != null && tone(x.pnl_half))}>{again ? <span className="text-slate-400">with {p.underlying} above</span> : x?.pnl_half == null ? "" : usd(x.pnl_half)}</td></>
                  : <><td className={`${td} hidden text-slate-300 sm:table-cell`}>{p.price.toFixed(2)}</td><td className={clsx(td, tone(p.gain))}>{usd(p.gain, 2)}</td></>}
              </tr>); })}</tbody></table></div>)}
      {risk && b.positions.length > 0 && <p className="mt-2 text-xs text-slate-400">"Moves like" is the amount of the stock itself that would gain and lose the same on a small move. "If its price halves" is the result at expiry of everything held on that name.</p>}
    </div>
  );
  return <Split list={list} title={id ? label(id) : undefined} onClose={() => go()} open={id && (one
    ? <ErrorBoundary name="This holding"><Holding key={id} p={one} b={b} done={refresh} /></ErrorBoundary> : <p className="text-sm text-slate-300">This is not held now.</p>)} />;
}

function Holding({ p, b, done }: { p: BookPosition; b: Book; done: () => void }) {
  const [close, setClose] = useState(false);
  const x = b.extremes[p.underlying], beside = b.positions.filter(o => o.underlying === p.underlying && o.symbol !== p.symbol), all = b.names[p.underlying];
  const legs = b.positions.filter(o => o.kind === "option" && o.underlying === p.underlying && parseOcc(o.symbol)?.expiry === parseOcc(p.symbol)?.expiry);
  const opened = p.opened_at && new Date(p.opened_at).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  const rows: [string, React.ReactNode][] = [
    ["Held", count(p)], ["Paid", `${p.entry.toFixed(2)} each${opened ? `, ${opened}` : ""}`],
    ["Price now", <>{p.price.toFixed(2)}{p.marked_at && <span className="text-slate-400">, {new Date(p.marked_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}</span>}</>],
    ["Value", usd(p.value, 2)], ["Gain", <span className={tone(p.gain)}>{usd(p.gain, 2)}</span>],
    ["Share of the account", share(p.share)],
    ...(all != null ? [[`${p.underlying} in all moves like`, <><span className={all > b.largest_name ? "text-amber-300" : undefined}>{pct(all)}</span><span className="text-slate-400"> of the account; {pct(b.largest_name, 0)} is allowed for new orders</span></>] as [string, React.ReactNode]] : []),
    ...(p.sessions != null ? [["Trading days left", p.sessions < 0 ? "Expired" : p.sessions] as [string, React.ReactNode]] : []),
    ...(p.moves_like != null && p.kind === "option" ? [["Moves like", `${usd(p.moves_like)} of ${p.underlying}`] as [string, React.ReactNode]] : []),
    ...(p.greeks ? ([["Delta", signed(p.greeks.delta, 1)], ["Gamma", signed(p.greeks.gamma, 2)], ["Theta", `${usd(p.greeks.theta, 2)} a day`], ["Vega", `${usd(p.greeks.vega, 2)} per point of volatility`]] as [string, React.ReactNode][]) : []),
    ...(p.sector ? [["Sector", p.sector] as [string, React.ReactNode]] : []),
  ];
  return (
    <div className="space-y-6 text-sm">
      {p.name && <p className="-mt-3 text-slate-300">{p.name}</p>}
      {p.why && <p role="status" className="text-amber-300">Its risk cannot be measured: {p.why}.{p.cautious && ` A careful value is $${p.cautious.price.toFixed(2)} a share, from the tail of the quoted puts below ${p.cautious.from}. It is a guide only.`}</p>}
      <dl>{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="text-slate-400"><Term>{k}</Term></dt><dd className="text-right tabular-nums text-slate-100">{v}</dd></div>)}</dl>
      {x && <section><h3 className="mb-1 font-medium text-slate-100">If {p.underlying} moves far{beside.length > 0 && ", with everything held on it"}</h3>
        <dl>{([["Its price halves", x.pnl_half], ["Its price doubles", x.pnl_double]] as const).map(([k, v]) => <div key={k} className="flex justify-between border-b border-slate-800 py-2"><dt className="text-slate-400"><Term>{k}</Term></dt>
          <dd className={clsx("tabular-nums", v != null && tone(v))}>{v == null ? "Not known" : usd(v)}</dd></div>)}</dl>
        {x.up < 0 && <p className="mt-2 text-amber-300">The loss has no limit when the price rises: you would owe {Math.abs(x.up).toLocaleString()} shares.</p>}</section>}
      {beside.length > 0 && <p className="text-slate-300">Also held on {p.underlying}: {beside.map((o, i) => <span key={o.symbol}>{i > 0 && "; "}<Link className="text-brand-400 hover:underline" to={encodeURIComponent(o.symbol)} relative="path">{count(o)} {label(o.symbol)}</Link></span>)}</p>}
      <div className="flex flex-wrap gap-2">
        {p.kind === "option" ? <><Link className={act} to={positionUrl(legs.map(l => ({ symbol: l.symbol, quantity: -l.quantity })))}>{legs.length > 1 ? "Close all of this expiry" : "Close it"}</Link>
          <Link className={act} to={sectionUrl("options", p.underlying, "hedge")}>Hedge</Link></>
          : p.kind === "event" ? <Link className={act} to={sectionUrl("dreamdex", "positions")}>Event contracts</Link>
          : <><button className={act} onClick={() => setClose(true)}>{p.quantity > 0 ? "Sell" : "Buy back"}</button><Link className={act} to={sectionUrl("assets", p.symbol)}>Chart and figures</Link></>}
        {p.kind !== "event" && <OpenInWorkspace symbol={p.underlying} text="Open in workspace" className={act} />}
        {p.kind === "option" && <OpenInWorkspace symbol={label(p.symbol)} contracts={[p.symbol]} text="Greeks over time" className={act} />}
        <Link className={act} to={`${sectionUrl("orders", "all")}?symbol=${encodeURIComponent(p.symbol)}`}>Its orders</Link>
      </div>
      {close && <OrderTicket of={{ symbol: p.symbol, side: p.quantity > 0 ? "sell" : "buy", quantity: Math.abs(p.quantity) }} onClose={() => setClose(false)} onSent={done} />}
    </div>
  );
}
const act = "rounded-lg border border-slate-600 px-3 py-2 text-sm text-slate-100 hover:bg-slate-800";
