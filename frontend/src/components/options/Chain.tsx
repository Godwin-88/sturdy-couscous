import { Term } from "@/components/info/Info";
import { useMemo, useRef, useEffect } from "react";
import clsx from "clsx";
import type { OptionContractRow } from "@/lib/api";
import { type Opt, signed, strikeName } from "./query";

const SETS = {
  quotes: { label: "Quotes", cols: ["iv", "delta"] },
  greeks: { label: "Greeks", cols: ["gamma", "theta", "vega"] },
  activity: { label: "Activity", cols: ["oi", "volume", "spread"] },
} as const;
type Col = (typeof SETS)[keyof typeof SETS]["cols"][number];
const COL: Record<Col, { label: string; what: string; show: (r: OptionContractRow) => string }> = {
  iv: { label: "IV", what: "Volatility per year that the midpoint of the quote implies", show: r => (r.implied_volatility ? `${(100 * r.implied_volatility).toFixed(1)}%` : "") },
  delta: { label: "Delta", what: "Change of the price when the underlying rises $1", show: r => (r.greeks?.delta != null ? r.greeks.delta.toFixed(2).replace("-", "−") : "") },
  gamma: { label: "Gamma", what: "Change of delta when the underlying rises $1", show: r => r.greeks?.gamma?.toFixed(4) ?? "" },
  theta: { label: "Theta", what: "Change of the price in one day", show: r => (r.greeks?.theta != null ? signed(r.greeks.theta, 3) : "") },
  vega: { label: "Vega", what: "Change of the price for one point more volatility", show: r => r.greeks?.vega?.toFixed(3) ?? "" },
  oi: { label: "Open", what: "Open contracts at the end of yesterday", show: r => r.open_interest?.toLocaleString("en-US") ?? "" },
  volume: { label: "Last size", what: "Contracts in the last trade", show: r => r.volume?.toLocaleString("en-US") ?? "" },
  spread: { label: "Spread", what: "Difference between bid and ask, of the midpoint", show: r => (r.spread_pct != null ? `${(100 * r.spread_pct).toFixed(0)}%` : "") },
};
const EACH_SIDE = 15;

/** Calls left, strikes in the middle, puts right. A click on a price adds a contract to the position. */
export function Chain({ q, rows, spot }: { q: Opt; rows: OptionContractRow[]; spot: number | null }) {
  const kind = (q.params.get("cols") ?? "quotes") as keyof typeof SETS, set = SETS[kind] ?? SETS.quotes;
  const all = q.params.get("strikes") === "all";
  const lines = useMemo(() => {
    const by = new Map<number, { strike: number; call?: OptionContractRow; put?: OptionContractRow }>();
    for (const r of rows) { const k = Number(r.strike_price), l = by.get(k) ?? { strike: k }; l[r.contract_type] = r; by.set(k, l); }
    return [...by.values()].sort((a, b) => a.strike - b.strike);
  }, [rows]);
  const above = spot ? lines.findIndex(l => l.strike >= spot) : -1;
  const shown = all || above < 0 ? lines : lines.filter((l, i) => Math.abs(i - above) <= EACH_SIDE || q.legs.some(x => x.symbol === l.call?.symbol || x.symbol === l.put?.symbol));
  const held = Object.fromEntries(q.legs.map(l => [l.symbol, l.quantity]));
  const here = useRef<HTMLTableRowElement>(null);
  useEffect(() => { here.current?.scrollIntoView({ block: "center" }); }, [rows.length > 0, all]);  // eslint-disable-line react-hooks/exhaustive-deps

  const price = (r: OptionContractRow | undefined, side: "bid" | "ask") => {
    const v = r?.[side], n = r ? held[r.symbol] ?? 0 : 0, mine = side === "bid" ? n < 0 : n > 0;
    if (!r || !v) return <td className="px-1 py-0.5 text-right text-slate-500">–</td>;
    const act = side === "bid" ? "Sell" : "Buy";
    return (
      <td className="px-0.5 py-0.5"><button disabled={!!r.problem || (!n && q.legs.length === 4)} title={r.problem ?? undefined} onClick={() => q.add(r.symbol, side === "bid" ? -1 : 1)}
        aria-label={`${act} the ${strikeName(Number(r.strike_price))} ${r.contract_type} at ${v.toFixed(2)}`}
        className={clsx("flex w-full items-center justify-end gap-1 rounded px-1.5 py-1 tabular-nums", mine ? "bg-brand-600 font-medium text-white" : r.problem ? "cursor-not-allowed text-slate-500" : "text-slate-100 hover:bg-slate-700")}>
        {mine && <span className="text-xs">{signed(n, 0)}</span>}{v.toFixed(2)}</button></td>);
  };
  // The column beside the prices always stays; the outer ones go first when it gets narrow.
  const hide = (i: number, side: "call" | "put") => {
    const out = side === "call" ? set.cols.length - 1 - i : i;
    return out === 0 ? "" : out === 2 && q.legs.length ? "hidden 2xl:table-cell" : "hidden sm:table-cell";
  };
  const figures = (r: OptionContractRow | undefined, side: "call" | "put") => (side === "call" ? set.cols : [...set.cols].reverse()).map((c, i) => (
    <td key={c} title={r?.problem ?? undefined} className={clsx("whitespace-nowrap px-2 py-0.5 text-right tabular-nums text-slate-300", hide(i, side))}>{r ? COL[c].show(r) || <span className="text-slate-500">–</span> : ""}</td>));
  const heads = (side: "call" | "put") => (side === "call" ? set.cols : [...set.cols].reverse()).map((c, i) => (
    <th key={c} scope="col" title={COL[c].what} className={clsx("px-2 py-1.5 text-right font-normal", hide(i, side))}><Term>{COL[c].label}</Term></th>));
  const quote = <><th scope="col" className="w-16 px-2 py-1.5 text-right font-normal"><Term>Bid</Term></th><th scope="col" className="w-16 px-2 py-1.5 text-right font-normal"><Term>Ask</Term></th></>;
  const bad = rows.filter(r => r.problem && (r.bid || r.ask)).length;

  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 pb-1 pt-2 text-xs text-slate-400">
        <span>Click an ask to buy, a bid to sell. Up to four contracts make one position.</span>
        {bad > 0 && <span title="A quote without a bid, or one that contradicts the quotes beside it, cannot be ordered. Point at it for the reason.">{bad} quotes failed our tests</span>}
        <span title="Alpaca's exact option quotes need its paid data plan. The free ones are good enough to practise with, not to judge a price to the cent.">On Alpaca's free plan these quotes are modified by Alpaca</span>
        <div role="tablist" aria-label="Columns" className="ml-auto flex">{(Object.keys(SETS) as (keyof typeof SETS)[]).map(k => (
          <button key={k} role="tab" aria-selected={set === SETS[k]} onClick={() => q.set({ cols: k === "quotes" ? null : k }, true)}
            className={clsx("border-b-2 px-2.5 py-1 text-sm", set === SETS[k] ? "border-brand-400 text-slate-100" : "border-transparent text-slate-400 hover:text-slate-200")}>{SETS[k].label}</button>))}</div>
      </div>
      <table className="w-full text-sm">
        <thead className="sticky top-0 z-10 bg-slate-950 text-xs text-slate-400 shadow-[inset_0_-1px_0] shadow-slate-600">
          <tr>{set.cols.map((c, i) => <td key={c} className={hide(i, "call")} />)}<th colSpan={2} scope="colgroup" className="pt-1.5 text-center font-medium text-slate-200">Calls</th>
            <td /><th colSpan={2} scope="colgroup" className="pt-1.5 text-center font-medium text-slate-200">Puts</th>{set.cols.map((c, i) => <td key={c} className={hide(i, "put")} />)}</tr>
          <tr>{heads("call")}{quote}<th scope="col" className="px-2 py-1.5 text-center font-normal"><Term>Strike</Term></th>{quote}{heads("put")}</tr></thead>
        <tbody>{shown.map(l => {
          const at = lines[above] === l;
          return (
            <tr key={l.strike} ref={at ? here : undefined} className={clsx("border-b border-slate-800", at && "shadow-[inset_0_2px_0] shadow-brand-400")}>
              {figures(l.call, "call")}{price(l.call, "bid")}{price(l.call, "ask")}
              <th scope="row" className={clsx("bg-slate-900 px-2 text-center font-medium tabular-nums text-slate-100", at && "shadow-[inset_0_2px_0] shadow-brand-400")}>{strikeName(l.strike)}{at && spot && <span className="sr-only">, first strike above the price of {spot}</span>}</th>
              {price(l.put, "bid")}{price(l.put, "ask")}{figures(l.put, "put")}
            </tr>); })}</tbody>
      </table>
      {shown.length < lines.length || all ? <div className="p-3 text-center"><button onClick={() => q.set({ strikes: all ? null : "all" }, true)} className="text-sm text-brand-400 hover:underline">{all ? "Only strikes near the price" : `Show all ${lines.length} strikes`}</button></div> : null}
    </div>
  );
}
