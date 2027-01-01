import { useEffect, useId, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { createPortal } from "react-dom";
import clsx from "clsx";
import { Info as Mark } from "lucide-react";
import { explain, type Entry } from "@/lib/glossary";

/** How much the reader wants to be told. "off" hides every mark. Kept on this computer. */
export const LEVELS = ["novice", "competent", "expert", "master"] as const;
export type Level = typeof LEVELS[number];
export const LEVEL_NAME: Record<Level, string> = { novice: "Novice", competent: "Competent", expert: "Expert", master: "Master" };
const KEY = "ga-explain", heard = new Set<() => void>();
const read = (): Level | "off" => { try { const v = localStorage.getItem(KEY); return v === "off" || LEVELS.includes(v as Level) ? v as Level | "off" : "novice"; } catch { return "novice"; } };
let now = read();
export function setLevel(v: Level | "off") { now = v; try { localStorage.setItem(KEY, v); } catch { /* kept for this visit */ } heard.forEach(f => f()); }
export const useLevel = () => useSyncExternalStore(f => { heard.add(f); return () => heard.delete(f); }, () => now);

const WIDTH = 340;

/** The mark ⓘ: hover or focus shows the explanation, a click keeps it open, Escape closes it. */
export function Info({ entry, name, children }: { entry: Entry; name: string; children?: ReactNode }) {
  const level = useLevel(), id = useId();
  const at = useRef<HTMLSpanElement>(null), card = useRef<HTMLDivElement>(null), timer = useRef<number>();
  const [open, setOpen] = useState(false), [kept, setKept] = useState(false), [place, setPlace] = useState<{ left: number; top: number }>();
  const soon = (v: boolean, ms: number) => { window.clearTimeout(timer.current); timer.current = window.setTimeout(() => setOpen(v), ms); };
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const shown = open || kept;
  useLayoutEffect(() => {
    if (!shown) { setPlace(undefined); return; }
    const r = at.current!.getBoundingClientRect(), h = card.current?.offsetHeight ?? 160, w = Math.min(WIDTH, window.innerWidth - 16);
    setPlace({ left: Math.max(8, Math.min(r.left, window.innerWidth - w - 8)), top: r.bottom + 6 + h > window.innerHeight && r.top > h + 12 ? r.top - h - 6 : r.bottom + 6 });
  }, [shown, level]);
  useEffect(() => {
    if (!shown) return;
    const close = () => { setOpen(false); setKept(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
    const away = (e: PointerEvent) => { const t = e.target as Node; if (!card.current?.contains(t) && !at.current?.contains(t)) close(); };
    const move = (e: Event) => { if (!card.current?.contains(e.target as Node)) close(); };
    document.addEventListener("keydown", key, true); document.addEventListener("pointerdown", away); document.addEventListener("scroll", move, true);
    return () => { document.removeEventListener("keydown", key, true); document.removeEventListener("pointerdown", away); document.removeEventListener("scroll", move, true); };
  }, [shown]);
  if (level === "off") return <>{children}</>;
  return (
    <span ref={at} className="inline-flex items-center gap-1" onPointerEnter={e => e.pointerType === "mouse" && soon(true, 180)} onPointerLeave={() => soon(false, 160)}>
      {children}
      <button type="button" aria-label={`What is ${name}?`} aria-expanded={shown} aria-describedby={shown ? id : undefined} data-testid="info"
        onClick={e => { e.stopPropagation(); e.preventDefault(); setKept(!kept); setOpen(!kept); }} onFocus={e => e.currentTarget.matches(":focus-visible") && setOpen(true)} onBlur={() => !kept && soon(false, 160)}
        className={clsx("relative shrink-0 rounded-full after:absolute after:-inset-1.5 hover:text-brand-400", kept ? "text-brand-400" : "text-slate-500")}><Mark size={13} aria-hidden /></button>
      {shown && createPortal(
        <div ref={card} id={id} role="tooltip" data-testid="info-card" onPointerEnter={() => soon(true, 0)} onPointerLeave={() => soon(false, 160)} onClick={e => e.stopPropagation()}
          style={{ width: `min(${WIDTH}px, calc(100vw - 16px))`, left: place?.left ?? 0, top: place?.top ?? 0, visibility: place ? "visible" : "hidden" }}
          className="fixed z-[80] rounded-lg border border-slate-500 bg-slate-800 p-3 text-left text-[13px] font-normal normal-case leading-relaxed tracking-normal text-slate-200 shadow-xl">
          <div className="font-semibold text-slate-100">{name}</div>
          <p className="mt-1 whitespace-pre-line">{entry[level]}</p>
          <div role="group" aria-label="How much to explain" className="mt-2.5 flex gap-1 border-t border-slate-600 pt-2">{LEVELS.map(l => (
            <button key={l} type="button" aria-pressed={l === level} onClick={() => { setKept(true); setLevel(l); }}
              className={clsx("rounded px-1.5 py-0.5 text-xs", l === level ? "bg-brand-600 text-white" : "text-slate-300 hover:bg-slate-700")}>{LEVEL_NAME[l]}</button>))}</div>
        </div>, document.body)}
    </span>
  );
}

/** A word of the interface with its explanation from the glossary. A word without an entry is shown as it is. */
export function Term({ children, id }: { children: ReactNode; id?: string }) {
  const key = id ?? (typeof children === "string" ? children : Array.isArray(children) ? children.join("") : "");
  const entry = explain(key);
  return entry ? <Info entry={entry} name={entry.name ?? (typeof children === "string" ? children : key)}>{children}</Info> : <>{children}</>;
}

/** One figure: its name with the explanation, the value, and a short remark. */
export function Stat({ label, value, note, tone, id }: { label: string; value: ReactNode; note?: ReactNode; tone?: "good" | "bad" | "warn"; id?: string }) {
  return (
    <div className="min-w-0 rounded-lg border border-slate-600 bg-slate-900 px-3 py-2.5">
      <div className="text-xs text-slate-400"><Term id={id}>{label}</Term></div>
      <div className={clsx("mt-1 whitespace-nowrap text-lg font-semibold tabular-nums", tone === "good" ? "text-emerald-400" : tone === "bad" ? "text-red-400" : tone === "warn" ? "text-amber-300" : "text-slate-100")}>{value}</div>
      {note && <div className="mt-0.5 text-xs text-slate-400">{note}</div>}
    </div>
  );
}

/** One block of a page with its title, its explanation and what can be done with it. */
export function Block({ title, id, action, children, className }: { title: string; id?: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section aria-label={title} className={clsx("min-w-0 rounded-lg border border-slate-600 bg-slate-900", className)}>
      <div className="flex min-h-[44px] items-center justify-between gap-3 border-b border-slate-600 px-4 py-2">
        <h2 className="text-sm font-semibold text-slate-100"><Term id={id}>{title}</Term></h2>{action}</div>
      <div className="p-4 text-sm">{children}</div>
    </section>
  );
}
