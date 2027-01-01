import { field } from "@/components/options/query";

/** Why a person decides against the platform, written before anyone knows how it ends. */
export const enough = (s: string) => s.trim().length >= 3;
export function Reason({ value, onChange, label = "Why?" }: { value: string; onChange: (v: string) => void; label?: string }) {
  return <label className="block"><span className="mb-1 block text-slate-300">{label} <span className="text-xs text-slate-400">Kept with its result, so that you can see later whether you were right.</span></span>
    <input className={`${field} w-full`} value={value} maxLength={500} onChange={e => onChange(e.target.value)} /></label>;
}
