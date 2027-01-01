import { useEffect, useState } from "react";
import clsx from "clsx";
import { Link2, Link2Off, Plus, Trash2, X } from "lucide-react";
import { hue } from "./ChartView";
import {
  fitRange, isPriceSource, newPanel, parseLine, writeLine, type Catalog, type ChartType, type LineSpec, type PageContext, type Panel, type RangeId, type SourceId, type ViewId,
} from "@/lib/charts";

export const control = "h-9 w-full rounded-lg border border-slate-600 bg-slate-800 px-2 text-[13px] text-slate-100 disabled:opacity-50";
const label = "block text-[12px] text-slate-300";

const VIEWS: Record<ViewId, string> = { auto: "Best fit", growth: "Growth from 100", actual: "Real values", scaled: "Growth, scaled to equal movement", delta: "Delta", gamma: "Gamma", theta: "Theta", vega: "Vega" };

/** Every chart by group; one that cannot work with the present choice still shows, with its reason. */
export function TypeList({ cat, current, onPick }: { cat: Catalog; current?: string; onPick: (t: ChartType) => void }) {
  const groups = [...new Set(cat.types.map(t => t.group))];
  return (
    <div className="space-y-3">
      {groups.map(g => (
        <div key={g}>
          <div className="px-1 pb-1 text-[12px] text-slate-400">{g}</div>
          {cat.types.filter(t => t.group === g).map(t => (
            <button key={t.id} type="button" onClick={() => onPick(t)} aria-pressed={current === t.id}
              className={clsx("flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left", current === t.id ? "bg-brand-600/25" : "hover:bg-slate-800")}>
              <span className="min-w-0"><span className="block text-[13px] text-slate-100">{t.name}</span><span className="block text-[12px] text-slate-400">{t.missing ? "Not available yet" : t.hint}</span></span>
              <span className="ml-auto shrink-0 pt-0.5 font-mono text-[11px] text-slate-400">{t.code}</span>
            </button>
          ))}
        </div>
      ))}
    </div>
  );
}

/** One line of a chart: where it comes from, which symbol, which series. */
function LineEdit({ value, i, type, cat, follows, onChange, onRemove }: {
  value: string; i: number; type: ChartType; cat: Catalog; follows: boolean; onChange: (v: string) => void; onRemove?: () => void;
}) {
  const l = parseLine(value);
  const [code, setCode] = useState(l.code);
  useEffect(() => setCode(l.code), [l.code]);
  const src = cat.sources.find(s => s.id === (l.source || "auto"))!;
  const put = (n: Partial<LineSpec>) => onChange(writeLine({ ...l, ...n }));
  const choose = (id: string) => {
    const s = cat.sources.find(x => x.id === id)!;
    if (s.codes) onChange(writeLine({ source: id, code: s.codes[0].id, field: "" }));
    else onChange(writeLine({ source: id === "auto" ? "" : id, code: isPriceSource(l.source) ? l.code : "SPY", field: isPriceSource(l.source) ? l.field : "" }));
  };
  const commit = () => { const c = code.trim().toUpperCase(); if (c && c !== l.code) put({ code: c }); else setCode(l.code); };
  const fixed = type.sources.length === 1;
  return (
    <fieldset className="space-y-2 rounded-lg border border-slate-600 p-2.5">
      <legend className="flex items-center gap-1.5 px-1 text-[12px] text-slate-300">
        {type.max > 1 && <i aria-hidden className="inline-block h-[3px] w-3 rounded" style={{ background: hue(i) }} />}{type.max > 1 ? `Line ${i + 1}` : "Data"}
      </legend>
      {follows ? <p className="text-[13px] text-slate-200">{l.code} <span className="text-slate-400">follows the page</span></p> : (
        <>
          <label className={label}>Source
            <select className={clsx(control, "mt-1")} value={fixed ? type.sources[0] : l.source || "auto"} disabled={fixed} onChange={e => choose(e.target.value)}>
              {cat.sources.filter(s => (s.id !== "option" || l.source === "option") && type.sources.includes(s.id) || (s.id === "auto" && !fixed)).map(s => <option key={s.id} value={s.id} disabled={!!s.why_not}>{s.id === "auto" ? "Same as the chart" : s.name}{s.why_not ? " (not connected)" : ""}</option>)}
            </select></label>
          {src.codes ? (
            <label className={label}>Series
              <select className={clsx(control, "mt-1")} value={l.code} onChange={e => put({ code: e.target.value })}>{src.codes.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
          ) : (
            <label className={label}>Symbol
              <input className={clsx(control, "mt-1 uppercase")} value={code} maxLength={21} spellCheck={false} onChange={e => setCode(e.target.value)} onBlur={commit} onKeyDown={e => e.key === "Enter" && commit()} /></label>
          )}
        </>
      )}
      {!src.codes && type.sources.includes("fred") && (
        <label className={label}>Series
          <select className={clsx(control, "mt-1")} value={l.field} onChange={e => put({ field: e.target.value })}>{src.fields!.map(f => <option key={f.id} value={f.id}>{f.name}</option>)}</select></label>
      )}
      {onRemove && <button type="button" onClick={onRemove} className="text-[12px] text-slate-300 underline hover:text-slate-100">Remove this line</button>}
    </fieldset>
  );
}

/** What can be changed about one chart. Every change shows at once in the chart beside it. */
export default function EditPane({ panel, cat, page, onChange, onRemove, onClose }: {
  panel: Panel; cat: Catalog; page: PageContext; onChange: (p: Panel) => void; onRemove: () => void; onClose: () => void;
}) {
  const type = cat.types.find(t => t.id === panel.type)!;
  const [size, setSize] = useState(panel.size ? String(panel.size) : "");
  useEffect(() => setSize(panel.size ? String(panel.size) : ""), [panel.size, panel.type]);
  const lead = parseLine(panel.symbols[0] ?? "");
  const follows = panel.linked && isPriceSource(lead.source);
  const shown = panel.symbols.map((s, i) => (i === 0 && follows ? writeLine({ source: "", code: page.symbol, field: lead.field }) : s));

  const pick = (t: ChartType) => {
    if (t.id === panel.type) return;
    // Keep what still makes sense: the lines, if the new chart can take their sources.
    const keep = shown.map(parseLine).filter(l => t.sources.includes(l.source || "auto") || (!l.source && t.sources.includes("yahoo")))
      .map(l => writeLine(t.sources.includes("fred") ? l : { ...l, field: "" })).filter((s, i, a) => a.indexOf(s) === i).slice(0, t.max);
    const fresh = newPanel(t, { ...page, symbol: isPriceSource(lead.source) && panel.symbols.length ? parseLine(shown[0]).code : page.symbol });
    const enough = t.max > 0 && keep.length >= t.min;
    const symbols = enough ? keep : fresh.symbols;
    onChange({ ...panel, type: t.id, symbols, linked: enough || t.max === 0 ? panel.linked : fresh.linked && panel.linked, range: fitRange(t, panel.range), size: undefined, view: "auto" });
  };
  const setLine = (i: number, v: string) => onChange({ ...panel, symbols: (follows && i > 0 ? [panel.symbols[0], ...shown.slice(1)] : shown).map((s, k) => (k === i ? v : s)) });
  const commitSize = () => { const n = Number(size); onChange({ ...panel, size: size.trim() && Number.isFinite(n) && n > 0 ? n : undefined }); };

  return (
    <aside aria-label={`Edit ${type.name}`} className="flex h-full w-full flex-col border-l border-slate-600 bg-slate-900" data-testid="chart-edit">
      <header className="flex h-11 shrink-0 items-center border-b border-slate-600 px-4">
        <h2 className="text-[14px] font-semibold text-slate-100">Edit chart</h2>
        <button onClick={onClose} aria-label="Close" className="ml-auto rounded p-1.5 text-slate-300 hover:bg-slate-800"><X size={16} /></button>
      </header>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
        <button type="button" onClick={() => onChange(panel.linked ? { ...panel, linked: false, symbols: shown, range: fitRange(type, page.range), source: page.source } : { ...panel, linked: true })}
          aria-pressed={panel.linked} className="flex w-full items-center gap-3 rounded-lg border border-slate-600 px-3 py-2 text-left hover:bg-slate-800">
          {panel.linked ? <Link2 size={16} className="text-brand-300" /> : <Link2Off size={16} className="text-slate-400" />}
          <span><span className="block text-[13px] text-slate-100">{panel.linked ? "Follows the page" : "Has its own settings"}</span>
            <span className="block text-[12px] text-slate-400">{panel.linked ? "Symbol, period and source come from the bar above" : "Press to follow the page again"}</span></span>
        </button>

        {type.max > 0 && shown.map((s, i) => (
          <LineEdit key={i} i={i} value={s} type={type} cat={cat} follows={follows && i === 0} onChange={v => setLine(i, v)}
            onRemove={shown.length > type.min && !(follows && i === 0) ? () => onChange({ ...panel, symbols: panel.symbols.filter((_, k) => k !== i) }) : undefined} />
        ))}
        {shown.length < type.max && type.max > 1 && (
          <button type="button" onClick={() => { const next = ["QQQ", "TLT", "GLD", "BTC-USD", "EURUSD=X", "IWM", "USO", "SPY"].find(x => !shown.includes(x))!; onChange({ ...panel, symbols: [...panel.symbols, next] }); }}
            className="flex items-center gap-1.5 text-[13px] text-brand-300 hover:text-brand-200"><Plus size={14} />Add a line</button>
        )}
        {type.views && <label className={label}>{type.id === "compare" ? "Compare as" : "Show"}
          <select className={clsx(control, "mt-1")} value={panel.view} onChange={e => onChange({ ...panel, view: e.target.value as ViewId })}>{type.views.map(v => <option key={v} value={v}>{VIEWS[v]}</option>)}</select></label>}
        {type.ranges.length > 0 && <label className={label}>Period
          <select className={clsx(control, "mt-1")} disabled={panel.linked} value={fitRange(type, panel.linked ? page.range : panel.range)} onChange={e => onChange({ ...panel, range: e.target.value as RangeId })}>{type.ranges.map(r => <option key={r}>{r}</option>)}</select></label>}
        {!panel.linked && type.sources.length > 1 && <label className={label}>Source for this chart
          <select className={clsx(control, "mt-1")} value={panel.source} onChange={e => onChange({ ...panel, source: e.target.value as SourceId })}>
            {cat.sources.filter(s => isPriceSource(s.id)).map(s => <option key={s.id} value={s.id} disabled={!!s.why_not}>{s.name}{s.why_not ? " (not connected)" : ""}</option>)}</select></label>}
        {type.size && <label className={label}>{type.size}
          <input className={clsx(control, "mt-1")} inputMode="decimal" value={size} placeholder="Chosen for you" onChange={e => setSize(e.target.value)} onBlur={commitSize} onKeyDown={e => e.key === "Enter" && commitSize()} /></label>}

        <div><h3 className="pb-2 text-[13px] font-semibold text-slate-100">Chart type</h3><TypeList cat={cat} current={panel.type} onPick={pick} /></div>
      </div>
      <footer className="shrink-0 border-t border-slate-600 p-3">
        <button onClick={onRemove} className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-[13px] text-slate-300 hover:bg-slate-800 hover:text-slate-100"><Trash2 size={14} />Remove chart</button>
      </footer>
    </aside>
  );
}
