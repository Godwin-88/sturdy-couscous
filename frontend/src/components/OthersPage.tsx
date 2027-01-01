import { useState } from "react";
import { AdminKeyBox } from "@/components/AdminKeyBox";
import { Block } from "@/components/info/Info";
import { Failed, Loading } from "@/components/OperatePages";
import { field, primary } from "@/components/options/query";
import { date } from "@/components/backtest/BacktestsPage";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi } from "@/lib/api";

const inAYear = () => new Date(Date.now() + 365 * 864e5).toISOString().slice(0, 10), now = () => new Date().toISOString().slice(0, 10);
const Field = ({ label, children }: { label: string; children: React.ReactNode }) => <label className="block"><span className="mb-1 block text-slate-300">{label}</span>{children}</label>;

/** Settings, Others: what must be true before anyone but the owner uses the platform. */
export default function OthersPage() {
  const { data: d, error, refresh } = usePolling(tradingApi.others, 300_000);
  if (error && !d) return <Failed what="The register could not be read" error={error} />;
  if (!d) return <Loading />;
  const clear = d.open.filter(o => !o.missing.length), blocked = d.open.filter(o => o.missing.length);
  return <div className="space-y-5 px-4 py-5 text-sm md:px-6">
    <h1 className="text-xl font-semibold text-slate-100">Others</h1>
    <p className="max-w-3xl text-base text-slate-100">{clear.length ? `Cleared: ${clear.map(c => `${d.services[c.service].toLowerCase()} in ${c.country}`).join("; ")}.` : "This platform is for you alone. No account for anyone else can be made until a lawyer has cleared it in writing."}</p>
    {blocked.map(b => <p key={b.country + b.service} className="text-amber-300">{d.services[b.service]} in {b.country}: {b.missing.join("; ")}.</p>)}
    <div className="grid items-start gap-5 xl:grid-cols-2">
      <Block title="Duties" action={<AdminKeyBox />}>{!d.duties.length ? <p className="mb-4 text-slate-300">None is written down. Ask a lawyer in each country which licences and duties apply, and enter each with the person who answers for it.</p> : <ul className="mb-4">{d.duties.map(x => <li key={x.id} className="border-b border-slate-800 py-2.5"><div className="flex justify-between gap-4"><span className="text-slate-100">{x.duty}</span><span className={x.done ? "text-emerald-400" : "text-amber-300"}>{x.done ? "Done" : "Open"}</span></div><p className="text-slate-400">{d.services[x.service]}, {x.country}. {x.owner} answers for it; look again on {date(x.review_on)}.</p></li>)}</ul>}
        <DutyForm services={d.services} done={refresh} /></Block>
      <Block title="Legal clearances">{!d.clearances.length ? <p className="mb-4 text-slate-300">None is on record.</p> : <ul className="mb-4">{d.clearances.map(c => <li key={c.id} className="border-b border-slate-800 py-2.5"><span className="text-slate-100">{d.services[c.service]}, {c.country}</span><p className="text-slate-400">{c.granted ? `Signed by ${c.signed_by} on ${date(c.signed_on)}, valid until ${date(c.valid_until)}. Kept at ${c.document}.` : `Taken back on ${date(c.signed_on)} by ${c.signed_by}.`}</p></li>)}</ul>}
        <ClearanceForm services={d.services} done={refresh} /></Block>
      <Block title="Consent"><p className="text-slate-300">Each person says yes or no for each purpose. Without a yes there is no use; a no works at once.</p>
        <ul className="mt-2">{Object.entries(d.purposes).map(([k, v]) => { const c = d.consents.find(x => x.purpose === k); return <li key={k} className="flex justify-between gap-4 border-b border-slate-800 py-2"><span className="text-slate-100">{v}</span><span className="text-slate-400">{c ? `${c.given} yes, ${c.taken_back} no` : "Nobody asked"}</span></li>; })}</ul></Block></div>
  </div>;
}

function useSave(done: () => void) {
  const [busy, setBusy] = useState(false), [error, setError] = useState<string>();
  return { busy, error, save: async (f: () => Promise<unknown>, after: () => void) => { setBusy(true); setError(undefined); try { await f(); after(); done(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } } };
}
type Services = Record<string, string>;
const Where = ({ services, country, service, set }: { services: Services; country: string; service: string; set: (k: "country" | "service", v: string) => void }) => <div className="grid grid-cols-[6rem_1fr] gap-3"><Field label="Country"><input className={`${field} w-full uppercase`} maxLength={2} placeholder="KE" value={country} onChange={e => set("country", e.target.value)} /></Field>
  <Field label="Service"><select className={`${field} w-full`} value={service} onChange={e => set("service", e.target.value)}>{Object.entries(services).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field></div>;

function DutyForm({ services, done }: { services: Services; done: () => void }) {
  const [v, setV] = useState({ country: "", service: "accounts", duty: "", owner: "", review_on: inAYear(), done: false }), { busy, error, save } = useSave(done), set = (k: string, x: unknown) => setV({ ...v, [k]: x });
  return <details className="border-t border-slate-700 pt-3"><summary className="cursor-pointer text-brand-400">Add or change a duty</summary><form className="mt-3 space-y-3" onSubmit={e => { e.preventDefault(); void save(() => tradingApi.addDuty({ ...v, note: "" }), () => setV({ ...v, duty: "" })); }}>
    <Where services={services} country={v.country} service={v.service} set={set} />
    <Field label="What has to be done"><input className={`${field} w-full`} value={v.duty} onChange={e => set("duty", e.target.value)} /></Field>
    <div className="grid gap-3 sm:grid-cols-2"><Field label="Who answers for it"><input className={`${field} w-full`} value={v.owner} onChange={e => set("owner", e.target.value)} /></Field><Field label="Look again on"><input type="date" className={`${field} w-full`} value={v.review_on} onChange={e => set("review_on", e.target.value)} /></Field></div>
    <label className="flex items-center gap-2 text-slate-300"><input type="checkbox" checked={v.done} onChange={e => set("done", e.target.checked)} />It is done</label>
    <button className={primary} disabled={busy || v.country.length !== 2 || !v.duty.trim() || !v.owner.trim()}>{busy ? "Saving…" : "Save duty"}</button>{error && <p role="alert" className="text-red-400">Not saved: {error}</p>}</form></details>;
}

function ClearanceForm({ services, done }: { services: Services; done: () => void }) {
  const [v, setV] = useState({ country: "", service: "accounts", signed_by: "", signed_on: now(), valid_until: inAYear(), document: "", granted: true }), { busy, error, save } = useSave(done), set = (k: string, x: unknown) => setV({ ...v, [k]: x });
  return <details className="border-t border-slate-700 pt-3"><summary className="cursor-pointer text-brand-400">Enter a clearance, or take one back</summary><form className="mt-3 space-y-3" onSubmit={e => { e.preventDefault(); void save(() => tradingApi.addClearance(v), () => setV({ ...v, document: "" })); }}>
    <Where services={services} country={v.country} service={v.service} set={set} />
    <div className="grid gap-3 sm:grid-cols-3"><Field label="Signed by"><input className={`${field} w-full`} value={v.signed_by} onChange={e => set("signed_by", e.target.value)} /></Field><Field label="Signed on"><input type="date" className={`${field} w-full`} value={v.signed_on} onChange={e => set("signed_on", e.target.value)} /></Field><Field label="Valid until"><input type="date" className={`${field} w-full`} value={v.valid_until} onChange={e => set("valid_until", e.target.value)} /></Field></div>
    <Field label="Where the signed document is kept"><input className={`${field} w-full`} value={v.document} onChange={e => set("document", e.target.value)} /></Field>
    <label className="flex items-center gap-2 text-slate-300"><input type="checkbox" checked={!v.granted} onChange={e => set("granted", !e.target.checked)} />This takes the clearance back</label>
    <button className={primary} disabled={busy || v.country.length !== 2 || !v.signed_by.trim() || !v.document.trim()}>{busy ? "Saving…" : "Save clearance"}</button>{error && <p role="alert" className="text-red-400">Not saved: {error}</p>}</form></details>;
}
