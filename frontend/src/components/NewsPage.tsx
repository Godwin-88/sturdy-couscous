import OpenInWorkspace from "@/components/workspace/OpenInWorkspace";
import { Term } from "@/components/info/Info";
import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import clsx from "clsx";
import { ExternalLink } from "lucide-react";
import ErrorBoundary from "@/components/ErrorBoundary";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { field } from "@/components/options/query";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { agentApi, researchApi, type NewsItem, type NewsResult } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

const TABS = [{ id: "stories", label: "Stories" }, { id: "names", label: "Names" }, { id: "calendar", label: "Calendar" }, { id: "regimes", label: "Regimes" }, { id: "feeds", label: "Feeds" }] as const;
type Tab = (typeof TABS)[number]["id"];
const FEEDS: Record<string, string> = { seeking_alpha: "Seeking Alpha", ft_markets: "Financial Times", cnbc_markets: "CNBC", fed_press: "Federal Reserve" };
const feedName = (f: string) => FEEDS[f] ?? (f.startsWith("yahoo:") ? `Yahoo, ${f.slice(6)}` : f);
const at = (t: string) => new Date(t).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const toneText = (v: number | null) => (v == null ? "No tone" : v > 0.05 ? "Good" : v < -0.05 ? "Bad" : "Mixed");
const toneCls = (v: number | null) => (v == null ? "text-slate-400" : v > 0.05 ? "text-emerald-400" : v < -0.05 ? "text-red-400" : "text-slate-300");
const num = (v: number) => `${v < 0 ? "−" : v > 0 ? "+" : ""}${Math.abs(v).toFixed(2)}`;
const row = (on: boolean) => clsx("flex w-full flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 border-b border-slate-800 px-2 py-2.5 text-left hover:bg-slate-900", on && "bg-slate-800");

/** Research, News: what was written, on which names, and what a forecast made now would take from it. */
export default function NewsPage() {
  const { levels, go } = useDrillDown("intelligence"), { search } = useLocation(), nav = useNavigate();
  const tab: Tab = TABS.find(t => t.id === levels[0])?.id ?? "stories", id = levels[1], hours = search.includes("days=5") ? 120 : 24;
  const { data, error } = usePolling(() => agentApi.news(undefined, hours), 60_000);
  const [find, setFind] = useState("");
  const item = tab === "stories" ? data?.items.find(i => i.id === id) : undefined;
  useCrumbLabel(id ? sectionUrl("intelligence", tab, id) : null, item?.title ?? (tab === "names" ? id : null));
  const open = (x: string | null) => nav(sectionUrl("intelligence", tab, x) + search);
  const bar = <>
    <h1 className="text-xl font-semibold text-slate-100">News</h1>
    <div role="tablist" aria-label="News" className="mb-4 mt-3 flex overflow-x-auto border-b border-slate-600">{TABS.map(t => <button key={t.id} role="tab" aria-selected={t.id === tab} onClick={() => go(t.id)}
      className={clsx("whitespace-nowrap border-b-2 px-3 py-2 text-sm", t.id === tab ? "border-brand-400 text-slate-100" : "border-transparent text-slate-400 hover:text-slate-200")}>{t.label}</button>)}</div>
  </>;
  if (tab === "calendar") return <Split list={<>{bar}<Calendar /></>} onClose={() => go()} />;
  if (tab === "regimes") return <Split list={<>{bar}<Regimes /></>} onClose={() => go()} />;
  if (!data) return <Split list={<>{bar}{error ? <Failed what="The news could not be read" error={error} /> : <Loading />}</>} onClose={() => go()} />;
  if (tab === "feeds") return <Split list={<>{bar}<Feeds data={data} /></>} onClose={() => go()} />;
  if (tab === "names") {
    const names = Object.entries(data.scores).sort((a, b) => Math.abs(b[1].score) - Math.abs(a[1].score));
    const few = [...new Set(data.items.flatMap(i => i.tickers))].filter(t => !data.scores[t]).sort();
    return <Split title={id} onClose={() => open(null)} open={id && <ErrorBoundary name="This name"><Name key={id} name={id} data={data} /></ErrorBoundary>} list={<>{bar}
      <p className="mb-3 max-w-prose text-sm text-slate-300">The score of the last day, from −1 to +1. Copies of a story count once, and a story about many names counts little for each. It has no weight in a trade until its record shows skill.</p>
      {!names.length && <p className="text-sm text-slate-300">No name has {data.min_stories} stories with a tone in the last day, so there is no score.</p>}
      <ul className="text-sm">{names.map(([n, s]) => <li key={n}><button className={row(n === id)} aria-current={n === id} onClick={() => open(n)}><span className="font-medium text-slate-100">{n}</span>
        <span className="flex items-center gap-3"><Tone v={s.score} /><span className={clsx("w-12 text-right tabular-nums", toneCls(s.score))}>{num(s.score)}</span></span><span className="w-full text-xs text-slate-400">{s.stories} stories{(data.attention[n]?.p ?? 1) < 0.05 && ", unusually many"}</span></button></li>)}</ul>
      {few.length > 0 && <section className="mt-6 text-sm"><h2 className="mb-1 font-medium text-slate-100">Too few stories for a score</h2><p className="flex flex-wrap gap-x-3 gap-y-1">{few.map(t => <button key={t} className="text-brand-400 hover:underline" onClick={() => open(t)}>{t}</button>)}</p></section>}
    </>} />;
  }
  const rows = data.items.filter(i => `${i.title} ${i.tickers.join(" ")} ${i.event ?? ""} ${feedName(i.feed)}`.toLowerCase().includes(find.toLowerCase())).sort((a, b) => (b.published_at ?? b.first_seen_at).localeCompare(a.published_at ?? a.first_seen_at));
  return <Split title={item?.title ?? "News item"} onClose={() => open(null)} open={id && (item ? <ErrorBoundary name="This item"><Item key={id} i={item} /></ErrorBoundary> : <p className="text-sm text-slate-300">This item is not in the period shown.</p>)} list={<>{bar}
    <div className="mb-3 flex flex-wrap items-center gap-3">
      <label className="flex-1"><span className="sr-only">Find</span><input className={`${field} w-full max-w-sm`} value={find} onChange={e => setFind(e.target.value)} placeholder="Name, word or event" /></label>
      <label className="text-sm text-slate-300">First seen in the last <select className={field} value={hours} onChange={e => nav(sectionUrl("intelligence", "stories") + (e.target.value === "120" ? "?days=5" : ""))}><option value={24}>day</option><option value={120}>5 days</option></select></label>
    </div>
    {data.failed > 0 && <p role="status" className="mb-3 text-sm text-amber-300">The AI model gave no usable answer for {data.failed} items; their tone comes from the word list.</p>}
    {!rows.length ? <p className="text-sm text-slate-300">{data.items.length ? "Nothing matches." : "Nothing new was seen. The agent reads the feeds in each cycle."}</p>
      : <ul className="text-sm">{rows.map(i => <li key={i.id}><button className={row(i.id === id)} aria-current={i.id === id} onClick={() => open(i.id)}>
        <span className="min-w-0 flex-1 text-slate-100">{i.title}</span><span className={toneCls(i.tone)}>{toneText(i.tone)}</span>
        <span className="w-full text-xs text-slate-400">{at(i.published_at ?? i.first_seen_at)}, {feedName(i.feed)}{i.also.length > 0 && ` and ${i.also.length} more`}{i.tickers.length > 0 && `, ${i.tickers.slice(0, 4).join(" ")}`}</span></button></li>)}</ul>}
  </>} />;
}

function Tone({ v }: { v: number }) {
  return <span className="relative h-1.5 w-28 rounded bg-slate-700" role="img" aria-label={`${toneText(v)}, ${num(v)}`}><span className="absolute left-1/2 top-[-2px] h-2.5 w-px bg-slate-400" />
    <span className={clsx("absolute h-1.5 rounded", v >= 0 ? "left-1/2 bg-emerald-500" : "right-1/2 bg-red-500")} style={{ width: `${50 * Math.min(1, Math.abs(v))}%` }} /></span>;
}

const Rows = ({ of }: { of: [string, React.ReactNode][] }) => <dl>{of.map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-b border-slate-800 py-2"><dt className="shrink-0 text-slate-400"><Term>{k}</Term></dt><dd className="text-right text-slate-100">{v}</dd></div>)}</dl>;

function Item({ i }: { i: NewsItem }) {
  const by = i.reader === "ok" ? `Read by ${i.model}` : i.reader === "failed" ? "Word list; the AI model failed" : "Word list; no AI model is set up";
  return <div className="space-y-5 text-sm">
    {/^https?:\/\//.test(i.link) && <a className="inline-flex items-center gap-1.5 text-brand-400 hover:underline" href={i.link} target="_blank" rel="noopener noreferrer nofollow">Read it at {feedName(i.feed)}<ExternalLink size={14} /></a>}
    <Rows of={[["Published", i.published_at ? at(i.published_at) : "Not known"], ["First seen here", at(i.first_seen_at)], ["Tone", <><span className={toneCls(i.tone)}>{toneText(i.tone)}{i.tone != null && `, ${num(i.tone)}`}</span></>], ["Tone from", by],
      ...(i.event ? [["About", i.event] as [string, React.ReactNode]] : []), ["New compared with the last 5 days", `${Math.round(100 * i.novelty)}%`], ...(i.also.length ? [["Also reported by", i.also.map(feedName).join(", ")] as [string, React.ReactNode]] : []),
      ...(i.concepts.length ? [["Topics", i.concepts.join(", ")] as [string, React.ReactNode]] : [])]} />
    <section><h3 className="mb-1 font-medium text-slate-100">Names</h3>{!i.tickers.length ? <p className="text-slate-300">No name we know is mentioned.</p>
      : <ul>{i.tickers.map(t => <li key={t} className="flex justify-between border-b border-slate-800 py-2"><Link className="text-brand-400 hover:underline" to={sectionUrl("intelligence", "names", t)}>{t}</Link><Link className="text-slate-300 hover:underline" to={sectionUrl("assets", t)}>Chart and figures</Link></li>)}</ul>}</section>
  </div>;
}

function attentionText(a?: NewsResult["attention"][string]) {
  if (!a) return "Not followed: this name has no feed of its own";
  const now = `${a.count} ${a.count === 1 ? "story" : "stories"} in a day`;
  if (a.p == null) return `${now}. What is usual is known after 8 weeks; ${Math.floor(a.weeks)} so far`;
  return <span className={a.p < 0.05 ? "text-amber-300" : undefined}>{now}, {a.expected!.toFixed(1)} expected. {a.p < 0.05 ? "Unusual" : "Usual"}: so many or more come {a.p < 0.001 ? "less than once in 1,000 days" : `on ${(100 * a.p).toFixed(a.p < 0.1 ? 1 : 0)}% of days`}</span>;
}

function Name({ name, data }: { name: string; data: NewsResult }) {
  const { data: five } = usePolling(() => agentApi.news(name, 120), 300_000), s = data.scores[name];
  return <div className="space-y-5 text-sm">
    <Rows of={[["Score of the last day", s ? <span className={toneCls(s.score)}>{num(s.score)}</span> : `None: fewer than ${data.min_stories} stories with a tone`], ...(s ? [["Stories counted", s.stories] as [string, React.ReactNode]] : []),
      ["Attention", attentionText(data.attention[name])]]} />
    <div className="flex flex-wrap gap-5"><Link className="text-brand-400 hover:underline" to={sectionUrl("assets", name)}>Chart and figures</Link><OpenInWorkspace symbol={name} text="Open in workspace" className="text-brand-400 hover:underline" /><Link className="text-brand-400 hover:underline" to={sectionUrl("controls", "strategies")}>Does news predict? Its record</Link></div>
    <section><h3 className="mb-1 font-medium text-slate-100">Last 5 days</h3>{!five ? <Loading /> : !five.items.length ? <p className="text-slate-300">Nothing.</p>
      : <ul>{five.items.map(i => <li key={i.id} className="border-b border-slate-800 py-2"><Link className="text-slate-100 hover:underline" to={`${sectionUrl("intelligence", "stories", i.id)}?days=5`}>{i.title}</Link>
        <div className="text-xs text-slate-400"><span className={toneCls(i.tone)}>{toneText(i.tone)}</span>, {at(i.published_at ?? i.first_seen_at)}</div></li>)}</ul>}</section>
  </div>;
}

function Feeds({ data }: { data: NewsResult }) {
  return !data.feeds.length ? <p className="text-sm text-slate-300">No feed has been read yet.</p> : <div className="overflow-x-auto"><table className="w-full text-sm">
    <thead className="text-xs text-slate-400"><tr className="border-b border-slate-600 text-left"><th className="px-2 py-1.5 font-normal">Feed</th><th className="px-2 py-1.5 font-normal">Last new item</th><th className="px-2 py-1.5 font-normal">State</th></tr></thead>
    <tbody>{data.feeds.map(f => <tr key={f.feed} className="border-b border-slate-800"><td className="px-2 py-2 font-medium text-slate-100">{feedName(f.feed)}</td><td className="px-2 py-2 text-slate-300">{f.last_new ? at(f.last_new) : "None yet"}</td>
      <td className={clsx("px-2 py-2", f.problem || f.silent ? "text-amber-300" : "text-emerald-400")}>{f.problem ? f.problem[0].toUpperCase() + f.problem.slice(1) : f.silent ? "Nothing new for a day" : "Works"}</td></tr>)}</tbody></table></div>;
}

const WHEN = { before: "before the open", during: "during trading", after: "after the close" };
function Calendar() {
  const { data, error } = usePolling(agentApi.macroLatest, 300_000);
  if (!data) return error ? <Failed what="The calendar could not be read" error={error} /> : <Loading />;
  const cuts = Object.entries(data.pre_event_signals);
  return <div className="max-w-3xl space-y-4 text-sm">
    {cuts.length > 0 && <p role="status" className="text-amber-300">New positions are smaller now: {cuts.map(([c, v]) => `${c} ${Math.round(100 * v)}%`).join(", ")}.</p>}
    {data.unknown.map(u => <p key={u} role="status" className="text-amber-300">{u[0].toUpperCase() + u.slice(1)}.</p>)}
    {!data.upcoming.length ? <p className="text-slate-300">{data.unknown.length ? "Nothing else is known for the next 45 days." : "Nothing is planned in the next 45 days."}</p> : <ul>{data.upcoming.map((e, i) => <li key={i} className="flex flex-wrap items-baseline gap-x-4 border-b border-slate-800 px-2 py-2.5">
      <span className="w-28 tabular-nums text-slate-300">{new Date(`${e.date}T12:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" })}</span>
      <span className="flex-1 font-medium text-slate-100">{e.symbol ? `${e.symbol}: results` : e.name}</span>
      <span className="text-slate-300">{e.estimated ? "expected, not confirmed" : e.at ? WHEN[e.at] : ""}</span></li>)}</ul>}
    <p className="text-xs text-slate-400">Federal Reserve decisions from its own page; consumer and producer prices and the jobs report from FRED; results of the companies the agent may trade from Yahoo. Other reports, such as GDP, are not followed.</p>
  </div>;
}

function Regimes() {
  const { data, error } = usePolling(() => researchApi.regimeForecast(90), 300_000);
  if (!data) return error ? <Failed what="The regimes could not be read" error={error} /> : <Loading />;
  if (!data.regimes.length) return <p className="text-sm text-slate-300">No change of regime was recorded yet.</p>;
  return <div className="overflow-x-auto text-sm"><p className="mb-3 max-w-prose text-slate-300">How often one market regime followed another in the last {data.observation_period_days} days, from cycle to cycle. This counts the past; it is no forecast of the next day.</p>
    <table className="tabular-nums"><thead className="text-xs text-slate-400"><tr className="border-b border-slate-600"><th className="px-2 py-1.5 text-left font-normal">From, to</th>{data.regimes.map(r => <th key={r} className="px-2 py-1.5 text-right font-normal">{r}</th>)}</tr></thead>
      <tbody>{data.regimes.map(f => <tr key={f} className="border-b border-slate-800"><th scope="row" className="px-2 py-2 text-left font-medium text-slate-100">{f}</th>{data.regimes.map(t => <td key={t} className="px-2 py-2 text-right text-slate-300">{Math.round(100 * (data.transition_matrix[f]?.[t] ?? 0))}%</td>)}</tr>)}</tbody></table></div>;
}
