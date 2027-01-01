import { Link, useNavigate } from "react-router-dom";
import { ChevronLeft, ChevronRight, Menu as MenuIcon } from "lucide-react";
import { Info } from "@/components/info/Info";
import { pageGuide } from "@/lib/glossary";
import { MENUS, menuPlaces, sectionById, subviewLabel } from "@/lib/nav";
import { useCrumbLabels, useSpot } from "@/hooks/useDrillDown";

function shortId(s: string): string {
  return s.length > 18 ? `${s.slice(0, 8)}…${s.slice(-4)}` : s;
}

/**
 * Menu › place › item trail for the current URL, with an "up one level" button.
 * Every crumb but the last is a link, so any level is one click away.
 */
export default function Breadcrumbs({ onMenu }: { onMenu: () => void }) {
  const navigate = useNavigate();
  const names = useCrumbLabels();
  const spot = useSpot();
  if (!spot) return null;
  const { place, rest } = spot;
  const section = sectionById(place.section);
  const menu = MENUS.find(m => m.id === place.menu)!;

  const crumbs: { label: string; to: string }[] = [];
  if (menuPlaces(menu.id).length > 1) crumbs.push({ label: menu.label, to: `/${menu.id}` });
  const parent = place.under && menuPlaces(menu.id).find(p => p.path === place.under);
  if (parent) crumbs.push({ label: parent.label, to: `/${parent.path}` });
  let to = `/${place.path}`;
  crumbs.push({ label: place.label, to });
  rest.forEach((seg, i) => {
    to += `/${encodeURIComponent(seg)}`;
    const sub = i === 0 && !place.sub && section ? subviewLabel(section, seg) : undefined;
    const noun = i > 0 || place.sub || !section?.subviews ? section?.entityNoun : undefined;
    crumbs.push({ label: names.get(to) ?? sub ?? (noun ? `${noun} ${shortId(seg)}` : shortId(seg)), to });
  });
  const guide = pageGuide(place.path);
  const up = rest.length > 0 || parent ? crumbs[crumbs.length - 2].to : null;

  return (
    <nav aria-label="Breadcrumb" data-testid="breadcrumbs"
         className="flex items-center gap-2 px-4 h-10 shrink-0 border-b border-slate-600 bg-slate-900/60 text-[13px]">
      <button type="button" onClick={onMenu} aria-label="Open the menu"
        className="md:hidden flex items-center justify-center w-7 h-7 rounded border border-slate-600 text-slate-300">
        <MenuIcon size={14} />
      </button>
      <button type="button" onClick={() => up && navigate(up)} disabled={!up} aria-label="Up one level" title="Up one level"
        className="flex items-center justify-center w-7 h-7 rounded border border-slate-600 text-slate-300 enabled:hover:text-slate-100 enabled:hover:bg-slate-800 disabled:opacity-30">
        <ChevronLeft size={14} />
      </button>
      <ol className="flex items-center gap-1.5 min-w-0">
        {crumbs.map((c, i) => {
          const last = i === crumbs.length - 1;
          return (
            <li key={c.to + i} className="flex items-center gap-1.5 min-w-0">
              {i > 0 && <ChevronRight size={12} className="text-slate-500 shrink-0" />}
              {last ? <span aria-current="page" className="text-slate-100 truncate">{c.label}</span>
                : <Link to={c.to} className="text-slate-300 hover:text-brand-400 truncate">{c.label}</Link>}
            </li>
          );
        })}
      </ol>
      {guide && <span className="ml-auto text-xs text-slate-400"><Info key={place.path} entry={guide} name={place.label}><span className="hidden sm:inline">About this page</span></Info></span>}
    </nav>
  );
}
