import { useState } from "react";
import { Link } from "react-router-dom";
import { Block, Stat } from "@/components/info/Info";
import { Loading, Split } from "@/components/OperatePages";
import { expiryName, field, positionUrl, usd } from "@/components/options/query";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi } from "@/lib/api";
import { RiskHead } from "./RiskHead";

const pc = (v: number, d = 0) => `${(100 * v).toFixed(d)}%`;

/** Protect, Risk, Insurance: what it costs to keep the book above a floor, with puts on the index. */
export function FloorView() {
  const [floor, setFloor] = useState(0.9), [months, setMonths] = useState(3);
  const { data: d, error } = usePolling(() => tradingApi.protection(floor, months), 120_000, [floor, months]);
  const cover = d?.contracts && d.spot && d.moves_like ? d.contracts * 100 * d.spot / d.moves_like : 0;
  return <Split onClose={() => undefined} list={<div><RiskHead view="insurance" /><div className="space-y-5 text-sm">
    <p className="max-w-3xl text-slate-300">A put pays when the market falls. Enough of them keep the book above the floor that you choose, on the day they end.</p>
    <form className="flex flex-wrap gap-5" onSubmit={e => e.preventDefault()}>
      <label className="text-slate-200">Most I accept to lose<select className={`${field} mt-1 block w-44`} value={floor} onChange={e => setFloor(+e.target.value)}>{[0.95, 0.9, 0.85, 0.8, 0.7].map(f => <option key={f} value={f}>{pc(1 - f)}</option>)}</select></label>
      <label className="text-slate-200">For how long<select className={`${field} mt-1 block w-44`} value={months} onChange={e => setMonths(+e.target.value)}>{[1, 3, 6, 12].map(m => <option key={m} value={m}>{m === 1 ? "1 month" : `${m} months`}</option>)}</select></label></form>
    {error && !d ? <p role="alert" className="text-red-400">It could not be worked out: {error}</p> : !d ? <Loading /> : d.strike == null ? <p role="status" className="text-slate-200">{d.why!.replace(/^./, c => c.toUpperCase())}.</p> : <>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Puts needed" value={String(d.contracts)} note={`On ${d.index}, until ${expiryName(d.expiry!)}`} />
        <Stat label="Strike" value={usd(d.quote?.strike ?? d.strike, 2)} note={`${d.index} is at ${usd(d.spot!, 2)}`} />
        <Stat label="Cost of the floor" value={d.cost == null ? "Not known" : usd(d.cost)} note={d.cost == null ? d.why ?? undefined : `${pc(d.cost / d.worth!, 2)} of the account`} />
        <Stat label="Cost a year" value={d.cost_year == null ? "Not known" : pc(d.cost_year, 1)} note="If bought again each time" /></div>
      <Block title="What it does"><p className="max-w-3xl text-slate-200">The book moves like {usd(d.moves_like!)} in {d.index}. If that falls below {usd(d.strike, 2)}, the puts gain what the book loses beyond {pc(1 - d.floor!)}: it stays at {usd(d.floor! * d.worth!)} or above.</p>
        {cover > 1.5 && <p className="mt-2 max-w-3xl text-amber-300">{d.contracts === 1 ? "One put covers" : "These puts cover"} {usd(d.contracts! * 100 * d.spot!)}, about {cover < 10 ? cover.toFixed(1) : cover.toFixed(0)} times what the book needs. So small a book pays too much for this insurance; holding less is cheaper.</p>}
        <p className="mt-2 max-w-3xl text-slate-400">That holds when the puts end, not every day before. A fall of one of your names alone is not insured.</p>
        {d.quote && <Link className="mt-3 inline-block text-brand-400 hover:underline" to={positionUrl([{ symbol: d.quote.symbol, quantity: d.contracts! }])}>See these puts before buying</Link>}</Block></>}
  </div></div>} />;
}
