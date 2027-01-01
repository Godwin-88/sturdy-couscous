import { useState } from "react";
import { AdminKeyBox } from "@/components/AdminKeyBox";
import { Block, Term } from "@/components/info/Info";
import { Failed, Loading } from "@/components/OperatePages";
import { primary } from "@/components/options/query";
import { date } from "@/components/backtest/BacktestsPage";
import { usePolling } from "@/hooks/usePolling";
import { Link } from "react-router-dom";
import { tradingApi, type LearnedUse, type LearningView, type TeamView } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

const GATES = [["simulator", "Practice market"], ["replay", "Our records"], ["shadow", "In thought"], ["paper", "On paper"], ["live", "Real money"]] as const;
const NEXT: Record<string, string> = { replay: "waits for trials on paper", shadow: "is followed in thought", paper: "acts on paper", live: "waits for you", stopped: "was stopped" };
const times = (x: number) => `×${x.toFixed(2).replace(/\.?0+$/, "")}`;
const does = (u: LearnedUse) => { const c = u.rule!.rule.correction;
  return u.use === "hedge_band" ? `Band ${times(c.width)} as wide as theory's${c.centre ? `, its middle moved by ${(100 * c.centre).toFixed(0)}% of its half width` : ""}` : `Starts ${c.first ? `${(100 * c.first).toFixed(0)}% of the way to the far side` : "at the midpoint"}, ${c.moves} moves, ${c.wait} seconds each`; };

/** Research, Learning: what was learned, and how far each has come between practice and money. */
export default function LearningPage() {
  const { data: d, error, refresh } = usePolling(tradingApi.learning, 60_000);
  if (error && !d) return <Failed what="What was learned could not be read" error={error} />;
  if (!d) return <Loading />;
  const acting = d.uses.filter(u => u.rule && (d.live ? u.rule.acts : ["paper", "live"].includes(u.rule.stage)));
  return <div className="space-y-5 px-4 py-5 text-sm md:px-6">
    <div className="flex flex-wrap items-center justify-between gap-3"><h1 className="text-xl font-semibold text-slate-100">Learning</h1><AdminKeyBox /></div>
    <p className="max-w-3xl text-base text-slate-100">{acting.length ? `${acting.map(u => u.title.toLowerCase()).join(" and ")}: a learned correction is in use.` : "Nothing learned is in use. Theory decides until a correction has passed its gates."}</p>
    <div className="grid items-start gap-5 xl:grid-cols-2">
      {d.uses.map(u => <Block key={u.use} id="learned correction" title={u.title}><Use u={u} share={d.explore_share} done={refresh} /></Block>)}
      <Block title="Graph network"><Net d={d} /></Block>
      <Block title="Research team"><Team t={d.team} /></Block></div>
    {d.team.proposals.length > 0 && <Proposals t={d.team} />}
  </div>;
}

function Use({ u, share, done }: { u: LearnedUse; share: number; done: () => void }) {
  const [busy, setBusy] = useState(false), [error, setError] = useState<string>(), r = u.rule;
  if (!r) return <p className="text-slate-300">Nothing has been learned yet. Start the platform with <code>./start.sh --with research</code> to train once a quarter.</p>;
  const live = async () => { setBusy(true); setError(undefined); try { await tradingApi.letRuleLive(r.id); done(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } };
  return <div className="space-y-4">
    <p className="text-slate-100">{does(u)}. It {r.acts ? "may act with real money" : r.stage === "replay" && u.use === "option_order" ? "goes no further for now" : NEXT[r.stage]}.</p>
    <ol className="divide-y divide-slate-800 border-y border-slate-800">{GATES.map(([g, name], i) => { const got = [...r.gates].reverse().find(x => x.gate === g), now = r.stage === g;
      return <li key={g} className="grid grid-cols-[1.25rem_1fr_auto] items-baseline gap-x-3 py-2.5"><span className="tabular-nums text-slate-400">{i + 1}</span>
        <span><span className="text-slate-100">{name}</span>{(got || now) && <span className="block text-slate-400">{got ? got.decision.reason : waiting(u, g, share)}</span>}</span>
        <span className={got?.passed ? "text-emerald-400" : got ? "text-red-400" : now ? "text-amber-300" : "text-slate-400"}>{got ? got.passed ? "Passed" : "Refused" : now ? "Now" : "Later"}</span></li>; })}</ol>
    {r.stage === "stopped" && r.gates.some(g => g.gate === "stopped") && <p className="text-red-400">{r.gates.find(g => g.gate === "stopped")!.decision.reason}</p>}
    {r.stage === "live" && !r.acts && <button className={primary} disabled={busy} onClick={live}>{busy ? "Saving…" : "Let it act with real money"}</button>}
    {error && <p role="alert" className="text-red-400">Not changed: {error}</p>}
    <p className="text-slate-400">Learned {date(r.made_at)}, attempt {u.tries}. {r.card.learners.length} learners, {r.card.months.toLocaleString("en-US")} simulated {u.use === "hedge_band" ? "months" : "orders"} each.</p>
  </div>;
}
function waiting(u: LearnedUse, gate: string, share: number) {
  if (gate === "replay") return u.use === "option_order" ? "Trials of order prices are not built: what an order not sent would have paid is not known."
    : share > 0 ? `${u.trials} of ${u.trials_needed} trials on paper` : <>Trials on paper are off. <Link className="text-brand-400 hover:underline" to={sectionUrl("controls", "settings")}>Allow some</Link></>;
  return gate === "live" ? "Only you can open this gate." : `${u.sessions} of ${u.sessions_needed} sessions`;
}

const TARGET: Record<string, string> = { "model:graph_net_variance": "Variance of the next month", "model:graph_net_return": "Return of the next week" };
function Net({ d }: { d: LearningView }) {
  const n = d.net;
  return <div className="space-y-4">{!n.last.length ? <p className="text-slate-300">It has not been tried here yet.</p> : n.last.map(x => <div key={x.source}>
    <p className="text-slate-100">{TARGET[x.source] ?? x.source}: {x.admitted ? "admitted, at weight 0 until its record shows skill" : "refused"}</p>
    {x.ladder && <ul className="mt-2">{x.ladder.steps.map(s => <li key={s.of + s.over} className="flex justify-between gap-4 border-b border-slate-800 py-1.5"><span className="text-slate-300">{STEP[s.of] ?? s.of} against {STEP[s.over] ?? s.over}</span><span className={`whitespace-nowrap ${s.passed ? "text-emerald-400" : "text-slate-400"}`}>{s.passed ? "Better" : "Not proven"}</span></li>)}</ul>}
    <p className="mt-2 text-slate-400">Tried {date(x.at)}.</p></div>)}
    <p className="border-t border-slate-800 pt-3 text-slate-300"><Term id="deeper learning">Deeper learning</Term>: {d.deep.may ? "may be built now." : `not yet. It needs an admitted network${d.deep.graph ? " (done)" : ""} and a correction that has beaten theory for ${d.deep.months_needed} months (${d.deep.months.toFixed(0)} so far).`}</p></div>;
}
const STEP: Record<string, string> = { own: "own past", market: "market added", linear: "neighbours added", net: "network", memory: "network with memory", random: "random links", frozen: "old links" };

const Team = ({ t }: { t: TeamView }) => <div className="space-y-2 text-slate-300">
  <p className="text-slate-100">{!t.examined ? "Off. It has not been compared with a single researcher yet." : t.examined.better ? "On. It did better than a single researcher." : "Off. It was no better than a single researcher."}</p>
  {t.examined ? <p>Score {t.examined.result.team.toFixed(2)} against {t.examined.result.single.toFixed(2)} over {t.examined.result.questions} questions, {date(t.examined.at)}.</p>
    : <p>The comparison needs an AI model. <Link className="text-brand-400 hover:underline" to={sectionUrl("settings")}>Set one up</Link>, then run <code>python -m evals.research_team --keep</code>.</p>}
  <p>{t.count ? `${t.count} proposals, ${t.candidates} of them tested. Each counts as an attempt.` : "No proposal yet."}</p></div>;

const Proposals = ({ t }: { t: TeamView }) => <Block title="Proposals"><div className="overflow-x-auto"><table className="w-full"><thead><tr className="border-b border-slate-700 text-left text-slate-400"><th className="py-2 pr-4 font-normal">Rule</th><th className="py-2 pr-4 font-normal">Question</th><th className="py-2 text-right font-normal">What came of it</th></tr></thead>
  <tbody>{t.proposals.map(p => <tr key={p.at + p.question} className="border-b border-slate-800 align-top"><td className="py-2.5 pr-4"><code className="text-slate-100">{p.proposal.rule ?? "No rule"}</code><span className="block text-slate-400">{p.proposal.reason}</span></td><td className="py-2.5 pr-4 text-slate-300">{p.question}</td>
    <td className="py-2.5 text-right text-slate-300">{p.refused ? `Refused: ${p.refused}` : p.result ? `Skill ${p.result.ic.toFixed(3)} ± ${p.result.error.toFixed(3)}, weight 0` : "–"}</td></tr>)}</tbody></table></div></Block>;
