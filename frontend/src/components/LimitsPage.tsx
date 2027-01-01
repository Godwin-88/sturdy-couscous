import { Term } from "@/components/info/Info";
import { useState } from "react";
import clsx from "clsx";
import { AdminKeyBox } from "@/components/AdminKeyBox";
import { GoalPane } from "@/components/GoalPane";
import { Failed, Loading, Split } from "@/components/OperatePages";
import { button, field, primary } from "@/components/options/query";
import { useCrumbLabel, useDrillDown } from "@/hooks/useDrillDown";
import { usePolling } from "@/hooks/usePolling";
import { tradingApi, type Book } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

type Unit = "share" | "USD" | "s" | "bp" | "sessions" | "count";
interface About { group: string; name: string; unit: Unit; says: string; used?: Book["limits"][number]["id"] }
/** What each limit of the risk check means to the owner. One that is not here is shown under its own name. */
const LIMITS: Record<string, About> = {
  max_drawdown_pct: { group: "Stops all trading", name: "Loss from the highest value", unit: "share", used: "drawdown", says: "When the account has fallen this far from its highest value, trading stops by itself. You switch it on again." },
  max_daily_loss_pct: { group: "Stops all trading", name: "Loss in one day", unit: "share", used: "day", says: "When the account has lost this much since the last close, trading stops by itself for you to look." },
  var_limit_pct: { group: "How much can be lost", name: "Loss on a bad day", unit: "share", used: "var", says: "The loss on the worst day in a hundred, by the most careful of six methods. An order that takes it over the limit is refused." },
  scenario_limit_pct: { group: "How much can be lost", name: "Loss in a sudden move", unit: "share", used: "scenario", says: "The worst case of a grid of sudden moves: everything together by 10%, one name alone by 20%, a single company down by half, each with volatility jumping. Also used for holdings that stop moving as usual." },
  max_option_loss_pct: { group: "How much can be lost", name: "All options go wrong", unit: "share", used: "options", says: "The most that all options together can lose by their expiry." },
  max_event_contract_pct: { group: "How much can be lost", name: "One event contract", unit: "share", says: "The most that may be lost on one contract that pays one dollar or nothing. It cannot be hedged near its end, so it stays small." },
  max_event_window_pct: { group: "How much can be lost", name: "Event contracts that end together", unit: "share", says: "All contracts on the same price and the same end: they win and lose together." },
  max_vega_pct: { group: "How much can be lost", name: "Volatility changes by one point", unit: "share", used: "vega", says: "What one point of 3-month volatility brings or costs, the maturities not set against each other." },
  max_gross_exposure_pct: { group: "How much can be held", name: "Size of all holdings", unit: "share", used: "gross", says: "All holdings added up, bought and sold alike, against the account's worth. Above 100% money is borrowed." },
  max_concentration_pct: { group: "How much can be held", name: "Share in one name", unit: "share", says: "Everything on one name together, options by the shares they move like." },
  max_sector_pct: { group: "How much can be held", name: "Share in one sector", unit: "share", says: "Everything in one sector together. Without a figure it is not checked." },
  max_position_notional: { group: "How much can be held", name: "Largest position", unit: "USD", says: "The largest value of one position, whatever the account is worth." },
  max_abs_dollar_delta: { group: "How much can be held", name: "Market direction", unit: "USD", says: "What the holdings move like together, in dollars of shares." },
  max_abs_vega: { group: "How much can be held", name: "Volatility, in dollars", unit: "USD", says: "What one point of volatility may bring or cost in dollars." },
  max_abs_dollar_gamma: { group: "How much can be held", name: "Extra result of a 1% move", unit: "USD", says: "What a move of 1% may bring or cost beyond delta, on its worse side." },
  max_exit_days: { group: "Getting out", name: "Time to sell a position", unit: "sessions", says: "How long it may take to sell a position while being a small part of the day's trading." },
  exit_participation: { group: "Getting out", name: "Our part of the day's trading", unit: "share", says: "The part of a day's volume we may be when getting out." },
  max_open_interest_pct: { group: "Getting out", name: "Part of an option's open contracts", unit: "share", says: "How much of all open contracts of one option may be ours." },
  min_sessions_short_option: { group: "Getting out", name: "Sold options before expiry", unit: "sessions", says: "No new sold option with fewer trading days left than this. You are asked about the ones you hold." },
  max_order_notional: { group: "Each order", name: "Largest order", unit: "USD", says: "Catches a wrong number of shares before it reaches the broker." },
  max_orders_per_minute: { group: "Each order", name: "Orders in a minute", unit: "count", says: "Stops a program that repeats itself." },
  price_collar_bps: { group: "Each order", name: "Distance from the market price", unit: "bp", says: "How far a price you set may be from the market. 100 bp is 1%." },
  max_spread_bps: { group: "Each order", name: "Gap between bid and ask", unit: "bp", says: "A wider gap means that the price cannot be trusted. 100 bp is 1%." },
  max_quote_age_seconds: { group: "Each order", name: "Age of the price", unit: "s", says: "An older price is not used for an order." },
  var_confidence: { group: "How it is measured", name: "How rare a bad day is", unit: "share", says: "99% means the worst day in a hundred." },
  min_history: { group: "How it is measured", name: "Days of prices needed", unit: "count", says: "A name with fewer days is measured with its stand-in, or refused." },
  risk_free_rate: { group: "How it is measured", name: "Interest rate in a pinch", unit: "share", says: "Only for a price that comes without its own rate. Orders use the Treasury's rate of the day." },
  default_option_iv: { group: "How it is measured", name: "Volatility of an option without a quote", unit: "share", says: "Used for old decisions only. New ones refuse an option without its own volatility." },
  fallback_daily_vol: { group: "How it is measured", name: "Daily move of a name without history", unit: "share", says: "A deliberately high figure, so that an unknown name takes up room." },
};
const SUFFIX: Record<Unit, string> = { share: "%", USD: "dollars", s: "seconds", bp: "bp", sessions: "trading days", count: "" };
const about = (k: string): About => LIMITS[k] ?? { group: "Other", name: k.replace(/_/g, " "), unit: "count", says: "No description yet." };
const n = (v: number, d = 2) => v.toLocaleString("en-US", { maximumFractionDigits: d });
const show = (v: unknown, u: Unit) => typeof v !== "number" ? "Not set" : u === "share" ? `${n(100 * v)}%` : u === "USD" ? `$${n(v, 0)}` : `${n(v)} ${SUFFIX[u]}`.trim();

/** Protect, Limits: what the risk check allows, in groups; one opens on the right, where it is changed with a reason. */
export default function LimitsPage() {
  const { entity: id, go } = useDrillDown("controls");
  const { data, error, refresh } = usePolling(tradingApi.controls, 60_000), { data: base } = usePolling(tradingApi.defaultLimits, 3_600_000), { data: book } = usePolling(tradingApi.book, 60_000);
  useCrumbLabel(id ? sectionUrl("controls", "limits", id) : null, id ? (id === "goal" ? "Your goal" : about(id).name) : null);
  if (error && !data) return <Failed what="The limits could not be read" error={error} />;
  if (!data) return <Loading />;
  const now = data.risk_limits, own = data.risk_limit_overrides, keys = Object.keys(now).filter(k => typeof now[k] === "number" || k === "max_sector_pct");
  const groups = [...new Set([...Object.values(LIMITS).map(a => a.group), "Other"])].map(g => ({ g, keys: [...Object.keys(LIMITS), ...keys.filter(k => !LIMITS[k])].filter(k => keys.includes(k) && about(k).group === g) })).filter(x => x.keys.length);
  const used = (k: string) => { const l = book?.limits.find(x => x.id === about(k).used); return l && l.used != null ? l.used / l.limit : null; };
  const list = (
    <>
      <h1 className="text-xl font-semibold text-slate-100">Limits</h1>
      <p className="mt-1 text-sm text-slate-300">Every order is checked against all of these, also yours. Selling what you hold is always possible.</p>
      <section className="mt-6"><h2 className="text-sm font-medium text-slate-400">What you want</h2><ul><li className="border-b border-slate-800"><button onClick={() => go("limits", "goal")} aria-current={id === "goal"} className={clsx("flex w-full justify-between gap-4 px-2 py-2.5 text-left text-sm hover:bg-slate-900", id === "goal" && "bg-slate-800")}><span className="text-slate-100">Your goal</span><span className="text-slate-400">What the size of the bets means for it</span></button></li></ul></section>
      {groups.map(({ g, keys: ks }) => <section key={g} className="mt-6"><h2 className="text-sm font-medium text-slate-400">{g}</h2><ul>{ks.map(k => { const a = about(k), u = used(k); return (
        <li key={k} className="border-b border-slate-800"><button onClick={() => go("limits", k)} aria-current={k === id} className={clsx("flex w-full items-center gap-4 px-2 py-2.5 text-left text-sm hover:bg-slate-900", k === id && "bg-slate-800")}>
          <span className="min-w-0 flex-1 text-slate-100">{a.name}{k in own && <span className="ml-2 text-amber-300">changed</span>}</span>
          {u != null && <span className="hidden w-28 items-center gap-2 text-xs text-slate-400 sm:flex"><span className="h-1.5 flex-1 rounded bg-slate-700" aria-hidden="true"><span className={clsx("block h-1.5 rounded", u >= 1 ? "bg-red-400" : u >= 0.8 ? "bg-amber-400" : "bg-brand-500")} style={{ width: `${Math.min(100, 100 * u)}%` }} /></span><span className="w-9 text-right tabular-nums">{Math.round(100 * u)}%</span></span>}
          <span className="w-28 text-right tabular-nums text-slate-100">{show(now[k], a.unit)}</span></button></li>); })}</ul></section>)}
    </>);
  return <Split list={list} title={id ? (id === "goal" ? "Your goal" : about(id).name) : undefined} onClose={() => go("limits")} open={id === "goal" ? <GoalPane /> : id && (keys.includes(id) ? <Edit key={id} k={id} now={now[id]} first={base?.[id]} own={own} used={used(id)} saved={refresh} /> : <p className="text-sm text-slate-300">There is no such limit.</p>)} />;
}

function Edit({ k, now, first, own, used, saved }: { k: string; now: unknown; first: unknown; own: Record<string, unknown>; used: number | null; saved: () => void }) {
  const a = about(k), shown = typeof now === "number" ? String(+(a.unit === "share" ? 100 * now : now).toFixed(6)) : "";
  const [value, setValue] = useState(shown), [why, setWhy] = useState(""), [busy, setBusy] = useState(false), [error, setError] = useState<string>(), [done, setDone] = useState(false);
  const typed = value.trim() === "" ? NaN : Number(value), next = a.unit === "share" ? typed / 100 : typed, changed = Number.isFinite(next) && value !== shown;
  const looser = changed && typeof now === "number" && (k.startsWith("min_") || k === "var_confidence" ? next < now : next > now);
  // The server keeps the whole set as it is sent, so the other changed limits go with it.
  const save = async (set: Record<string, unknown>) => { setBusy(true); setError(undefined); setDone(false); try { await tradingApi.setLimits(set, why); setWhy(""); setDone(true); saved(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } };
  return (
    <div className="space-y-5 text-sm">
      <p className="text-slate-200">{a.says}</p>
      <dl>{([["Now", show(now, a.unit)], ["Suggested", first === undefined ? "Loading" : show(first, a.unit)], ...(used != null ? [["Used now", `${Math.round(100 * used)}% of it`]] : [])] as [string, string][]).map(([t, v]) => <div key={t} className="flex justify-between border-b border-slate-800 py-2"><dt className="text-slate-400"><Term>{t}</Term></dt><dd className="tabular-nums text-slate-100">{v}</dd></div>)}</dl>
      <form className="space-y-3" onSubmit={e => { e.preventDefault(); void save({ ...own, [k]: next }); }}>
        <div className="flex"><AdminKeyBox /></div>
        <label className="block"><span className="mb-1 block font-medium text-slate-100">New limit</span><span className="flex items-center gap-2"><input inputMode="decimal" className={`${field} w-36 text-right tabular-nums`} value={value} onChange={e => { setValue(e.target.value); setDone(false); }} /><span className="text-slate-300">{SUFFIX[a.unit]}</span></span></label>
        {value.trim() !== "" && !Number.isFinite(next) && <p className="text-red-400">Write a number.</p>}
        {looser && <p className="text-amber-300">This lets more risk through than now.</p>}
        <label className="block"><span className="mb-1 block font-medium text-slate-100">Why</span><input className={`${field} w-full`} value={why} onChange={e => setWhy(e.target.value)} /></label>
        <div className="flex flex-wrap gap-2"><button className={primary} disabled={busy || !changed || why.trim().length < 3}>{busy ? "Saving" : "Save"}</button>
          {k in own && <button type="button" className={button} disabled={busy || why.trim().length < 3} onClick={() => { const { [k]: _, ...rest } = own; void save(rest); setValue(typeof first === "number" ? String(+(a.unit === "share" ? 100 * first : first).toFixed(6)) : ""); }}>Back to the suggested limit</button>}</div>
        {done && <p role="status" className="text-emerald-400">Saved. The next order is checked against it.</p>}{error && <p role="alert" className="text-red-400">{error}</p>}
      </form>
    </div>);
}
