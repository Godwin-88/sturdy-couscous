import { Fragment, useState } from "react";
import type { WorkspaceData } from "@/lib/charts";
import { Link, useNavigate } from "react-router-dom";
import clsx from "clsx";
import { Plus } from "lucide-react";
import { useDrillDown } from "@/hooks/useDrillDown";
import { store, useWorkspaces } from "./store";

/** A workspace about one name, its options or its contracts begins with the symbol. */
const about = (w: WorkspaceData) => w.name.toUpperCase() === w.context.symbol || w.name.toUpperCase().startsWith(`${w.context.symbol} `);

/** The saved workspaces, in the menu's place. */
export default function WorkspaceList() {
  const { list, error } = useWorkspaces();
  const { sub } = useDrillDown("workspace");
  const navigate = useNavigate();
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const open = sub ?? list?.[0]?.id;

  const create = async () => {
    setBusy(true); setErr(null);
    try { const w = await store.create(name.trim()); setNaming(false); setName(""); navigate(`/workspace/${w.id}`); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div>
      {error && !list && <p role="alert" className="px-3 text-[13px] text-red-400">{error}</p>}
      {[...(list ?? [])].sort((a, b) => Number(about(a)) - Number(about(b)) || (about(a) ? a.name.localeCompare(b.name) : 0)).map((w, i, all) => <Fragment key={w.id}>
        {about(w) && (!i || !about(all[i - 1])) && <h3 className="px-3 pb-1 pt-4 text-[12px] text-slate-400">By asset</h3>}
        <Link to={`/workspace/${w.id}`} aria-current={w.id === open ? "page" : undefined}
          className={clsx("flex items-center gap-2 px-3 py-2 text-[13px] rounded-lg", w.id === open ? "bg-brand-600/20 font-semibold text-slate-100" : "text-slate-300 hover:bg-slate-800 hover:text-slate-100")}>
          <span className="truncate">{w.name}</span><span className="ml-auto text-[12px] font-normal text-slate-400" title="Charts">{w.panels.length}</span>
        </Link>
      </Fragment>)}
      {naming ? (
        <form className="mt-2 space-y-2 px-2" onSubmit={e => { e.preventDefault(); void create(); }}>
          <label className="block text-[12px] text-slate-300">Name
            <input autoFocus value={name} maxLength={60} onChange={e => setName(e.target.value)} onKeyDown={e => e.key === "Escape" && setNaming(false)}
              className="mt-1 w-full rounded-lg border border-slate-600 bg-slate-800 px-2 py-1.5 text-[13px] text-slate-100" /></label>
          <button disabled={busy || !name.trim()} className="rounded-lg bg-brand-600 px-3 py-1.5 text-[13px] font-semibold text-white disabled:opacity-40">Create</button>
          {err && <p role="alert" className="text-[12px] text-red-400">{err}</p>}
        </form>
      ) : (
        <button onClick={() => setNaming(true)} className="mt-1 flex w-full items-center gap-2 rounded-lg px-3 py-2 text-[13px] text-slate-300 hover:bg-slate-800 hover:text-slate-100"><Plus size={14} />New workspace</button>
      )}
    </div>
  );
}
