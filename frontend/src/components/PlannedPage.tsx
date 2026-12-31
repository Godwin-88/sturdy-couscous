import { Link } from "react-router-dom";
import type { Place } from "@/lib/nav";

/** A place whose step of the plan is not built yet: what it will answer, and what to use until then. */
export default function PlannedPage({ place }: { place: Place }) {
  const p = place.planned!;
  return (
    <div className="mx-auto max-w-xl px-4 py-16" data-testid="planned">
      <h1 className="text-xl font-semibold text-slate-100">{place.label} is not built yet</h1>
      <p className="mt-3 text-[15px] leading-relaxed text-slate-300">It will answer: {p.answers}</p>
      <p className="mt-2 text-sm text-slate-400">It comes with step {p.step} of the plan. No figures are shown here until they are real.</p>
      {p.meanwhile && <Link to={p.meanwhile.to} className="mt-6 inline-block rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-500">{p.meanwhile.label}</Link>}
    </div>
  );
}
