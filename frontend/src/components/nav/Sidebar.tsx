import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import clsx from "clsx";
import {
  Activity, BarChart3, CalendarCheck, ChevronLeft, ChevronRight, FlaskConical, LayoutGrid, Moon, Radio, Settings2, ShieldCheck, Sun, Wallet,
} from "lucide-react";
import { MENUS, menuPlaces, menuUrl, type Place } from "@/lib/nav";
import { useSpot } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi } from "@/lib/api";
import WorkspaceList from "@/components/workspace/WorkspaceList";

const ICON: Record<string, JSX.Element> = {
  today: <CalendarCheck size={16} />, workspace: <LayoutGrid size={16} />, invest: <Wallet size={16} />, protect: <ShieldCheck size={16} />,
  research: <FlaskConical size={16} />, results: <BarChart3 size={16} />, operate: <Activity size={16} />, settings: <Settings2 size={16} />,
};

const row = (on: boolean) => clsx("flex items-center gap-2.5 w-full px-3 py-2 text-[13px] rounded-lg transition-colors",
  on ? "bg-brand-600/20 text-slate-100 font-semibold" : "text-slate-300 hover:text-slate-100 hover:bg-slate-800");

/** Drill-down menu: a menu opens in place of the list of menus; ‹ goes back without leaving the page. */
export default function Sidebar({ light, onTheme, marketUrl, open, onClose }: {
  light: boolean; onTheme: () => void; marketUrl: () => string; open: boolean; onClose: () => void;
}) {
  const spot = useSpot();
  const { pathname } = useLocation();
  const menu = MENUS.find(m => m.id === spot?.place.menu);
  const [top, setTop] = useState(false);
  useEffect(() => { setTop(false); onClose(); }, [pathname]);   // eslint-disable-line react-hooks/exhaustive-deps
  const waiting = usePolling(tradingApi.approvals, 30_000).data?.length ?? 0;
  const controls = usePolling(tradingApi.controls, 30_000);
  const inside = menu && !top && (menuPlaces(menu.id).length > 1 || menu.id === "workspace");

  const badge = (n: number) => n > 0 && (
    <span aria-label={`${n} waiting`} className="ml-auto rounded-full bg-brand-500 px-1.5 text-[11px] font-semibold text-white">{n}</span>
  );
  const places = menu ? menuPlaces(menu.id) : [];
  const here = (p: Place) => spot?.place === p || spot?.place.under === p.path;
  const url = (p: Place) => (p.section === "analytics" ? marketUrl() : `/${p.path}`);

  return (
    <>
      {open && <button aria-label="Close the menu" onClick={onClose} className="md:hidden fixed inset-0 z-30 bg-black/50" />}
      <aside className={clsx("w-56 shrink-0 flex-col bg-slate-900 border-r border-slate-600 h-full",
        open ? "flex fixed inset-y-0 left-0 z-40 md:static" : "hidden md:flex")}>
        <Link to="/today" className="flex items-center gap-2 px-4 h-14 shrink-0 border-b border-slate-600">
          <span className="w-7 h-7 rounded bg-brand-600 flex items-center justify-center"><Radio size={14} className="text-white" /></span>
          <span className="text-sm font-bold text-slate-100">Graph<span className="text-brand-400">Alpha</span></span>
        </Link>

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
            <span className={clsx("w-2 h-2 rounded-full", controls.data ? controls.data.kill_switch.on ? "bg-red-500" : "bg-emerald-500" : "bg-slate-500")} />
            {controls.data ? controls.data.kill_switch.on ? "Trading is stopped" : "Trading is on" : controls.error ? "Trading state not known" : "Checking…"}
          </Link>
          <button onClick={onTheme} className="flex items-center gap-2 hover:text-slate-100">
            {light ? <Moon size={13} /> : <Sun size={13} />}{light ? "Dark colours" : "Light colours"}
          </button>
        </div>
      </aside>
    </>
  );
}
