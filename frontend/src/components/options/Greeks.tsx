import { Block } from "@/components/info/Info";
import type { OptionContractRow } from "@/lib/api";
import OpenInWorkspace from "@/components/workspace/OpenInWorkspace";
import { LineChart } from "./LineChart";
import { strikeName } from "./query";

const SHOW = [["Delta", "delta", 2], ["Gamma", "gamma", 4], ["Theta", "theta", 3], ["Vega", "vega", 3]] as const;

/** Each Greek by strike for the chosen expiry, calls and puts, from the quotes of the chain. */
export function Greeks({ rows, spot, name, legs }: { rows: OptionContractRow[]; spot: number | null; name: string; legs: string[] }) {
  const near = rows.filter(r => spot && !r.problem && r.greeks && Math.abs(Number(r.strike_price) / spot - 1) <= 0.25), x = [...new Set(near.map(r => Number(r.strike_price)))].sort((a, b) => a - b);
  const links = <p className="flex flex-wrap gap-x-5 gap-y-2"><OpenInWorkspace symbol={name} about="options" text="All expiries in the workspace" className="text-brand-400 hover:underline" />
    {legs.length > 0 ? <OpenInWorkspace symbol="the position" contracts={legs} text="The position day by day" className="text-brand-400 hover:underline" /> : <span className="text-slate-400">Choose a contract in the chain to see its Greeks day by day.</span>}</p>;
  if (!spot || x.length < 4) return <div className="space-y-3 px-4 py-4 text-sm"><p className="text-slate-300">Too few strikes have a usable quote on both sides now, so their Greeks are not known. Outside market hours this is normal.</p>{links}</div>;
  const line = (right: "call" | "put", k: (typeof SHOW)[number][1]) => { const by = new Map(near.filter(r => r.contract_type === right).map(r => [Number(r.strike_price), r.greeks?.[k] ?? null])); return x.map(v => by.get(v) ?? null); };
  return (
    <div className="space-y-4 px-4 py-4 text-sm">{links}
      <div className="grid gap-4 xl:grid-cols-2">{SHOW.map(([title, k, d]) => <Block key={k} title={title}>
        <LineChart x={x} rest={spot} height={230} base={k === "delta" || k === "theta" ? 0 : undefined} marks={[{ x: spot, label: `Now ${spot.toFixed(2)}` }]} fmt={v => v.toFixed(d).replace("-", "−")} fmtX={strikeName} label={`${title} by strike for ${name}`}
          lines={[{ name: "Calls", y: line("call", k), hue: 0 }, { name: "Puts", y: line("put", k), hue: 1 }]} /></Block>)}</div>
      <p className="text-xs text-slate-400">For one share; a contract is 100. Theta is per calendar day, vega per point of volatility. Our own calculation at the midpoint of each quote.</p>
    </div>
  );
}
