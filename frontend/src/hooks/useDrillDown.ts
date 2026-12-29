import { useCallback, useEffect, useMemo, useSyncExternalStore } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { sectionById, sectionByPath } from "@/lib/nav";

/** Path segments below the section, decoded: /orders/all/ord-1 → ["all", "ord-1"]. */
export function useDrillLevels(): { sectionPath: string | undefined; levels: string[] } {
  const { pathname } = useLocation();
  return useMemo(() => {
    const segs = pathname.split("/").filter(Boolean).map(s => {
      try { return decodeURIComponent(s); } catch { return s; }
    });
    return { sectionPath: segs[0], levels: segs.slice(1) };
  }, [pathname]);
}

/**
 * Drill-down state for one section, held in the URL.
 * `go(sub, entity)` pushes a history entry, so the browser back button and the
 * breadcrumbs walk back up the same path.
 */
export function useDrillDown(sectionId: string) {
  const navigate = useNavigate();
  const { search } = useLocation();
  const { sectionPath, levels } = useDrillLevels();
  const section = sectionById(sectionId);
  const mine = !!section && sectionByPath(sectionPath)?.id === section.id;
  const lv = mine ? levels : [];

  const go = useCallback(
    (...parts: (string | null | undefined)[]) => {
      if (!section) return;
      const clean = parts.filter((p): p is string => !!p).map(encodeURIComponent);
      navigate("/" + [section.path, ...clean].join("/"));
    },
    [navigate, section],
  );

  return { section, levels: lv, sub: lv[0], entity: lv[1], detail: lv[2], search, go };
}

/**
 * A section's tab bar bound to the URL (second path segment). Unknown or
 * missing values show `fallback`; switching tabs keeps deeper levels out.
 */
export function useSubview<T extends string>(sectionId: string, allowed: readonly T[], fallback: T) {
  const { sub, go } = useDrillDown(sectionId);
  const current = (allowed as readonly string[]).includes(sub ?? "") ? (sub as T) : fallback;
  const set = useCallback((t: T) => go(t), [go]);
  return [current, set] as const;
}

// ── Entity names for breadcrumbs ───────────────────────────────────────────
// A page that knows what an id means (an order's ticker, a node's name) names it
// here; the breadcrumb shows that name instead of the raw id.
const labels = new Map<string, string>();
const listeners = new Set<() => void>();
let version = 0;
const emit = () => { version += 1; listeners.forEach(l => l()); };

export function useCrumbLabel(path: string | null | undefined, label: string | null | undefined) {
  useEffect(() => {
    if (!path || !label) return;
    labels.set(path, label);
    emit();
    return () => {
      if (labels.get(path) === label) {
        labels.delete(path);
        emit();
      }
    };
  }, [path, label]);
}

export function useCrumbLabels(): ReadonlyMap<string, string> {
  return useSyncExternalStore(
    cb => { listeners.add(cb); return () => listeners.delete(cb); },
    () => snapshot(),
  );
}

let snap: Map<string, string> = new Map();
let snapVersion = -1;
function snapshot() {
  if (snapVersion !== version) {
    snap = new Map(labels);
    snapVersion = version;
  }
  return snap;
}
