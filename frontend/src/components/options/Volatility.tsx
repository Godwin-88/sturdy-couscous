import type { OptionContractRow } from "@/lib/api";
import { LineChart } from "./LineChart";
import { strikeName } from "./query";

/** The volatility each strike implies: one point per strike, from the side that is out of the money and trades. */
export function Volatility({ rows, spot, name }: { rows: OptionContractRow[]; spot: number | null; name: string }) {
  const used = spot ? rows.filter(r => !r.problem && r.implied_volatility && (r.contract_type === "call") === Number(r.strike_price) >= spot && Math.abs(Number(r.strike_price) / spot - 1) <= 0.35)
    .sort((a, b) => Number(a.strike_price) - Number(b.strike_price)) : [];
  if (!spot || used.length < 4) return <p className="px-4 py-6 text-sm text-slate-300">Too few strikes have a usable quote on both sides now. Outside market hours this is normal.</p>;
  const x = used.map(r => Number(r.strike_price)), pct = (v?: number | null) => (v ? 100 * v : null);
  const at = (k: number) => used.reduce((b, r) => (Math.abs(Number(r.strike_price) - k) < Math.abs(Number(b.strike_price) - k) ? r : b));
  const mid = pct(at(spot).implied_volatility)!, low = pct(at(spot * 0.9).implied_volatility)!, high = pct(at(spot * 1.1).implied_volatility)!;
  return (
    <div className="space-y-4 px-4 py-4 text-sm">
      <p className="text-slate-300">At today’s price, {name} options imply {mid.toFixed(1)}% a year, about {(mid / Math.sqrt(252)).toFixed(1)}% on an ordinary day.
        {x[0] <= spot * 0.91 && x[x.length - 1] >= spot * 1.09 && ` Strikes 10% lower imply ${low.toFixed(1)}%, 10% higher ${high.toFixed(1)}%: ${low > high + 0.5 ? "protection against a fall costs more than a bet on a rise" : high > low + 0.5 ? "a bet on a rise costs more than protection against a fall" : "both sides cost about the same"}.`}</p>
      <LineChart x={x} lines={[{ name: "Volatility", y: used.map(r => pct(r.implied_volatility)), hue: 0 }]} band={{ lo: used.map(r => pct(r.iv_bid)), hi: used.map(r => pct(r.iv_ask)) }}
        marks={[{ x: spot, label: `Now ${spot.toFixed(2)}` }]} fmt={v => `${v.toFixed(1)}%`} fmtX={strikeName} rest={spot} height={360} label={`Implied volatility by strike for ${name}`} />
      <p className="text-xs text-slate-400">The line is the volatility at the midpoint; each bar runs from the bid to the ask, so a long bar says little. Puts below today’s price, calls above it. Our own calculation, with the Treasury rate and the dividends of each expiry.</p>
    </div>
  );
}
