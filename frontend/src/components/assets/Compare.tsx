import OpenInWorkspace from "@/components/workspace/OpenInWorkspace";
import ChartInfo from "@/components/workspace/ChartInfo";
import { Term } from "@/components/info/Info";
import { useEffect, useMemo, useState } from "react";
import clsx from "clsx";
import ChartView, { hue } from "@/components/workspace/ChartView";
import { assetsApi, type Asset, type Comparison } from "@/lib/api";
import type { Drawn } from "@/lib/charts";
import { FIG, show } from "./query";

const PERIODS = [["6M", 183], ["1Y", 365], ["5Y", 1825]] as const;
const ROWS = ["month", "year", "volatility", "drawdown", "beta", "dollar_volume"] as const;

/** Two to six names on the days they share: growth of 100, figures, and how they move together. */
export function Compare({ symbols }: { symbols: string[] }) {
  const [days, setDays] = useState(365);
  const [got, setGot] = useState<{ key: string; c?: Comparison; a?: Asset[]; error?: string }>();
  const [hover, setHover] = useState<string | null>(null);
  const shared = useMemo(() => ({ hover, setHover }), [hover]);
  const few = symbols.length < 2, many = symbols.length > 6, key = `${symbols.join()}|${days}`;
  useEffect(() => {
    if (few || many) return;
    let stop = false;
    Promise.all([assetsApi.compare(symbols, days), Promise.all(symbols.map(assetsApi.one))])
      .then(([c, a]) => { if (!stop) setGot({ key, c, a }); }, e => { if (!stop) setGot({ key, error: (e as Error).message }); });
    return () => { stop = true; };
  }, [key]);  // eslint-disable-line react-hooks/exhaustive-deps
  if (few || many) return <p className="text-sm text-slate-300">{few ? "Tick two to six names in the list to compare them." : `${symbols.length} names are chosen. Six is the most; untick some.`}</p>;
  if (!got) return <p className="text-sm text-slate-300">Loading the prices of {symbols.join(", ")}…</p>;
  const { c, a } = got;
  const drawn = c && { type: "compare", symbols: c.symbols, range: null, status: "ok", as_of: c.last, source: "", kind: "time", t: c.dates,
    panes: [{ title: "Growth of 100", unit: "", base: 100, series: c.symbols.map((name, i) => ({ name, i, y: c.growth[name] })) }] } as Drawn;
  return (
    <div className={clsx("space-y-6 text-sm text-slate-200", got.key !== key && "opacity-40")}>
      <div role="group" aria-label="Period" className="flex">{PERIODS.map(([l, d]) => <button key={l} aria-pressed={d === days} onClick={() => setDays(d)} className={clsx("border-b-2 px-2.5 py-1 text-xs", d === days ? "border-brand-400 text-slate-100" : "border-transparent text-slate-400 hover:text-slate-200")}>{l}</button>)}</div>
      {got.error && <p role="alert" className="text-red-400">{got.error}</p>}
      {c && a && drawn && <>
        <div><div className="mb-1 flex items-center gap-1.5"><h3 className="font-medium text-slate-100">Growth of 100, with dividends</h3><ChartInfo type="compare" title={`Compare: ${c.symbols.join(", ")}`} symbols={c.symbols.map(s => s.replace("/", "-"))} data={drawn} /></div>
          <div className="h-60 border border-slate-600 bg-[var(--chart-bg)]"><ChartView d={drawn} shared={shared} /></div>
          <p className="mt-1 text-xs text-slate-400">{c.first} to {c.last}, {c.days} days that all of them have</p></div>
        <div className="overflow-x-auto"><h3 className="mb-1 font-medium text-slate-100">Side by side</h3>
          <table className="w-full"><thead className="text-xs text-slate-400"><tr><td />{c.symbols.map((s, i) => <th key={s} scope="col" className="px-1.5 py-1 text-right font-normal"><span className="mr-1 inline-block h-0.5 w-3 align-middle" style={{ background: hue(i) }} aria-hidden />{s}<OpenInWorkspace symbol={s} className="ml-1 align-middle text-slate-400 hover:text-slate-100" /></th>)}</tr></thead>
            <tbody>{ROWS.map(r => <tr key={r} className="border-t border-slate-700"><th scope="row" title={FIG[r].what} className="py-1.5 text-left font-normal text-slate-400"><Term id={FIG[r].label}>{FIG[r].short}</Term></th>{a.map(x => <td key={x.symbol} className="px-1.5 text-right tabular-nums">{show(r, x[r]) || "–"}</td>)}</tr>)}</tbody></table></div>
        <div className="overflow-x-auto"><h3 className="mb-1 font-medium text-slate-100"><Term>How they move together</Term></h3>
          <table className="w-full"><thead className="text-xs text-slate-400"><tr><td />{c.symbols.map(s => <th key={s} scope="col" className="px-1.5 py-1 text-right font-normal">{s}</th>)}</tr></thead>
            <tbody>{c.symbols.map((s, i) => <tr key={s} className="border-t border-slate-700"><th scope="row" className="py-1.5 text-left font-normal text-slate-400">{s}</th>{c.correlation[i].map((v, j) => <td key={j} className={clsx("px-1.5 text-right tabular-nums", i === j && "text-slate-500")}>{v.toFixed(2)}</td>)}</tr>)}</tbody></table>
          <p className="mt-1 text-xs text-slate-400">Correlation of daily returns: 1 is together, 0 unrelated, −1 opposite. Names near 1 add little spread of risk.</p></div>
      </>}
    </div>
  );
}
