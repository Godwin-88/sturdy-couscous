import OpenInWorkspace from "@/components/workspace/OpenInWorkspace";
import { Term } from "@/components/info/Info";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import clsx from "clsx";
import { ArrowDown, ArrowUp, Search, SlidersHorizontal, X } from "lucide-react";
import { AdminKeyBox } from "@/components/AdminKeyBox";
import { Failed, Loading } from "@/components/OperatePages";
import { AssetDetail } from "@/components/assets/AssetDetail";
import { Compare } from "@/components/assets/Compare";
import { COLUMN_SETS, FIG, FIGURES, KIND, RANGE, money, pct, scale, show, useAssetQuery, type ColumnSet } from "@/components/assets/query";
import { useCrumbLabel, useDrillDown, useSpot } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { assetsApi, type Asset, type AssetPage, type Figure, type LivePrice, type Universe } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

const field = "h-9 rounded-lg border border-slate-600 bg-slate-950 px-3 text-sm text-slate-100";
const button = "h-9 rounded-lg border border-slate-600 px-3 text-sm text-slate-100 hover:bg-slate-800 disabled:opacity-50";
const looksLikeSymbol = (q: string) => /^[A-Za-z]{1,5}([./-][A-Za-z]{1,4})?$/.test(q);
const STEP = 100;

/** Invest, Assets: the front door to everything that can be traded. Lists left, names in the middle, one name or a comparison right. */
export function AssetsPage() {
  const { levels } = useDrillDown("assets");
  const q = useAssetQuery();
  const universes = usePolling(assetsApi.universes, 60_000);
  const view = levels[0] === "compare" ? levels[0] : undefined, symbol = !view && levels.length ? levels.join("/").replace("-USD", "/USD") : undefined;
  useCrumbLabel(symbol ? sectionUrl("assets", ...levels) : null, symbol);
  const title = "Compare";
  useCrumbLabel(view ? sectionUrl("assets", view) : null, title);
  const open = !!view || !!symbol;
  const [found, setFound] = useState(0);   // a name was looked up: the list is read again
  const filters = q.asked.toString();
  const { data, error } = usePolling(() => assetsApi.find(filters + `&limit=${STEP}`), 120_000, [filters, found]);
  return (
    <div className="flex h-full min-h-0">
      <Rail q={q} universes={universes.data ?? []} page={data} />
      <div className={clsx("flex min-w-0 flex-1 flex-col", open && "hidden xl:flex")}>
        <Filters q={q} page={data} universes={universes.data ?? []} changed={universes.refresh} />
        {error && !data ? <Failed what="The asset list could not be read" error={error} /> : !data ? <Loading />
          : <Results key={filters} q={q} page={data} filters={filters} chosen={symbol} narrow={open} />}
        {q.picked.length > 0 && <Picked q={q} universes={universes.data ?? []} changed={universes.refresh} />}
      </div>
      {open && (
        <section aria-label={symbol ?? title} className="h-full w-full overflow-y-auto border-l border-slate-600 px-4 py-5 xl:w-[440px] xl:shrink-0">
          <div className="mb-3 flex items-start justify-between gap-3">
            <h2 className="text-lg font-semibold text-slate-100">{symbol ?? title}</h2>
            <button onClick={() => q.go()} aria-label="Close" className="rounded p-1 text-slate-300 hover:bg-slate-700"><X size={18} /></button>
          </div>
          {symbol ? <AssetDetail key={symbol} symbol={symbol} universes={universes.data ?? []} changed={universes.refresh} loaded={() => setFound(n => n + 1)} />
            : <Compare symbols={q.picked} />}
        </section>
      )}
    </div>
  );
}

/** The other markets keep the same lists on the left. */
export function AssetsFrame({ children }: { children: ReactNode }) {
  const q = useAssetQuery();
  const universes = usePolling(assetsApi.universes, 60_000);
  const page = usePolling(() => assetsApi.find("limit=1"), 600_000);
  return <div className="flex h-full min-h-0"><Rail q={q} universes={universes.data ?? []} page={page.data} /><div className="min-w-0 flex-1 overflow-y-auto">{children}</div></div>;
}

type Query = ReturnType<typeof useAssetQuery>;

// ── left: kinds and lists ────────────────────────────────────────────────────
function Rail({ q, universes, page }: { q: Query; universes: Universe[]; page: AssetPage | null }) {
  const at = useSpot()?.place.section, here = at === "assets";
  const kind = q.params.get("class") ?? "", list = q.params.get("universe") ?? "";
  const row = (label: string, chosen: boolean, act: () => void, n?: number) => (
    <li key={label}><button onClick={act} aria-current={here && chosen} className={clsx("flex w-full items-baseline justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-sm", here && chosen ? "bg-slate-800 text-slate-100" : "text-slate-300 hover:bg-slate-800")}>
      <span className="truncate">{label}</span>{n !== undefined && <span className="text-xs tabular-nums text-slate-400">{n.toLocaleString("en-US")}</span>}</button></li>);
  const all = page ? Object.values(page.kinds).reduce((a, b) => a + (b ?? 0), 0) : undefined;
  return (
    <nav aria-label="Kinds and lists" className="hidden w-48 shrink-0 overflow-y-auto border-r border-slate-600 p-3 lg:block">
      <ul>{row("All", !kind && !list, () => q.set({ class: null, universe: null }), all)}
        {(Object.keys(KIND) as Asset["class"][]).map(k => row(k === "crypto" ? "Crypto" : `${KIND[k]}s`, kind === k, () => q.set({ class: k, universe: null, sector: null }), page ? page.kinds[k] ?? 0 : undefined))}
      </ul>
      <h2 className="mb-1 mt-5 px-2.5 text-xs text-slate-400">Lists</h2>
      <ul>{universes.map(u => row(u.agent ? "Agent may trade" : u.name, list === u.name, () => q.set({ universe: u.name, class: null }), u.members.length))}</ul>
      <h2 className="mb-1 mt-5 px-2.5 text-xs text-slate-400">Other markets</h2>
      <ul>{([["Event contracts", "dreamdex"], ["Crypto signals", "crypto"], ["Options", "options"]] as const).map(([label, section]) => (
        <li key={section}><Link to={sectionUrl(section)} aria-current={at === section} className={clsx("block rounded-lg px-2.5 py-1.5 text-sm", at === section ? "bg-slate-800 text-slate-100" : "text-slate-300 hover:bg-slate-800")}>{label}</Link></li>))}</ul>
    </nav>
  );
}

// ── top: search, filters, columns ────────────────────────────────────────────
function Filters({ q, page, universes, changed }: { q: Query; page: AssetPage | null; universes: Universe[]; changed: () => void }) {
  const now = q.params.get("q") ?? "";
  const [text, setText] = useState(now);
  const [adding, setAdding] = useState(false);
  useEffect(() => { const t = window.setTimeout(() => { if (text !== now) q.set({ q: text }, true); }, 250); return () => window.clearTimeout(t); });
  const cols = (q.params.get("cols") ?? "overview") as ColumnSet;
  const chips: { key: string; label: string }[] = [...q.params].flatMap(([k, v]) => {
    const m = RANGE.exec(k), f = m && FIG[m[2] as Figure];
    if (f) return [{ key: k, label: `${f.label} ${m[1] === "min" ? "from" : "up to"} ${f.unit.startsWith("$") ? "$" : ""}${+(Number(v) / scale(f.unit)).toFixed(4)}${f.unit === "$M" ? "M" : f.unit === "%" ? "%" : ""}` }];
    return k === "sector" || k === "venue" ? [{ key: k, label: k === "venue" ? `At ${v}` : v }] : [];
  });
  return (
    <header className="border-b border-slate-600 px-4 pb-2 pt-4">
      <h1 className="sr-only">Assets</h1>
      <div className="flex flex-wrap items-center gap-2">
        <label className="relative min-w-[12rem] flex-1"><span className="sr-only">Symbol or name</span>
          <Search size={16} className="absolute left-3 top-2.5 text-slate-400" aria-hidden />
          <input value={text} onChange={e => setText(e.target.value)} placeholder="Symbol or name" className={`${field} w-full pl-9`} /></label>
        <select aria-label="Kind or list" className={`${field} lg:hidden`} value={q.params.get("universe") ? `u:${q.params.get("universe")}` : q.params.get("class") ?? ""}
          onChange={e => q.set(e.target.value.startsWith("u:") ? { universe: e.target.value.slice(2), class: null } : { class: e.target.value, universe: null })}>
          <option value="">All</option>{Object.entries(KIND).map(([k, v]) => <option key={k} value={k}>{v}</option>)}{universes.map(u => <option key={u.name} value={`u:${u.name}`}>{u.agent ? "Agent may trade" : u.name}</option>)}</select>
        <button className={clsx(button, "flex items-center gap-1.5")} aria-expanded={adding} onClick={() => setAdding(x => !x)}><SlidersHorizontal size={14} aria-hidden />Filter</button>
      </div>
      {adding && <AddFilter q={q} page={page} done={() => setAdding(false)} />}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {chips.map(c => <button key={c.key} onClick={() => q.set({ [c.key]: null })} aria-label={`Remove: ${c.label}`} className="flex items-center gap-1 rounded-lg bg-slate-800 px-2 py-1 text-xs text-slate-200 hover:bg-slate-700">{c.label}<X size={12} aria-hidden /></button>)}
        {(chips.length > 0 || q.params.get("class")) && <SaveList q={q} changed={changed} />}
        <div role="tablist" aria-label="Columns" className="ml-auto flex">{(Object.keys(COLUMN_SETS) as ColumnSet[]).map(c => (
          <button key={c} role="tab" aria-selected={cols === c} onClick={() => q.set({ cols: c === "overview" ? null : c }, true)}
            className={clsx("border-b-2 px-2.5 py-1.5 text-sm", cols === c ? "border-brand-400 text-slate-100" : "border-transparent text-slate-400 hover:text-slate-200")}>{COLUMN_SETS[c].label}</button>))}</div>
      </div>
    </header>
  );
}

function AddFilter({ q, page, done }: { q: Query; page: AssetPage | null; done: () => void }) {
  const [id, setId] = useState<string>("dollar_volume");
  const [low, setLow] = useState(""), [high, setHigh] = useState("");
  const f = FIG[id as Figure];
  const put = (v: string) => (v.trim() && Number.isFinite(Number(v)) ? String(Number(v) * scale(f.unit)) : null);
  const box = (label: string, v: string, set: (v: string) => void) => (
    <label className="flex items-center gap-1.5 text-sm text-slate-300">{label}<input inputMode="decimal" value={v} onChange={e => set(e.target.value)} className={`${field} w-24`} />{f.unit === "$M" ? "$ million" : f.unit}</label>);
  return (
    <form className="mt-2 flex flex-wrap items-center gap-2 rounded-lg border border-slate-600 p-3" onSubmit={e => { e.preventDefault(); q.set({ [`min_${id}`]: put(low), [`max_${id}`]: put(high) }); done(); }}>
      <select aria-label="Figure" value={id} onChange={e => setId(e.target.value)} className={field}>{FIGURES.map(x => <option key={x.id} value={x.id}>{x.label}</option>)}</select>
      {box("from", low, setLow)}{box("to", high, setHigh)}
      <button className={button} disabled={!put(low) && !put(high)}>Apply</button>
      <span className="mx-1 h-5 w-px bg-slate-600" aria-hidden />
      <select aria-label="Sector" className={field} value={q.params.get("sector") ?? ""} onChange={e => q.set({ sector: e.target.value })}><option value="">All sectors</option>{(page?.sectors ?? []).map(s => <option key={s}>{s}</option>)}</select>
      <select aria-label="Place to trade" className={field} value={q.params.get("venue") ?? ""} onChange={e => q.set({ venue: e.target.value })}>
        <option value="">Anywhere</option>{["kraken", "binance", "bybit", "okx", "coinbase"].map(v => <option key={v} value={v}>{v === "okx" ? "OKX" : v[0].toUpperCase() + v.slice(1)}</option>)}</select>
    </form>
  );
}

function SaveList({ q, changed }: { q: Query; changed: () => void }) {
  const [name, setName] = useState<string | null>(null);
  const [problem, setProblem] = useState<string>();
  if (name === null) return <button className="px-1 text-xs text-brand-400 hover:underline" onClick={() => setName("")}>Save as a list</button>;
  const save = async () => {
    const f: Record<string, unknown> = { limit: 200 };
    for (const [k, v] of q.params) if (RANGE.test(k)) f[k] = Number(v); else if (["q", "class", "sector", "venue"].includes(k)) f[k] = v;
    try { await assetsApi.create(name.trim(), f); changed(); setName(null); } catch (e) { setProblem((e as Error).message); }
  };
  return (
    <form className="flex flex-wrap items-center gap-2" onSubmit={e => { e.preventDefault(); void save(); }}>
      <input autoFocus aria-label="Name of the list" placeholder="Name of the list" maxLength={60} value={name} onChange={e => setName(e.target.value)} className={`${field} h-8 w-40`} />
      <button disabled={!name.trim()} className={`${button} h-8`}>Save</button><AdminKeyBox />
      <span className="text-xs text-slate-400">It follows the filters every day, up to 200 names.</span>
      {problem && <span role="alert" className="text-xs text-red-400">Not saved: {problem}</span>}
    </form>
  );
}

// ── middle: the names ────────────────────────────────────────────────────────
/** Half a year of closes. Shape only, so it has no axis; the figures beside it carry the numbers. */
export function Trend({ v }: { v: number[] | null }) {
  if (!v || v.length < 2) return <span className="block h-6 w-20" />;
  const lo = Math.min(...v), hi = Math.max(...v), y = (x: number) => (hi === lo ? 12 : 22 - (20 * (x - lo)) / (hi - lo));
  return <svg viewBox="0 0 80 24" className="h-6 w-20 text-slate-300" aria-hidden><polyline fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" points={v.map((x, i) => `${(80 * i) / (v.length - 1)},${y(x).toFixed(1)}`).join(" ")} /></svg>;
}

const EXCHANGE: Record<string, string> = { alpaca: "Alpaca", kraken: "Kraken", binance: "Binance", bybit: "Bybit", okx: "OKX", coinbase: "Coinbase" };
const places = (a: Asset) => [...(a.source === "alpaca" ? ["alpaca"] : []), ...a.venues].map(v => EXCHANGE[v] ?? v).join(", ");
const tone = (v: number | null) => (v === null || v === 0 ? "text-slate-300" : v > 0 ? "text-emerald-400" : "text-red-400");
const SIGNED = new Set(["day", "month", "quarter", "year"]);

function Results({ q, page, filters, chosen, narrow }: { q: Query; page: AssetPage; filters: string; chosen?: string; narrow: boolean }) {
  const [more, setMore] = useState<Asset[]>([]);
  const [busy, setBusy] = useState(false);
  const rows = useMemo(() => { const seen = new Set<string>(); return [...page.assets, ...more].filter(a => !seen.has(a.symbol) && !!seen.add(a.symbol)); }, [page.assets, more]);
  const cols = (q.params.get("cols") ?? "overview") as ColumnSet, set = COLUMN_SETS[cols] ?? COLUMN_SETS.overview;
  const columns = (narrow ? set.columns.slice(0, 2) : set.columns) as readonly (Figure | "dollar_volume")[];
  const visible = rows.slice(-STEP).map(a => a.symbol);   // the newest page; earlier ones keep what they had
  const [prices, setPrices] = useState<Record<string, LivePrice>>({});
  const live = usePolling(async () => { if (document.hidden || !visible.length) return null; const r = await assetsApi.live(visible); setPrices(p => ({ ...p, ...r.prices })); return r; }, 15_000, [visible.join()]);
  const sort = q.params.get("sort") ?? "dollar_volume", down = q.params.get("down") !== "false";
  const by = (id: string) => q.set(sort === id ? { down: down ? "false" : null } : { sort: id === "dollar_volume" ? null : id, down: id === "symbol" || id === "name" ? "false" : null }, true);
  const load = async () => { setBusy(true); try { const r = await assetsApi.find(`${filters}&limit=${STEP}&offset=${rows.length}`); setMore(m => [...m, ...r.assets]); } finally { setBusy(false); } };
  const Head = ({ id, children, right, title, cls }: { id: string; children: ReactNode; right?: boolean; title?: string; cls?: string }) => (
    <th scope="col" aria-sort={sort === id ? (down ? "descending" : "ascending") : undefined} className={clsx("whitespace-nowrap px-2 py-2 font-normal", right ? "text-right" : "text-left", cls)}>
      <button title={title} onClick={() => by(id)} className={clsx("inline-flex items-center gap-1 hover:text-slate-100", sort === id && "text-slate-100")}>{children}{sort === id && (down ? <ArrowDown size={12} aria-hidden /> : <ArrowUp size={12} aria-hidden />)}</button></th>);
  const word = (q.params.get("q") ?? "").trim().toUpperCase();
  return (
    <div className="min-h-0 flex-1 overflow-auto">
      <p className="flex flex-wrap gap-x-4 px-4 py-2 text-xs text-slate-400"><span>{page.found.toLocaleString("en-US")} names</span>
        {page.figures_day && <span>Figures to the close of {page.figures_day}</span>}
        <span>{live.data?.problem ? `No live prices: ${live.data.problem}` : "Prices: Alpaca, every 15 seconds"}</span></p>
      <table className="w-full text-sm">
        <thead className="sticky top-0 z-10 bg-slate-950 text-xs text-slate-400 shadow-[inset_0_-1px_0] shadow-slate-600"><tr>
          <th className="w-9 px-2"><span className="sr-only">Choose</span></th><Head id="symbol">Name</Head><Head id="price" right title={FIG.price.what}>Price</Head>
          {cols === "signals" && <th scope="col" className="px-2 py-2 text-left font-normal"><Term>Forecast</Term></th>}
          {columns.map((c, i) => <Head key={c} id={c} cls={i ? "hidden sm:table-cell" : undefined} right title={FIG[c].what}><Term id={FIG[c].label}>{FIG[c].short}</Term></Head>)}
          {!narrow && <th scope="col" className="hidden px-2 py-2 text-left font-normal md:table-cell"><Term>Half a year</Term></th>}</tr></thead>
        <tbody>{rows.map(a => {
          const p = prices[a.symbol], price = p?.price ?? a.price;
          return (
            <tr key={a.symbol} onClick={() => q.go(a.symbol.replace("/", "-"))} aria-current={chosen === a.symbol} className={clsx("cursor-pointer border-b border-slate-800 hover:bg-slate-900", chosen === a.symbol && "bg-slate-800")}>
              <td className="px-2" onClick={e => e.stopPropagation()}><input type="checkbox" aria-label={`Choose ${a.symbol}`} checked={q.picked.includes(a.symbol)} onChange={() => q.pick(a.symbol)} className="h-4 w-4 accent-brand-500" /></td>
              <td className="max-w-0 px-2 py-2" style={{ width: "40%" }}><button className="font-medium text-slate-100 hover:underline" onClick={e => { e.stopPropagation(); q.go(a.symbol.replace("/", "-")); }}>{a.symbol}</button>
                {a.status.trade && <span className="ml-2 whitespace-nowrap text-xs text-slate-400" title={a.status.trade}>View only</span>}
                <span className="block truncate text-xs text-slate-400">{a.name === a.symbol.split("/")[0] ? "" : a.name}{a.class === "crypto" ? (a.venues.length ? ` at ${places(a)}` : "") : a.sector ? ` · ${a.sector}` : ""}</span></td>
              <td className="whitespace-nowrap px-2 text-right tabular-nums text-slate-100" title={p ? `${p.source}${p.at ? `, ${new Date(p.at).toLocaleString()}` : ""}` : a.stats_day ? `Close of ${a.stats_day}` : undefined}>{price ? money(price) : <span className="text-slate-400">None</span>}</td>
              {cols === "signals" && <td className="whitespace-nowrap px-2 text-xs"><Forecast a={a} /></td>}
              {columns.map((c, i) => <td key={c} className={clsx(i > 0 && "hidden sm:table-cell", "whitespace-nowrap px-2 text-right tabular-nums", SIGNED.has(c) ? tone(a[c as Figure]) : "text-slate-300")}>{show(c, a[c])}</td>)}
              {!narrow && <td className="hidden px-2 md:table-cell"><span className="flex items-center gap-1"><Trend v={a.trend} /><OpenInWorkspace symbol={a.symbol} /></span></td>}
            </tr>); })}</tbody>
      </table>
      {word && looksLikeSymbol(word) && !rows.some(a => a.symbol === word) && <p className="px-4 py-3 text-sm text-slate-300">{word} is not in the list. <button onClick={() => q.go(word.replace("/", "-"))} className="text-brand-400 hover:underline">Look it up</button></p>}
      {!rows.length && !word && <p className="px-4 py-6 text-sm text-slate-300">No name fits these filters.</p>}
      {rows.length < page.found && <div className="p-4 text-center"><button className={button} disabled={busy} onClick={() => void load()}>{busy ? "Loading…" : `Show ${Math.min(STEP, page.found - rows.length)} more`}</button></div>}
      {!page.broker_list && <p className="px-4 py-4 text-sm text-slate-400">The full list comes from Alpaca within an hour of <Link className="text-brand-400 hover:underline" to="/settings/connections">connecting it</Link>. Until then, names are added as you look them up.</p>}
    </div>
  );
}

function Forecast({ a }: { a: Asset }) {
  const s = a.signal;
  if (!s) return <span className="text-slate-400">None</span>;
  return <span className="text-slate-300">{s.score > 0 ? "Up" : "Down"} {Math.abs(s.score).toFixed(2)} <span className="text-slate-400">{s.proven ? `P(win) ${pct(s.win_prob, 0).replace("+", "")}` : "not proven, no bet"}</span></span>;
}

// ── bottom: act on the chosen names ──────────────────────────────────────────
function Picked({ q, universes, changed }: { q: Query; universes: Universe[]; changed: () => void }) {
  const [said, setSaid] = useState<string>();
  const n = q.picked.length, hand = universes.filter(u => !u.filter);
  const add = async (list: string) => {
    setSaid("Adding…");
    const bad: string[] = [];
    for (const s of q.picked) try { await assetsApi.setMember(list, s, true); } catch (e) { bad.push(`${s}: ${(e as Error).message}`); }
    setSaid(bad.length ? `Not added: ${bad.join(" ")}` : "Added."); changed();
  };
  return (
    <div role="region" aria-label="Chosen names" className="flex flex-wrap items-center gap-2 border-t border-slate-600 bg-slate-900 px-4 py-2 pr-48 text-sm text-slate-200">
      <span className="tabular-nums">{n} chosen</span>
      <button className={button} disabled={n < 2 || n > 6} title={n > 6 ? "Six at most" : n < 2 ? "Choose at least two" : undefined} onClick={() => q.go("compare")}>Compare</button>
      {n > 1 && <Link className={clsx(button, "flex items-center")} to={`${sectionUrl("portfolios", "new")}?names=${encodeURIComponent(q.picked.join(","))}`}>Portfolio</Link>}
      <Link className={clsx(button, "flex items-center")} to={`/workspace?add=${encodeURIComponent(q.picked.slice(0, 6).join(","))}`}>Charts</Link>
      <select aria-label="Add to a list" value="" onChange={e => { if (e.target.value) void add(e.target.value); }} className={field}><option value="">Add to a list</option>{hand.map(u => <option key={u.name} value={u.name}>{u.agent ? "Agent may trade" : u.name}</option>)}</select>
      <AdminKeyBox />
      <button className="ml-auto text-slate-400 hover:text-slate-200" onClick={() => q.set({ pick: null }, true)}>Clear</button>
      {said && <span role="status" className="basis-full text-xs text-slate-300">{said}</span>}
    </div>
  );
}
