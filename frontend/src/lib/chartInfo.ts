import { big, contractName, num, parseLine, pct as percent, when, type ChartData, type Drawn } from "@/lib/charts";
import type { Entry } from "@/lib/glossary";

/**
 * What the information mark of a chart says: how this kind of chart is read, then what the series on it shows now.
 * The figures come from the points that are drawn. They are for reading only: no order, size or limit uses them.
 */
const e = (novice: string, competent: string, expert: string, master: string): Entry => ({ novice, competent, expert, master });

const TYPES: Record<string, Entry> = {
  line: e("The value at the end of each step, joined by a line.", "Look at where it began, where it is, and how far it swung in between.", "Prices are adjusted for splits and dividends, so an old price is not what was paid that day.", "One path out of many that could have happened. A line shows no probability."),
  area: e("The same as a line, filled below so that the height is easier to see.", "Look at the top edge; the filled part has no meaning of its own.", "The scale does not begin at zero, so the filled height exaggerates a change.", "One path out of many that could have happened. Filling it makes it no more certain."),
  bars: e("Each bar shows the lowest and highest price of one step.", "The tick on the left is the first price, the one on the right the last.", "Long bars mean wide swings within the step; they tend to come in groups.", "The order of high and low within a bar is unknown, so a stop cannot be tested on bars alone."),
  candles: e("Each candle is one step of time. Green ended higher than it began, red lower.", "The body runs from first to last price, the thin line to the highest and lowest. The columns below are volume.", "A long thin line is a price that was tried and refused. Judge it with its volume.", "Patterns of candles have little proven value after costs. Test one before you trust it."),
  spread: e("The first price minus the second.", "Above zero the first costs more. A steady level means that they move together.", "A spread of prices depends on the price levels; for a trade you need the right amounts of each.", "That it came back in the past is no proof that it returns: two random walks often look tied together."),
  ratio: e("The first price divided by the second. Rising: the first is doing better.", "It takes out what both have in common, such as the whole market.", "Equal moves of both in percent leave it unchanged, unlike a difference.", "A trend here is relative. The ratio can rise while both lose money."),
  compare: e("Several names on the same days, so that you can see which did better.", "Prices begin at 100: 150 means a gain of half. A yield keeps its percent in its own pane.", "Only days that all lines share are used, which can leave out part of a longer history.", "The first day decides the order of the lines. Move the period before you believe a winner."),
  drawdown: e("How far the price is below its best level so far. Zero means a new high.", "The deepest point is the worst that a buyer at the top went through.", "A fall of half needs a gain of 100% to come back: the way up is always longer.", "The worst fall so far only grows with time. It is the smallest guess of the worst to come, never the limit."),
  months: e("The gain or loss of each month, one row for each year.", "Look for a month that is often good or bad, and for the size of the worst ones.", "With 12 months, one will look special by luck alone.", "Each calendar month has one result a year. That is far too few to trade on a season."),
  renko: e("A brick is added each time the price moves one full size. Time is left out.", "Bricks in one colour are a move; a change of colour is a turn.", "A turn needs two sizes, so small noise vanishes and every signal comes late.", "The brick size decides what you see. A rule that works with one size only has been fitted."),
  "range-bars": e("A new bar begins each time the price has covered a set distance.", "Many bars in a day mean a busy day.", "Each bar holds about the same movement, which makes quiet and wild hours comparable.", "They are built from bars, not from every trade, so the edges are not exact."),
  kase: e("A new bar begins after a move of a set share of the usual daily range.", "The distance fits the name: a calm one gets smaller bars.", "The usual range is measured now and used for all bars on the chart.", "Today's range on past bars is knowledge from later. Do not test a rule on it."),
  pnf: e("X columns are rises, O columns are falls. Time is left out.", "A new column needs a turn of three boxes.", "Flat tops and bottoms show prices where the move stopped more than once.", "Price targets read from columns have no proof behind them."),
  ticks: e("Each bar holds the same number of trades.", "Many bars in a short time mean heavy trading.", "Returns per trade count are closer to a bell curve than returns per minute.", "These are the trades of one exchange, and only the latest ones."),
  "market-profile": e("How long the last session spent at each price. Each letter is half an hour.", "The longest row is the price it stayed at most; the shaded part holds 70% of the time.", "The dashed lines are the first hour. Leaving that range shows who took the day.", "It describes a day that is over. That a price was fair then does not hold it there."),
  "volume-profile": e("How much was traded at each price.", "The longest bar is the price with most trading; the shaded part holds 70% of it.", "Thin zones were crossed quickly. Many people hold positions near the thick ones.", "An estimate: the volume of a bar is spread evenly over its range. Nobody reports it by price."),
  footprint: e("Who was in a hurry at each price: sellers on the left, buyers on the right.", "More on the right means that buyers paid the asking price.", "A large imbalance without a move means that somebody absorbed it.", "One exchange and the latest trades only. The side is known, the reason for the trade is not."),
  depth: e("Orders that wait now: buyers on one side, sellers on the other.", "The gap in the middle is what an immediate round trip costs.", "The steeper the wall, the more can be traded before the price moves.", "Waiting orders can be taken away in an instant, and often are just when you need them."),
  curve: e("What the US government pays to borrow, by length of the loan.", "Usually longer costs more. When it falls to the right, markets expect lower rates.", "These are par yields, compounded twice a year; they are not the zero rates used for pricing.", "The slope mixes expected rates with a premium for waiting, and no one can see the two apart."),
  slope: e("The ten-year yield minus the two-year yield.", "Below zero, short loans cost more than long ones. That often came before recessions.", "It can rise because long yields rise or because short ones fall; those are different worlds.", "There have been few recessions since there is data. The delay ran from months to years, so it is no clock."),
  skew: e("How much movement options expect, by strike. 100% is the price now.", "The left side is usually higher: protection against a fall costs more.", "Flatter for later expiries. Calculated by our engine from the middle of each quote.", "A high left side is the price of a crash, not a forecast of one. Selling it earns until it does not."),
  "greeks-strike": e("One sensitivity of calls at each strike. 100% is the price now.", "Each line is one expiry. Near the price is where most changes.", "Worked out by our engine at the volatility of each strike, for one share; a contract is 100.", "They hold for a small move today. After a large one every point has moved."),
  "vol-surface": e("Expected movement by strike and by expiry. Stronger colour means more.", "Read across for protection against falls, and down for how the worry changes with time.", "A short expiry above the later ones points to an event or to stress now.", "Cells are averages of quotes, and empty ones are not filled. Do not price from this picture."),
  rotation: e("Who does better or worse than the first name, and whether that is growing.", "Right is stronger, up is gaining. Names tend to turn clockwise.", "Two smoothed figures of the same ratio, so they cannot confirm each other.", "The turning comes from the calculation itself and appears in random prices too."),
  correlation: e("Which names move together: 1 is always, 0 not at all, −1 opposite.", "Names close to 1 are one bet, however many you hold.", "An average over the period. It changes, and mostly for the worse.", "In a crisis nearly everything moves together, just when spreading was meant to help."),
  breadth: e("How many of 30 large US companies rise and how many fall each day.", "The line adds up the difference. A rising index with a falling line rests on few names.", "Each company counts the same, whatever its size.", "Today's members are used for the past too: the losers that left are missing."),
  scatter: e("Each name by how much it moves and what it returned in a year.", "Up is more return, right is more movement. Up and left is best.", "Only names on the same days are compared; costs and taxes are left out.", "The height is mostly luck over short periods; the width is known far better."),
  "holdings-map": e("What you hold: the size is the value, the colour is gain or loss.", "One large field means that one name decides your result.", "Value is not risk: an option can be small here and decide everything.", "For the risk look at Protect, Risk. This map leaves out how names move together."),
  "net-worth": e("What the account was worth over time.", "Money paid in or taken out moves the line too.", "Results, Performance takes such payments out and shows the error of the result.", "A short line says almost nothing about skill."),
  bridge: e("From the first value to the last, step by step.", "Green steps added, red ones took away; all together give the last value.", "The order of the steps has no meaning.", "It explains where money came from, not whether it can come again."),
  limits: e("How much of each loss limit is used.", "A full bar stops new risk. Closing a position always stays possible.", "These are the limits of the risk check before each order.", "A limit holds only for the risks that are measured."),
  mix: e("The share of each holding, day by day.", "A share can grow without buying, when its price rises most.", "It needs the book at the end of each day.", "Steady shares can hide a growing risk."),
};

/** One figure of a contract, day by day. */
const GREEK: Record<string, Entry> = {
  "": e("What one share of this option cost at its last trade of each day.", "A contract is 100 shares, so multiply by 100.", "It moves with the stock, with volatility and with time; the other charts split these apart.", "A last trade can be hours older than the close of the stock. On quiet days the line lags."),
  iv: e("How much movement the price of this option expects, per year.", "Rising means the option got dearer even if the stock stood still.", "Found by our engine from price, stock, rate and dividends of each day.", "Most of one contract's path is its strike moving along the smile, not the market changing its mind."),
  delta: e("How much the option gains when the stock rises one dollar.", "For a call 0 to 1, for a put −1 to 0. About 0.5 means the price is near the strike.", "Also the number of shares per share of option that takes the direction out today.", "It assumes that volatility stays as it is when the stock moves. It rarely does."),
  gamma: e("How fast delta changes when the stock moves one dollar.", "It is largest near the strike and grows as expiry comes near.", "Bought options gain from it on large moves, sold ones lose. Theta is its price.", "Close to expiry it is so sharp that a hedge set in the morning is wrong by noon."),
  theta: e("What the option loses in one day if nothing else changes.", "Per share and calendar day; times 100 for a contract.", "It grows towards expiry near the strike, and shrinks far from it.", "It is no income: it is what the buyer pays for gamma, and the seller earns it only if the stock stays calm."),
  vega: e("How much the option gains when implied volatility rises one point.", "Per share; times 100 for a contract. It shrinks as expiry comes near.", "Largest near the strike and for long expiries.", "Points of volatility of different expiries do not move alike, so vegas cannot simply be added."),
};

// ── What this series shows ───────────────────────────────────────────────────

/** A change that rounds to nothing has no sign. */
const pct = (x: number | null | undefined, d = 1) => (x != null && Math.abs(x) < 0.5 * 10 ** (-d - 2) ? `${num(0, d)}%` : percent(x, d));
type Four = [string, string, string, string];
type Pt = { t: string; y: number };
const points = (t: string[], y: (number | null)[]): Pt[] => t.flatMap((x, i) => { const v = y[i]; return v != null && Number.isFinite(v) ? [{ t: x, y: v }] : []; });
const top = <T,>(a: T[], f: (x: T) => number) => a.reduce((m, x) => (f(x) > f(m) ? x : m));
const median = (a: number[]) => { const s = [...a].sort((x, y) => x - y), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
const plain = (x: number, d = 0) => pct(x, d).replace("+", "");
const list = (a: string[]) => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} and ${a[a.length - 1]}`);

/** The deepest fall from a high: where it began, where it ended. */
function deepest(p: Pt[]) {
  let high = p[0], out = { from: p[0], to: p[0], fall: 0 };
  for (const x of p) { if (x.y > high.y) high = x; const f = x.y / high.y - 1; if (f < out.fall) out = { from: high, to: x, fall: f }; }
  return out;
}

/** A price or a worth: changes in percent. */
function price(name: string, p: Pt[]): Four {
  const a = p[0], b = p[p.length - 1], hi = top(p, x => x.y), lo = top(p, x => -x.y), d = deepest(p);
  const r = p.slice(1).map((x, i) => ({ t: x.t, y: x.y / p[i].y - 1 })), big1 = top(r, x => Math.abs(x.y)), usual = median(r.map(x => Math.abs(x.y)));
  const best = [...r].sort((x, y) => y.y - x.y).slice(0, 5), without = best.reduce((v, x) => v / (1 + x.y), b.y / a.y) - 1;
  return [
    `${name} went from ${num(a.y)} on ${when(a.t)} to ${num(b.y)} on ${when(b.t)}: ${pct(b.y / a.y - 1)}.`,
    `Highest ${num(hi.y)} on ${when(hi.t)}, lowest ${num(lo.y)} on ${when(lo.t)}. ${b.t === hi.t ? "It is at its highest now" : `It is ${plain(1 - b.y / hi.y, 1)} below its highest`}, ${pct(b.y / a.y - 1)} since ${when(a.t)}.`,
    `${d.fall < 0 ? `The deepest fall was ${pct(d.fall)}, from ${when(d.from.t)} to ${when(d.to.t)}. ` : ""}The largest single step was ${pct(big1.y)} on ${when(big1.t)}; half of all steps are under ${plain(usual, 2)}.`,
    r.length < 30 ? `Only ${r.length} steps: too few to say anything about what ${name} usually does.` : `${pct(b.y / a.y - 1)} over ${num(r.length, 0)} steps. Without the five best steps it would be ${pct(without)}: a few days decide the result, and nobody knows them before.`,
  ];
}
/** A yield, a difference, a share: changes in points. */
function level(name: string, p: Pt[], unit: string): Four {
  const a = p[0], b = p[p.length - 1], hi = top(p, x => x.y), lo = top(p, x => -x.y), u = unit === "%" ? "%" : unit ? ` ${unit}` : "", of = unit === "%" ? " points" : u;
  const r = p.slice(1).map((x, i) => ({ t: x.t, y: x.y - p[i].y })), one = top(r, x => Math.abs(x.y)), below = p.filter(x => x.y <= b.y).length / p.length, sign = (v: number) => (v > 0 ? "+" : "") + num(v);
  const neg = p.filter(x => x.y < 0).length;
  return [
    `${name} is ${num(b.y)}${u} on ${when(b.t)}. On ${when(a.t)} it was ${num(a.y)}${u}.`,
    `Changed by ${sign(b.y - a.y)}${of}. Highest ${num(hi.y)}${u} on ${when(hi.t)}, lowest ${num(lo.y)}${u} on ${when(lo.t)}.`,
    `It stood at or below today's level on ${plain(below)} of the days shown. Largest single step: ${sign(one.y)}${of} on ${when(one.t)}.${neg && neg < p.length ? ` Below zero on ${plain(neg / p.length)} of them.` : ""}`,
    `${num(p.length, 0)} values from one stretch of history. The range ${num(lo.y)} to ${num(hi.y)}${u} is what happened, not what can happen.`,
  ];
}
/** Volume, volatility and the like: no start and end, only usual and unusual. */
function amount(name: string, p: Pt[], unit = ""): Four {
  const b = p[p.length - 1], hi = top(p, x => x.y), m = median(p.map(x => x.y)), n = (v: number) => (Math.abs(v) >= 1e4 ? big(v) : num(v)) + (unit === "%" ? "%" : "");
  return [
    `${name} is ${n(b.y)} on ${when(b.t)}. Usual is about ${n(m)}.`, `Highest ${n(hi.y)} on ${when(hi.t)}. The latest is ${m ? `${num(b.y / m, 1)} times the usual` : n(b.y)}.`,
    `On ${plain(p.filter(x => x.y <= b.y).length / p.length)} of the steps it was at or below the latest value.${/volume/i.test(name) ? " The last step may not be finished." : ""}`,
    `The usual value is the median of ${num(p.length, 0)} steps, so single extremes such as ${when(hi.t)} do not move it.`,
  ];
}

function several(s: { name: string; p: Pt[] }[]): Four {
  const gain = (p: Pt[], i = 0) => p[p.length - 1].y / p[i].y - 1, rank = (i: (p: Pt[]) => number) => [...s].sort((a, b) => gain(b.p, i(b.p)) - gain(a.p, i(a.p)));
  const now = rank(() => 0), mid = rank(p => p.length >> 1), t0 = s[0].p[0].t, tm = s[0].p[s[0].p.length >> 1].t, falls = s.map(x => ({ name: x.name, ...deepest(x.p) })), w = top(falls, x => -x.fall);
  const same = now.map(x => x.name).join() === mid.map(x => x.name).join();
  return [
    `Since ${when(t0)}, ${now[0].name} did best (${pct(gain(now[0].p))}) and ${now[now.length - 1].name} worst (${pct(gain(now[now.length - 1].p))}).`,
    `Since ${when(t0)}: ${list(now.map(x => `${x.name} ${pct(gain(x.p))}`))}.`,
    `What it cost to hold them, as the deepest fall: ${list(falls.map(x => `${x.name} ${pct(x.fall)}`))}. The worst ran from ${when(w.from.t)} to ${when(w.to.t)}.`,
    `Counted from ${when(tm)} instead: ${list(mid.map(x => `${x.name} ${pct(gain(x.p, x.p.length >> 1))}`))}. ${same ? "The order stays the same, which is still one period only." : "The order changes: the first day made the winner."}`,
  ];
}

const runs = (up: boolean[]) => { let n = 0, longest = 0; up.forEach((u, i) => { n = i && up[i - 1] === u ? n + 1 : 1; longest = Math.max(longest, n); }); return { now: n, longest, turns: up.filter((u, i) => i && u !== up[i - 1]).length }; };
const near = (pts: [number, number][], x: number) => pts.reduce((m, p) => (Math.abs(p[0] - x) < Math.abs(m[0] - x) ? p : m));
const YEARS: Record<string, number> = { "6M": 0.5, "1Y": 1, "5Y": 5 };
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

function reading(d: Drawn): Four | null {
  const s = d.symbols.map(x => x.replace(/^[a-z]+:/, ""))[0] ?? "";
  switch (d.kind) {
    case "time": {
      const all = d.panes.flatMap(p => p.series.map(x => ({ name: x.name, unit: p.unit, p: points(d.t, x.y) }))).filter(x => x.p.length > 1);
      if (!all.length) return null;
      if (d.type === "drawdown") {
        const p = all[0].p, b = p[p.length - 1], lo = top(p, x => -x.y), deep = p.filter(x => x.y < -10).length / p.length;
        return [b.y > -0.05 ? `${s} is at its best level of this period.` : `${s} is ${num(-b.y, 1)}% below its best level of this period.`, `Deepest: ${num(lo.y, 1)}% on ${when(lo.t)}. Now ${num(b.y, 1)}%.`,
          `It was more than 10% below its high on ${plain(deep)} of the steps. From the deepest point, ${pct(1 / (1 + lo.y / 100) - 1)} was needed to come back.`, `${num(lo.y, 1)}% is the worst of this period only. Choose MAX to see a worse one before you plan with it.`];
      }
      const kind = (x: typeof all[number]) => (/ (volume|volatility)/i.test(x.name) ? "amount" : / (delta|gamma|theta|vega)$/.test(x.name) ? "level" : ["spread", "slope"].includes(d.type) || x.unit === "%" || x.unit === "points" || x.p.some(q => q.y <= 0) ? "level" : "price");
      const prices = all.filter(x => kind(x) === "price"), rest = all.filter(x => kind(x) !== "price");
      const parts = [...(prices.length > 1 ? [several(prices)] : prices.map(x => price(x.name, x.p))), ...rest.map(x => (kind(x) === "amount" ? amount(x.name, x.p, x.unit) : level(x.name, x.p, x.unit)))];
      const named = prices.length > 1 ? [null, ...rest.map(x => x.name)] : [...prices, ...rest].map(x => x.name);      // the first text names its line, the others need it when there are several
      return [0, 1, 2, 3].map(i => parts.map((p, k) => (i && parts.length > 1 && named[k] ? `${named[k]}: ${p[i]}` : p[i])).join("\n")) as Four;
    }
    case "ohlc": {
      const p = d.bars.map(b => ({ t: b.t, y: b.c })); if (p.length < 2) return null;
      const r = price(s, p), up = d.bars.filter(b => b.c >= b.o).length / d.bars.length, wide = top(d.bars, b => (b.h - b.l) / b.l), v = d.bars.filter(b => b.v > 0), most = v.length ? top(v, b => b.v) : null;
      const half = d.bars.slice(d.bars.length >> 1);
      return [`${r[0]} ${plain(up)} of the bars ended higher than they began.`, r[1], `${r[2]} Widest bar: ${when(wide.t)}, ${plain((wide.h - wide.l) / wide.l, 1)} from low to high.${most ? ` Most volume: ${when(most.t)}, ${big(most.v)}.` : ""}`,
        `${r[3]} In the later half ${plain(half.filter(b => b.c >= b.o).length / half.length)} of the bars ended higher, against ${plain(up)} of all.`];
    }
    case "renko": case "pnf": {
      const u = d.kind === "renko" ? d.bricks.map(b => b.up) : d.columns.map(b => b.up), x = runs(u), what = d.kind === "renko" ? "bricks" : "columns", last = u[u.length - 1];
      if (!u.length) return null;
      const ups = u.filter(Boolean).length;
      return d.kind === "renko"
        ? [`The last ${x.now === 1 ? "brick of" : `${x.now} bricks of`} ${s} went ${last ? "up" : "down"}.`, `${ups} bricks up, ${u.length - ups} down, each of ${num(d.size)}. The longest run was ${x.longest}.`, `${x.turns} turns in ${u.length} bricks. By a fair coin about ${Math.round((u.length - 1) / 2)} would be expected, but a turn needs two sizes here.`, `All of this is for a size of ${num(d.size)}. Change it in the settings of the chart: if the story changes, there was none.`]
        : [`${s} is in a ${last ? "rising (X)" : "falling (O)"} column now.`, `${ups} rising and ${u.length - ups} falling ${what}, with boxes of ${num(d.size)}.`, `The highest column is ${num(Math.max(...d.columns.map(c => c.hi - c.lo + 1)) * d.size)} tall. A turn needs ${num(3 * d.size)}.`, `${u.length} columns are ${u.length} turns at this box size. Half the size gives another picture of the same prices.`];
    }
    case "profile": case "tpo": {
      const low = (d.rows as { p: number }[]).map(x => x.p), lo = low[d.lo], hi = low[d.hi] + d.step, poc = low[d.poc];       // poc, lo and hi are places in the list of rows
      const where = d.last > hi ? "above" : d.last < lo ? "below" : "inside", to = num(poc + d.step), span = `${num(lo)} to ${num(hi)}`;
      if (d.kind === "profile") {
        const all = d.rows.reduce((a, r) => a + r.v, 0), up = d.rows.reduce((a, r) => a + r.up, 0), over = d.rows.filter(r => r.p >= d.last).reduce((a, r) => a + r.v, 0);
        return [`${s} traded most between ${num(poc)} and ${to}. It is at ${num(d.last)} now.`, `70% of the volume lies from ${span}; the price now is ${where} that range.`, `About ${plain(over / (all || 1))} of the volume was traded above the price now: who bought there and still holds is below the price paid.${up > 0 ? ` ${plain(up / (all || 1))} came in rising bars.` : ""}`, `${num(d.rows.length, 0)} prices, each ${num(d.step)} wide, estimated from ${big(all)} of volume. A finer step would look more exact without being so.`];
      }
      const single = d.rows.filter(r => r.s.length === 1).length, n = Math.max(...d.rows.map(r => r.s.length)), out = d.last > d.ib_high ? "above" : d.last < d.ib_low ? "below" : "inside";
      return [`On ${when(d.session)} ${s} spent most time between ${num(poc)} and ${to}. The last price was ${num(d.last)}.`, `70% of the time lies from ${span}; it ended ${where} that range.`, `The first hour ran from ${num(d.ib_low)} to ${num(d.ib_high)}; the day ended ${out} it. ${single} of ${d.rows.length} prices were touched in one half hour only.`, `The fullest price has ${n} half hours. One day of ${s}: compare several before you call this its fair price.`];
    }
    case "footprint": {
      const c = d.cols.flatMap(x => x.cells.map(z => ({ ...z, t: x.t }))); if (!c.length) return null;
      const buy = c.reduce((a, z) => a + z.buy, 0), sell = c.reduce((a, z) => a + z.sell, 0), m = top(c, z => z.buy + z.sell), net = buy - sell;
      return [`${net >= 0 ? "Buyers" : "Sellers"} of ${s} were in more of a hurry: ${num(buy)} bought, ${num(sell)} sold.`, `The difference is ${num(net)}, ${plain(Math.abs(net) / (buy + sell || 1))} of all that was traded here.`, `Most was traded at ${num(d.first + m.r * d.step)}: ${num(m.buy)} bought, ${num(m.sell)} sold.`, `From ${when(d.cols[0].t)} on. In so short a time one large order can make the whole difference.`];
    }
    case "depth": {
      const b = Math.max(...d.bids.map(x => x.p)), a = Math.min(...d.asks.map(x => x.p)), mid = (a + b) / 2, sum = (x: { q: number }[]) => x.reduce((v, y) => v + y.q, 0), qb = sum(d.bids), qa = sum(d.asks), close = (x: { p: number; q: number }[]) => sum(x.filter(y => Math.abs(y.p / mid - 1) <= 0.0005));
      return [`${s}: you could sell at ${num(b)} and buy at ${num(a)} now.`, `The gap is ${num(a - b)}, ${plain((a - b) / mid, 4)} of the price. Waiting: ${num(qb)} to buy, ${num(qa)} to sell.`, `Within 0.05% of the middle: ${num(close(d.bids))} to buy and ${num(close(d.asks))} to sell. An order larger than that moves the price.`, `${plain(qb / (qa + qb))} of what is shown are buyers. Showing an order costs nothing, so this share is a weak sign.`];
    }
    case "curve": {
      const l = d.lines[0]; if (!l?.points.length) return null;
      if (d.what) {
        const near100 = d.lines.map(x => ({ name: x.name, v: near(x.points, 100)[1] })), hi = top(l.points, p => Math.abs(p[1])), a = near(l.points, 95), b = near(l.points, 105), last = near100[near100.length - 1];
        return [`At today's price of ${s} the ${d.what} of a call is ${num(near100[0].v)} for ${l.name}.`, `At the price: ${list(near100.map(x => `${num(x.v)} for ${x.name}`))}.`, `For ${l.name} it is ${num(a[1])} at ${num(a[0], 0)}% and ${num(b[1])} at ${num(b[0], 0)}% of the price; largest at ${num(hi[0], 0)}%.`,
          last.name !== l.name ? `From ${l.name} to ${last.name} it goes from ${num(near100[0].v)} to ${num(last.v)} at the price. A position over two expiries does not cancel out at every price.` : "Only one expiry had enough quotes."];
      }
      if (d.x === "term") {
        const two = near(l.points, 2), ten = near(l.points, 10), short = near(l.points, 0.25), old = d.lines[d.lines.length - 1], diff = ten[1] - two[1], hi = top(l.points, p => p[1]);
        return [`On ${when(l.date)} the government pays ${num(two[1])}% for two years and ${num(ten[1])}% for ten.`, `Ten years pay ${num(Math.abs(diff))} points ${diff >= 0 ? "more" : "less"} than two: the curve ${diff >= 0 ? "rises" : "is inverted"}. Three months pay ${num(short[1])}%.`,
          old !== l ? `Against ${when(old.date)}: two years ${num(two[1] - near(old.points, 2)[1])} points, ten years ${num(ten[1] - near(old.points, 10)[1])} points. The highest yield is at ${hi[0] < 1 ? `${Math.round(hi[0] * 12)} months` : `${num(hi[0], 0)} years`}.` : `The highest yield is ${num(hi[1])}%.`,
          `A slope of ${num(diff)} points is not a forecast of ${num(diff)} points: part of it is pay for holding long bonds.`];
      }
      const at = (q: typeof l, x: number) => near(q.points, x), m = at(l, 100), lo = at(l, 90), hi = at(l, 110), far = d.lines[d.lines.length - 1], fm = at(far, 100), lowest = top(l.points, p => -p[1]);
      return [`Options on ${s} expect about ${num(m[1], 1)}% of movement a year over ${l.name}.`, `For ${l.name}: ${num(lo[1], 1)}% at a strike of ${num(lo[0], 0)}% of the price, ${num(m[1], 1)}% at ${num(m[0], 0)}%, ${num(hi[1], 1)}% at ${num(hi[0], 0)}%.`,
        `The lower strike costs ${num(lo[1] - m[1], 1)} points more than the middle. ${far !== l ? `The middle is ${num(m[1], 1)}% for ${l.name} and ${num(fm[1], 1)}% for ${far.name}.` : ""}`, `The lowest point is at ${num(lowest[0], 0)}%. ${l.points.length} quotes carry this line; between and beyond them nothing is known.`];
    }
    case "matrix": {
      const c = d.rows.flatMap((r, i) => r.cells.map((v, j) => ({ r: r.name, c: d.columns[j], i, j, v }))).filter((x): x is typeof x & { v: number } => x.v != null);
      if (!c.length) return null;
      if (d.scale === "diverging") {
        const p = c.filter(x => x.i < x.j); if (!p.length) return null;
        const hi = top(p, x => x.v), lo = top(p, x => -x.v), avg = p.reduce((a, x) => a + x.v, 0) / p.length;
        return [`${hi.r} and ${hi.c} move together most (${num(hi.v, 2)}).`, `Most alike: ${hi.r} and ${hi.c} at ${num(hi.v, 2)}. Least alike: ${lo.r} and ${lo.c} at ${num(lo.v, 2)}.`, `On average the pairs are at ${num(avg, 2)}. ${hi.r} explains about ${plain(hi.v * hi.v)} of the moves of ${hi.c}.`, avg > 0 ? `If all pairs went to 0.9 in a crisis, little of the spreading between these ${d.columns.length} would be left.` : `Names that offset each other on average may fall together on the one day that counts.`];
      }
      const hi = top(c, x => x.v), lo = top(c, x => -x.v), mid = d.columns.reduce((m, x, j) => (Math.abs(parseFloat(x) - 100) < Math.abs(parseFloat(d.columns[m]) - 100) ? j : m), 0), m = c.filter(x => x.j === mid);
      return [`The most movement is expected at a strike of ${hi.c} in ${hi.r}: ${num(hi.v, 1)}% a year.`, `From ${num(lo.v, 1)}% (${lo.c}, ${lo.r}) to ${num(hi.v, 1)}% (${hi.c}, ${hi.r}).`, m.length > 1 ? `Near the price: ${num(m[0].v, 1)}% for ${m[0].r}, ${num(m[m.length - 1].v, 1)}% for ${m[m.length - 1].r}. ${m[0].v > m[m.length - 1].v ? "The near end is more nervous." : "The far end is higher, as in calm times."}` : "There are too few quotes near the price to compare the expiries.", `${c.length} of ${d.rows.length * d.columns.length} cells have a quote. The empty ones are not calm, they are unknown.`];
    }
    case "months": {
      const r = d.rows; if (!r.length) return null;
      const b = top(r, x => x.r), w = top(r, x => -x.r), won = r.filter(x => x.r > 0).length, nm = (x: { m: number; y: number }) => `${MONTHS[x.m - 1]} ${x.y}`;
      const by = MONTHS.map((n, i) => ({ n, v: r.filter(x => x.m === i + 1).map(x => x.r) })).filter(x => x.v.length), mean = (v: number[]) => v.reduce((a, x) => a + x, 0) / v.length, bm = top(by, x => mean(x.v)), wm = top(by, x => -mean(x.v));
      return [`${s} gained in ${won} of ${r.length} months.`, `Best: ${nm(b)}, ${pct(b.r)}. Worst: ${nm(w)}, ${pct(w.r)}.`, `On average ${bm.n} was best (${pct(mean(bm.v))}) and ${wm.n} worst (${pct(mean(wm.v))}).`, `${bm.n} rests on ${bm.v.length} ${bm.v.length === 1 ? "value" : "values"}. Among twelve months one must be the best, also when none is special.`];
    }
    case "rotation": {
      const q = d.tails.filter(t => t.points.length).map(t => { const p = t.points[t.points.length - 1], a = t.points[0]; return { name: t.name, ...p, far: Math.hypot(p.x - a.x, p.y - a.y), w: p.x >= 100 ? (p.y >= 100 ? "leading" : "weakening") : p.y >= 100 ? "improving" : "lagging" }; });
      if (!q.length) return null;
      const b = top(q, x => x.x), m = top(q, x => x.far);
      return [`Against ${d.benchmark}: ${list(q.map(x => `${x.name} is ${x.w}`))}.`, `${b.name} is strongest (${num(b.x, 1)}). 100 is the same as ${d.benchmark}.`, `${m.name} moved farthest in the eight weeks shown. Near 100 on both sides a place means little.`, `All is relative to ${d.benchmark}: a leading name can still lose money.`];
    }
    case "breadth": {
      const n = d.t.length - 1; if (n < 1) return null;
      const more = d.adv.filter((a, i) => a > d.dec[i]).length, all = top(d.t.map((t, i) => ({ t, v: d.adv[i] })), x => -x.v);
      return [`On ${when(d.t[n])} ${d.adv[n]} rose and ${d.dec[n]} fell.`, `More names rose than fell on ${plain(more / (n + 1))} of the days. The sum is ${num(d.line[n], 0)} now, from ${num(d.line[0], 0)}.`, `Weakest day: ${when(all.t)}, with only ${all.v} rising.`, `Thirty names are one corner of the market. A weak sum has come long before falls, and without any.`];
    }
    case "scatter": {
      const p = d.points; if (!p.length) return null;
      const r = top(p, x => x.ret), v = top(p, x => x.vol), per = top(p, x => x.ret / (x.vol || Infinity)), y = YEARS[d.range ?? ""];
      return [`${r.name} returned most (${pct(r.ret)} a year); ${v.name} moved most (${plain(v.vol)} a year).`, list(p.map(x => `${x.name} ${pct(x.ret)} with ${plain(x.vol)} of movement`)) + ".", `Most return for its movement: ${per.name}.`, y ? `Over this period the error of a yearly return is about ${list(p.map(x => `±${num(100 * x.vol / Math.sqrt(y), 0)} points for ${x.name}`))}. Compare that with the distances between them.` : "The error of a return is large over short periods."];
    }
    case "treemap": {
      const i = d.items; if (!i.length) return null;
      const all = i.reduce((a, x) => a + Math.abs(x.v), 0), b = top(i, x => Math.abs(x.v)), known = i.filter(x => x.r != null), w = known.length ? top(known, x => x.r!) : null;
      return [`${i.length} ${i.length === 1 ? "holding" : "holdings"}. The largest is ${b.name}.`, `${b.name} is ${plain(Math.abs(b.v) / all)} of what is held.`, w ? `Best since bought: ${w.name}, ${pct(w.r)}.` : "No gain is known yet.", `${i.filter(x => x.short).length} sold short. A short position can lose more than its size here.`];
    }
    case "bridge": {
      const q = d.steps.filter(x => !x.total), b = q.length ? top(q, x => Math.abs(x.v)) : null, a = d.steps[0], z = d.steps[d.steps.length - 1];
      return [`From $${num(a.v)} to $${num(z.v)}.`, b && b.v ? `The largest step was ${b.name}: $${num(b.v)}.` : "Nothing has changed it yet.", `Steps that added: ${q.filter(x => x.v > 0).length}. Steps that took away: ${q.filter(x => x.v < 0).length}.`, "Ask of the largest step whether you would expect it again."];
    }
    case "limits": {
      const u = d.items.filter(x => x.used != null && x.limit).map(x => ({ ...x, s: x.used! / x.limit! })), none = d.items.length - u.length; if (!u.length) return null;
      const m = top(u, x => x.s);
      return [`Closest to its limit: ${m.name}, ${plain(m.s)} used.`, `${m.name}: ${plain(m.used!, 2)} of ${plain(m.limit!, 2)}.`, list(u.map(x => `${x.name} ${plain(x.s)}`)) + " used.", none ? `${none} could not be measured. That is not zero.` : "All are measured now. A jump can pass a limit before any check runs."];
    }
  }
}

/** The explanation of one chart at four levels: how to read it, then what its series shows. */
export function chartEntry(type: string, data?: ChartData | null, symbols: string[] = []): Entry {
  const first = symbols.length ? parseLine(symbols[0]) : null, t = (first?.source === "option" ? GREEK[first.field] : null) ?? TYPES[type] ?? TYPES.line;
  let here: Four | null = null, why = "";
  if (data?.status === "ok") { try { here = reading(data); } catch { why = "What it shows now could not be worked out."; } }
  else if (data?.status === "unavailable") why = `Nothing is drawn now: ${data.reason}`;
  const add = (x: string, i: number) => [x, here?.[i] ?? why].filter(Boolean).join("\n\n");
  return { novice: add(t.novice, 0), competent: add(t.competent, 1), expert: add(t.expert, 2), master: add(t.master, 3) };
}

/** What a line that is no company or coin stands for. */
const SERIES: Record<string, string> = {
  FEDFUNDS: "what US banks charge each other overnight; the central bank steers it", UNRATE: "the share of people who look for work and find none, once a month", BAMLH0A0HYM2: "what risky companies pay above the government; it jumps when fear rises",
  CPIAUCSL: "US consumer prices, once a month; its change over a year is inflation", GDP: "what the US produces, once a quarter and revised later", INDPRO: "output of US factories, mines and power plants, once a month",
  DTWEXBGS: "the dollar against the money of trading partners; up means a stronger dollar", VIXCLS: "the movement that options on the S&P 500 expect over 30 days",
  NAV: "your account with everything in it", CASH: "the cash in your account", RESULT: "the result of your account without money paid in or out",
  "^GSPC": "the 500 largest US companies, as an index that cannot be bought itself", "^VIX": "the movement that options on the S&P 500 expect over 30 days", "^TNX": "the ten-year US government yield",
};
export const meaning = (source: string, code: string): string | null =>
  contractName(code) ? (o => `the right to ${o.call ? "buy" : "sell"} ${o.under} at ${o.strike} until ${o.expiry}`)(contractName(code)!)
  : source === "treasury" ? `what the US government pays a year to borrow for ${code.replace(/^(\d+)M$/, "$1 months").replace(/^(\d+)Y$/, "$1 years").replace(/^1 (\w+)s$/, "1 $1")}` : SERIES[code] ?? null;
