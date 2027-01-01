import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import clsx from "clsx";
import {
  Activity, BarChart3, CalendarCheck, ChevronLeft, ChevronRight, FlaskConical, LayoutGrid, Moon, PanelLeftClose, PanelLeftOpen, Radio, Settings2, ShieldCheck, Sun, Wallet,
} from "lucide-react";
import { MENUS, menuPlaces, menuUrl, type Place } from "@/lib/nav";
import { useSpot } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi } from "@/lib/api";
import { LEVELS, LEVEL_NAME, setLevel, useLevel, type Level } from "@/components/info/Info";
import WorkspaceList from "@/components/workspace/WorkspaceList";

const ICON: Record<string, JSX.Element> = {
  today: <CalendarCheck size={16} />, workspace: <LayoutGrid size={16} />, invest: <Wallet size={16} />, protect: <ShieldCheck size={16} />,
  research: <FlaskConical size={16} />, results: <BarChart3 size={16} />, operate: <Activity size={16} />, settings: <Settings2 size={16} />,
};

const row = (on: boolean) => clsx("flex items-center gap-2.5 w-full px-3 py-2 text-[13px] rounded-lg transition-colors",
  on ? "bg-brand-600/20 text-slate-100 font-semibold" : "text-slate-300 hover:text-slate-100 hover:bg-slate-800");

const SMALL = "ga-menu-small";
const wasSmall = () => { try { return localStorage.getItem(SMALL) === "1"; } catch { return false; } };

/** Drill-down menu, or a strip of icons whose places open beside it. "[" switches between the two.
 *  A menu opens in place of the list of menus; ‹ goes back without leaving the page. */
export default function Sidebar({ light, onTheme, marketUrl, open, onClose }: {
  light: boolean; onTheme: () => void; marketUrl: () => string; open: boolean; onClose: () => void;
}) {
  const spot = useSpot();
  const { pathname } = useLocation();
  const menu = MENUS.find(m => m.id === spot?.place.menu);
  const [top, setTop] = useState(false), [small, setSmall] = useState(wasSmall), [fly, setFly] = useState<string | null>(null);
  const level = useLevel();
  const narrow = small && !open;          // on a phone the opened menu is always whole
  const fold = (v: boolean) => { setSmall(v); setFly(null); try { localStorage.setItem(SMALL, v ? "1" : "0"); } catch { /* for this visit */ } };
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "[" && !e.ctrlKey && !e.metaKey && !e.altKey && !(e.target as HTMLElement).closest("input, textarea, select, [contenteditable]")) fold(!small); };
    document.addEventListener("keydown", key); return () => document.removeEventListener("keydown", key);
  }, [small]);
  useEffect(() => { setTop(false); setFly(null); onClose(); }, [pathname]);   // eslint-disable-line react-hooks/exhaustive-deps
  const waiting = usePolling(tradingApi.approvals, 30_000).data?.length ?? 0;
  const controls = usePolling(tradingApi.controls, 30_000);
  const inside = menu && !top && (menuPlaces(menu.id).length > 1 || menu.id === "workspace");

  const badge = (n: number) => n > 0 && (
    <span aria-label={`${n} waiting`} className="ml-auto rounded-full bg-brand-500 px-1.5 text-[11px] font-semibold text-white">{n}</span>
  );
  const places = menu ? menuPlaces(menu.id) : [];
  const here = (p: Place) => spot?.place === p || spot?.place.under === p.path;
  const dot = controls.data ? controls.data.kill_switch.on ? "bg-red-500" : "bg-emerald-500" : "bg-slate-500";
  const state = controls.data ? controls.data.kill_switch.on ? "Trading is stopped" : "Trading is on" : controls.error ? "Trading state not known" : "Checking…";
  const url = (p: Place) => (p.section === "analytics" ? marketUrl() : `/${p.path}`);

  if (narrow) return (
    <aside className="hidden h-full w-14 shrink-0 flex-col items-center border-r border-slate-600 bg-slate-900 md:flex" data-testid="menu-small">
      <button onClick={() => fold(false)} aria-label="Open the menu wide" title="Open the menu wide  [" className="flex h-14 w-full shrink-0 items-center justify-center border-b border-slate-600 text-slate-300 hover:text-slate-100"><PanelLeftOpen size={18} /></button>
      <nav aria-label="Main" className="flex w-full flex-1 flex-col items-center gap-1 py-3">{MENUS.map(m => { const list = menuPlaces(m.id), on = menu?.id === m.id; return (
        <div key={m.id} className="relative" onPointerEnter={e => e.pointerType === "mouse" && setFly(m.id)} onPointerLeave={() => setFly(null)}
          onFocus={() => setFly(m.id)} onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setFly(null); }}>
          <Link to={menuUrl(m.id)} aria-label={m.label} aria-current={on ? "page" : undefined} className={clsx("relative flex h-10 w-10 items-center justify-center rounded-lg", on ? "bg-brand-600/20 text-slate-100" : "text-slate-400 hover:bg-slate-800 hover:text-slate-100")}>
            {ICON[m.id]}{(m.id === "invest" || m.id === "today") && waiting > 0 && <span aria-label={`${waiting} waiting`} className="absolute right-1 top-1 h-2 w-2 rounded-full bg-brand-500" />}</Link>
          {fly === m.id && <div className="absolute left-full top-0 z-50 pl-2"><div className="w-52 rounded-lg border border-slate-500 bg-slate-800 p-1.5 shadow-xl">
            <div className="px-2.5 py-1.5"><div className="text-[13px] font-semibold text-slate-100">{m.label}</div><div className="text-xs text-slate-400">{m.asks}</div></div>
            {list.length > 1 && list.map(p => <Link key={p.path} to={url(p)} aria-current={here(p) ? "page" : undefined} className={clsx("block rounded px-2.5 py-1.5 text-[13px]", here(p) ? "bg-brand-600/20 font-semibold text-slate-100" : "text-slate-200 hover:bg-slate-700")}>{p.label}</Link>)}</div></div>}
        </div>); })}</nav>
      <Link to="/protect/switch" aria-label={state} title={state} className="flex h-10 w-10 items-center justify-center"><span className={clsx("h-2.5 w-2.5 rounded-full", dot)} /></Link>
      <button onClick={onTheme} aria-label={light ? "Dark colours" : "Light colours"} title={light ? "Dark colours" : "Light colours"} className="mb-3 flex h-10 w-10 items-center justify-center text-slate-300 hover:text-slate-100">{light ? <Moon size={15} /> : <Sun size={15} />}</button>
    </aside>
  );

  return (
    <>
      {open && <button aria-label="Close the menu" onClick={onClose} className="md:hidden fixed inset-0 z-30 bg-black/50" />}
      <aside className={clsx("w-56 shrink-0 flex-col bg-slate-900 border-r border-slate-600 h-full",
        open ? "flex fixed inset-y-0 left-0 z-40 md:static" : "hidden md:flex")}>
        <div className="flex h-14 shrink-0 items-center border-b border-slate-600 pl-4 pr-2">
          <Link to="/today" className="flex min-w-0 flex-1 items-center gap-2">
            <span className="w-7 h-7 rounded bg-brand-600 flex items-center justify-center"><Radio size={14} className="text-white" /></span>
            <span className="text-sm font-bold text-slate-100">Graph<span className="text-brand-400">Alpha</span></span>
          </Link>
          <button onClick={() => fold(true)} aria-label="Make the menu small" title="Make the menu small  [" className="hidden h-8 w-8 items-center justify-center rounded text-slate-400 hover:bg-slate-800 hover:text-slate-100 md:flex"><PanelLeftClose size={16} /></button>
        </div>

        <nav aria-label="Main" className="flex-1 min-h-0 overflow-y-auto px-2 py-3">
          {inside ? (
            <>
              <button onClick={() => setTop(true)} className="mb-2 flex w-full items-center gap-1.5 rounded-lg px-2 py-2 text-[13px] font-semibold text-slate-100 hover:bg-slate-800">
                <ChevronLeft size={16} className="text-slate-400" aria-hidden /><span className="sr-only">Back to all menus, from </span>{menu.label}
              </button>
              {menu.id === "workspace" ? <WorkspaceList /> : places.map((p, i) => (
                <div key={p.path}>
                  {p.heading && p.heading !== places[i - 1]?.heading && <div className="px-3 pt-4 pb-1 text-[11px] text-slate-400">{p.heading}</div>}
                  <Link to={url(p)} aria-current={here(p) ? "page" : undefined} className={row(here(p))}>
                    <span className={clsx(p.planned && "text-slate-400")}>{p.label}</span>
                    {p.planned && <span className="ml-auto text-[11px] text-slate-400">soon</span>}
                    {p.path === "invest/approvals" && badge(waiting)}
                  </Link>
                </div>
              ))}
            </>
          ) : MENUS.map(m => (
            <Link key={m.id} to={menuUrl(m.id)} onClick={() => setTop(false)} title={m.asks}
              aria-current={menu?.id === m.id ? "page" : undefined} className={row(menu?.id === m.id)}>
              <span className="text-slate-400">{ICON[m.id]}</span>{m.label}
              {(m.id === "today" || m.id === "invest") && badge(waiting)}
              {menuPlaces(m.id).length > 1 && !(m.id === "invest" && waiting) && <ChevronRight size={14} className="ml-auto text-slate-500" aria-hidden />}
            </Link>
          ))}
        </nav>

        <div className="px-4 py-3 border-t border-slate-600 text-[12px] text-slate-300 space-y-2">
          <Link to="/protect/switch" className="flex items-center gap-2 hover:text-slate-100">
            <span className={clsx("w-2 h-2 rounded-full", dot)} />{state}
          </Link>
          <button onClick={onTheme} className="flex items-center gap-2 hover:text-slate-100">
            {light ? <Moon size={13} /> : <Sun size={13} />}{light ? "Dark colours" : "Light colours"}
          </button>
          <label className="flex items-center justify-between gap-2">Explanations
            <select value={level} onChange={e => setLevel(e.target.value as Level | "off")} className="rounded border border-slate-600 bg-slate-800 px-1.5 py-1 text-slate-100">
              {LEVELS.map(l => <option key={l} value={l}>{LEVEL_NAME[l]}</option>)}<option value="off">Off</option></select></label>
        </div>
      </aside>
    </>
  );
}
