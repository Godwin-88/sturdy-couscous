import { useEffect, useState } from "react";
import { Info } from "@/components/info/Info";
import { assetsApi } from "@/lib/api";
import { chartEntry, meaning } from "@/lib/chartInfo";
import { contractName, isPriceSource, parseLine, type ChartData } from "@/lib/charts";
import OpenInWorkspace, { chartCode } from "./OpenInWorkspace";

const names = new Map<string, Promise<string | null>>();
/** The full name from our own list of assets; null when it is not there. */
function nameOf(code: string) {
  let p = names.get(code);
  if (!p) {
    const own = code.replace(/^([A-Z0-9]{2,8})-(USD|EUR|GBP)$/, "$1/$2");
    p = assetsApi.find(new URLSearchParams({ q: own, limit: "50" }).toString()).then(r => r.assets.find(a => chartCode(a.symbol) === code)?.name ?? null);
    p.catch(() => names.delete(code)); names.set(code, p);
  }
  return p;
}

function Line({ symbol, link }: { symbol: string; link: boolean }) {
  const { source, code } = parseLine(symbol), known = meaning(source, code), asset = isPriceSource(source) && !known;
  const [name, setName] = useState<string | null>(null);
  useEffect(() => { let here = true; if (asset) nameOf(code).then(n => here && setName(n), () => undefined); return () => { here = false; }; }, [code, asset]);
  return <li className="flex items-center justify-between gap-2"><span className="min-w-0"><span className="font-medium text-slate-100">{contractName(code)?.full ?? code}</span>{(known ?? name) && `: ${known ?? name}`}</span>{asset && link && <OpenInWorkspace symbol={code} />}</li>;
}

/** The mark of one chart: what this kind of chart is, what its series shows now, and what each line stands for. */
export default function ChartInfo({ type, title, symbols, data, link = true }: { type: string; title: string; symbols: string[]; data?: ChartData | null; link?: boolean }) {
  return <Info entry={chartEntry(type, data, symbols)} name={title} more={symbols.length ? () => <ul className="mt-2 border-t border-slate-600 pt-2 text-slate-300">{symbols.map(s => <Line key={s} symbol={s} link={link} />)}</ul> : undefined} />;
}
