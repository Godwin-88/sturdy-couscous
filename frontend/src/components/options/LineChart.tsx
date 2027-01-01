import { useEffect, useRef, useState } from "react";
import { hue, parts } from "@/components/workspace/ChartView";

const { ticks, lin, extent, T, YAxis, Readout, INK, DIM, BG, HEAD, AXIS, FOOT } = parts;
export interface Line { name: string; y: (number | null)[]; hue: number; dash?: boolean }

/** Lines over a price or strike, in the look of the workspace. The readout names each line and follows the pointer. */
export function LineChart({ x, lines, base, marks = [], fmt, fmtX, label, rest, height = 220, band }: {
  x: number[]; lines: Line[]; base?: number; marks?: { x: number; label: string }[]; fmt: (v: number) => string; fmtX: (v: number) => string;
  label: string; rest: number; height?: number; band?: { lo: (number | null)[]; hi: (number | null)[]; dots?: boolean };
}) {
  const box = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(0), [at, setAt] = useState<number | null>(null);
  useEffect(() => { const el = box.current!, ro = new ResizeObserver(() => setW(Math.floor(el.clientWidth))); ro.observe(el); return () => ro.disconnect(); }, []);
  const h = height - HEAD - FOOT, x1 = w - AXIS;
  const near = (v: number) => x.reduce((b, a, i) => (Math.abs(a - v) < Math.abs(x[b] - v) ? i : b), 0);
  const i = at ?? near(rest), px = lin(x[0], x[x.length - 1], 6, x1 - 6);
  const [lo, hi] = extent([...lines.flatMap(l => l.y), ...(band ? [...band.lo, ...band.hi] : [])], 0.06, base), y = lin(lo, hi, h - 2, 3);
  const axis = (v: number) => { const s = fmt(v); return ticks(lo, hi, h / 34).filter(t => fmt(t) === s).length > 1 ? v.toFixed(3) : s; };      // a small range needs more digits
  const path = (v: (number | null)[]) => { let d = "", pen = false; v.forEach((a, k) => { if (a == null) { pen = false; return; } d += `${pen ? "L" : "M"}${px(x[k]).toFixed(1)} ${y(a).toFixed(1)}`; pen = true; }); return d; };
  const move = (e: React.PointerEvent<SVGElement>) => { const r = e.currentTarget.getBoundingClientRect(); setAt(near(x[0] + ((e.clientX - r.left - 6) / (x1 - 12)) * (x[x.length - 1] - x[0]))); };
  return (
    <div ref={box} className="border border-slate-600 bg-[var(--chart-bg)]" style={{ height: height + 2 }}>
      {w > 140 && <>
        <Readout items={[{ name: fmtX(x[i]), v: "" }, ...lines.map(l => ({ c: hue(l.hue), name: lines.length > 1 ? l.name : "", v: l.y[i] == null ? "–" : fmt(l.y[i]!) }))]} />
        <svg width={w} height={h + FOOT} role="img" aria-label={label} onPointerMove={move} onPointerDown={move} onPointerLeave={() => setAt(null)} style={{ touchAction: "pan-y" }}>
          <YAxis lo={lo} hi={hi} y={y} x0={0} x1={x1} n={h / 34} fmt={axis} />
          {base !== undefined && <line x1={0} x2={x1} y1={y(base)} y2={y(base)} stroke={DIM} />}
          {marks.map(m => <g key={m.label}><line x1={px(m.x)} x2={px(m.x)} y1={0} y2={h} stroke={INK} strokeDasharray="3 3" opacity={0.6} /><T x={px(m.x) + (px(m.x) > x1 * 0.75 ? -4 : 4)} y={h - 9} a={px(m.x) > x1 * 0.75 ? "end" : "start"}>{m.label}</T></g>)}
          {band && x.map((v, k) => band.lo[k] != null && band.hi[k] != null && <line key={k} x1={px(v)} x2={px(v)} y1={y(band.lo[k]!)} y2={y(band.hi[k]!)} stroke={DIM} strokeWidth={2} />)}
          {lines.map(l => <path key={l.name} d={path(l.y)} fill="none" stroke={hue(l.hue)} strokeWidth={1.8} strokeLinejoin="round" strokeDasharray={l.dash ? "5 3" : undefined} />)}
          {at !== null && <line x1={px(x[i])} x2={px(x[i])} y1={0} y2={h} stroke={INK} strokeDasharray="2 2" opacity={0.7} />}
          {lines.map(l => (at !== null || band?.dots) && l.y[i] != null && <circle key={l.name} cx={px(x[i])} cy={y(l.y[i]!)} r={4} fill={hue(l.hue)} stroke={BG} strokeWidth={2} />)}
          {ticks(x[0], x[x.length - 1], Math.max(2, x1 / 80)).filter(v => px(v) > 14 && px(v) < x1 - 14).map(v => <T key={v} x={px(v)} y={h + FOOT / 2} a="middle">{fmtX(v)}</T>)}
        </svg></>}
    </div>
  );
}
