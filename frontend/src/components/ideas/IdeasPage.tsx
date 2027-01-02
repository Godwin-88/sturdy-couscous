import { Link, useLocation } from "react-router-dom";
import clsx from "clsx";
import ErrorBoundary from "@/components/ErrorBoundary";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { primary } from "@/components/options/query";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { ideasApi, type Idea } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";
import { IdeaForm } from "./IdeaForm";
import { END, IdeaView, VIEW } from "./IdeaView";

const title = (i: Idea) => (i.view === "other" ? i.symbol : `${i.symbol} ${VIEW[i.view]}`);

/** Research, Ideas: the list, one idea with its next step, and the form for a new one or a change. */
export default function IdeasPage() {
  const { levels, go } = useDrillDown("hypotheses"), { search } = useLocation(), id = levels[0], fresh = id === "new", edit = levels[1] === "edit";
  const { data, error, refresh } = usePolling(ideasApi.list, 20_000);
  const one = data?.ideas.find(i => i.id === id);
  useCrumbLabel(id ? sectionUrl("hypotheses", id) : null, fresh ? "New idea" : one && title(one));
  useCrumbLabel(edit ? sectionUrl("hypotheses", id, "edit") : null, "Change");
  if (error && !data) return <Failed what="The ideas could not be read" error={error} />;
  if (!data) return <Loading />;
  const c = data.count, ended = c.right + c.wrong + c.unclear + c.dropped;
  const list = <>
    <div className="mb-4 flex items-center justify-between gap-3"><h1 className="text-xl font-semibold text-slate-100">Ideas</h1>{!fresh && <Link className={clsx(primary, "inline-flex items-center")} to={sectionUrl("hypotheses", "new")}>New idea</Link>}</div>
    {!id && <p className="mb-4 max-w-3xl text-sm text-slate-300">{ended ? `${ended} finished: ${c.right} right, ${c.wrong} wrong, ${c.unclear} unclear, ${c.dropped} given up.` : "Write down what you expect, test it, trade it on paper, and keep what you learned. Each idea shows its next step."}</p>}
    {!data.ideas.length ? <p className="text-sm text-slate-300">There is no idea yet.</p> : <ul className="text-sm">{data.ideas.map(i => <li key={i.id}>
      <button onClick={() => go(i.id)} aria-current={i.id === id} className={clsx("w-full border-b border-slate-800 px-2 py-3 text-left hover:bg-slate-900", i.id === id && "bg-slate-800")}>
        <span className="flex flex-wrap justify-between gap-x-3"><span className="font-medium text-slate-100">{title(i)}</span><span className={i.closed || i.next.wait ? "text-slate-400" : "text-brand-400"}>{i.closed ? END[i.closed.end] : i.next.what}</span></span>
        <span className="block truncate text-slate-300">{i.claim}</span></button></li>)}</ul>}
  </>;
  const open = fresh ? <ErrorBoundary name="The new idea"><IdeaForm key={search} symbol={new URLSearchParams(search).get("ticker") ?? undefined} done={x => { refresh(); go(x); }} cancel={() => go()} /></ErrorBoundary>
    : edit && one ? <ErrorBoundary name="The change"><IdeaForm key={id} of={one} done={() => { refresh(); go(id); }} cancel={() => go(id)} /></ErrorBoundary>
    : id ? <ErrorBoundary name="This idea"><IdeaView key={id} id={id} edit={() => go(id, "edit")} changed={refresh} /></ErrorBoundary> : null;
  return <Split wide list={list} title={fresh ? "New idea" : one ? title(one) : "Idea"} onClose={() => go()} open={open} />;
}
