import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CheckCircle2, ChevronRight, CircleHelp } from "lucide-react";
import { Term } from "@/components/info/Info";
import { placeOf } from "@/components/ideas/next";
import { button, primary } from "@/components/options/query";
import { ideasApi, tradingApi } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { usePolling } from "@/hooks/usePolling";

interface Need { text: string; why: string; to: string; bad?: boolean }

/** Today: one sentence that says whether anything needs you, then the list, then the overview. */
export default function Today({ overview }: { overview: ReactNode }) {
  const approvals = usePolling(tradingApi.approvals, 30_000);
  const controls = usePolling(tradingApi.controls, 30_000);
  const expiry = usePolling(tradingApi.expiry, 60_000);
  const backups = usePolling(tradingApi.backups, 60_000);

  const parts: [string, { data: unknown; error: string | null }][] = [
    ["waiting orders", approvals], ["the trading switch", controls], ["options near expiry", expiry], ["backups", backups]];
  const unknown = parts.filter(([, p]) => p.error).map(([n]) => n);
  const loading = parts.some(([, p]) => !p.data && !p.error);

  const needs: Need[] = [];
  const ks = controls.data?.kill_switch;
  if (ks?.on) needs.push({ text: "Trading is stopped", why: ks.reason ?? "No reason was given", to: "/protect/switch", bad: true });
  const apart = (controls.data?.brokers ?? []).filter(b => b.problem);
  if (apart.length) needs.push({ text: "The book could not be checked against the broker", why: apart[0].problem!, to: "/protect/switch", bad: true });
  const n = approvals.data?.length ?? 0;
  if (n) needs.push({ text: n === 1 ? "One order waits for your decision" : `${n} orders wait for your decision`, why: approvals.data!.slice(0, 3).map(o => `${o.side} ${o.symbol}`).join(", "), to: "/invest/approvals" });
  const due = (expiry.data?.alerts.length ?? 0) + (expiry.data?.awaiting.length ?? 0) + (expiry.data?.assignments?.length ?? 0);
  if (due) needs.push({ text: due === 1 ? "One option is at or near its expiry" : `${due} options are at or near expiry`, why: "Decide before the last trading day", to: "/protect/risk/options" });
  const alarms = backups.data?.alarms ?? [];
  if (alarms.length) needs.push({ text: "The backups need attention", why: alarms[0], to: "/operate/backups", bad: true });

  const title = loading ? "Checking…" : needs.length ? needs.length === 1 ? "One thing needs you" : `${needs.length} things need you`
    : unknown.length ? "Not everything could be checked" : "Nothing needs you";
  return (
    <div className="h-full overflow-y-auto px-4 py-6" data-testid="today">
      <div className="mx-auto max-w-6xl space-y-6">
        <section aria-live="polite">
          <h1 className="flex items-center gap-2 text-2xl font-semibold text-slate-100">
            {!loading && !needs.length && (unknown.length ? <CircleHelp size={22} className="text-slate-400" /> : <CheckCircle2 size={22} className="text-emerald-500" />)}{title}
          </h1>
          {unknown.length > 0 && <p className="mt-1 text-sm text-red-400">Not known at the moment: {unknown.join(", ")}.</p>}
          {needs.length > 0 && (
            <ul className="mt-4 divide-y divide-slate-600 rounded-xl border border-slate-600 bg-slate-900">
              {needs.map(x => (
                <li key={x.text}>
                  <Link to={x.to} className="flex items-center gap-3 px-4 py-3 hover:bg-slate-800">
                    {x.bad && <AlertTriangle size={16} className="shrink-0 text-red-400" />}
                    <span className="min-w-0"><span className="block text-[15px] text-slate-100">{x.text}</span><span className="block truncate text-[13px] text-slate-400">{x.why}</span></span>
                    <ChevronRight size={16} className="ml-auto shrink-0 text-slate-400" />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
        <YourIdea />
        {overview}
      </div>
    </div>
  );
}

/** The one next step of the person's own ideas. It asks for a first idea when there is none. */
function YourIdea() {
  const { data, error } = usePolling(ideasApi.next, 60_000);
  if (error && !data) return <p role="alert" className="text-sm text-red-400">Your ideas could not be read: {error}</p>;
  if (!data) return null;
  const i = data.idea, more = data.count.open - 1, place = i && placeOf(i), here = i && sectionUrl("hypotheses", i.id);
  return (
    <section data-testid="your-idea" className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-600 p-4 text-sm">
      <div className="min-w-0 max-w-prose">
        <p className="text-xs text-slate-400"><Term>Next step</Term>{i && <> for <Link className="text-brand-400 hover:underline" to={here!}>your idea about {i.symbol}</Link></>}</p>
        <p className="mt-1 text-base font-medium text-slate-100">{i ? i.next.what : "Write down what you expect"}</p>
        <p className="mt-0.5 text-slate-300">{i ? i.next.why : "Choose one name, say what should happen and what would prove you wrong. From there the platform leads you to a test, a paper trade and a lesson."}</p>
        {more > 0 && <Link className="mt-1 inline-block text-brand-400 hover:underline" to={sectionUrl("hypotheses")}>{more === 1 ? "One more open idea" : `${more} more open ideas`}</Link>}
      </div>
      <Link className={`${i?.next.wait ? button : primary} inline-flex shrink-0 items-center`} to={i ? place!.to ?? here! : sectionUrl("hypotheses", "new")}>{i ? place!.label : "Write an idea"}</Link>
    </section>
  );
}
