/**
 * Workspace: one to six charts on one page. The bar on top sets symbol, period and source for every
 * linked chart; a chart can be unlinked and keep its own.
 *   /workspace/<name>                 the charts
 *   /workspace/<name>/<chart>         one chart being edited, beside the others
 *   /workspace/<name>/<chart>/full    that chart alone
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import clsx from "clsx";
import { Link2, Link2Off, Maximize2, Minimize2, Plus, SlidersHorizontal, Table2, X } from "lucide-react";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import {
  age, chartsApi, effective, isPriceSource, newPanel, num, parseLine, queryFor, readCommand, sayLine,
  type Catalog, type ChartData, type ChartType, type PageContext, type Panel, type RangeId, type SourceId, type WorkspaceData,
} from "@/lib/charts";
import ErrorBoundary from "@/components/ErrorBoundary";
import ChartView, { toTable, type Shared } from "./ChartView";
import ChartInfo from "./ChartInfo";
import EditPane, { TypeList, control } from "./EditPane";
import { store, useWorkspaces } from "./store";

const LIVE = ["ticks", "footprint", "depth"];

function useChart(query: string, live: boolean) {
  const [state, setState] = useState<{ query: string; data: ChartData | null; error: string | null; at: number }>({ query, data: null, error: null, at: 0 });
  useEffect(() => {
    let stop = false, timer = 0;
    const ctl = new AbortController();
    const load = async () => {
      if (!document.hidden) {
        try { const data = await chartsApi.data(query, ctl.signal); if (!stop) setState({ query, data, error: null, at: Date.now() }); }
        catch (e) { if (!stop) setState(s => ({ query, data: s.query === query ? s.data : null, error: (e as Error).message, at: s.at })); }
      }
      if (!stop) timer = window.setTimeout(load, live ? 10_000 : 60_000);
    };
    void load();
    const wake = () => { if (!document.hidden) { window.clearTimeout(timer); void load(); } };
    document.addEventListener("visibilitychange", wake);
    return () => { stop = true; ctl.abort(); window.clearTimeout(timer); document.removeEventListener("visibilitychange", wake); };
  }, [query, live]);
  // While a new question is on its way the old picture stays, dimmed, so the page does not jump.
  return { ...state, loading: state.query !== query || (!state.data && !state.error) };
}

const iconButton = "rounded p-1.5 text-slate-300 hover:bg-slate-700 hover:text-slate-100";

function ChartPanel({ panel, type, page, shared, open, full, onEdit, onFull, onLink, cls }: {
  panel: Panel; type: ChartType; page: PageContext; shared: Shared; open: boolean; full: boolean; onEdit: () => void; onFull: () => void; onLink: () => void; cls?: string;
}) {
  const query = queryFor(panel, type, page), e = effective(panel, type, page);
  const { data, error, loading } = useChart(query, LIVE.includes(type.id) || (e.range === "1D" && type.ranges.length > 0));
  const [table, setTable] = useState(false);
  const names = e.symbols.map(sayLine).join(", ");
  const rows = useMemo(() => (table && data?.status === "ok" ? toTable(data) : null), [table, data]);
  return (
    <section aria-label={`${type.name} ${names}`} data-testid={`chart-${type.id}`}
      className={clsx("flex min-h-[250px] min-w-0 flex-col border bg-[var(--chart-bg)] lg:min-h-0", open ? "border-brand-400" : "border-slate-600", cls)}>
      <header className="flex h-8 shrink-0 items-center gap-2 border-b border-slate-600 bg-slate-900 pl-2 pr-1">
        <span className="font-mono text-[11px] text-slate-400" title="Type this code to draw this chart">{type.code}</span>
        <h2 className="truncate text-[13px] font-semibold text-slate-100">{names || type.name}</h2>
        <span className="truncate text-[12px] text-slate-400">{names ? (type.id === "greeks-strike" ? `${panel.view === "auto" ? "delta" : panel.view} by strike` : type.name) : ""}{type.ranges.length ? `${names ? ", " : ""}${e.range}` : ""}</span>
        <span className="ml-auto flex shrink-0 items-center">
          <span className="mr-1 flex"><ChartInfo type={type.id} title={`${type.name}${names ? `: ${names}` : ""}`} symbols={e.symbols} data={loading ? null : data} link={e.symbols.length > 1} /></span>
          <button className={iconButton} onClick={onLink} aria-pressed={panel.linked} title={panel.linked ? "Follows the page. Press to keep its own settings" : "Has its own settings. Press to follow the page"} aria-label={panel.linked ? "Stop following the page" : "Follow the page"}>
            {panel.linked ? <Link2 size={14} className="text-brand-300" /> : <Link2Off size={14} className="text-slate-400" />}</button>
          <button className={iconButton} onClick={() => setTable(t => !t)} aria-pressed={table} title={table ? "Show the chart" : "Show as a table"} aria-label={table ? "Show the chart" : "Show as a table"}><Table2 size={14} /></button>
          <button className={iconButton} onClick={onFull} title={full ? "Show all charts" : "Show only this chart"} aria-label={full ? "Show all charts" : "Show only this chart"}>{full ? <Minimize2 size={14} /> : <Maximize2 size={14} />}</button>
          <button className={iconButton} onClick={onEdit} aria-expanded={open} title="Change this chart" aria-label="Change this chart"><SlidersHorizontal size={14} /></button>
        </span>
      </header>
      <div className={clsx("min-h-0 flex-1 transition-opacity", loading && data && "opacity-40")} aria-busy={loading}>
        {loading && !data && <p className="p-4 text-[13px] text-slate-400">Loading…</p>}
        {!loading && error && !data && <p role="alert" className="p-4 text-[13px] text-red-400">{error}</p>}
        {data?.status === "unavailable" && <div className="flex h-full items-center justify-center p-6"><p className="max-w-sm text-center text-[13px] leading-relaxed text-slate-300">{data.reason}</p></div>}
        {data?.status === "ok" && (rows ? (
          <div className="h-full overflow-auto"><table className="w-full text-[12px] text-slate-200">
            <thead className="sticky top-0 bg-slate-900 text-slate-400"><tr>{rows.cols.map(c => <th key={c} className="px-2 py-1 text-right font-normal first:text-left">{c}</th>)}</tr></thead>
            <tbody>{rows.rows.slice(0, 500).map((r, i) => <tr key={i} className="border-t border-slate-700">{r.map((x, j) => <td key={j} className="px-2 py-1 text-right tabular-nums first:text-left">{x}</td>)}</tr>)}</tbody></table></div>
        ) : <ErrorBoundary key={query} name="This chart"><ChartView d={data} shared={shared} /></ErrorBoundary>)}
      </div>
      {data?.status === "ok" && (
        <footer className="flex shrink-0 items-start gap-2 border-t border-slate-700 px-2 py-1 text-[11px] leading-4 text-slate-400">
          <span className="min-w-0 truncate" title={data.note ?? undefined}>{data.note ?? ""}</span>
          <span className={clsx("ml-auto shrink-0", error && "text-red-400")} title={data.as_of}>{data.source.split(",")[0]}{data.source.includes("Kraken") && data.source.includes("Yahoo") ? " and Kraken" : ""}, {error ? "not updated since " : ""}{age(data.as_of)}</span>
        </footer>
      )}
    </section>
  );
}

/** Six is the most; an odd number gives the first chart the double place. */
const LAYOUT = ["", "lg:grid-cols-1", "lg:grid-cols-2", "lg:grid-cols-2", "lg:grid-cols-2", "lg:grid-cols-3", "lg:grid-cols-3"];

function PageBar({ w, cat, full, onContext, onAdd, onOpen }: { w: WorkspaceData; cat: Catalog; full: boolean; onContext: (c: Partial<PageContext>) => void; onAdd: (p: Panel) => void; onOpen: () => void }) {
  const [text, setText] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (e.key === "/" && !e.ctrlKey && !e.metaKey && !/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) && !el.isContentEditable) { e.preventDefault(); input.current?.focus(); }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const run = () => {
    const c = readCommand(text, cat);
    setMsg(null);
    if (c.type) {
      if (c.symbols.length && (c.symbols.length < c.type.min || c.symbols.length > c.type.max)) return setMsg(c.type.max === 0 ? `${c.type.name} takes no symbol.` : `${c.type.name} takes ${c.type.min === c.type.max ? c.type.min : `${c.type.min} to ${c.type.max}`} symbol${c.type.max > 1 ? "s" : ""}.`);
      if (full) return setMsg(`Six charts is the most. Remove one, or change one with its settings button.`);
      onAdd(newPanel(c.type, w.context, c.symbols, c.range, c.source));
    } else if (c.symbols.length > 1) {
      return setMsg("Add a chart code to compare, for example SPY TLT COMP.");
    } else if (c.symbols.length || c.range || c.source) {
      const l = c.symbols[0] ? parseLine(c.symbols[0]) : null;
      if (l && (l.source || l.field)) return setMsg("Add a chart code, for example GP for a line.");
      onContext({ ...(l && { symbol: l.code }), ...(c.range && { range: c.range }), ...(c.source && { source: c.source }) });
    } else return;
    setText("");
  };
  return (
    <div className="shrink-0 border-b border-slate-600 bg-slate-900 px-3 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <form className="flex min-w-[210px] flex-1 sm:max-w-md" onSubmit={e => { e.preventDefault(); run(); }}>
          <input ref={input} value={text} onChange={e => { setText(e.target.value); setMsg(null); }} spellCheck={false} aria-label="Symbol or command"
            placeholder="AAPL, or AAPL GPC 1Y, then Enter" className={clsx(control, "font-mono uppercase placeholder:font-sans placeholder:normal-case placeholder:text-slate-400")} />
        </form>
        <span className="text-[13px] text-slate-300">Linked charts show <b className="text-slate-100">{w.context.symbol}</b></span>
        <div className="flex overflow-hidden rounded-lg border border-slate-600" role="group" aria-label="Period">
          {cat.ranges.map(r => <button key={r} aria-pressed={w.context.range === r} onClick={() => onContext({ range: r as RangeId })}
            className={clsx("h-9 px-2.5 text-[12px]", w.context.range === r ? "bg-brand-600 font-semibold text-white" : "text-slate-300 hover:bg-slate-800")}>{r}</button>)}
        </div>
        <label className="flex items-center gap-2 text-[13px] text-slate-300">Source
          <select className={clsx(control, "w-auto")} value={w.context.source} onChange={e => onContext({ source: e.target.value as SourceId })}>
            {cat.sources.filter(s => isPriceSource(s.id)).map(s => <option key={s.id} value={s.id} disabled={!!s.why_not}>{s.name}{s.why_not ? " (not connected)" : ""}</option>)}</select></label>
        <button onClick={onOpen} disabled={full} title={full ? "Six charts is the most" : undefined}
          className="ml-auto flex h-9 items-center gap-1.5 rounded-lg bg-brand-600 px-3 text-[13px] font-semibold text-white hover:bg-brand-500 disabled:opacity-40"><Plus size={15} />Add chart</button>
      </div>
      {msg && <p role="alert" className="pt-1.5 text-[13px] text-red-400">{msg}</p>}
    </div>
  );
}

function Rename({ w, onDone }: { w: WorkspaceData; onDone: () => void }) {
  const [name, setName] = useState(w.name), [sure, setSure] = useState(false), [err, setErr] = useState<string | null>(null);
  const navigate = useNavigate();
  return (
    <form className="flex flex-wrap items-center gap-2 border-b border-slate-600 bg-slate-900 px-3 py-2 text-[13px]" onSubmit={e => { e.preventDefault(); if (name.trim()) { store.update(w.id, x => ({ ...x, name: name.trim() })); onDone(); } }}>
      <label className="flex items-center gap-2 text-slate-300">Name<input className={clsx(control, "w-56")} value={name} maxLength={60} onChange={e => setName(e.target.value)} /></label>
      <button className="h-9 rounded-lg bg-brand-600 px-3 font-semibold text-white disabled:opacity-40" disabled={!name.trim()}>Save name</button>
      <button type="button" className="h-9 rounded-lg px-3 text-slate-300 hover:bg-slate-800" onClick={onDone}>Cancel</button>
      <button type="button" className="ml-auto h-9 rounded-lg px-3 text-red-400 hover:bg-slate-800" onClick={() => { if (!sure) return setSure(true); store.remove(w.id).then(() => { onDone(); navigate("/workspace"); }, e => setErr((e as Error).message)); }}>
        {sure ? `Yes, delete “${w.name}” and its ${w.panels.length} charts` : "Delete workspace"}</button>
      {err && <span role="alert" className="text-red-400">{err}</span>}
    </form>
  );
}

export default function Workspace() {
  const { list, error, unsaved } = useWorkspaces();
  const { sub, entity, detail, go } = useDrillDown("workspace");
  const [params, setParams] = useSearchParams();
  const [cat, setCat] = useState<Catalog | null>(null);
  const [catError, setCatError] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const [naming, setNaming] = useState(false);
  const [gone, setGone] = useState<{ panel: Panel; at: number; id: string } | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const shared = useMemo(() => ({ hover, setHover }), [hover]);

  const loadCatalog = useCallback(() => { chartsApi.catalog().then(c => { setCat(c); setCatError(null); }, e => setCatError((e as Error).message)); }, []);
  useEffect(loadCatalog, [loadCatalog]);
  const w = sub ? list?.find(x => x.id === sub) : list?.[0];
  const panel = w?.panels.find(p => p.id === entity), type = panel && cat?.types.find(t => t.id === panel.type);
  useCrumbLabel(w ? `/workspace/${w.id}` : null, w?.name);
  useCrumbLabel(w && panel ? `/workspace/${w.id}/${panel.id}` : null, type?.name);
  useCrumbLabel(w && panel ? `/workspace/${w.id}/${panel.id}/full` : null, "Alone");
  useEffect(() => { setPicking(false); setNaming(false); }, [sub]);
  useEffect(() => { if (!gone) return; const t = window.setTimeout(() => setGone(null), 10_000); return () => window.clearTimeout(t); }, [gone]);

  const full = !!w && !!cat && w.panels.length >= cat.max_panels;
  const add = (p: Panel) => { if (w && !full) { store.update(w.id, x => ({ ...x, panels: [...x.panels, p] })); setPicking(false); } };

  // Another page asked for the workspace of one name: /workspace?focus=AAPL
  const focus = params.get("focus"), navigate = useNavigate();
  const [noFocus, setNoFocus] = useState<string | null>(null);
  useEffect(() => {
    if (!focus) return;
    let here = true;
    setNoFocus(null);
    store.focus(focus, params.get("about")).then(id => here && navigate(`/workspace/${id}`, { replace: true }), e => here && setNoFocus((e as Error).message));
    return () => { here = false; };
  }, [focus]);   // eslint-disable-line react-hooks/exhaustive-deps

  // Another page asked for a chart: /workspace?add=AAPL, or AAPL,MSFT
  const asked = params.get("add");
  const [askedFull, setAskedFull] = useState<string | null>(null);
  useEffect(() => {
    if (!asked || !w || !cat) return;
    if (full) setAskedFull(asked);
    else {
      const names = asked.toUpperCase().split(",").map(s => s.trim().replace("/", "-")).filter(Boolean).slice(0, 6);   // several names: one chart that compares them
      add(newPanel(cat.types.find(t => t.id === (names.length > 1 ? "compare" : "candles"))!, w.context, names));
    }
    setParams({}, { replace: true });
  }, [asked, w?.id, !!cat]);   // eslint-disable-line react-hooks/exhaustive-deps

  if (focus) return noFocus ? <p role="alert" className="p-6 text-sm text-red-400">The workspace of {focus} could not be opened: {noFocus} <Link className="underline" to="/workspace">Show the workspaces</Link></p>
    : <p className="p-6 text-sm text-slate-300">Opening the workspace of {focus}…</p>;
  if ((error && !list) || (catError && !cat)) return (
    <p role="alert" className="p-6 text-sm text-red-400">{error ?? catError} <button className="underline" onClick={() => { void store.load(); loadCatalog(); }}>Try again</button></p>);
  if (!list || !cat) return <p className="p-6 text-sm text-slate-300">Loading…</p>;
  if (!w) return <p className="p-6 text-sm text-slate-300">{list.length ? "This workspace does not exist. Choose one in the menu." : "There is no workspace yet. Make one in the menu."}</p>;

  const change = (p: Panel) => store.update(w.id, x => ({ ...x, panels: x.panels.map(q => (q.id === p.id ? p : q)) }));
  const remove = (p: Panel) => { setGone({ panel: p, at: w.panels.indexOf(p), id: w.id }); store.update(w.id, x => ({ ...x, panels: x.panels.filter(q => q.id !== p.id) })); go(w.id); };
  const alone = detail === "full" && panel;
  const shown = alone ? [panel] : w.panels, n = shown.length;
  const link = (p: Panel) => {
    const t = cat.types.find(x => x.id === p.type)!, e = effective(p, t, w.context);
    change(p.linked ? { ...p, linked: false, ...e } : { ...p, linked: true });
  };

  return (
    <div className="flex h-full flex-col" data-testid="workspace">
      <PageBar w={w} cat={cat} full={full} onContext={c => store.update(w.id, x => ({ ...x, context: { ...x.context, ...c } }))} onAdd={add} onOpen={() => { setPicking(p => !p); if (entity) go(w.id); }} />
      {naming && <Rename key={w.id} w={w} onDone={() => setNaming(false)} />}
      {unsaved && <p role="alert" className="border-b border-slate-600 px-3 py-1.5 text-[13px] text-red-400">Your last change is not saved: {unsaved} <button className="underline" onClick={() => void store.flush(w.id)}>Save again</button></p>}
      {askedFull && <p role="alert" className="border-b border-slate-600 px-3 py-1.5 text-[13px] text-slate-200">{askedFull} was not added: six charts is the most. <button className="underline" onClick={() => setAskedFull(null)}>Close</button></p>}
      {gone && gone.id === w.id && <p role="status" className="border-b border-slate-600 px-3 py-1.5 text-[13px] text-slate-200">Chart removed. {!full && <button className="underline" onClick={() => { store.update(w.id, x => ({ ...x, panels: [...x.panels.slice(0, gone.at), gone.panel, ...x.panels.slice(gone.at)] })); setGone(null); }}>Put it back</button>}</p>}

      <div className={clsx("grid min-h-0 flex-1 grid-rows-[minmax(0,1fr)]", (panel || picking) && "lg:grid-cols-[minmax(0,1fr)_320px]")}>
        <div className={clsx("min-h-0 overflow-y-auto p-1.5", (panel || picking) && "hidden lg:block")}>
          {n === 0 ? (
            <div className="mx-auto max-w-md py-16 text-center"><h2 className="text-lg font-semibold text-slate-100">Add your first chart</h2>
              <p className="mt-2 text-[14px] text-slate-300">Press Add chart, or type a symbol and a code above, such as SPY GPC. A workspace holds up to six charts.</p></div>
          ) : (
            <div className={clsx("grid gap-1.5 lg:h-full lg:auto-rows-[minmax(190px,1fr)]", (panel || picking) && !alone && n > 1 ? "lg:grid-cols-2" : LAYOUT[n])}>
              {shown.map((p, i) => {
                const t = cat.types.find(x => x.id === p.type)!;
                return <ChartPanel key={p.id} panel={p} type={t} page={w.context} shared={shared} open={p.id === entity && !alone} full={!!alone}
                  onEdit={() => { setPicking(false); if (p.id === entity && !alone) go(w.id); else go(w.id, p.id); }} onFull={() => (alone ? go(w.id) : go(w.id, p.id, "full"))} onLink={() => link(p)}
                  cls={i === 0 && (n === 3 || n === 5) && !alone ? "lg:col-span-2" : undefined} />;
              })}
            </div>
          )}
        </div>
        {picking && !panel && (
          <aside aria-label="Add a chart" className="flex min-h-0 flex-col border-l border-slate-600 bg-slate-900" data-testid="chart-picker">
            <header className="flex h-11 shrink-0 items-center border-b border-slate-600 px-4"><h2 className="text-[14px] font-semibold text-slate-100">Add a chart</h2>
              <span className="ml-2 text-[12px] text-slate-400">{w.panels.length} of {num(cat.max_panels, 0)}</span>
              <button onClick={() => setPicking(false)} aria-label="Close" className="ml-auto rounded p-1.5 text-slate-300 hover:bg-slate-800"><X size={16} /></button></header>
            <div className="min-h-0 flex-1 overflow-y-auto p-3"><TypeList cat={cat} onPick={t => add(newPanel(t, w.context))} /></div>
          </aside>
        )}
        {panel && !alone && <EditPane key={panel.id} panel={panel} cat={cat} page={w.context} onChange={change} onRemove={() => remove(panel)} onClose={() => go(w.id)} />}
      </div>
      <footer className="flex h-7 shrink-0 items-center gap-3 border-t border-slate-600 pl-3 pr-44 text-[12px] text-slate-400">
        <span>{w.panels.length} of {num(cat.max_panels, 0)} charts</span>
        <button className="underline hover:text-slate-200" onClick={() => setNaming(x => !x)}>Rename or delete</button>
        <span className="ml-auto hidden sm:block">Prices here are for looking at; orders use the platform's own checks</span>
      </footer>
    </div>
  );
}
