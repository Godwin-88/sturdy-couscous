import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { sectionUrl } from "@/lib/nav";

export const VIEWS = [["now", "Now"], ["causes", "By cause"], ["moves", "Large moves"], ["options", "Options"], ["insurance", "Insurance"], ["tails", "Large days"], ["plan", "Plan"], ["record", "Track record"]] as const;
export type RiskView = typeof VIEWS[number][0];

/** Title and the views of Protect, Risk. The first has no name of its own in the address. */
export function RiskHead({ view }: { view: RiskView }) {
  const { go } = useDrillDown("risk");
  useCrumbLabel(view === "now" ? null : sectionUrl("risk", view), VIEWS.find(v => v[0] === view)![1]);
  return (
    <header className="mb-6">
      <h1 className="text-xl font-semibold text-slate-100">Risk</h1>
      <div role="tablist" aria-label="Risk" className="mt-2 flex gap-5 overflow-x-auto border-b border-slate-600">{VIEWS.map(([id, label]) => (
        <button key={id} role="tab" aria-selected={view === id} onClick={() => go(id === "now" ? null : id)}
          className={`min-h-[40px] shrink-0 border-b-2 text-sm ${view === id ? "border-brand-400 text-slate-100" : "border-transparent text-slate-300 hover:text-slate-100"}`}>{label}</button>))}</div>
    </header>
  );
}
