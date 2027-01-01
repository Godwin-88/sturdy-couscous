import { useEffect, useSyncExternalStore } from "react";
import { chartsApi, focusFor, type WorkspaceData } from "@/lib/charts";

/** Saved workspaces, shared by the menu and the page. Changes show at once and are saved half a second later. */
interface State { list: WorkspaceData[] | null; error: string | null; unsaved: string | null }
let state: State = { list: null, error: null, unsaved: null };
const listeners = new Set<() => void>();
const timers = new Map<string, number>();
const saving = new Map<string, Promise<void>>();
const opening = new Map<string, Promise<string>>();
const set = (s: Partial<State>) => { state = { ...state, ...s }; listeners.forEach(l => l()); };

export const store = {
  async load() {
    try {
      const list = await chartsApi.list();
      // A change that is not saved yet wins over the server's older copy.
      set({ list: list.map(w => (timers.has(w.id) || saving.has(w.id) ? state.list?.find(x => x.id === w.id) ?? w : w)), error: null });
    } catch (e) { set({ error: (e as Error).message }); }
  },
  update(id: string, change: (w: WorkspaceData) => WorkspaceData) {
    set({ list: state.list?.map(w => (w.id === id ? change(w) : w)) ?? null });
    window.clearTimeout(timers.get(id));
    timers.set(id, window.setTimeout(() => void store.flush(id), 500));
  },
  /** One save at a time per workspace, always of the newest state. */
  async flush(id: string) {
    window.clearTimeout(timers.get(id));
    timers.delete(id);
    await saving.get(id);
    const w = state.list?.find(x => x.id === id);
    if (!w) return;
    const run = chartsApi.save(w).then(() => { if (state.unsaved) set({ unsaved: null }); }, e => set({ unsaved: (e as Error).message }))
      .finally(() => saving.delete(id));
    saving.set(id, run);
    await run;
  },
  async create(name: string, from?: Pick<WorkspaceData, "panels" | "context">) {
    const w = await chartsApi.create({ name, panels: from?.panels ?? [], context: from?.context ?? { symbol: "SPY", range: "1Y", source: "auto" } });
    set({ list: [...(state.list ?? []), w] });
    return w;
  },
  /** The workspace of one name, its options or some contracts, made on the first visit. Two calls at once make one workspace. */
  focus(focus: string, about: string | null): Promise<string> {
    const { name, layout } = focusFor(focus, about), { symbol } = layout.context;
    let run = opening.get(name);
    if (!run) {
      run = (async () => {
        await store.load();
        if (state.error || !state.list) throw new Error(state.error ?? "The workspaces could not be read.");
        const own = state.list.find(w => w.name.toUpperCase() === name.toUpperCase());
        if (!own) return (await store.create(name, layout)).id;
        if (own.context.symbol !== symbol) store.update(own.id, w => ({ ...w, context: { ...w.context, symbol } }));
        return own.id;
      })().finally(() => opening.delete(name));
      opening.set(name, run);
    }
    return run;
  },
  async remove(id: string) {
    window.clearTimeout(timers.get(id));
    timers.delete(id);
    await saving.get(id);
    await chartsApi.remove(id);
    set({ list: state.list?.filter(w => w.id !== id) ?? null });
  },
};

window.addEventListener("pagehide", () => timers.forEach((_, id) => void store.flush(id)));

export function useWorkspaces(): State {
  const s = useSyncExternalStore(l => { listeners.add(l); return () => listeners.delete(l); }, () => state);
  useEffect(() => { if (!state.list) void store.load(); }, []);
  return s;
}
