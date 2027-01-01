/**
 * One renderer per kind of chart, in SVG. Dense and quiet: value axis on the right, hairline grid,
 * readout on top, no decoration. Direction is never told by colour alone: rising candles are hollow,
 * signs are written, rows are labelled. One scale per pane.
 */
import { memo, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { big, num, pct, when, type Bar, type Drawn, type Pane } from "@/lib/charts";

const FONT = 11;
const INK = "var(--chart-ink)", DIM = "var(--chart-dim)", GRID = "var(--chart-grid)", BG = "var(--chart-bg)", UP = "var(--chart-up)", DOWN = "var(--chart-down)";
export const hue = (i: number) => `var(--chart-${(i % 8) + 1})`;

export interface Shared { hover: string | null; setHover: (t: string | null) => void }
type P<K extends Drawn["kind"]> = { d: Extract<Drawn, { kind: K }>; w: number; h: number };

// ── Scales ───────────────────────────────────────────────────────────────────

function ticks(lo: number, hi: number, n: number): number[] {
  if (!(hi > lo)) return [lo];
  const raw = (hi - lo) / Math.max(1, n), p = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(m => m * p).find(s => s >= raw)!;
  const out: number[] = [];
  for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + step * 1e-9; k++) out.push(k * step);
  return out;
}
const lin = (a: number, b: number, x: number, y: number) => (v: number) => (b === a ? (x + y) / 2 : x + ((v - a) / (b - a)) * (y - x));
function extent(xs: (number | null)[], pad = 0.05, keep?: number | null): [number, number] {
  let lo = Infinity, hi = -Infinity;
  for (const x of xs) if (x != null) { if (x < lo) lo = x; if (x > hi) hi = x; }
  if (keep != null) { lo = Math.min(lo, keep); hi = Math.max(hi, keep); }
  if (!Number.isFinite(lo)) return [0, 1];
  const m = hi === lo ? Math.abs(hi) * 0.01 || 1 : (hi - lo) * pad;
  return [lo - m, hi + m];
}
const digitsFor = (lo: number, hi: number) => { const s = (hi - lo) / 5; return s >= 5 ? 0 : s >= 0.5 ? 1 : s >= 0.05 ? 2 : s >= 0.0005 ? 4 : 6; };

const T = ({ x, y, children, a = "start", fill = DIM, size = FONT, bold }: { x: number; y: number; children: ReactNode; a?: "start" | "middle" | "end"; fill?: string; size?: number; bold?: boolean }) => (
  <text x={x} y={y} textAnchor={a} fill={fill} fontSize={size} fontWeight={bold ? 600 : undefined} dominantBaseline="central">{children}</text>
);

function YAxis({ lo, hi, y, x0, x1, n, fmt, last }: { lo: number; hi: number; y: (v: number) => number; x0: number; x1: number; n: number; fmt?: (v: number) => string; last?: number | null }) {
  const d = digitsFor(lo, hi), f = fmt ?? ((v: number) => num(v, d));
  return (
    <g>
      {ticks(lo, hi, n).map(v => (
        <g key={v}>
          <line x1={x0} x2={x1} y1={y(v)} y2={y(v)} stroke={GRID} strokeWidth={1} shapeRendering="crispEdges" />
          {(last == null || Math.abs(y(last) - y(v)) > 13) && <T x={x1 + 5} y={y(v)}>{f(v)}</T>}
        </g>
      ))}
      {last != null && <g><rect x={x1 + 1} y={y(last) - 8} width={56} height={16} fill={INK} /><T x={x1 + 5} y={y(last)} fill={BG} bold>{f(last)}</T></g>}
    </g>
  );
}

/** Times along the bottom, thinned until they do not touch. */
function XAxis({ t, x, y, w }: { t: string[]; x: (i: number) => number; y: number; w: number }) {
  const n = Math.max(2, Math.floor(w / 72));
  const day0 = t[0].slice(0, 10), dayN = t[t.length - 1].slice(0, 10);
  const span = (Date.parse(dayN) - Date.parse(day0)) / 864e5;
  const style = day0 === dayN ? "time" : span > 200 ? "month" : "day";
  const marks: [number, string][] = [];
  let before = "";
  for (let i = 0; i < t.length; i++) {
    const s = when(t[i], style);
    if (style === "time" ? i % Math.ceil(t.length / n) === 0 : s !== before) marks.push([i, s]);
    before = s;
  }
  let right = -Infinity;
  return (
    <g>{marks.filter((_, k) => style === "time" || k % Math.ceil(marks.length / n) === 0).map(([i, s]) => {
      const px = x(i);
      if (px - right < 46 || px < 14 || px > w - 14) return null;
      right = px;
      return <T key={i} x={px} y={y} a="middle">{s}</T>;
    })}</g>
  );
}

/** Pointer to index, shared between charts by time. */
function useCross(t: string[], n: number, x0: number, x1: number, shared: Shared) {
  const at = useMemo(() => {
    if (!shared.hover) return null;
    const exact = t.indexOf(shared.hover);
    if (exact >= 0) return exact;
    const day = shared.hover.slice(0, 10);                 // another chart, another bar length: same day
    if (day < t[0].slice(0, 10) || day > t[t.length - 1].slice(0, 10)) return null;
    let i = t.length - 1;
    while (i > 0 && t[i].slice(0, 10) > day) i--;
    return i;
  }, [t, shared.hover]);
  const move = (e: React.PointerEvent<SVGElement>) => {
    const r = (e.currentTarget.ownerSVGElement ?? (e.currentTarget as unknown as SVGSVGElement)).getBoundingClientRect();
    const i = Math.round(((e.clientX - r.left - x0) / (x1 - x0)) * n - 0.5);
    shared.setHover(t[Math.max(0, Math.min(n - 1, i))]);
  };
  return { at, area: (h: number) => <rect x={x0} y={0} width={Math.max(0, x1 - x0)} height={h} fill="transparent" onPointerMove={move} onPointerDown={move} onPointerLeave={() => shared.setHover(null)} style={{ touchAction: "pan-y" }} /> };
}

const HEAD = 22, AXIS = 62, FOOT = 18;

const Readout = ({ items }: { items: { c?: string; hollow?: boolean; name: string; v: string }[] }) => (
  <div className="flex items-center gap-x-3 overflow-hidden px-2 text-[12px]" style={{ color: DIM, height: HEAD }}>
    {items.map((x, i) => (
      <span key={i} className="inline-flex items-center gap-1 whitespace-nowrap">
        {x.c && <i aria-hidden className="inline-block h-[3px] w-3 rounded" style={{ background: x.c }} />}{x.name}
        <b className="font-semibold tabular-nums" style={{ color: INK }}>{x.v}</b>
      </span>
    ))}
  </div>
);

// ── Over time ────────────────────────────────────────────────────────────────

function TimeChart({ d, w, h, shared }: P<"time"> & { shared: Shared }) {
  const n = d.t.length, x1 = w - AXIS, heads = d.panes.length * HEAD;
  const each = Math.max(30, (h - FOOT - heads) / d.panes.length);
  const x = (i: number) => ((i + 0.5) / n) * x1;
  const cross = useCross(d.t, n, 0, x1, shared);
  const i = cross.at ?? n - 1;
  const unit = (p: Pane, v: number | null) => num(v) + (p.unit === "%" && v != null ? "%" : "");
  return (
    <div>
      {d.panes.map((p, k) => {
        const [lo, hi] = extent(p.series.flatMap(s => s.y), 0.06, p.base);
        const y = lin(lo, hi, each - 2, 3);
        const lone = p.series.length === 1;
        return (
          <div key={p.title}>
            <Readout items={[{ name: cross.at == null ? p.title : when(d.t[i]), v: "" }, ...p.series.map(s => ({ c: hue(s.i), name: lone && s.name === p.title ? "" : s.name, v: unit(p, s.y[i]) }))]} />
            <svg width={w} height={each + (k === d.panes.length - 1 ? FOOT : 0)} role="img" aria-label={`${p.title}, ${p.series.map(s => `${s.name} ${unit(p, s.y[n - 1])}`).join(", ")}`}>
              <YAxis lo={lo} hi={hi} y={y} x0={0} x1={x1} n={each / 34} last={lone ? p.series[0].y[n - 1] : null} fmt={p.unit === "%" ? v => `${num(v, digitsFor(lo, hi))}%` : undefined} />
              {p.base != null && <line x1={0} x2={x1} y1={y(p.base)} y2={y(p.base)} stroke={DIM} strokeDasharray="3 3" />}
              {p.series.map(s => {
                let path = "", pen = false;
                s.y.forEach((v, j) => { if (v == null) { pen = false; return; } path += `${pen ? "L" : "M"}${x(j).toFixed(1)} ${y(v).toFixed(1)}`; pen = true; });
                const solid = d.area && lone && !s.y.includes(null);
                const floor = y(p.base ?? lo);
                return <g key={s.name}>{solid && <path d={`${path}L${x(n - 1)} ${floor}L${x(0)} ${floor}Z`} fill={hue(s.i)} opacity={0.16} />}
                  <path d={path} fill="none" stroke={hue(s.i)} strokeWidth={lone ? 1.6 : 1.8} strokeLinejoin="round" /></g>;
              })}
              {cross.at != null && <line x1={x(i)} x2={x(i)} y1={0} y2={each} stroke={INK} strokeDasharray="2 2" opacity={0.7} />}
              {cross.at != null && p.series.map(s => s.y[i] != null && <circle key={s.name} cx={x(i)} cy={y(s.y[i]!)} r={4} fill={hue(s.i)} stroke={BG} strokeWidth={2} />)}
              {k === d.panes.length - 1 && <XAxis t={d.t} x={x} y={each + FOOT / 2} w={x1} />}
              {cross.area(each)}
            </svg>
          </div>
        );
      })}
    </div>
  );
}

/** Too many bars for the width are joined, and the chart says so. */
function join(bars: Bar[], max: number): [Bar[], number] {
  const k = Math.max(1, Math.ceil(bars.length / max));
  if (k === 1) return [bars, 1];
  const out: Bar[] = [];
  for (let i = bars.length % k ? (bars.length % k) - k : 0; i < bars.length; i += k) {
    const g = bars.slice(Math.max(0, i), i + k);
    out.push({ t: g[0].t, o: g[0].o, h: Math.max(...g.map(b => b.h)), l: Math.min(...g.map(b => b.l)), c: g[g.length - 1].c, v: g.reduce((a, b) => a + b.v, 0), open: g[g.length - 1].open });
  }
  return [out, k];
}

function Ohlc({ d, w, h, shared }: P<"ohlc"> & { shared: Shared }) {
  const x1 = w - AXIS;
  const [bars, k] = useMemo(() => join(d.bars, Math.max(20, Math.floor(x1 / 4))), [d.bars, x1]);
  const n = bars.length, vol = bars.some(b => b.v > 0), H = h - HEAD - FOOT;
  const top = vol ? H * 0.8 : H;
  const [lo, hi] = useMemo(() => extent(bars.flatMap(b => [b.l, b.h]), 0.04), [bars]);
  const y = lin(lo, hi, top - 3, 3), vmax = Math.max(...bars.map(b => b.v)), vy = lin(0, vmax || 1, H, top + 5);
  const step = x1 / n, x = (i: number) => (i + 0.5) * step, bw = Math.max(1, Math.min(11, step - Math.max(1, step * 0.28)));
  const ts = useMemo(() => bars.map(b => b.t), [bars]);
  const cross = useCross(ts, n, 0, x1, shared);
  const b = bars[cross.at ?? n - 1], before = bars[(cross.at ?? n - 1) - 1];
  const shapes = useMemo(() => bars.map((b, i) => {
    const up = b.c >= b.o, c = up ? UP : DOWN, X = Math.round(x(i)) + 0.5;
    if (d.style === "bars") return <path key={i} d={`M${X} ${y(b.h)}V${y(b.l)}M${X - bw / 2} ${y(b.o)}H${X}M${X} ${y(b.c)}H${X + bw / 2}`} stroke={c} fill="none" />;
    const a = y(Math.max(b.o, b.c)), z = Math.max(1, y(Math.min(b.o, b.c)) - a);
    return (
      <g key={i} stroke={c} opacity={b.open ? 0.55 : 1}>
        <path d={`M${X} ${y(b.h)}V${a}M${X} ${a + z}V${y(b.l)}`} />
        <rect x={X - bw / 2} y={a} width={bw} height={z} fill={up && bw > 2.5 ? BG : c} />
      </g>
    );
  }), [bars, w, h]);   // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div>
      <Readout items={[{ name: when(b.t), v: "" }, { name: "O", v: num(b.o) }, { name: "H", v: num(b.h) }, { name: "L", v: num(b.l) }, { name: "C", v: num(b.c) },
        ...(before ? [{ name: "", v: pct(b.c / before.c - 1, 2) }] : []), ...(vol ? [{ name: "Vol", v: big(b.v) }] : [])]} />
      <svg width={w} height={H + FOOT} role="img" aria-label={`Price from ${num(bars[0].o)} to ${num(bars[n - 1].c)}`}>
        <YAxis lo={lo} hi={hi} y={y} x0={0} x1={x1} n={top / 34} last={bars[n - 1].c} />
        {shapes}
        {vol && bars.map((b, i) => b.v > 0 && <rect key={i} x={x(i) - bw / 2} y={vy(b.v)} width={bw} height={H - vy(b.v)} fill={b.c >= b.o ? UP : DOWN} opacity={0.45} />)}
        {k > 1 && <T x={6} y={9}>{`Each shows ${k} bars`}</T>}
        {vol && <T x={x1 + 5} y={top + 11}>{big(vmax)}</T>}
        {d.uneven ? <><T x={4} y={H + FOOT / 2}>{when(ts[0], "day")}</T><T x={x1 - 4} y={H + FOOT / 2} a="end">{`${n} bars, uneven in time`}</T></> : <XAxis t={ts} x={x} y={H + FOOT / 2} w={x1} />}
        {cross.at != null && <g><line x1={x(cross.at)} x2={x(cross.at)} y1={0} y2={H} stroke={INK} strokeDasharray="2 2" opacity={0.7} /><line x1={0} x2={x1} y1={y(b.c)} y2={y(b.c)} stroke={INK} strokeDasharray="2 2" opacity={0.7} /></g>}
        {cross.area(H)}
      </svg>
    </div>
  );
}

function Breadth({ d, w, h, shared }: P<"breadth"> & { shared: Shared }) {
  const n = d.t.length, x1 = w - AXIS, H = h - 2 * HEAD - FOOT, a = H * 0.62, b = H - a;
  const x = (i: number) => ((i + 0.5) / n) * x1, cross = useCross(d.t, n, 0, x1, shared), i = cross.at ?? n - 1;
  const [lo, hi] = extent(d.line, 0.06), y = lin(lo, hi, a - 2, 3), m = Math.max(...d.adv, ...d.dec), z = lin(-m, m, b - 1, 1), bw = Math.max(1, x1 / n - 1);
  const guide = (H: number) => cross.at != null && <line x1={x(i)} x2={x(i)} y1={0} y2={H} stroke={INK} strokeDasharray="2 2" opacity={0.7} />;
  return (
    <div>
      <Readout items={[{ name: when(d.t[i]), v: "" }, { c: hue(0), name: "Running sum", v: num(d.line[i], 0) }]} />
      <svg width={w} height={a} role="img" aria-label="Running sum of rising minus falling shares">
        <YAxis lo={lo} hi={hi} y={y} x0={0} x1={x1} n={a / 34} last={d.line[n - 1]} />
        <path d={d.line.map((v, j) => `${j ? "L" : "M"}${x(j).toFixed(1)} ${y(v).toFixed(1)}`).join("")} stroke={hue(0)} strokeWidth={1.6} fill="none" />{guide(a)}{cross.area(a)}
      </svg>
      <Readout items={[{ c: UP, name: "Rising", v: String(d.adv[i]) }, { c: DOWN, name: "Falling", v: String(d.dec[i]) }]} />
      <svg width={w} height={b + FOOT} role="img" aria-label="Shares rising and falling each day">
        {d.adv.map((v, j) => <g key={j}><rect x={x(j) - bw / 2} width={bw} y={z(v)} height={z(0) - z(v)} fill={UP} /><rect x={x(j) - bw / 2} width={bw} y={z(0)} height={z(-d.dec[j]) - z(0)} fill={DOWN} /></g>)}
        <line x1={0} x2={x1} y1={z(0)} y2={z(0)} stroke={DIM} /><T x={x1 + 5} y={8}>{m}</T><T x={x1 + 5} y={b - 8}>{m}</T>
        <XAxis t={d.t} x={x} y={b + FOOT / 2} w={x1} />{guide(b)}{cross.area(b)}
      </svg>
    </div>
  );
}

// ── Without time ─────────────────────────────────────────────────────────────

function Boxes({ d, w, h }: P<"renko"> | P<"pnf">) {
  const all = d.kind === "renko" ? d.bricks : d.columns.map(c => ({ ...c, lo: c.lo * d.size - d.size / 2, hi: c.hi * d.size + d.size / 2 }));
  const x1 = w - AXIS, H = h - HEAD - FOOT, fit = Math.floor(x1 / (d.kind === "renko" ? 5 : 9)), items = all.slice(-fit);
  const [lo, hi] = extent(items.flatMap(b => [b.lo, b.hi]), 0.03), y = lin(lo, hi, H - 3, 3), bw = Math.min(22, x1 / items.length);
  const [at, setAt] = useState<number | null>(null), s = items[at ?? items.length - 1];
  const px = Math.abs(y(0) - y(d.size));
  return (
    <div onPointerLeave={() => setAt(null)}>
      <Readout items={[{ name: when(s.t), v: "" }, { name: s.up ? "Up to" : "Down to", v: num(s.up ? s.hi : s.lo) }, { name: "Size", v: num(d.size) }, ...(items.length < all.length ? [{ name: `last ${items.length} of ${all.length}`, v: "" }] : [])]} />
      <svg width={w} height={H + FOOT} role="img" aria-label={`${items.length} ${d.kind === "renko" ? "bricks" : "columns"} of ${d.size}`}>
        <YAxis lo={lo} hi={hi} y={y} x0={0} x1={x1} n={H / 34} />
        {items.map((b, i) => {
          const c = b.up ? UP : DOWN, X = i * bw, hit = <rect x={X} y={0} width={bw} height={H} fill="transparent" stroke="none" onPointerMove={() => setAt(i)} />;
          if (d.kind === "renko") return <g key={i}><rect x={X + 1} y={y(b.hi) + 0.5} width={Math.max(2, bw - 1.5)} height={Math.max(1, px - 1)} fill={b.up ? BG : c} stroke={c} />{hit}</g>;
          const k = Math.round((b.hi - b.lo) / d.size), r = Math.min(bw, px) / 2 - 1;
          return (
            <g key={i} stroke={c} strokeWidth={1.4} fill="none">
              {r < 1.5 ? <line x1={X + bw / 2} x2={X + bw / 2} y1={y(b.hi)} y2={y(b.lo)} strokeWidth={Math.max(2, bw - 3)} /> : Array.from({ length: k }, (_, j) => {
                const cy = y(b.lo + (j + 0.5) * d.size), cx = X + bw / 2;
                return b.up ? <path key={j} d={`M${cx - r} ${cy - r}L${cx + r} ${cy + r}M${cx + r} ${cy - r}L${cx - r} ${cy + r}`} /> : <circle key={j} cx={cx} cy={cy} r={r} />;
              })}{hit}
            </g>
          );
        })}
        <T x={4} y={H + FOOT / 2}>{when(items[0].t)}</T><T x={Math.min(x1 - 4, items.length * bw)} y={H + FOOT / 2} a="end">{items.length > 12 ? when(items[items.length - 1].t) : ""}</T>
      </svg>
    </div>
  );
}

// ── Trading activity ─────────────────────────────────────────────────────────

function Profile({ d, w, h }: P<"profile"> | P<"tpo">) {
  const H = h - HEAD - 4, n = d.rows.length, rh = H / n, x0 = 62, W = w - x0 - 8;
  const size = (r: (typeof d.rows)[number]) => ("v" in r ? r.v : r.s.length), max = Math.max(...d.rows.map(size));
  const [at, setAt] = useState<number | null>(null), i = at ?? d.poc, row = d.rows[i], y = (k: number) => H - (k + 1) * rh;
  const lastRow = Math.max(0, Math.min(n - 1, Math.floor((d.last - d.rows[0].p) / d.step))), every = Math.max(1, Math.ceil(14 / rh));
  const letter = Math.min(9, W / max), dg = digitsFor(d.rows[0].p, d.rows[n - 1].p + d.step);
  return (
    <div onPointerLeave={() => setAt(null)}>
      <Readout items={[{ name: at == null ? "Fullest" : "Price", v: `${num(row.p, dg)}–${num(row.p + d.step, dg)}` },
        "v" in row ? { name: "Volume", v: big(row.v) } : { name: "Half hours", v: String(row.s.length) },
        { name: "70% in", v: `${num(d.rows[d.lo].p, dg)}–${num(d.rows[d.hi].p + d.step, dg)}` }]} />
      <svg width={w} height={H} role="img" aria-label="Activity at each price">
        <rect x={x0} y={y(d.hi)} width={W} height={(d.hi - d.lo + 1) * rh} fill={hue(0)} opacity={0.1} />
        {d.rows.map((r, k) => (
          <g key={k} onPointerMove={() => setAt(k)}>
            <rect x={0} y={y(k)} width={w} height={rh} fill="transparent" />
            {(k - d.poc) % every === 0 && <T x={x0 - 6} y={y(k) + rh / 2} a="end" fill={k === d.poc ? INK : DIM} bold={k === d.poc}>{num(r.p, dg)}</T>}
            {"v" in r
              ? <g><rect x={x0} y={y(k) + 0.5} height={Math.max(1, rh - 1.5)} width={(r.v / max) * W} fill={hue(0)} opacity={k >= d.lo && k <= d.hi ? 1 : 0.45} />{k === d.poc && <rect x={x0} y={y(k) + 0.5} height={Math.max(1, rh - 1.5)} width={W * (r.v / max)} fill="none" stroke={INK} />}</g>
              : rh >= 8 ? <text x={x0} y={y(k) + rh / 2} fontSize={Math.min(FONT, rh)} dominantBaseline="central" fill={k === d.poc ? INK : hue(0)} fontWeight={k === d.poc ? 700 : 400} fontFamily="ui-monospace, monospace" textLength={r.s.length ? r.s.length * letter : undefined}>{r.s}</text>
              : <rect x={x0} y={y(k) + 0.5} height={Math.max(1, rh - 1)} width={(r.s.length / max) * W * 0.9} fill={k === d.poc ? INK : hue(0)} />}
          </g>
        ))}
        <path d={`M${x0 - 5} ${y(lastRow) + rh / 2 - 4}l5 4l-5 4z`} fill={INK} /><T x={w - 4} y={Math.max(8, y(lastRow) + rh / 2 - 8)} a="end" fill={INK}>{`now ${num(d.last)}`}</T>
        {"ib_low" in d && [d.ib_low, d.ib_high].map(p => { const Y = H - ((p - d.rows[0].p) / d.step) * rh; return <line key={p} x1={x0} x2={w} y1={Y} y2={Y} stroke={hue(1)} strokeDasharray="4 3" />; })}
        {"ib_low" in d && <T x={w - 4} y={H - ((d.ib_high - d.rows[0].p) / d.step) * rh - 8} a="end">First hour</T>}
      </svg>
    </div>
  );
}

function Footprint({ d, w, h }: P<"footprint">) {
  const H = h - HEAD - 34, x0 = 62, cw = (w - x0) / d.cols.length, rh = H / d.rows, max = Math.max(...d.cols.flatMap(c => c.cells.flatMap(x => [x.sell, x.buy])));
  const [at, setAt] = useState<[number, number] | null>(null), y = (r: number) => H - (r + 1) * rh, dg = digitsFor(d.first, d.first + d.rows * d.step);
  const cell = at && d.cols[at[0]].cells.find(c => c.r === at[1]), short = (v: number) => (v >= 10 ? num(v, 0) : v >= 1 ? num(v, 1) : v >= 0.005 ? num(v, 2) : "0");
  const total = d.cols.reduce((a, c) => a + c.delta, 0);
  return (
    <div onPointerLeave={() => setAt(null)}>
      <Readout items={cell && at ? [{ name: "Price", v: num(d.first + at[1] * d.step, dg) }, { c: DOWN, name: "Sold", v: num(cell.sell) }, { c: UP, name: "Bought", v: num(cell.buy) }] : [{ name: "Bought minus sold, all", v: `${total > 0 ? "+" : ""}${num(total)}` }]} />
      <svg width={w} height={H + 34} role="img" aria-label="Volume sold and bought at each price">
        {Array.from({ length: d.rows }, (_, r) => r % Math.ceil(14 / rh) === 0 && <T key={r} x={x0 - 6} y={y(r) + rh / 2} a="end">{num(d.first + r * d.step, dg)}</T>)}
        {d.cols.map((c, i) => (
          <g key={i}>
            <line x1={x0 + i * cw} x2={x0 + i * cw} y1={0} y2={H} stroke={GRID} />
            {c.cells.map(z => {
              const X = x0 + i * cw, m = X + cw / 2;
              return (
                <g key={z.r} onPointerMove={() => setAt([i, z.r])}>
                  <rect x={X + 1} y={y(z.r)} width={cw - 2} height={rh - 1} fill="transparent" />
                  <rect x={m - (z.sell / max) * (cw / 2 - 2)} y={y(z.r)} width={(z.sell / max) * (cw / 2 - 2)} height={rh - 1.5} fill={DOWN} opacity={0.55} />
                  <rect x={m} y={y(z.r)} width={(z.buy / max) * (cw / 2 - 2)} height={rh - 1.5} fill={UP} opacity={0.55} />
                  {cw > 62 && rh > 11 && <><T x={m - 4} y={y(z.r) + rh / 2} a="end" fill={INK} size={10}>{short(z.sell)}</T><T x={m + 4} y={y(z.r) + rh / 2} fill={INK} size={10}>{short(z.buy)}</T></>}
                </g>
              );
            })}
            <T x={x0 + (i + 0.5) * cw} y={H + 9} a="middle" fill={INK}>{`${c.delta > 0 ? "+" : ""}${num(c.delta, Math.abs(c.delta) >= 10 ? 0 : 2)}`}</T>
            {(i % Math.ceil(44 / cw) === 0) && <T x={x0 + (i + 0.5) * cw} y={H + 25} a="middle">{c.t.slice(11, 16)}</T>}
          </g>
        ))}
        <T x={x0 - 6} y={H + 9} a="end">Net</T><T x={x0 - 6} y={H + 25} a="end">UTC</T>
      </svg>
    </div>
  );
}

function Depth({ d, w, h }: P<"depth">) {
  const x1 = w - AXIS, H = h - HEAD - FOOT;
  const run = (xs: { p: number; q: number }[]) => { let a = 0; return xs.map(x => ({ p: x.p, q: x.q, sum: (a += x.q) })); };
  const b = useMemo(() => run(d.bids), [d]), a = useMemo(() => run(d.asks), [d]);
  const mid = (b[0].p + a[0].p) / 2, reach = Math.min(mid - b[b.length - 1].p, a[a.length - 1].p - mid);
  const x = lin(mid - reach, mid + reach, 0, x1), bs = b.filter(q => q.p >= mid - reach), as = a.filter(q => q.p <= mid + reach);
  const top = Math.max(bs[bs.length - 1]?.sum ?? 0, as[as.length - 1]?.sum ?? 0), y = lin(0, top * 1.05, H, 4);
  const [at, setAt] = useState<number | null>(null);
  const side = at != null && at < mid ? bs : as, hit = at == null ? null : [...side].reverse().find(q => (at < mid ? q.p >= at : q.p <= at));
  const area = (xs: typeof b) => `M${x(xs[0].p)} ${H}` + xs.map((q, i) => `L${x(q.p)} ${y(i ? xs[i - 1].sum : 0)}L${x(q.p)} ${y(q.sum)}`).join("") + `L${x(xs[xs.length - 1].p)} ${H}Z`;
  return (
    <div>
      <Readout items={hit ? [{ name: at! < mid ? "To sell down to" : "To buy up to", v: num(hit.p) }, { name: "waiting", v: num(hit.sum) }] : [{ name: "Best bid", v: num(b[0].p) }, { name: "Best ask", v: num(a[0].p) }, { name: "Gap", v: `${num(((a[0].p - b[0].p) / mid) * 1e4, 2)} bp` }]} />
      <svg width={w} height={H + FOOT} role="img" aria-label="Orders waiting to buy on the left, to sell on the right">
        <YAxis lo={0} hi={top * 1.05} y={y} x0={0} x1={x1} n={H / 34} />
        <path d={area(bs)} fill={UP} fillOpacity={0.25} stroke={UP} strokeWidth={1.5} /><path d={area(as)} fill={DOWN} fillOpacity={0.25} stroke={DOWN} strokeWidth={1.5} />
        <T x={8} y={12} fill={INK}>Buyers</T><T x={x1 - 8} y={12} a="end" fill={INK}>Sellers</T>
        {ticks(mid - reach, mid + reach, x1 / 90).map(v => <T key={v} x={Math.max(20, Math.min(x1 - 20, x(v)))} y={H + FOOT / 2} a="middle">{num(v)}</T>)}
        {at != null && <line x1={x(at)} x2={x(at)} y1={0} y2={H} stroke={INK} strokeDasharray="2 2" />}
        <rect width={x1} height={H} fill="transparent" onPointerLeave={() => setAt(null)} onPointerMove={e => { const r = e.currentTarget.getBoundingClientRect(); setAt(mid - reach + ((e.clientX - r.left) / r.width) * 2 * reach); }} />
      </svg>
    </div>
  );
}

// ── Curves and relations ─────────────────────────────────────────────────────

const TERM: [number, string][] = [[1 / 12, "1M"], [0.25, "3M"], [0.5, "6M"], [1, "1Y"], [2, "2Y"], [3, "3Y"], [5, "5Y"], [7, "7Y"], [10, "10Y"], [20, "20Y"], [30, "30Y"]];
const termName = (v: number) => (v < 1 ? `${Math.round(v * 12)} months` : v === 1 ? "1 year" : `${num(v, 0)} years`);

function Curve({ d, w, h }: P<"curve">) {
  const x1 = w - AXIS, H = h - HEAD - FOOT, warp = d.x === "term" ? Math.sqrt : (v: number) => v;   // short terms get room
  const xs = useMemo(() => [...new Set(d.lines.flatMap(l => l.points.map(p => p[0])))].sort((a, b) => a - b), [d]);
  const x = lin(warp(xs[0]), warp(xs[xs.length - 1]), 14, x1 - 14), [lo, hi] = extent(d.lines.flatMap(l => l.points.map(p => p[1])), 0.08), y = lin(lo, hi, H - 2, 4);
  const [at, setAt] = useState<number | null>(null);
  const near = (l: (typeof d.lines)[number]) => (at == null ? null : l.points.reduce((a, b) => (Math.abs(b[0] - at) < Math.abs(a[0] - at) ? b : a)));
  return (
    <div>
      <Readout items={[...(at != null ? [{ name: d.x === "term" ? termName(at) : `Strike ${num(at, 0)}% of price`, v: "" }] : []),
        ...d.lines.map((l, i) => ({ c: hue(i), name: at == null && d.x === "term" ? when(l.date) : l.name, v: at == null ? "" : `${num(near(l)![1], d.unit === "%" ? 2 : undefined)}${d.unit}` }))]} />
      <svg width={w} height={H + FOOT} role="img" aria-label={d.lines.map(l => l.name).join(", ")}>
        <YAxis lo={lo} hi={hi} y={y} x0={0} x1={x1} n={H / 34} fmt={v => `${num(v, digitsFor(lo, hi))}${d.unit}`} />
        {d.x === "strike" && <line x1={x(100)} x2={x(100)} y1={0} y2={H} stroke={DIM} strokeDasharray="3 3" />}
        {[...d.lines].reverse().map(l => { const i = d.lines.indexOf(l); return (
          <g key={l.name}><path d={l.points.map((p, j) => `${j ? "L" : "M"}${x(warp(p[0])).toFixed(1)} ${y(p[1]).toFixed(1)}`).join("")} fill="none" stroke={hue(i)} strokeWidth={i ? 1.4 : 2.2} />
            {d.x === "term" && !i && l.points.map(p => <circle key={p[0]} cx={x(warp(p[0]))} cy={y(p[1])} r={2.5} fill={hue(i)} />)}</g>); })}
        {d.x === "term" ? TERM.filter(([v]) => v >= 1 || v === 0.25).map(([v, s]) => <T key={v} x={x(warp(v))} y={H + FOOT / 2} a="middle">{s}</T>)
          : ticks(xs[0], xs[xs.length - 1], x1 / 60).map(v => <T key={v} x={x(v)} y={H + FOOT / 2} a="middle">{num(v, 0)}</T>)}
        {at != null && <line x1={x(warp(at))} x2={x(warp(at))} y1={0} y2={H} stroke={INK} strokeDasharray="2 2" />}
        <rect width={x1} height={H} fill="transparent" onPointerLeave={() => setAt(null)} onPointerMove={e => { const r = e.currentTarget.getBoundingClientRect(), px = e.clientX - r.left; setAt(xs.reduce((a, b) => (Math.abs(x(warp(b)) - px) < Math.abs(x(warp(a)) - px) ? b : a))); }} />
      </svg>
    </div>
  );
}

/** Two hues and a neutral middle for signed figures; one hue for sizes. */
const signed = (v: number, m: number) => `color-mix(in oklab, ${v >= 0 ? "var(--chart-1)" : "var(--chart-2)"} ${Math.round(Math.min(1, Math.abs(v) / m) * 85)}%, var(--chart-mid))`;
const sized = (f: number) => `color-mix(in oklab, var(--chart-1) ${Math.round(18 + 70 * f)}%, var(--chart-bg))`;

function Grid({ cols, rows, w, h, head, foot }: { cols: string[]; rows: { name: string; cells: ({ v: string; bg: string; tip: string } | null)[] }[]; w: number; h: number; head: string; foot?: ReactNode }) {
  const [tip, setTip] = useState<string | null>(null);
  const x0 = Math.min(86, 14 + 7 * Math.max(...rows.map(r => r.name.length))), H = h - HEAD - FOOT, cw = (w - x0 - 4) / cols.length, rh = Math.min(46, H / rows.length);
  return (
    <div onPointerLeave={() => setTip(null)}>
      <Readout items={[{ name: tip ?? head, v: "" }]} />
      <svg width={w} height={H + FOOT} role="img" aria-label={head}>
        {cols.map((c, i) => (i % Math.ceil(34 / cw) === 0) && <T key={c} x={x0 + (i + 0.5) * cw} y={FOOT / 2} a="middle">{c.length * 7 > cw * Math.ceil(34 / cw) ? c.slice(0, Math.floor(cw / 7)) : c}</T>)}
        {rows.map((r, j) => (
          <g key={r.name}>
            {(rh >= 12 || j % Math.ceil(12 / rh) === 0) && <T x={x0 - 6} y={FOOT + (j + 0.5) * rh} a="end">{r.name}</T>}
            {r.cells.map((c, i) => c && (
              <g key={i} onPointerMove={() => setTip(c.tip)}>
                <rect x={x0 + i * cw + 1} y={FOOT + j * rh + 1} width={Math.max(1, cw - 2)} height={Math.max(1, rh - 2)} fill={c.bg} />
                {cw > 32 && rh > 13 && <T x={x0 + (i + 0.5) * cw} y={FOOT + (j + 0.5) * rh} a="middle" fill={INK}>{c.v}</T>}
              </g>
            ))}
          </g>
        ))}
        {foot}
      </svg>
    </div>
  );
}

function Matrix({ d, w, h }: P<"matrix">) {
  const vals = d.rows.flatMap(r => r.cells).filter((x): x is number => x != null), lo = Math.min(...vals), hi = Math.max(...vals), div = d.scale === "diverging";
  return <Grid w={w} h={h} cols={d.columns} head={div ? "1 moves together, 0 unrelated, −1 opposite" : `From ${num(lo, 1)}% to ${num(hi, 1)}% a year; stronger colour is higher`}
    rows={d.rows.map(r => ({ name: r.name, cells: r.cells.map((v, i) => v == null ? null : ({ v: num(v, div ? 2 : 1), bg: div ? signed(v, 1) : sized(hi > lo ? (v - lo) / (hi - lo) : 0.5),
      tip: div ? `${r.name} with ${d.columns[i]}: ${num(v, 2)}` : `${r.name}${r.date ? ` (${when(r.date)})` : ""}, strike ${d.columns[i]}: ${num(v, 1)}%` })) }))} />;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function Months({ d, w, h }: P<"months">) {
  const m = Math.max(0.02, ...d.rows.map(r => Math.abs(r.r))), years = [...new Set(d.rows.map(r => r.y))].reverse();
  const up = d.rows.filter(r => r.r > 0).length;
  return <Grid w={w} h={h} cols={MONTHS} head={`${up} of ${d.rows.length} months rose`} rows={years.map(y => ({ name: String(y), cells: MONTHS.map((mn, i) => {
    const r = d.rows.find(x => x.y === y && x.m === i + 1);
    return r ? { v: pct(r.r), bg: signed(r.r, m), tip: `${mn} ${y}: ${pct(r.r, 2)}` } : null;
  }) }))} />;
}

/** Names beside points, moved apart when they would touch. */
function spread(ys: number[], gap: number): number[] {
  const o = ys.map((y, i) => [y, i] as [number, number]).sort((a, b) => a[0] - b[0]), out = [...ys];
  for (let k = 1; k < o.length; k++) if (out[o[k][1]] - out[o[k - 1][1]] < gap) out[o[k][1]] = out[o[k - 1][1]] + gap;
  return out;
}

function Rotation({ d, w, h }: P<"rotation">) {
  const H = h - HEAD, ps = d.tails.flatMap(t => t.points), r = Math.max(1, ...ps.flatMap(p => [Math.abs(p.x - 100), Math.abs(p.y - 100)])) * 1.12;
  const x = lin(100 - r, 100 + r, 6, w - 50), y = lin(100 - r, 100 + r, H - 6, 6), [at, setAt] = useState<number | null>(null);
  const ends = d.tails.map(t => t.points[t.points.length - 1]), side = (p: { x: number; y: number }) => (p.x >= 100 ? (p.y >= 100 ? "leading" : "weakening") : p.y >= 100 ? "improving" : "lagging");
  const ly = spread(ends.map(p => y(p.y)), 13);
  return (
    <div onPointerLeave={() => setAt(null)}>
      <Readout items={at == null ? [{ name: `Against ${d.benchmark}. Right is stronger, up is gaining`, v: "" }] : [{ c: hue(at), name: d.tails[at].name, v: side(ends[at]) }]} />
      <svg width={w} height={H} role="img" aria-label={d.tails.map((t, i) => `${t.name} ${side(ends[i])}`).join(", ")}>
        <line x1={x(100)} x2={x(100)} y1={0} y2={H} stroke={DIM} /><line x1={0} x2={w} y1={y(100)} y2={y(100)} stroke={DIM} />
        <T x={w - 6} y={10} a="end">Leading</T><T x={6} y={10}>Improving</T><T x={6} y={H - 9}>Lagging</T><T x={w - 6} y={H - 9} a="end">Weakening</T>
        {d.tails.map((t, i) => (
          <g key={t.name} opacity={at == null || at === i ? 1 : 0.25} onPointerMove={() => setAt(i)}>
            <path d={t.points.map((p, j) => `${j ? "L" : "M"}${x(p.x).toFixed(1)} ${y(p.y).toFixed(1)}`).join("")} stroke="transparent" strokeWidth={14} fill="none" />
            <path d={t.points.map((p, j) => `${j ? "L" : "M"}${x(p.x).toFixed(1)} ${y(p.y).toFixed(1)}`).join("")} stroke={hue(i)} strokeWidth={1.8} fill="none" />
            {t.points.slice(0, -1).map((p, j) => <circle key={j} cx={x(p.x)} cy={y(p.y)} r={1.8} fill={hue(i)} />)}
            <circle cx={x(ends[i].x)} cy={y(ends[i].y)} r={5} fill={hue(i)} stroke={BG} strokeWidth={2} />
            <T x={x(ends[i].x) + 9} y={ly[i]} fill={INK}>{t.name}</T>
          </g>
        ))}
      </svg>
    </div>
  );
}

function Scatter({ d, w, h }: P<"scatter">) {
  const x1 = w - AXIS, H = h - HEAD - FOOT, [at, setAt] = useState<number | null>(null);
  const X = Math.max(...d.points.map(p => p.vol)) * 1.18, [lo, hi] = extent(d.points.map(p => p.ret), 0.15, 0), x = lin(0, X, 0, x1), y = lin(lo, hi, H - 2, 4), ly = spread(d.points.map(p => y(p.ret)), 13);
  const p = at == null ? null : d.points[at];
  return (
    <div onPointerLeave={() => setAt(null)}>
      <Readout items={p ? [{ name: p.name, v: "" }, { name: "Return a year", v: pct(p.ret) }, { name: "Movement a year", v: `${num(100 * p.vol, 1)}%` }] : [{ name: "Up is more return, right is more movement (both per year)", v: "" }]} />
      <svg width={w} height={H + FOOT} role="img" aria-label={d.points.map(q => `${q.name} return ${pct(q.ret)}, movement ${num(100 * q.vol, 1)}%`).join("; ")}>
        <YAxis lo={lo} hi={hi} y={y} x0={0} x1={x1} n={H / 34} fmt={v => `${num(100 * v, 0)}%`} />
        <line x1={0} x2={x1} y1={y(0)} y2={y(0)} stroke={DIM} strokeDasharray="3 3" />
        {ticks(0, X, x1 / 70).map(v => v > 0 && <T key={v} x={x(v)} y={H + FOOT / 2} a="middle">{`${num(100 * v, 0)}%`}</T>)}
        {d.points.map((q, i) => (
          <g key={q.name} onPointerMove={() => setAt(i)}><circle cx={x(q.vol)} cy={y(q.ret)} r={16} fill="transparent" />
            <circle cx={x(q.vol)} cy={y(q.ret)} r={5} fill={hue(0)} stroke={BG} strokeWidth={2} /><T x={x(q.vol) + 9} y={ly[i]} fill={INK}>{q.name}</T></g>
        ))}
      </svg>
    </div>
  );
}

// ── Risk and results ─────────────────────────────────────────────────────────

/** Halve the values as evenly as possible, always across the longer side. */
function tiles<A extends { v: number }>(xs: A[], x: number, y: number, w: number, h: number): (A & { x: number; y: number; w: number; h: number })[] {
  if (xs.length === 1) return [{ ...xs[0], x, y, w, h }];
  const total = xs.reduce((a, b) => a + b.v, 0);
  let k = 1, s = xs[0].v;
  while (k < xs.length - 1 && Math.abs(s + xs[k].v - total / 2) < Math.abs(s - total / 2)) s += xs[k++].v;
  const f = s / total;
  return w >= h ? [...tiles(xs.slice(0, k), x, y, w * f, h), ...tiles(xs.slice(k), x + w * f, y, w * (1 - f), h)]
    : [...tiles(xs.slice(0, k), x, y, w, h * f), ...tiles(xs.slice(k), x, y + h * f, w, h * (1 - f))];
}

function Treemap({ d, w, h }: P<"treemap">) {
  const total = d.items.reduce((a, b) => a + b.v, 0), H = h - HEAD, [at, setAt] = useState<number | null>(null), m = Math.max(0.02, ...d.items.map(i => Math.abs(i.r ?? 0))), it = at == null ? null : d.items[at];
  return (
    <div onPointerLeave={() => setAt(null)}>
      <Readout items={it ? [{ name: it.name + (it.short ? " (sold short)" : ""), v: `$${num(it.v, 0)}` }, { name: "Share", v: `${num((100 * it.v) / total, 1)}%` }, { name: "Since bought", v: pct(it.r) }] : [{ name: "Worth", v: `$${num(total, 0)}` }, { name: "Size: worth. Colour: result since bought", v: "" }]} />
      <svg width={w} height={H} role="img" aria-label={d.items.map(i => `${i.name} $${num(i.v, 0)} ${pct(i.r)}`).join(", ")}>
        {tiles(d.items, 0, 0, w, H).map((q, i) => (
          <g key={q.name} onPointerMove={() => setAt(i)}><rect x={q.x + 1} y={q.y + 1} width={Math.max(0, q.w - 2)} height={Math.max(0, q.h - 2)} fill={q.r == null ? "var(--chart-mid)" : signed(q.r, m)} />
            {q.w > 7.5 * q.name.length + 10 && q.h > 20 && <T x={q.x + 8} y={q.y + 13} fill={INK} bold size={12}>{q.name}</T>}{q.w > 56 && q.h > 38 && <T x={q.x + 8} y={q.y + 29} fill={INK}>{pct(q.r)}</T>}</g>
        ))}
      </svg>
    </div>
  );
}

function Bridge({ d, w, h }: P<"bridge">) {
  let run = 0;
  const bars = d.steps.map(s => { const a = s.total ? 0 : run; run = s.total ? s.v : run + s.v; return { ...s, a, b: run }; });
  const H = h - 34, moving = bars.filter(b => !b.total), all = bars.flatMap(b => (b.total ? [b.b] : [b.a, b.b]));
  const [lo0, hi] = extent(all, 0.12), lo = lo0 > 0 && moving.length ? lo0 : Math.min(0, lo0), y = lin(lo, hi, H - 2, 16), cw = w / bars.length, bw = Math.min(90, cw * 0.62);
  return (
    <svg width={w} height={h} role="img" aria-label={d.steps.map(s => `${s.name} ${num(s.v, 2)}`).join(", ")}>
      {bars.map((b, i) => {
        const X = (i + 0.5) * cw, top = b.total ? y(b.b) : Math.min(y(b.a), y(b.b)), bot = b.total ? H : Math.max(y(b.a), y(b.b));
        return (
          <g key={b.name}><rect x={X - bw / 2} y={top} width={bw} height={Math.max(1.5, bot - top)} fill={b.total ? hue(0) : b.v > 0 ? UP : b.v < 0 ? DOWN : DIM} />
            {b.total && lo > 0 && <path d={`M${X - bw / 2 - 3} ${H - 9}l${bw / 4} -5l${bw / 4} 5l${bw / 4} -5l${bw / 4 + 6} 5`} stroke={BG} strokeWidth={3} fill="none" />}
            {i < bars.length - 1 && <line x1={X + bw / 2} x2={X + cw - bw / 2} y1={y(b.b)} y2={y(b.b)} stroke={DIM} strokeDasharray="2 2" />}
            <T x={X} y={top - 9} a="middle" fill={INK} bold>{b.total ? `$${num(b.v, 0)}` : `${b.v > 0 ? "+" : b.v < 0 ? "−" : ""}$${num(Math.abs(b.v), 2)}`}</T>
            <T x={X} y={H + 12} a="middle">{b.name.length * 6.2 > cw ? b.name.split(" ").slice(0, 2).join(" ") : b.name}</T></g>
        );
      })}
      {lo > 0 && <T x={4} y={h - 7}>Bars are cut at the bottom; read the figures.</T>}
    </svg>
  );
}

function Limits({ d }: P<"limits">) {
  return (
    <div className="space-y-5 p-4">
      {d.items.map(i => {
        const f = i.used != null && i.limit ? i.used / i.limit : null, word = f == null ? "Not known now" : f >= 1 ? "Reached: no new risk" : f >= 0.75 ? "Close" : "Fine";
        return (
          <div key={i.name}>
            <div className="flex items-baseline justify-between text-[13px]" style={{ color: INK }}><span>{i.name}</span><span className="tabular-nums">{f == null ? word : `${num(100 * i.used!, 1)}% of ${num(100 * i.limit!, 1)}% allowed`}</span></div>
            <div className="mt-1.5 h-3 rounded-sm" style={{ background: GRID }}><div className="h-3 rounded-sm" style={{ width: `${Math.min(100, Math.max(0, 100 * (f ?? 0)))}%`, background: f != null && f >= 0.75 ? DOWN : hue(0) }} /></div>
            {f != null && <div className="mt-1 text-[12px]" style={{ color: DIM }}>{word}, {num(100 * f, 0)}% used</div>}
          </div>
        );
      })}
    </div>
  );
}

// ── Table: the same figures, for reading and for screen readers ──────────────

export function toTable(d: Drawn): { cols: string[]; rows: (string | number)[][] } {
  const n = (x: number | null | undefined) => num(x);
  switch (d.kind) {
    case "time": { const s = d.panes.flatMap(p => p.series.map(x => ({ ...x, p }))); return { cols: ["Time", ...s.map(x => (x.name === x.p.title ? x.name : `${x.name} (${x.p.title})`))], rows: d.t.map((t, i) => [when(t), ...s.map(x => n(x.y[i]))]).reverse() }; }
    case "ohlc": return { cols: ["Time", "Open", "High", "Low", "Close", "Volume"], rows: d.bars.map(b => [when(b.t), n(b.o), n(b.h), n(b.l), n(b.c), n(b.v)]).reverse() };
    case "renko": return { cols: ["Time", "From", "To"], rows: d.bricks.map(b => [when(b.t), n(b.up ? b.lo : b.hi), n(b.up ? b.hi : b.lo)]).reverse() };
    case "pnf": return { cols: ["Started", "Direction", "Lowest", "Highest"], rows: d.columns.map(b => [when(b.t), b.up ? "Up (X)" : "Down (O)", n(b.lo * d.size), n(b.hi * d.size)]).reverse() };
    case "profile": return { cols: ["Price from", "Volume"], rows: d.rows.map(r => [n(r.p), n(r.v)]).reverse() };
    case "tpo": return { cols: ["Price from", "Half hours"], rows: d.rows.map(r => [n(r.p), r.s]).reverse() };
    case "footprint": return { cols: ["Slice from", "Price", "Sold", "Bought"], rows: d.cols.flatMap(c => c.cells.map(z => [when(c.t), n(d.first + z.r * d.step), n(z.sell), n(z.buy)])) };
    case "depth": return { cols: ["Side", "Price", "Amount"], rows: [...[...d.asks].reverse().map(q => ["Sell", n(q.p), n(q.q)]), ...d.bids.map(q => ["Buy", n(q.p), n(q.q)])] };
    case "curve": return { cols: ["Line", d.x === "term" ? "Term" : "Strike, % of price", d.unit || "Value"], rows: d.lines.flatMap(l => l.points.map(p => [l.name, d.x === "term" ? termName(p[0]) : n(p[0]), n(p[1])])) };
    case "matrix": return { cols: ["", ...d.columns], rows: d.rows.map(r => [r.name, ...r.cells.map(n)]) };
    case "months": return { cols: ["Month", "Return"], rows: d.rows.map(r => [`${MONTHS[r.m - 1]} ${r.y}`, pct(r.r, 2)]).reverse() };
    case "rotation": return { cols: ["Name", "Strength", "Momentum"], rows: d.tails.map(t => { const p = t.points[t.points.length - 1]; return [t.name, n(p.x), n(p.y)]; }) };
    case "breadth": return { cols: ["Day", "Rising", "Falling", "Running sum"], rows: d.t.map((t, i) => [when(t), d.adv[i], d.dec[i], d.line[i]]).reverse() };
    case "scatter": return { cols: ["Name", "Return a year", "Movement a year"], rows: d.points.map(p => [p.name, pct(p.ret), pct(p.vol).replace("+", "")]) };
    case "treemap": return { cols: ["Holding", "Worth, $", "Since bought"], rows: d.items.map(i => [i.name, n(i.v), pct(i.r)]) };
    case "bridge": return { cols: ["Step", "$"], rows: d.steps.map(s => [s.name, n(s.v)]) };
    case "limits": return { cols: ["Limit", "Used", "Allowed"], rows: d.items.map(i => [i.name, pct(i.used, 2).replace("+", ""), pct(i.limit, 2).replace("+", "")]) };
  }
}

function Chart({ d, w, h, shared }: { d: Drawn; w: number; h: number; shared: Shared }) {
  switch (d.kind) {
    case "time": return <TimeChart d={d} w={w} h={h} shared={shared} />;
    case "ohlc": return <Ohlc d={d} w={w} h={h} shared={shared} />;
    case "breadth": return <Breadth d={d} w={w} h={h} shared={shared} />;
    case "renko": return <Boxes d={d} w={w} h={h} />;
    case "pnf": return <Boxes d={d} w={w} h={h} />;
    case "profile": return <Profile d={d} w={w} h={h} />;
    case "tpo": return <Profile d={d} w={w} h={h} />;
    case "footprint": return <Footprint d={d} w={w} h={h} />;
    case "depth": return <Depth d={d} w={w} h={h} />;
    case "curve": return <Curve d={d} w={w} h={h} />;
    case "matrix": return <Matrix d={d} w={w} h={h} />;
    case "months": return <Months d={d} w={w} h={h} />;
    case "rotation": return <Rotation d={d} w={w} h={h} />;
    case "scatter": return <Scatter d={d} w={w} h={h} />;
    case "treemap": return <Treemap d={d} w={w} h={h} />;
    case "bridge": return <Bridge d={d} w={w} h={h} />;
    case "limits": return <Limits d={d} w={w} h={h} />;
  }
}

/** Fills its box; redraws when the box changes size. */
export default memo(function ChartView({ d, shared }: { d: Drawn; shared: Shared }) {
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<[number, number] | null>(null);
  useEffect(() => {
    const el = box.current!;
    const ro = new ResizeObserver(() => setSize([Math.floor(el.clientWidth), Math.floor(el.clientHeight)]));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return <div ref={box} className="h-full w-full overflow-hidden">{size && size[0] > 140 && size[1] > 90 && <Chart d={d} w={size[0]} h={size[1]} shared={shared} />}</div>;
});

/** For charts outside the workspace that must look the same. */
export const parts = { ticks, lin, extent, digitsFor, T, YAxis, Readout, INK, DIM, GRID, BG, HEAD, AXIS, FOOT };
