/**
 * Settings: the owner's account and every outside service the platform uses.
 *
 *   /settings/overview             what works now: broker, AI model, data; what to do next
 *   /settings/brokers|ai|data|alerts|chains   the services of one kind
 *   /settings/<group>/<service>    connect, check, change or remove one service
 *   /settings/account              the owner, and the last changes
 *
 * Fields, help texts and limits come from the API (common/connectors/registry.py).
 */
import { Term } from "@/components/info/Info";
import { useCallback, useEffect, useId, useMemo, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import clsx from "clsx";
import { Bell,
  AlertTriangle, ArrowLeft, Bot, CheckCircle2, ChevronRight, Circle, Database, ExternalLink, Eye, EyeOff, Link2,
  Loader2, Lock, LogOut, Wallet,
} from "lucide-react";
import {
  authStore, settingsApi,
  type ConnectorCheck, type ConnectorField, type ConnectorInfo, type ConnectorsState, type SettingsLogRow,
} from "@/lib/api";
import { useCrumbLabel, useDrillDown, useSubview } from "@/hooks/useDrillDown";
import { sectionById, sectionUrl } from "@/lib/nav";

const SUBS = ["overview", "brokers", "ai", "data", "alerts", "chains", "account"] as const;
type Sub = typeof SUBS[number];
type Group = ConnectorInfo["group"];

const GROUPS: Record<Group, { title: string; lead: string; icon: typeof Wallet }> = {
  brokers: { title: "Brokers", lead: "Accounts that can take your orders. Start with a practice account: no real money is involved.", icon: Wallet },
  ai: { title: "AI models", lead: "One model reads news, answers your questions and explains the screens. Connect several and switch whenever you like.", icon: Bot },
  data: { title: "Data", lead: "Extra sources for the agents. The platform works without them.", icon: Database },
  alerts: { title: "Alarms", lead: "How the platform reaches you when something goes wrong.", icon: Bell },
  chains: { title: "Blockchains", lead: "Optional markets on test networks. Use a wallet made for testing only.", icon: Link2 },
};
const VENUE_NAMES: Record<string, string> = { simulated: "Simulation (inside the platform)" };

const errorText = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong.");
const when = (s?: string | null) => (s ? new Date(s).toLocaleString() : "");

const inputCls = "w-full rounded-lg border border-slate-600 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-brand-500";

// ── Small parts ──────────────────────────────────────────────────────────────

function Button({ children, busy, quiet, danger, ...rest }: {
  children: ReactNode; busy?: boolean; quiet?: boolean; danger?: boolean;
  type?: "button" | "submit"; disabled?: boolean; onClick?: () => void;
}) {
  return (
    <button type="button" {...rest} disabled={rest.disabled || busy}
      className={clsx("inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold transition-colors",
        "focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 disabled:cursor-not-allowed disabled:opacity-60",
        danger ? "border border-red-500 text-red-500 hover:bg-red-500/10"
          : quiet ? "border border-slate-600 text-slate-200 hover:bg-slate-700"
            : "bg-[#334a9e] text-[#ffffff] hover:bg-[#25387c]")}>
      {busy && <Loader2 size={15} className="animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

function Note({ kind, children }: { kind: "good" | "bad" | "info"; children: ReactNode }) {
  const Icon = kind === "good" ? CheckCircle2 : kind === "bad" ? AlertTriangle : Circle;
  return (
    <div role={kind === "bad" ? "alert" : "status"}
      className={clsx("flex items-start gap-2 rounded-lg border px-3 py-2 text-sm",
        kind === "good" ? "border-emerald-600/50 bg-emerald-500/10 text-slate-100"
          : kind === "bad" ? "border-red-500/50 bg-red-500/10 text-slate-100"
            : "border-slate-600 bg-slate-800 text-slate-200")}>
      <Icon size={16} aria-hidden className={clsx("mt-0.5 shrink-0",
        kind === "good" ? "text-emerald-500" : kind === "bad" ? "text-red-500" : "text-slate-400")} />
      <div className="min-w-0 break-words">{children}</div>
    </div>
  );
}

const STATES: Record<ConnectorInfo["state"], { label: string; cls: string }> = {
  ok: { label: "Connected", cls: "text-emerald-600 border-emerald-600/50 bg-emerald-500/10" },
  problem: { label: "Needs attention", cls: "text-red-500 border-red-500/50 bg-red-500/10" },
  unchecked: { label: "From .env, not checked", cls: "text-slate-300 border-slate-600" },
  off: { label: "Not connected", cls: "text-slate-400 border-slate-600" },
};

function State({ c }: { c: ConnectorInfo }) {
  const s = STATES[c.state];
  return <span className={clsx("whitespace-nowrap rounded-full border px-2 py-0.5 text-xs", s.cls)}>{s.label}</span>;
}

function Secret({ id, value, onChange, placeholder, autoComplete = "off", describedBy }: {
  id: string; value: string; onChange: (v: string) => void; placeholder?: string; autoComplete?: string; describedBy?: string;
}) {
  const [show, setShow] = useState(false);
  return (
    <div className="relative">
      <input id={id} type={show ? "text" : "password"} className={clsx(inputCls, "pr-10")} value={value} autoComplete={autoComplete}
        placeholder={placeholder} aria-describedby={describedBy} spellCheck={false} onChange={e => onChange(e.target.value)} />
      <button type="button" onClick={() => setShow(s => !s)} aria-label={show ? "Hide" : "Show"}
        className="absolute inset-y-0 right-0 px-3 text-slate-400 hover:text-slate-200">
        {show ? <EyeOff size={16} /> : <Eye size={16} />}
      </button>
    </div>
  );
}

// ── Page ─────────────────────────────────────────────────────────────────────

export default function SettingsPanel() {
  const [signedIn, setSignedIn] = useState(!!authStore.getToken());
  const [sub, setSub] = useSubview<Sub>("settings", SUBS, "overview");
  const { entity, go } = useDrillDown("settings");
  const [state, setState] = useState<ConnectorsState | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    try {
      setState(await settingsApi.connectors());
      setError(null);
    } catch (e) {
      if (!authStore.getToken()) { setSignedIn(false); setState(null); }
      else setError(errorText(e));
    }
  }, []);
  useEffect(() => { if (signedIn) void reload(); }, [signedIn, reload]);

  if (!signedIn) return <SignIn onDone={() => setSignedIn(true)} />;

  const current = entity ? state?.connectors.find(c => c.id === entity && c.group === sub) : undefined;
  return (
    <div className="mx-auto max-w-5xl px-4 py-5" data-testid="settings">
      <div className="mb-5 flex flex-wrap gap-1 border-b border-slate-600 pb-2" role="tablist" aria-label="Settings">
        {sectionById("settings")!.subviews!.map(t => (
          <button key={t.id} role="tab" aria-selected={sub === t.id} onClick={() => setSub(t.id as Sub)}
            className={clsx("rounded-lg px-3 py-2 text-sm transition-colors", sub === t.id
              ? "bg-brand-500/15 font-semibold text-slate-100" : "text-slate-300 hover:bg-slate-800")}>{t.label}</button>
        ))}
      </div>
      {error && <Note kind="bad">{error} <button className="underline" onClick={() => void reload()}>Try again</button></Note>}
      {!state && !error && <p className="flex items-center gap-2 text-sm text-slate-300"><Loader2 size={16} className="animate-spin" />Loading…</p>}
      {state && (
        <>
          {!state.can_save && <div className="mb-4"><Note kind="bad">Keys cannot be saved yet, because the key that encrypts them is missing. Run <code>./start.sh</code> once; it creates it.</Note></div>}
          {sub === "overview" && <Overview state={state} go={go} />}
          {sub === "account" && <Account state={state} onOut={() => { authStore.setToken(null); setState(null); setSignedIn(false); }} />}
          {sub in GROUPS && (entity
            ? current ? <Detail key={current.id} c={current} state={state} reload={reload} back={() => go(sub)} />
              : <Note kind="bad">There is no service called “{entity}” here.</Note>
            : <GroupList group={sub as Group} state={state} reload={reload} open={id => go(sub, id)} />)}
        </>
      )}
    </div>
  );
}

// ── First visit and sign-in ──────────────────────────────────────────────────

function SignIn({ onDone }: { onDone: () => void }) {
  const [mode, setMode] = useState<"loading" | "create" | "signin" | "forgot" | "down">("loading");
  const [min, setMin] = useState(10);
  const [name, setName] = useState("");
  const [pass, setPass] = useState("");
  const [again, setAgain] = useState("");
  const [admin, setAdmin] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const look = useCallback(() => {
    setMode("loading");
    settingsApi.account().then(a => { setMin(a.min_passphrase); setMode(a.exists ? "signin" : "create"); })
      .catch(() => setMode("down"));
  }, []);
  useEffect(look, [look]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (mode === "create" && name.trim().length < 2) return setError("Choose a name of at least 2 characters.");
    if (mode !== "signin" && pass.length < min) return setError(`Use at least ${min} characters. A few words are easy to remember.`);
    if (mode !== "signin" && pass !== again) return setError("The two passphrases are not the same.");
    setBusy(true);
    try {
      const r = mode === "create" ? await settingsApi.register(name.trim(), pass)
        : mode === "forgot" ? await settingsApi.resetPassphrase(pass, admin.trim()) : await settingsApi.login(name.trim(), pass);
      authStore.setToken(r.token);
      onDone();
    } catch (err) { setError(errorText(err)); } finally { setBusy(false); }
  };

  const text = {
    create: ["Create your account", "This platform has no owner yet. The account you make now is the only one, and it holds the keys to your broker and AI services.", "Create account"],
    signin: ["Welcome back", "Sign in to connect brokers, AI models and data.", "Sign in"],
    forgot: ["Choose a new passphrase", "To show this is your machine, enter the admin key: the value of TRADING_ADMIN_KEYS in the project's .env file. Your connections are kept.", "Save and sign in"],
  } as const;

  return (
    <div className="flex min-h-full items-start justify-center px-4 py-10">
      <div className="w-full max-w-md rounded-2xl border border-slate-600 bg-slate-800 p-6 shadow-sm">
        {mode === "loading" && <p className="flex items-center gap-2 text-sm text-slate-300"><Loader2 size={16} className="animate-spin" />Loading…</p>}
        {mode === "down" && (
          <div className="space-y-4"><Note kind="bad">The platform does not answer. It may still be starting.</Note>
            <Button quiet onClick={look}>Try again</Button></div>
        )}
        {(mode === "create" || mode === "signin" || mode === "forgot") && (
          <form onSubmit={submit} className="space-y-4" noValidate>
            <div>
              <h1 className="text-xl font-semibold text-slate-100">{text[mode][0]}</h1>
              <p className="mt-1 text-sm text-slate-300">{text[mode][1]}</p>
            </div>
            {mode !== "forgot" && (
              <div>
                <label htmlFor="s-name" className="mb-1 block text-sm font-medium text-slate-200">Name</label>
                <input id="s-name" className={inputCls} value={name} autoComplete="username" autoFocus onChange={e => setName(e.target.value)} />
              </div>
            )}
            {mode === "forgot" && (
              <div>
                <label htmlFor="s-admin" className="mb-1 block text-sm font-medium text-slate-200">Admin key</label>
                <Secret id="s-admin" value={admin} onChange={setAdmin} />
              </div>
            )}
            <div>
              <label htmlFor="s-pass" className="mb-1 block text-sm font-medium text-slate-200">{mode === "forgot" ? "New passphrase" : "Passphrase"}</label>
              <Secret id="s-pass" value={pass} onChange={setPass} autoComplete={mode === "signin" ? "current-password" : "new-password"} describedBy="s-hint" />
              {mode !== "signin" && <p id="s-hint" className="mt-1 text-xs text-slate-400">At least {min} characters. A few words are easy to remember.</p>}
            </div>
            {mode !== "signin" && (
              <div>
                <label htmlFor="s-again" className="mb-1 block text-sm font-medium text-slate-200">Passphrase again</label>
                <Secret id="s-again" value={again} onChange={setAgain} autoComplete="new-password" />
              </div>
            )}
            {error && <Note kind="bad">{error}</Note>}
            <div className="flex flex-wrap items-center gap-3">
              <Button type="submit" busy={busy}>{text[mode][2]}</Button>
              {mode === "signin" && <button type="button" className="text-sm text-slate-300 underline" onClick={() => { setMode("forgot"); setError(null); setPass(""); }}>Forgot passphrase?</button>}
              {mode === "forgot" && <button type="button" className="text-sm text-slate-300 underline" onClick={() => { setMode("signin"); setError(null); setPass(""); }}>Back to sign in</button>}
            </div>
            <p className="flex items-start gap-2 border-t border-slate-600 pt-3 text-xs text-slate-400">
              <Lock size={14} className="mt-0.5 shrink-0" aria-hidden />Keys are stored encrypted on this machine and are never shown again after you save them.
            </p>
          </form>
        )}
      </div>
    </div>
  );
}

// ── Overview ─────────────────────────────────────────────────────────────────

function Overview({ state, go }: { state: ConnectorsState; go: (...p: string[]) => void }) {
  const by = (id: string | null) => state.connectors.find(c => c.id === id);
  const name = (v: string) => VENUE_NAMES[v] ?? by(v)?.name ?? v;
  const ai = by(state.ai.active);
  const outside = state.orders.stocks !== "simulated" || state.orders.crypto !== "simulated";
  const problems = state.connectors.filter(c => c.state === "problem");
  const data = state.connectors.filter(c => c.group === "data" && c.state !== "off");
  const broker = state.connectors.some(c => c.group === "brokers" && c.orders.length > 0 && c.state === "ok");

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-xl font-semibold text-slate-100">Your connections</h1>
        <p className="mt-1 text-sm text-slate-300">Changes reach the whole platform within a few seconds. Nothing needs a restart, except the helper programs for blockchains, which restart themselves.</p>
      </header>
      {state.live && <Note kind="bad">Live trading is on in .env: orders use real money, and the choices below for practice orders are ignored.</Note>}
      {problems.map(c => (
        <Note key={c.id} kind="bad">{c.name}: {c.note || "the last check failed."} <button className="underline" onClick={() => go(c.group, c.id)}>Fix it</button></Note>
      ))}
      <div className="divide-y divide-slate-600 rounded-2xl border border-slate-600 bg-slate-800">
        <Step done={outside || state.live} title="Broker" onOpen={() => go("brokers")}
          text={outside ? `Shares and options: ${name(state.orders.stocks)}. Crypto: ${name(state.orders.crypto)}.`
            : broker ? "A broker is connected, but orders still stay in the simulation. Choose where they go."
              : "Orders are simulated inside the platform. Connect a free practice account to test with a real broker."}
          action={outside ? "Change" : broker ? "Choose" : "Connect"} />
        <Step done={!!ai} title="AI model" onOpen={() => go("ai")}
          text={ai ? `${ai.name}, ${state.ai.model}` : state.ai.off ? "Turned off. News is scored by word lists, and the assistant only lists facts." : "None yet. News is scored by word lists, and the assistant only lists facts."}
          action={ai ? "Change" : "Connect"} />
        <Step done={data.length > 0} optional title="Extra data" onOpen={() => go("data")}
          text={data.length ? data.map(c => c.name).join(", ") : "Economic data, meaning search in your books, earnings calls."} action={data.length ? "Change" : "Add"} />
      </div>
    </div>
  );
}

function Step({ done, optional, title, text, action, onOpen }: {
  done: boolean; optional?: boolean; title: string; text: string; action: string; onOpen: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-4 p-4">
      {done ? <CheckCircle2 size={22} className="text-emerald-500" aria-label="Done" /> : <Circle size={22} className="text-slate-400" aria-label="Not done" />}
      <div className="min-w-[12rem] flex-1">
        <div className="text-sm font-semibold text-slate-100">{title}{optional && <span className="ml-2 font-normal text-slate-400">optional</span>}</div>
        <div className="text-sm text-slate-300">{text}</div>
      </div>
      <Button quiet={done || optional} onClick={onOpen}>{action}</Button>
    </div>
  );
}

// ── One kind of service ──────────────────────────────────────────────────────

function GroupList({ group, state, reload, open }: {
  group: Group; state: ConnectorsState; reload: () => Promise<void>; open: (id: string) => void;
}) {
  const g = GROUPS[group];
  const list = state.connectors.filter(c => c.group === group);
  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-xl font-semibold text-slate-100">{g.title}</h1>
        <p className="mt-1 text-sm text-slate-300">{g.lead}</p>
      </header>
      {group === "brokers" && <Orders state={state} reload={reload} />}
      {group === "ai" && <ActiveModel state={state} reload={reload} />}
      <ul className="grid gap-3 sm:grid-cols-2">
        {list.map(c => (
          <li key={c.id}>
            <button onClick={() => open(c.id)} data-testid={`connector-${c.id}`}
              className="flex h-full w-full items-start gap-3 rounded-xl border border-slate-600 bg-slate-800 p-4 text-left transition-colors hover:border-brand-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-400">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-slate-100">{c.name}</span>
                  <State c={c} />
                </div>
                <p className="mt-1 text-sm text-slate-300">{c.summary}</p>
              </div>
              <ChevronRight size={18} className="mt-0.5 shrink-0 text-slate-400" aria-hidden />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Orders({ state, reload }: { state: ConnectorsState; reload: () => Promise<void> }) {
  const o = state.orders;
  const [pick, setPick] = useState({ stocks: o.stocks, crypto: o.crypto });
  const [msg, setMsg] = useState<{ kind: "good" | "bad"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setPick({ stocks: o.stocks, crypto: o.crypto }), [o.stocks, o.crypto]);
  const changed = pick.stocks !== o.stocks || pick.crypto !== o.crypto;

  const save = async () => {
    setBusy(true); setMsg(null);
    try {
      await settingsApi.chooseOrders(pick.stocks, pick.crypto);
      await reload();
      setMsg({ kind: "good", text: "Saved. New orders go there from now on." });
    } catch (e) { setMsg({ kind: "bad", text: errorText(e) }); } finally { setBusy(false); }
  };

  const row = (kind: "stocks" | "crypto", label: string) => (
    <div>
      <label htmlFor={`o-${kind}`} className="mb-1 block text-sm font-medium text-slate-200">{label}</label>
      <select id={`o-${kind}`} className={inputCls} value={pick[kind]} disabled={state.live}
        onChange={e => { setPick(p => ({ ...p, [kind]: e.target.value })); setMsg(null); }}>
        {o.options[kind].map(v => {
          const c = state.connectors.find(x => x.id === v);
          const ready = v === "simulated" || c?.state === "ok" || c?.state === "unchecked";
          return <option key={v} value={v} disabled={!ready}>{VENUE_NAMES[v] ?? c?.name ?? v}{ready ? "" : " (connect it first)"}</option>;
        })}
      </select>
    </div>
  );
  return (
    <section className="space-y-3 rounded-2xl border border-slate-600 bg-slate-800 p-4">
      <h2 className="text-sm font-semibold text-slate-100"><Term>Where practice orders go</Term></h2>
      <div className="grid gap-3 sm:grid-cols-2">{row("stocks", "Shares and options")}{row("crypto", "Crypto")}</div>
      {state.live && <Note kind="bad">Live trading is on in .env, so this choice has no effect.</Note>}
      {msg && <Note kind={msg.kind}>{msg.text}</Note>}
      {changed && <Button busy={busy} onClick={() => void save()}>Send orders there</Button>}
      <p className="text-xs text-slate-400">Every order still passes the risk checks and approvals under Controls. You can switch only while you hold nothing of that kind, so that your books always match one account. Real-money trading cannot be turned on from this page.</p>
    </section>
  );
}

function ActiveModel({ state, reload }: { state: ConnectorsState; reload: () => Promise<void> }) {
  const ready = state.connectors.filter(c => c.group === "ai" && c.state !== "off" && c.fields.some(f => f.name === "model" && f.value));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!ready.length) return <Note kind="info">No model is connected yet. Without one, news is scored by word lists and the assistant only lists facts.</Note>;
  const set = async (id: string) => {
    setBusy(true); setError(null);
    try { await settingsApi.chooseAi(id); await reload(); } catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <section className="space-y-2 rounded-2xl border border-slate-600 bg-slate-800 p-4">
      <label htmlFor="ai-active" className="block text-sm font-semibold text-slate-100">Model in use</label>
      <select id="ai-active" className={inputCls} disabled={busy} value={state.ai.active ?? "none"} onChange={e => void set(e.target.value)}>
        {ready.map(c => <option key={c.id} value={c.id}>{c.name}: {c.fields.find(f => f.name === "model")?.value}</option>)}
        <option value="none">No AI model</option>
      </select>
      {error && <Note kind="bad">{error}</Note>}
      <p className="text-xs text-slate-400">The AI explains and suggests. Prices, sizes and risk checks never come from it.</p>
    </section>
  );
}

// ── One service ──────────────────────────────────────────────────────────────

function Detail({ c, state, reload, back }: {
  c: ConnectorInfo; state: ConnectorsState; reload: () => Promise<void>; back: () => void;
}) {
  useCrumbLabel(sectionUrl("settings", c.group, c.id), c.name);
  const initial = useMemo(() => Object.fromEntries(c.fields.map(f => [f.name, f.value])), [c]);
  const [v, setV] = useState<Record<string, string>>(initial);
  const [result, setResult] = useState<(ConnectorCheck & { saved?: boolean; can_force?: boolean }) | null>(null);
  const [busy, setBusy] = useState<"check" | "save" | "remove" | null>(null);
  const [asking, setAsking] = useState(false);
  const usedBy = (["stocks", "crypto"] as const).filter(k => state.orders[k] === c.id);

  const change = (name: string, value: string) => { setV(o => ({ ...o, [name]: value })); setResult(r => (r?.models ? { ...r, message: "" } : null)); };
  const act = async (kind: "check" | "save" | "remove", fn: () => Promise<void>) => {
    setBusy(kind);
    try { await fn(); } catch (e) { setResult(r => ({ ok: false, message: errorText(e), models: r?.models })); } finally { setBusy(null); }
  };
  const check = () => act("check", async () => setResult(await settingsApi.check(c.id, v)));
  const save = (anyway = false) => act("save", async () => {
    const r = await settingsApi.save(c.id, v, anyway);
    setResult(old => ({ ...r, models: r.models ?? old?.models }));
    if (r.saved) {
      setV(o => ({ ...o, ...Object.fromEntries(c.fields.filter(f => f.kind === "secret").map(f => [f.name, ""])) }));
      await reload();
    }
  });
  const remove = () => act("remove", async () => {
    const r = await settingsApi.remove(c.id);
    setAsking(false);
    await reload();
    setResult({ ok: true, message: r.still_in_env ? "Removed. The keys in .env are used again." : "Removed." });
  });

  return (
    <div className="max-w-2xl space-y-5">
      <button onClick={back} className="inline-flex items-center gap-1 text-sm text-slate-300 hover:text-slate-100"><ArrowLeft size={16} aria-hidden />{GROUPS[c.group].title}</button>
      <header>
        <div className="flex flex-wrap items-center gap-3"><h1 className="text-xl font-semibold text-slate-100">{c.name}</h1><State c={c} /></div>
        <p className="mt-1 text-sm text-slate-300">{c.summary}</p>
        {c.signup && <a href={c.signup} target="_blank" rel="noreferrer" className="mt-2 inline-flex items-center gap-1 text-sm font-medium text-brand-500 underline">{c.group === "ai" || c.group === "brokers" || c.group === "data" ? "Get your keys" : "About this network"}<ExternalLink size={14} aria-hidden /></a>}
      </header>
      {c.limits && <Note kind="info">{c.limits}</Note>}
      {c.source === "env" && <Note kind="info">These values come from .env. Save here to use the page instead; .env is then ignored for {c.name}.</Note>}
      {c.state === "problem" && !result && <Note kind="bad">{c.note || "The last check failed."}</Note>}
      {usedBy.length > 0 && !state.live && <Note kind="good">Your practice {usedBy.map(k => k === "stocks" ? "share and option" : "crypto").join(" and ")} orders go here.</Note>}

      <form className="space-y-4 rounded-2xl border border-slate-600 bg-slate-800 p-5" onSubmit={e => { e.preventDefault(); void save(); }} noValidate>
        {c.fields.map(f => <FieldInput key={f.name} f={f} value={v[f.name] ?? ""} models={result?.models} onChange={x => change(f.name, x)} />)}
        {result?.message && <Note kind={result.ok ? "good" : result.need ? "info" : "bad"}>{result.saved ? `Saved. ${result.message}` : result.message}</Note>}
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" busy={busy === "save"} disabled={!!busy || !state.can_save}>Check and save</Button>
          <Button quiet busy={busy === "check"} disabled={!!busy} onClick={() => void check()}>Check only</Button>
          {result?.can_force && !result.saved && <button type="button" className="text-sm text-slate-300 underline" onClick={() => void save(true)}>Save anyway</button>}
        </div>
      </form>

      {c.source === "settings" && (
        <section className="space-y-3">
          {c.checked_at && <p className="text-xs text-slate-400">Last checked {when(c.checked_at)}. {c.state === "ok" ? c.note : ""}</p>}
          {asking ? (
            <div className="space-y-3 rounded-xl border border-slate-600 p-4">
              <p className="text-sm text-slate-200">Remove {c.name}? Its saved keys are deleted from the platform. The keys stay valid at {c.name} until you cancel them there.</p>
              <div className="flex gap-3"><Button danger busy={busy === "remove"} onClick={() => void remove()}>Remove</Button><Button quiet onClick={() => setAsking(false)}>Keep</Button></div>
            </div>
          ) : <button className="text-sm text-red-500 underline" onClick={() => setAsking(true)}>Remove this connection</button>}
        </section>
      )}
    </div>
  );
}

function FieldInput({ f, value, models, onChange }: {
  f: ConnectorField; value: string; models?: string[]; onChange: (v: string) => void;
}) {
  const id = useId();
  const hint = `${id}-h`;
  if (f.kind === "toggle") {
    const on = value === "1";
    return (
      <div className="flex items-start gap-3">
        <button type="button" role="switch" id={id} aria-checked={on} aria-label={f.label} onClick={() => onChange(on ? "0" : "1")}
          className={clsx("relative mt-0.5 h-6 w-11 shrink-0 rounded-full border transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-400",
            on ? "border-[#334a9e] bg-[#334a9e]" : "border-slate-500 bg-slate-600")}>
          <span className={clsx("absolute left-0.5 top-0.5 h-[18px] w-[18px] rounded-full bg-[#ffffff] shadow transition-transform", on && "translate-x-5")} />
        </button>
        <div><label htmlFor={id} className="text-sm font-medium text-slate-200">{f.label}</label>{f.help && <p className="text-xs text-slate-400">{f.help}</p>}</div>
      </div>
    );
  }
  const saved = f.kind === "secret" && f.saved;
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-slate-200">{f.label}{!f.required && !f.default && f.kind !== "select" && <span className="ml-2 font-normal text-slate-400">optional</span>}</label>
      {f.kind === "secret" ? <Secret id={id} value={value} onChange={onChange} autoComplete="new-password" describedBy={hint} placeholder={saved ? `Saved ${f.hint || ""}`.trim() : ""} />
        : f.kind === "select" ? <select id={id} className={inputCls} value={value} onChange={e => onChange(e.target.value)} aria-describedby={hint}>{f.options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}</select>
          : <input id={id} className={inputCls} value={value} spellCheck={false} autoComplete="off" list={models?.length ? `${id}-m` : undefined}
              placeholder={f.kind === "model" && models?.length ? `Type to search ${models.length} models` : f.default} onChange={e => onChange(e.target.value)} aria-describedby={hint} />}
      {f.kind === "model" && models && models.length > 0 && <datalist id={`${id}-m`}>{models.map(m => <option key={m} value={m} />)}</datalist>}
      <p id={hint} className="mt-1 text-xs text-slate-400">{f.kind === "model" && models?.length ? `${models.length} models available with this key.` : f.help || (saved ? "Leave empty to keep the saved one." : "")}</p>
    </div>
  );
}

// ── Account ──────────────────────────────────────────────────────────────────

function Account({ state, onOut }: { state: ConnectorsState; onOut: () => void }) {
  const [log, setLog] = useState<SettingsLogRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { settingsApi.log().then(setLog).catch(e => setError(errorText(e))); }, []);
  const name = (id: string) => state.connectors.find(c => c.id === id)?.name ?? { ai: "AI model in use", orders: "Where orders go", account: "Account" }[id] ?? id;
  return (
    <div className="max-w-2xl space-y-5">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div><h1 className="text-xl font-semibold text-slate-100">{state.user}</h1><p className="text-sm text-slate-300">Owner of this platform. You stay signed in for 8 hours.</p></div>
        <Button quiet onClick={onOut}><LogOut size={15} aria-hidden />Sign out</Button>
      </header>
      <section>
        <h2 className="mb-2 text-sm font-semibold text-slate-100">Last changes</h2>
        {error && <Note kind="bad">{error}</Note>}
        {log && !log.length && <p className="text-sm text-slate-300">Nothing has been changed yet.</p>}
        {log && log.length > 0 && (
          <ul className="divide-y divide-slate-600 rounded-xl border border-slate-600 bg-slate-800">
            {log.map((r, i) => (
              <li key={i} className="flex flex-wrap justify-between gap-2 px-4 py-2 text-sm">
                <span className="text-slate-200">{name(r.subject)}: {r.action}</span><span className="text-slate-400">{when(r.at)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <p className="text-xs text-slate-400">Risk limits, the stop switch and approvals are under Controls.</p>
    </div>
  );
}
