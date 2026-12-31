import { KeyRound } from "lucide-react";
import { useState } from "react";
import { tradingAdminKey } from "@/lib/api";

export function AdminKeyBox() {
  const [key, setKey] = useState(tradingAdminKey.get());
  const [editing, setEditing] = useState(false);
  return (
    <div className="ml-auto flex items-center gap-2 text-[11px] font-mono">
      <KeyRound size={12} className={key ? "text-emerald-400" : "text-slate-500"} />
      {editing ? (
        <>
          <input type="password" autoFocus value={key} onChange={e => setKey(e.target.value)} placeholder="admin key"
            aria-label="Admin key"
            className="w-40 px-2 py-1 rounded bg-slate-800 border border-slate-700 text-slate-200" />
          <button className="px-2 py-1 rounded border border-slate-700 text-slate-300 hover:bg-slate-800"
            onClick={() => { tradingAdminKey.set(key); setEditing(false); }}>Save</button>
        </>
      ) : (
        <button className="text-slate-400 hover:text-slate-200" onClick={() => setEditing(true)}>
          {key ? "admin key set (this session)" : "set admin key to make changes"}
        </button>
      )}
    </div>
  );
}
