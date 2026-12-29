import { Link, useNavigate } from "react-router-dom";
import { ChevronLeft, ChevronRight, Home } from "lucide-react";
import { sectionByPath, subviewLabel } from "@/lib/nav";
import { useCrumbLabels, useDrillLevels } from "@/hooks/useDrillDown";

function shortId(s: string): string {
  return s.length > 18 ? `${s.slice(0, 8)}…${s.slice(-4)}` : s;
}

/**
 * Section › subview › entity trail for the current URL, with an "up one level"
 * button. Every crumb but the last is a link, so any level is one click away.
 */
export default function Breadcrumbs() {
  const navigate = useNavigate();
  const names = useCrumbLabels();
  const { sectionPath, levels } = useDrillLevels();
  const section = sectionByPath(sectionPath);
  if (!section) return null;

  const crumbs: { label: string; to: string }[] = [{ label: section.label, to: `/${section.path}` }];
  let to = `/${section.path}`;
  levels.forEach((seg, i) => {
    to += `/${encodeURIComponent(seg)}`;
    const named = names.get(to);
    const sub = i === 0 ? subviewLabel(section, seg) : undefined;
    const noun = i > 0 || !section.subviews ? section.entityNoun : undefined;
    crumbs.push({ label: named ?? sub ?? (noun ? `${noun} ${shortId(seg)}` : shortId(seg)), to });
  });
  const up = crumbs.length > 1 ? crumbs[crumbs.length - 2].to : null;

  return (
    <nav aria-label="Breadcrumb" data-testid="breadcrumbs"
         className="flex items-center gap-2 px-4 h-9 shrink-0 border-b border-slate-800 bg-slate-900/60 text-xs font-mono">
      <button
        type="button"
        onClick={() => up && navigate(up)}
        disabled={!up}
        aria-label="Up one level"
        title="Up one level"
        className="flex items-center justify-center w-6 h-6 rounded border border-slate-700 text-slate-400 enabled:hover:text-slate-100 enabled:hover:bg-slate-800 disabled:opacity-30"
      >
        <ChevronLeft size={13} />
      </button>
      <Link to="/dashboard" aria-label="Dashboard" className="text-slate-500 hover:text-slate-200"><Home size={12} /></Link>
      <ol className="flex items-center gap-1.5 min-w-0">
        {crumbs.map((c, i) => {
          const last = i === crumbs.length - 1;
          return (
            <li key={c.to} className="flex items-center gap-1.5 min-w-0">
              <ChevronRight size={11} className="text-slate-600 shrink-0" />
              {last ? (
                <span aria-current="page" className="text-slate-100 truncate">{c.label}</span>
              ) : (
                <Link to={c.to} className="text-slate-400 hover:text-brand-400 truncate">{c.label}</Link>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
