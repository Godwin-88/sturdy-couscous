# P12: Quantitative Upgrade Plan

**Status:** 10 of 24 books done (2026-12-31). Ready to build in the order of [section 14](#14-order-of-work); later books add to it. Steps 1 to 4 are written and tested on a developer machine; they are on the branch `graphalpha-steps-1-4`, not merged and not running yet ([14.6](#146-steps-1-to-4-as-built)).
**Architecture:** 12 domains, 35 epics, 68 features, 88 user stories and 163 acceptance criteria in [section 15](#15-solution-architecture).
**Reading source:** `Strategic reading timetable.xlsx` (12 weeks from 2026-12-28).
**Code:** GraphAlpha (`agent/`, `api/`, `backtest/`) and the Rust `quant_engine` (psychic-invention, `src/`).
**Rules:** this plan adds to the Quant Engineering Standard in `CLAUDE.md` and never relaxes it.

Contents: [1. What the system is for](#1-what-the-system-is-for) · [2. Observations so far](#2-observations-so-far) · [3. How each book is used](#3-how-each-book-is-used) · [4. Book 1: Baxter & Rennie](#4-book-1-baxter--rennie-financial-calculus) · [5. Book 2: Think Bayes 2](#5-book-2-downey-think-bayes-2) · [6. Book 3: Hull](#6-book-3-hull-options-futures-and-other-derivatives) · [7. Book 4: Gatheral](#7-book-4-gatheral-the-volatility-surface) · [8. Book 5: Quantum ML](#8-book-5-jacquier--kondratyev-quantum-machine-learning-and-optimisation-in-finance) · [9. Book 6: Sinclair](#9-book-6-sinclair-volatility-trading) · [10. Book 7: Taleb, Dynamic Hedging](#10-book-7-taleb-dynamic-hedging) · [11. Book 8: Taleb, Fat Tails](#11-book-8-taleb-statistical-consequences-of-fat-tails) · [12. Book 9: Optimization](#12-book-9-guenin-könemann--tunçel-a-gentle-introduction-to-optimization) · [13. Book 10: Factor portfolios](#13-book-10-conlon-cotter--kynigakis-machine-learning-and-factor-based-portfolio-optimization) · [14. Order of work](#14-order-of-work) · [15. Solution architecture](#15-solution-architecture) · [16. Book register](#16-book-register) · [Appendix A: why each pricer is correct](#appendix-a-why-each-pricer-is-correct)

---

## 1. What the system is for

GraphAlpha began as a hackathon trading agent built on one idea: **"the graph is the brain."** Finance theory from the course material (concepts, formulas, strategies, regimes) is held as a knowledge graph. A trade must be traceable through it:

```
market regime ─ACTIVATED_BY─ strategy ─DERIVED_FROM─ concept ─HAS_FORMULA─ formula
                                  └── CONTRADICTED_BY (blocks)
```

Three commitments followed, and this plan is judged against them:

| Commitment | Source | What it requires |
|---|---|---|
| **Grounded:** a trade follows from theory, not from a model's guess | `KG_BREAKDOWN.md`, hackathon notes | The number that sizes a trade is the number the cited theory produces |
| **Testable:** grounding is measured, KG against no KG | `quantprod.md` | The backtest runs the *same* signal code as live |
| **Controlled:** one path to the broker, fail closed, replayable | `CLAUDE.md`, integration plan | Rust holds every number; Python orchestrates |

**Where it stands.** The third commitment is largely met: the gate, OMS, approvals and replay are the strongest part of the system. The first two are not. Theory reaches the *label* on a trade more reliably than it reaches the *number*, and the backtest tests different code from the live agent. That gap is what the plan closes.

---

## 2. Observations so far

Measured before any book was opened, by running the code, a simulation or a database query. "Latent" means the fault is real but something else currently stops it from affecting orders.

### 2.1 Forecasts and sizing

| # | Observation | Evidence |
|---|---|---|
| O1 | **Kelly bets on coin flips.** A win means "direction was right", yet a payoff of 1.5 to 1 is assumed. | At P(win) = 0.50, half-Kelly is 0.083 gross and 0.066 net of costs. It stays at 0.066 after 10,000 coin-flip outcomes. |
| O2 | **Forecasts are counted many times.** A 5-day forecast is recorded every 5 minutes as if each were independent. | A zero-skill source passes the 5% test 46% of the time; 21.7% if daily and overlapping; 6.6% if non-overlapping. This feeds skill, calibration, the breaker and promotion. |
| O3 | **Each order is the full target**, not target minus holdings, and each signal is sized alone. | Code reading: repeated cycles add to the position until the gate's limits stop them. |
| O4 | RiskAgent and the orchestrator add short notional to NAV; the ledger signs it correctly. | Code reading. |
| O5 | Five correlated ETFs give little breadth. | Universe: SPY, QQQ, XLF, XLE, GLD. |

### 2.2 Backtest

| # | Observation | Evidence |
|---|---|---|
| O6 | **It does not test the live system.** Different signal code and regime classifier, no combiner, no calibration. | Of 8 active price strategies, 5 score 0 and 2 trade the wrong ticker. |
| O7 | **Annualisation is wrong.** NAV is sampled every 5 days but scaled by √252. | True Sharpe 0.31 is reported as 1.26; volatility 15.8% as 35.5%. |
| O8 | The walk-forward never uses its training window, and positions vanish at window edges at no cost. | Code reading. |
| O9 | GARCH returns are ×100 but thresholds are decimals. | Score is −1 for any true volatility from 5% to 60%. |
| O10 | Synthetic data can replace real data without notice. | `XBTUSD` returns 404, then a random walk is used; the event engine falls back to a straight line. |

### 2.3 Regime and operations

| # | Observation | Evidence |
|---|---|---|
| O11 | **The regime detector calls noise mean-reverting.** | 66% of random walks pass the variance-ratio test; all 86 logged regimes were MeanReverting. |
| O12 | One stress condition can never fire, and "3-cycle confirmation" is 15 minutes of daily data. | `downside_ratio >= 1.6`, whose maximum is 1. |
| O13 | No order can fill yet: the Alpaca keys are placeholders, so the gate refuses for lack of a quote. | Gate decisions. Fractional shorts would probably be refused as well. |
| O14 | Risk methods exist in the engine but are never called: multi-asset Kelly, Black-Litterman, HRP, Heston calibration. *Corrected: a Student-t VaR was listed here, but none exists (TF4). Several of the others are wrong (12.4).* | Import search. |

### 2.4 Choosing assets

Added 2026-12-31, after the three portfolio books, from the question: *can a portfolio be built from any asset in any universe?* Today, no.

| # | Observation | Evidence |
|---|---|---|
| O15 | **The calculation accepts almost any asset, but there is no screen to choose them.** The Optimise panel always sends the selected ticker with SPY, TLT and GLD. | `AnalyticsPanel.tsx`; a direct request with SPY, Bitcoin, gold futures, euro, Vodafone (London) and TLT was accepted |
| O16 | **It fails silently.** Unknown tickers are dropped. With a 25% cap, two assets return weights that sum to 50% and three to 75%, shown as "optimal". Risk parity always crashes. | Run: `UnboundLocalError: x0`; `SCOM.NR` and a made-up ticker vanished from the answer |
| O17 | **A result cannot become a portfolio.** Nothing turns weights into orders, and `/portfolio/rebalance` labels equal weights "KG-optimal". | `research.py`, `get_portfolio_rebalance` |
| O18 | **The agent trades a fixed list.** Signals cover SPY, QQQ, XLF, XLE and GLD; sizing has prices for 8 tickers and rejects every other with "no price". | `KG_SIGNAL_TICKERS`, `SECTOR_MAP` in `risk_agent.py` |
| O19 | **No currency anywhere, and labels are trusted.** In the simulated book Toyota at 3,627 *yen* counts as $3,627 and Vodafone at 126 *pence* as $126. A gold future sent as "equity" is accepted without its multiplier of 100. | `quotes.close_proxy_quotes`; `OrderIntent.problems()` returns nothing |

---

## 3. How each book is used

One section per book, always in this order:

1. **Tenet ledger:** what the book establishes, with chapter and page, and what it means here.
2. **Check:** the book's own numbers run through our engine, then our code tested against the theory.
3. **Upgrades:** principle → change → files → acceptance test.
4. **Not taken:** what we leave out, and why.

**Codes.** Each book has one prefix. `<prefix><n>` is a **finding** (a problem in our code, with evidence). `<prefix>R<n>` is a **recommended upgrade** (principle, change, files, acceptance test). For example, D4 is the fourth finding from Downey and DR1 the first upgrade. Two series run across all books: **O** = observation made before any book was opened (section 2); **T** = tenet, a principle taken from a book, numbered in one sequence. Prefixes for all 24 books are in the [register](#16-book-register).

**Specs.** Each upgrade carries what is needed to build it without reopening the book: the formula, units and sign conventions, valid input range, what happens on bad input, and a published number to test against.

A finding is stated as fact only if it was run. Upgrades from different books that touch the same code are merged in [section 14](#14-order-of-work).

---

## 4. Book 1: Baxter & Rennie, *Financial Calculus*

*Cambridge University Press. Read: the parable, chapters 1–6, and the exercise answers used below. Page numbers are the book's.*

### 4.1 The one idea

A bookmaker who sets odds from the true probabilities breaks even on average but can lose badly on any race. One who sets odds from the money wagered makes the same profit whoever wins (pp. 1–2). A price that can be *enforced* comes from replication, not from expected value.

So there are two different numbers, and the system needs both without mixing them:

| | Measure **Q** (risk-neutral) | Measure **P** (real world) |
|---|---|---|
| Question | What does this cost to replicate? | What will probably happen? |
| Drift | r − q | μ, which must be estimated |
| Use in GraphAlpha | prices, Greeks, hedges, scenario revaluation | P(win), Kelly, signal skill, VaR |
| Wrong use | reading a delta as a chance of winning | pricing an option from a forecast |

**GraphAlpha's agency layer is a P machine and `quant_engine` is a Q machine.** Most of the faults below sit where the two meet.

### 4.2 Tenet ledger

| # | Where | Tenet | Meaning here |
|---|---|---|---|
| T1 | Parable; 1.3 | An arbitrage price overrides an expected value | Classify each trade as a hedge, an arbitrage or a bet. Only bets are sized with Kelly |
| T2 | 2.1 | A claim is fully defined by its payoff in every state; the replicating portfolio is (φ, ψ) | Maximum loss comes from the payoff function, never from a per-strategy formula |
| T3 | 2.2–2.3 | The hedge is φ = Δf/ΔS, a number of **units of stock** | Delta is already in shares. Dividing by price is a unit error |
| T4 | 2.3; 3.6 | Holdings are previsible, and a self-financing portfolio satisfies dV = φ dS + ψ dB | The accounting identity for backtest and ledger: no unexplained cash, and cash earns r |
| T5 | 3.1–3.3 | Noise scales with √t: (dW)² = dt | Every volatility needs a clock, and that clock must match the horizon |
| T6 | 3.4 | Changing measure changes the drift and never the volatility | Volatility is comparable between P and Q; implied minus realised is therefore a real signal |
| T7 | 3.7–3.8 | The option price does not depend on μ | A directional view is not an option edge unless converted to a P-value and compared with the Q-price |
| T8 | 3.8 | An American option is a supremum over stopping times | One exercise style everywhere, including in the gate |
| T9 | 4.2 | A dividend-paying stock is not the tradable asset; the reinvested stock is. F = S·e^((r−q)T) | Needs a real q per underlying, and total-return prices everywhere |
| T10 | 4.4 | All tradables driven by one source of risk share one market price of risk, λ = (μ − r)/σ | One view per underlying must imply one consistent view on its stock, calls and puts |
| T11 | 5.1; 6.4 | Discounting uses P(0,T); any numeraire gives the same price | One rate source with a maturity, not several constants |
| T12 | 6.3; 6.6 | Complete ⇔ the martingale measure is unique ⇔ the volatility matrix is invertible | Heston has two risks and one stock: it is incomplete, so its volatility risk must be calibrated or hedged with options |

### 4.3 The engine against the book

The deployed engine (0.2.0) reproduces the book:

| Example | Book | Engine |
|---|---|---|
| Call, S 20, K 25, σ 18%, r 6%, 2 years (p. 92) | 1.221 | 1.2210 |
| Exercise 3.16, call, S 10, K 12, σ 20%, r 5% | 0.325 | 0.3247 |
| FTSE forward with 4% yield (p. 110) | 1.133 | 1.1331 |
| FTSE calls at 1.444 and 2 (p. 110) | 0.0422, 0.0067 | 0.0422, 0.0067 |
| Guaranteed equity contract (p. 110) | 0.9712 | 0.9712 |
| Same contract, dividends forgotten (p. 110) | 1.0183 | 1.0183 |
| Exercise 3.17, digital, S 10, K 10 | 0.532 | 0.5323 (test script; the engine has no digital pricer) |

**The core pricers are sound, and the engine's dividend handling matches section 4.2.** This answers the tracker's week 1 and week 2 build items; the week 1 note is [Appendix A](#appendix-a-why-each-pricer-is-correct). The faults are in how GraphAlpha calls the engine or bypasses it.

### 4.4 Findings

| # | Finding | Evidence | Tenet | State |
|---|---|---|---|---|
| **B1** | **The delta hedge is divided by the share price.** `hedge_agent.py:237` uses `-net_delta / spot`, but `net_delta` is already in shares. | Short 10 calls, delta 0.5, SPY at 600: the right hedge is **500 shares; the code gives 0.83**. `test_hedge_shares_math_and_band` asserts the wrong value. | T3 | Live path, needs user confirmation |
| **B2** | Share deltas of different underlyings are added together and hedged with one ticker (SPY by default). | `hedge_agent.py:121`: 100 XLF shares count the same as 100 SPY shares. | T3, T12 | Live path |
| **B3** | The band is reported but not applied: the trigger compares with 1 share, not with the band. | `hedge_agent.py:241`. Hidden today by B1. | T3 | Appears once B1 is fixed |
| **B4** | **Unlimited losses are recorded as zero.** Short straddles and strangles have `max_loss = 0`, so they skip the NAV cap and the loss-aversion penalty. | See the table below. | T2 | Live on option cards |
| **B5** | The order proposal's `est_max_loss_usd` uses premiums only, so a naked short shows no loss. | `api/routes/options.py:343` | T2 | Live in the approval view |
| **B6** | **The event-contract clock is wrong.** `tau = min(1.5, 100000/interval)` gives a 5-minute window the variance of 1.5 years. | 20 bp from the strike with 50% volatility: true P(up) is 0.90, the code says 0.50. It then **buys DOWN at 0.48 when DOWN is worth 0.10.** | T5 | Latent (B7) |
| **B7** | Event contracts can never be scored, for two separate reasons: regime names do not match the live ones, and the relay sends `askDepth` while the agent reads `ask_depth`. | No live regime name is eligible; a relay-shaped row returns `None`. | – | **Do not fix before B6** |
| **B8** | Event inputs are invented when data is missing (spot = 0.9 × strike), and the "p-value" is a logistic of the edge with no sample size. | `dreamdex_agent.py:191, 233, 236` | T5 | Latent (B7) |
| **B9** | **Dividends never reach the gate or the option Greeks.** `Quote.dividend_yield` exists in Rust but nothing sets it. | With illustrative yields: 90-day SPY call 4.7% too high at q = 1.2%; 1-year XLE call 19% too high at q = 3.3%, delta 0.61 instead of 0.54. | T9 | Live |
| **B10** | Several risk-free rates at once: 0.05 (risk book, backtest), 0.04 (gate), 0.02 (credit), 0 (frontend). | Same option, different Greeks per screen. | T11 | Live |
| **B11** | The gate uses European Greeks, the risk book American ones. | Put, S 100, K 130, 1 year, σ 30%: delta −0.72 against −0.81. | T8 | Live |
| **B12** | **Weekends are filled in as trading days** in the Alpaca loader, then scaled by √252. | 250 rows become 350, 29% of returns are zero, and 16.2% volatility reads as **13.7%**. VaR history is diluted the same way. | T5 | Latent (O13) |
| **B13** | The two price sources disagree: yfinance is total-return, while Alpaca bars are requested with no adjustment setting. | `alpaca_data.py:220, 259`. The API default is believed to be raw prices; confirm it when real keys are in place. | T9 | Latent (O13) |
| **B14** | Option cards are scored with no fair value. "IV rank" ranks a contract within its own chain, which measures the smile, not whether volatility is cheap. | `_score`, `_iv_rank` in `option_signal.py` | T6, T7 | Live |
| **B15** | "Spot" is the strike with delta nearest 0.50. | `option_signal.py:353`; error of up to half a strike gap or more. | T9 | Live |
| **B16** | Cash earns nothing in the backtest, yet 5% is subtracted for Sharpe. | At 50% idle cash that is 2.5% a year missing. | T4 | Live |
| **B17** | A second Black-Scholes lives in the frontend (r = 0, no dividends, approximate normal CDF). | `optionmath.ts:40`. Breaks "Rust holds every number". | T11 | Live |
| **B18** | Batch pricers accept no dividend and return 0.0 for an invalid strike. | `price_calls_batch([-5, 100])` → `[0.0, 10.45]` | T9 | Engine; not used by GraphAlpha |

**B4 in numbers.** Our card builder against the true payoff (S = 100, 30 days, per structure, $; the covered call and collar include 100 shares):

| Structure | Max loss: code | Max loss: true | Max profit: code | Max profit: true |
|---|---|---|---|---|
| Short straddle | **0** | **unlimited** | 504 | 505 |
| Short strangle | **0** | **unlimited** | 133 | 132 |
| Covered call | **0** | 9,918 | 82 | 582 |
| Iron condor (uneven wings) | 128 | **229** | 72 | 71 |
| Collar | 32 | 433 | −32 | 567 |
| Butterfly | 25 | 24 | **375** | 176 |
| Vertical spreads, cash-secured put | correct | – | correct | – |

### 4.5 How good is replication in practice?

The book assumes continuous, free trading. Test: sell a 30-day at-the-money call at 20% implied volatility and hedge it to expiry (20,000 paths; results as a percentage of the premium).

| Rebalances | Standard deviation, no cost | Mean, 5 bp cost |
|---|---|---|
| 1 | 70% | −1.6% |
| 4 | 38% | −3.1% |
| 21 (about daily) | 17% | −5.0% |
| 84 | 9% | −8.3% |
| 336 | 4% | −14.1% |

- **Drift does not matter.** With μ from −30% to +30% a year, mean P&L stays within 0.2% of the premium (T7).
- **Volatility does.** Realised 25% against implied 20% loses 23.4%, against 23.2% from the pricing formula.
- **More hedging is not better.** Error falls with 1/√n while cost rises. A fixed band in shares ignores this; the band should depend on gamma, volatility and cost.

### 4.6 Upgrades

**Priority A: wrong numbers on a path a user can trade today**

**BR1. Hedge in shares, per underlying** (B1, B2, B3)
- *Principle:* φ = ∂V/∂S units of that stock (pp. 25, 95).
- *Change:* Net delta per underlying; `hedge_shares = -net_delta`; apply the band. Portfolio hedging with an index is a separate mode using beta-weighted dollar delta. Move the calculation to Rust.
- *Spec:* Δᵤ = Σ qty·m·δ in shares (short qty is negative; put δ is negative; stock has δ = 1, m = 1). Trade −Δᵤ when |Δᵤ| exceeds the band, rounded towards zero. Index mode: −Σ βᵤΔᵤSᵤ / S_index (Hull 3.5). Needs finite δ with |δ| ≤ 1 and a fresh spot > 0; otherwise no proposal for that name, with the reason. *Benchmarks:* Hull p. 381, buy 1,200; p. 386, buy 14,900 (today: 2 and 24); p. 62, β 1.5 on $5.05m gives 30 contracts.
- *Files:* `agent/hedge_agent.py`, `tests/test_hedge_agent.py`, engine `src/risk/`.
- *Accept:* Short 10 calls at delta 0.5 proposes buying 500 shares; delta after the hedge is 0; a 100-share XLF position never proposes a SPY order. The old assertion is replaced by a regression test named after the bug.

**BR2. One payoff function** (B4, B5)
- *Principle:* A claim is its payoff in every state (section 2.1).
- *Change:* Rust `payoff_bounds(legs, stock)` evaluates the piecewise-linear payoff at 0, every strike and the end slope. It returns maximum profit, maximum loss (or `unbounded`) and break-evens. Delete the per-strategy formulas. An unbounded loss is ranked and capped on a stress loss, never on 0.
- *Spec:* profit(S) = Σ qty·m·max(±(S − K), 0) + shares·(S − cost) − net premium, in $ per structure. Evaluate at S = 0 and every strike; the slope beyond the last strike is Σ call qty·m + shares, and a negative slope means unbounded loss. One expiry only; mixed expiries, no legs or K ≤ 0 return an error. *Benchmarks* (per share): bull spread −2 to +3 (Hull p. 239), butterfly −1 to +4 (p. 243), straddle −7 at 70 and +13 at 90 (p. 247).
- *Files:* engine `src/`, `agent/trading/quant.py`, `agent/option_signal.py`, `api/routes/options.py`.
- *Accept:* Every structure `_build_legs` can produce matches a brute-force payoff. A short straddle fails the cap or shows its stress loss. Property test: no random set of legs has a payoff below the reported minimum.

**BR3. One market-data context for pricing** (B9, B10, B11, B15)
- *Principle:* Knowing the forward and the term volatility is enough to price (p. 109); discount with P(0,T).
- *Change:* A `PricingContext` per underlying and expiry: spot, forward, discount factor, q, exercise style, timestamp. Rates come from a dated Treasury curve; dividends from a dated source per underlying. Put-call parity near the money checks the forward. The gate, risk book, option cards and frontend all read it. If it is missing or stale, refuse.
- *Spec:* F = S·e^((r−q)T), or (S − PV(dividends))·e^(rT) when dates are known (HR6). r is continuously compounded for the option's own maturity; T = calendar days ÷ 365 for discounting. Valid: S > 0, T > 0, |r| < 0.25, 0 ≤ q < 0.25. Quote older than 60 s or curve older than 3 sessions: refuse. American check: S − D − K ≤ C − P ≤ S − K·e^(−rT) (Hull 10.11), within the combined half-spreads. *Benchmarks:* 0.9712 (p. 110); Hull 16.1, 51.83.
- *Files:* new `agent/trading/pricing_context.py`, `quotes.py`, `gate.py`, `risk_book.py`, `option_signal.py`; engine gateway (American Greeks, rate per expiry).
- *Accept:* The p. 110 example as a regression test (0.9712, not 1.0183). The same option shows the same delta on every screen and in the gate. Replay stays identical.
- *Caution:* US equity options are American, so parity is an inequality. Use it as a check near the money, not as the source of q.

**Priority B: needed before the related feature is switched on**

**BR4. Price event contracts as digitals** (B6, B7, B8)
- *Principle:* Exercise 3.17: value = e^(−rT)·N(d₂), with T the actual time to close.
- *Change:* Rust `price_digital`. Agent uses seconds to `closesAt`, a short-horizon volatility from intraday data, and real spot. No data means no candidate. Replace the logistic with a real test on resolved outcomes. **Only then** fix the field and regime names.
- *Spec:* V = e^(−rT)·N(d₂), d₂ = [ln(S/K) + (r − q − σ²/2)T]/(σ√T), T = seconds to close ÷ 31,536,000 for a 24-hour market; σ is annual on the same clock. 0 ≤ V ≤ e^(−rT). At T ≤ 0 it is the settled payoff. No spot, σ ≤ 0 or no close time: no candidate. *Benchmark:* 0.532 (exercise 3.17).
- *Files:* engine `src/black_scholes.rs`, `agent/dreamdex_agent.py`, `agent/dreamdex_adapter.py`.
- *Accept:* 0.532 for exercise 3.17; the digital equals the call-spread limit −∂C/∂K; UP + DOWN = e^(−rT); the 20 bp example gives 0.90. A contract test uses a real relay-shaped row and live regime names.
- *Extended by* GR4 (skew).
- *Note:* Over 5 minutes the drift is negligible, so P and Q nearly agree. Any edge must come from better volatility or faster data, not a directional view.

**BR5. Clean clock and total-return prices** (B12, B13)
- *Principle:* (dW)² = dt; the tradable is the reinvested stock.
- *Change:* No calendar fill for equities; annualise by the instrument's own calendar (252 or 365); request adjusted bars for signals and keep raw prices for execution and strikes; check both sources on overlap.
- *Spec:* u = ln(Sᵢ/Sᵢ₋₁), or ln((Sᵢ + D)/Sᵢ₋₁) on an ex-date; σ = s·√N with N = 252 for equities and 365 for crypto; standard error σ/√(2n). At least 20 returns, else no estimate. Duplicate dates, prices ≤ 0 or missing sessions: error, never filled. *Benchmark:* Hull Table 14.1: 1.216% a day, 19.3% a year, standard error 3.1%.
- *Files:* `agent/alpaca_data.py`, a shared `annualise()` helper.
- *Accept:* No Saturday rows for SPY; volatility from both sources agrees within sampling error; returns match across an ex-dividend date and a split. **Must land before real Alpaca keys are used.**

**BR6. Self-financing identity** (B16, O7, O8)
- *Principle:* dV = φ dS + ψ dB (p. 81).
- *Change:* Assert it at every backtest step and every ledger day: ΔNAV = price P&L + dividends + interest − costs. Accrue interest on cash. Book dividends in the ledger as admin entries, not orders.
- *Spec:* ΔNAV = Σ φ₍ₜ₋₎·(ΔS + D) + B₍ₜ₋₎·(e^(rΔt) − 1) − costs, in $, with φ and B as held *before* the move. Interest on the actual cash balance, actual days ÷ 365; borrowing rate on negative cash. An unexplained difference over $0.01 stops the run. *Benchmarks:* Hull Tables 18.2 and 18.3 replayed week by week: hedging costs $263,300 and $256,600.
- *Files:* `backtest/engine.py`, `agent/trading/external.py`, `reconcile.py`.
- *Accept:* Unexplained P&L under $0.01 per step; an all-cash backtest earns r with an excess return of 0; positions cannot vanish at a window edge. Ships with a Postgres test.

**Priority C: new capability**

**BR7. Declare what kind of trade it is** (T1)
- *Change:* Every order carries `thesis: hedge | arbitrage | bet`. A **bet** needs a calibrated P-probability and is sized by Kelly. A **hedge** needs the risk it reduces and is sized by φ. An **arbitrage** needs its replicating legs and a profit after costs.
- *Spec:* *Hedge:* |Δᵤ| or VaR falls. *Arbitrage:* the smallest payoff over all states, less price and costs, is > 0, allowing for early exercise. *Bet:* P(edge > cost) from DR2 above its threshold. Anything else, or a missing field: refuse. *Benchmarks:* Hull p. 223: a put at 2.25 yields 1.02 and a put at 1.00 yields 0.27, risk-free; p. 244: the American box at $5.10 must be **refused** (true value 5.26).
- *Files:* executor payload, `agent/trading/executor.py`, `risk_agent.py`, evidence record.
- *Accept:* An order without a thesis is refused; a "hedge" that increases risk is refused; results are reported per type.

**BR8. One market price of risk per underlying** (B14)
- *Principle:* λ = (μ − r)/σ is the same for every claim on one source of risk (p. 119).
- *Change:* Convert the calibrated P(win) into λ, then value each structure as `edge = E_P[payoff] − price − costs`. This replaces the 0–100 score. Replace IV rank with implied minus forecast volatility at the same maturity.
- *Spec:* λ = (μ − r)/σ per √year, μ including dividends. P(S_h > S₀) = N((μ − q − σ²/2)√h/σ), so μ follows from P(win). Edge = e^(−rT)·E_P[payoff] − price − costs, with E_P the BSM formula at drift μ − q. σ from HR7. |λ| > 1 is flagged for review; σ ≤ 0 or P outside (0,1) is an error. *Benchmarks:* λ = 0 returns the BSM price (Hull: 2.40); Hull p. 259 separates p = 0.6523 (Q) from 0.7041 (P).
- *Files:* engine (closed-form E_P with drift r + λσ), `agent/agency/combiner.py`, `option_signal.py`.
- *Accept:* With λ = 0 and realised volatility equal to implied, every structure has an edge of 0 before costs. A bullish view gives long calls and short puts the same sign.
- *Sanity check gained:* a 5-day P(win) of 0.52, 0.55 or 0.60 implies an annual Sharpe of roughly 0.4, 0.9 or 1.8. Flag implausible calibration before it is sized.

**BR9. Hedging error as a budget** (section 4.5)
- *Change:* Rust simulator for discrete hedging with costs; the band is chosen from gamma, volatility and cost. Report hedge P&L as delta, gamma-theta, volatility and cost.
- *Spec:* Performance = standard deviation of discounted hedging cost ÷ option price, with a stated seed and its Monte Carlo error. Inputs: σ implied and realised, μ, steps, cost in bp. Steps < 1 or paths < 1,000: error. *Benchmark:* Hull Table 18.4, 0.43 to 0.09, reproduced in 6.3; a stop-loss rule stays above 0.7.
- *Accept:* Reproduces the table in 4.5; error falls with 1/√n; zero-cost mean is 0 for any drift. *The band rule is SR3; this simulator tests it.*

**BR10. Engine tidy-up** (B17, B18)
- *Change:* Add `q` to the batch pricers and return an error for a bad strike; serve payoff and Greek surfaces from the engine and delete the TypeScript copy; add the 4.3 table as `test_baxter_rennie.py`.
- *Spec:* q is annual and continuous, default 0; a scalar or one value per strike. K ≤ 0, NaN or unequal lengths raise an error naming the index. Batch equals single to 1e-12. *Benchmarks:* the tables in 4.3 and 6.3.
- *Accept:* No pricing formula in `frontend/src`.

### 4.7 Not taken

| Topic | Why not now | Revisit when |
|---|---|---|
| HJM, short-rate and BGM models (ch. 5) | No rate options are traded. Only discounting by maturity is needed (BR3) | We trade bond options, or hold options beyond about 2 years |
| Quantos and FX (4.1, 4.5, 6.5) | Everything is priced in USD | A non-USD underlying or collateral is added |
| Joint log-normal stock and rates (6.2) | Small for expiries of days to months | Long-dated options |
| Discrete-dividend lattice (4.2) | The yield version covers index ETFs | **Now planned:** HR6 (Hull) |

**Limits of the book.** It assumes no costs, continuous trading, constant volatility and no jumps. Correct pricing in this framework is not evidence of a trading edge. Gatheral covers the smile, Sinclair volatility forecasting, and Taleb tails and hedging practice.

---

## 5. Book 2: Downey, *Think Bayes 2*

*O'Reilly, 2nd edition, author's public notebooks. Read: chapters 1–10 and 18, and the first half of 11. The tracker asks for 1–9; 10 (testing) and 18 (conjugate priors) were added because our breaker and calibration use them. The book's numbers were reproduced in our own scripts; the notebooks themselves were not executed. References are to chapters.*

### 5.1 The one idea

Bayesian work ends in a **distribution**, and a decision is made by averaging the gain or loss over that whole distribution (ch. 9). A single best estimate throws away how unsure we are.

Book 1 split the system into a Q machine (prices) and a P machine (forecasts). This book is about the P machine. GraphAlpha already uses the right tools: a Beta-binomial calibration and a shrunken skill estimate. The mathematics in Rust is correct. **What goes into it is not: the priors assume skill, and the same evidence is counted many times.**

### 5.2 Tenet ledger

| # | Where | Tenet | Meaning here |
|---|---|---|---|
| T13 | Ch. 1 | P(A given B) is not P(B given A) | "The test passes when the market mean-reverts" does not say how likely mean reversion is when the test passes |
| T14 | Ch. 1–2 | Posterior = prior × likelihood; the base rate matters | A win rate means nothing until compared with how often the asset rises anyway |
| T15 | Ch. 2 | How the data was produced is part of the likelihood (Monty Hall) | 100 copies of one forecast are one observation |
| T16 | Ch. 4–5 | With enough data priors are swamped; with little data they decide the answer. Use informative priors | We will have little data for years, so the prior must be realistic |
| T17 | Ch. 5 | Test sensitivity to the prior | Report each result under a tighter and a looser prior |
| T18 | Ch. 6 | Posterior odds = prior odds × Bayes factor. Evidence *consistent* with a claim may not favour it | Independent sources add in log-odds; copies of one source do not |
| T19 | Ch. 7–8 | Predictions are mixtures over the unknown parameter | The next trade is less certain than the skill estimate (France: 75% better, 65% to win the rematch) |
| T20 | Ch. 7 | The maximum of n draws is biased upward | The best of many strategies looks skilled by luck |
| T21 | Ch. 8 | Counts per unit of time follow a Poisson process with a gamma prior | News volume can be scored as a surprise against its normal rate |
| T22 | Ch. 9 | The action that wins most often is not the one that gains most | Size on expected net gain, not on P(win) |
| T23 | Ch. 10 | A Bayes factor depends on how the alternative is defined; prediction and decision are the useful questions | Define "skill" before looking at outcomes |
| T24 | Ch. 10 | Bandits: explore and exploit together | A way to share paper capital between strategies, later |
| T25 | Ch. 18 | Beta(α, β) after k wins in n is Beta(α + k, β + n − k) | The prior strength is a number of imaginary trades and must be defensible as one |

### 5.3 The engine against the book

| Example | Book | Ours |
|---|---|---|
| Euro coin, 140 of 250, uniform prior: posterior mean (ch. 4) | 0.56 | 0.5595 (**engine** `calibrate`; exact 141/252) |
| Same, 90% credible interval (ch. 10) | 0.51 to 0.61 | 0.508 to 0.611 (script) |
| Two-sided p-value (ch. 4) | 6.6% | 6.6% (script) |
| Bayes factor, "56%" against fair (ch. 10) | about 6 | 6.08 (script) |
| Bayes factor, fair against "any bias" (ch. 10) | about 2.1 | 2.14 (script) |

The last three rows are the lesson for trading. A result that is "almost significant" is evidence **for** a fair coin once the alternative is stated honestly.

### 5.4 Tracker build 1: the Euro problem with market returns

"Heads" is an up move. Adjusted prices, 2005-01-03 to 2026-12-30; 5-day returns do not overlap.

| | Up days | Up 5-day periods | 90% interval (5-day) | Average win ÷ average loss (5-day) | Break-even P(win) |
|---|---|---|---|---|---|
| SPY | 54.9% | **59.9%** | 57.4% to 62.2% | **0.88** | 53.2% |
| QQQ | 55.3% | 58.8% | 56.3% to 61.2% | 0.94 | 51.5% |
| XLF | 51.8% | 54.2% | 51.7% to 56.6% | 0.97 | 50.9% |
| XLE | 52.8% | 57.1% | 54.6% to 59.5% | 0.89 | 52.8% |
| GLD | 53.1% | 53.3% | 50.8% to 55.7% | 1.10 | 47.6% |

1. **The payoff ratio is about 0.9 to 1.1, not 1.5.** The sizer's break-even of 40% should be 48% to 53%. This settles the root cause of O1.
2. **A signal with no information that is always long SPY wins 59.9% of the time.** One that is long 80% of the time at random wins 55.9%. Our calibration would read that as skill.
3. One year says little. For 2022 (43.4% up days) a uniform prior gives 43.5%; a prior worth 316 observations gives 47.1%.

### 5.5 Findings

| # | Finding | Evidence | Tenet | State |
|---|---|---|---|---|
| **D1** | **The calibration prior assumes large skill.** With no evidence a score of 0.6 means P(win) = 0.61, and a score of 1 means 0.75, which is an annual Sharpe of about 4.8. | Engine run | T16, T25 | Live |
| **D2** | **The prior is far too weak.** It is worth 20 trades. If true Sharpe ratios vary by about 0.5 between strategies, it should be worth about 316. | σ(p) = φ(0) × 0.5/√50.4 = 0.028 | T16 | Live |
| **D3** | **The payoff odds cannot be corrected by configuration.** `AGENCY_PAYOFF_ODDS` reaches calibration only; the sizer always uses 1.5. | Calibration set to 1:1 gives P(win) = 0.50, and the sizer still bets 0.083. No caller passes `payoff_odds`. | T22 | Live |
| **D4** | **Skill memory is hours long for a five-day bet.** The half-life is 60 *observations*. A strategy scoring one ticker makes one every 10 minutes, so its half-life is about 10 hours. | 126 cycles in 21 hours in the database; effective sample is capped at 173 | T15 | Starts with the first outcomes |
| **D5** | **The skill error bar is wrong by more than five times.** | Simulated zero-skill source, 5 tickers, a score held through the day: true spread of the skill estimate 0.375, reported 0.067 | T15 | As D4 |
| **D6** | **An unproven source gains weight by luck.** `max(IC, 0)` keeps the lucky half. The rule "weight 0 until outcomes show skill" is not enforced. | With perfectly *independent* data, a zero-skill source has positive weight 52% of the time, and more than a quant strategy's prior (0.03) 32% of the time | T16, T20 | As D4 |
| **D7** | **Regime skill counts its data twice.** The regime's own outcomes are already in the pooled prior. | 50 outcomes with IC 1 and a prior worth 50: should be 0.50, code gives 0.75. All 728 forecasts are in one regime, so both sets are identical today | T15 | As D4 |
| **D8** | **Strength of evidence never reaches the bet.** The combined score is a weighted average, so only relative weights count. | Weight 0.000001 or 0.5 gives the same P(win), 0.68. Ten agreeing sources give the same as one | T18 | Live |
| **D9** | **Calibration has no base rate.** Wins of long and short signals share one bucket. | Section 5.4, item 2 | T14 | As D4 |
| **D10** | **The breaker's false-alarm rate is not 1%.** It holds for one look, but the test runs every cycle. | Zero-edge strategy, false alarms: 1.0% for one look, **7.7%** after 250 independent bets, **48%** in a year of daily overlapping forecasts, **89%** at one every 5 minutes | T15, T23 | As D4 |
| **D11** | **The horizon has two definitions.** Forecasts are due after 5 *calendar* days, about 3.2 sessions, while costs use √5 sessions. They are also scored at the price when the agent next runs, not at the due time. | Risk unit is 25% too large, so cost looks too small; a stopped agent changes the horizon | T15 | Live |
| **D12** | **Regime "confidence" is not a probability.** It is a distance from a threshold, clipped to 0–1, and Recovery is a constant 0.65. It is shown to users as a percentage. | `regime_agent.py:261`. By Bayes's rule, with O11's 66% false-pass rate, a perfect detector moves a 30% prior to at most **39%** | T13 | Live, display only |
| **D13** | **CreditGraph updates default risk backwards.** Collateral and attestations *raise* the probability of default; liabilities and exposure *lower* it. The reported prior is also wrong. | Prior 10%, ten full-strength items: liabilities give **6.7%**, collateral gives **40%**. Reported prior α is −8. | T14, T25 | Live on the Credit dashboard; not used by lending or trading code |

**Timing.** "As D4" findings begin to act when the first forecasts resolve, from **2027-01-04**. 728 are waiting and none has resolved. After about 30 cycles (5 hours) the breaker and the graph's `skill_ic < 0` rule both have enough *apparent* evidence to switch strategies off. Results before DR1 lands should not be believed in either direction.

### 5.6 Tracker build 2: a Bayesian confidence score

**Definition.** The score is the posterior probability that a signal's edge is larger than its cost:

```
s  = true mean of (signed return − drift) / σ per bet      prior  s ~ N(0, τ²)
after n independent bets with mean z̄:   s | data ~ N( n·z̄/(n + 1/τ²),  1/(n + 1/τ²) )
confidence = P( s·σ > cost | data )          expected net edge = E[s]·σ − cost
```

With τ = 0.5/√50.4 (annual Sharpe spread of 0.5), the prior is worth about 202 five-day bets, or four years of one strategy. That is the honest rate of learning.

**Decision test (ch. 9).** 20,000 strategies drawn from that prior; volatility 2.5% per bet, cost 10 bp; score 0.6.

| Independent outcomes | Rule | Strategies traded | Traded with true edge below cost | Net result per unit traded |
|---|---|---|---|---|
| 0 | Today | **100%** | 72% | **−10.0 bp** |
| 0 | Confidence score | 0% | – | – |
| 60 | Today | 98% | 71% | −6.6 bp |
| 60 | Confidence score | 12% | 39% | +5.5 bp |
| 250 | Today | 99% | 72% | −5.3 bp |
| 250 | Confidence score | 22% | 30% | +8.4 bp |
| 1,000 | Today | **100%** | 72% | −4.4 bp |
| 1,000 | Confidence score | 27% | 18% | +10.6 bp |

Today's rule does not learn to stop: after 1,000 honest outcomes it still trades everything. The comparison favours the new rule somewhat, because the strategies were drawn from the prior it assumes. The acceptance test for DR2 therefore repeats it with a wrong prior.

### 5.7 Upgrades

**Priority A: before any outcome is believed**

**DR1. Count evidence once** (D4, D5, D7, D11, O2)
- *Principle:* The likelihood must describe how the data was produced (ch. 2).
- *Change:* One scored forecast per source, ticker and session; later cycles on the same day are stored for audit but not scored. Overlapping forecasts get weight 1/overlap, and tickers are discounted for correlation. The half-life is in **days**. Horizon is in sessions and the exit price is the close on the due session. For regimes, use as prior the data from *other* regimes only.
- *Spec:* One row per source, ticker and session, the first after the open. Overlap weight 1/H for an H-session horizon. Effective n across m tickers = n·m/(1 + (m − 1)ρ̄), ρ̄ floored at 0. Decay 2^(−age/half-life), age in **sessions**. H = 5 sessions; exit = adjusted close on that session. No price: the row stays pending, never estimated. *Benchmark:* rows repeated 78 times leave n unchanged. *Parameter to agree:* half-life; at least 252 sessions is suggested.
- *Corrected while building:* the effective-n formula above misses its own acceptance line, because scores persist from day to day and n·m/(1 + (m − 1)ρ̄) does not see it. Built instead: the exact variance of the information coefficient under no skill, given the scores (Bartlett 1946; overlap term of Hansen & Hodrick 1980). Returns run close to close, so the hour the agent runs does not matter.
- *Files:* `agent/agency/store.py`, `sessions.py`, `combiner.py`, `config.py`, migration 005; engine `src/alpha/evidence.rs`.
- *Accept:* Repeating every row 78 times changes nothing. A zero-skill source passes a 5% test 5% ± 1% of the time under the live recording pattern. The reported error matches the simulated spread within 10%. The D7 example gives 0.50. An agent stopped for a week resolves at the same prices. Ships with a Postgres test.

**DR2. Sceptical prior, true odds, and the confidence score** (D1, D2, D3, D8, D9, O1)
- *Principle:* Informative priors (ch. 5); decide on expected gain over the posterior (ch. 9).
- *Change:* Rust `alpha::edge` implements section 5.6. The prior is centred on **no skill**. Drift is removed per ticker and direction. Sizing uses expected net edge and variance; the fixed 1.5 odds and the 0.75 cap are deleted. One parameter set feeds calibration and sizing.
- *Spec:* z = (signed return − drift)/σ_H per bet. Posterior mean m = n·z̄/(n + 1/τ²), variance v = 1/(n + 1/τ²), τ = 0.5/√50.4. Edge = m·σ_H − cost, as a fraction of notional. f = ½·edge/(σ_H²·(1 + v)), 0 if edge ≤ 0, then the existing caps. Missing σ, n < 0 or non-finite input: f = 0. *Benchmark:* n = 60, z̄ = 0.10, σ_H = 2.5%, cost 10 bp gives m = 0.0229, confidence 0.391, edge −4.3 bp, no bet.
- *Files:* engine `src/alpha/`, `src/risk/sizing.rs`; `agent/trading/quant.py`, `agent/agency/combiner.py`, `agent/risk_agent.py`.
- *Accept:* No evidence gives no bet. Always-long SPY has confidence no higher than its prior. The Euro example is exact. The table in 5.6 is reproduced, and results are reported for τ at half and double the assumed value. Replay stays identical.
- *Effect to expect:* **the system will stop trading until evidence exists.** That is the correct behaviour. Shadow and paper scoring continue, so it keeps learning. This changes the `CLAUDE.md` invariant "no evidence means sizing equals the prior score map", which needs the owner's agreement.

**DR3. Weight needs demonstrated skill** (D6)
- *Principle:* Prior strength is 1/τ² (ch. 18). A prior worth 50 says an IC of 0.14 is ordinary; 0.04 is more realistic, which is worth 625.
- *Change:* Derive `PRIOR_N` from a stated IC spread. An unproven source also needs P(IC > 0) ≥ 0.95 before its weight can leave 0.
- *Spec:* N₀ = 1/σ_IC², with σ_IC = 0.04 giving 625. Posterior IC = n·ic/(n + N₀); P(IC > 0) = Φ(n·ic/√(n + N₀)); weight = that IC if P ≥ 0.95, else 0. n is DR1's effective n; |ic| > 1 is an error. *Benchmarks:* ic 0.10 with n = 400: P = 0.894, weight 0; with n = 900: P = 0.989, weight 0.059.
- *Files:* `agent/agency/config.py`, `combiner.py`, engine `skill.rs`.
- *Accept:* A zero-skill source exceeds weight 0.03 less than 5% of the time (now 31%; 3.4% with a prior of 625 in simulation).

**DR4. Correct CreditGraph's direction** (D13)
- *Principle:* α counts evidence for default, β against (ch. 18).
- *Change:* Liabilities and exposure add to α; collateral and attestations add to β. Report the actual prior. Replace the normal approximation of the interval with exact Beta quantiles.
- *Spec:* Default probability = α/(α + β); each item adds strength in [0,1]. Strength outside that range, or a prior not in (0,1), is an error. *Benchmark:* prior Beta(2, 18) = 10%; ten full-strength liabilities give 12/30 = **40%**, ten of collateral give 2/30 = **6.7%** (today they are swapped).
- *Files:* `api/creditgraph/services/bayesian.py`, new test.
- *Accept:* More liabilities never lower the default probability, more collateral never raises it; the reported prior equals the input; no test exists today, so one is added.

**Priority B**

**DR5. A breaker that may be checked at any time** (D10)
- *Principle:* Evidence is a likelihood ratio on a continuous scale (ch. 6, 10).
- *Change:* Replace the repeated t-test with a sequential likelihood ratio, averaged over a prior on the edge (a mixture SPRT; Robbins 1970, not in this book). Its false-alarm bound holds however often it is checked. Needs DR1 first.
- *Spec:* With S the sum of n standardised net results: Λ = (1 + nτ²)^(−½)·exp(τ²S²/(2(1 + nτ²))). Demote when S < 0 and Λ ≥ 1/0.01 = 100. Results use DR1's effective observations and known-scale σ. Missing data: no update, no reset. *Benchmark:* τ = 0.2, n = 100, S = −40 gives Λ = 269, demote.
- *Files:* engine `src/risk/breakers.rs`, `agent/trading/monitor.py`.
- *Accept:* False alarms stay under 1% over 1,000 looks (prototype: 0.4%).
- *Cost, stated plainly:* it is slower. At a true Sharpe of −0.2 per bet it needs a median of 245 bets against 92. The portfolio drawdown limit remains the fast protection and does not change.

**DR6. Combine sources by evidence** (D8)
- *Principle:* Independent evidence multiplies odds (ch. 6).
- *Change:* Expected edge is IC′·R⁻¹·z, where R is the correlation between sources, shrunk toward high correlation until measured.
- *Spec:* Combined edge e = ICᵀR⁻¹z; P(win) = Φ(e/√(1 − ICᵀR⁻¹IC)). R is shrunk, R ← (1 − k)R + k·R₀.₉, with k = 1 for no shared history. R must be positive definite (smallest eigenvalue > 1e-6), else use R₀.₉. *Benchmarks:* the values below.
- *Files:* engine `src/alpha/combine.rs`.
- *Accept:* At IC 0.05 and a one-sigma forecast: one source gives P(win) 0.520; three independent 0.560; three at correlation 0.9 give 0.521. A duplicated source changes nothing. A source with near-zero skill gives a near-zero bet.

**DR7. Regime as a posterior** (D12, O11, O12)
- *Change:* P(regime given data) from likelihoods and base rates, summing to 1 over regimes, with transition persistence as the prior. Until then, stop showing the current number as a percentage. Forecasts are weighted over regimes (T19) instead of using one label.
- *Spec:* P(k | x) ∝ L_k(x)·Σⱼ P(j)·A_jk, summing to 1; A is the daily transition matrix. A missing feature has likelihood 1, so the prior stands. Updated once per session. *Benchmark:* prior 30%, true-pass 100%, false-pass 66% gives 39.4%.
- *Files:* `agent/regime_agent.py`, engine; screens that print confidence.
- *Accept:* On simulated random walks the posterior stays at the prior. Of the times it says 70%, it is right about 70% on simulated regimes.

**Priority C: new behavioural data**

**DR8. News surprise** (T21)
- *Change:* A gamma-Poisson count of articles per ticker and hour of week; the signal is how unusual today's count is. It captures attention, which article sentiment alone does not. It enters as an unproven source at weight 0 under DR3.
- *Spec:* Rate ~ Gamma(α, β) per ticker and hour of week; after k articles in t periods, Gamma(α + k, β + t). Surprise = P(N ≥ today's count) under the negative binomial predictive. Under 8 weeks of data: no signal. *Benchmark:* Gamma(1.4, 1) after 4 in one period is Gamma(5.4, 2), mean 2.7 (ch. 8).
- *Files:* `agent/news_agent.py`, engine.
- *Accept:* Conjugate and grid posteriors agree (ch. 18); syndicated copies count once. If counts are over-dispersed, use the negative binomial predictive.

### 5.8 Not taken

| Topic | Why not now | Revisit when |
|---|---|---|
| Thompson sampling between strategies (ch. 10) | Randomised allocation complicates replay, and there is no clean evidence to learn from | DR1 and DR2 have run for a few months |
| Grid approximation in production | Conjugate forms are exact and faster | A model has no conjugate form |
| MCMC and full hierarchical models (ch. 19, not read) | Partial pooling in closed form is enough for a handful of sources | Dozens of strategies share data |
| Kernel density priors (ch. 9) | Too few outcomes | Several hundred independent outcomes |
| Train, tank and rabbit counting (ch. 5) | No trading use found, apart from the lesson on priors | – |

**Limits of the book.** Its examples have independent data and fixed parameters. Market outcomes overlap, correlate and drift, so its formulas are only valid after DR1. It does not cover sizing under fat tails (Taleb) or selection across many trials (Jansen).

---

## 6. Book 3: Hull, *Options, Futures and Other Derivatives*

*8th edition. Read for this plan: chapters 3 (3.3 to 3.5), 10, 11 (to strangles), 12 (from the two-step tree), 14.4 and 14.12, 16 (to 16.6), 18, 19, 20 (to the start of finite differences in 20.8), 21 (to 21.9) and 22. The tracker asks for 18–20; the others were added because the gate, the sizer and the option cards depend on them. Page numbers are the book's.*

### 6.1 The one idea

Book 1 says what an option is worth when hedging is perfect. Hull is about the days when it is not. **Delta is the risk you have removed. What is left is gamma, vega and time, and it has to be measured, limited and revalued under scenarios** (pp. 389–397).

GraphAlpha prices this well and limits it badly. Every Hull number we tried comes out of the engine correctly. But the check that should stop a dangerous option trade depends on an input that most option orders never send.

### 6.2 Tenet ledger

| # | Where | Tenet | Meaning here |
|---|---|---|---|
| T26 | 18.4–18.6 | Delta hedging fails through curvature: ΔΠ ≈ Θ Δt + ½ Γ ΔS² | A delta-neutral book is not a low-risk book |
| T27 | 18.10; p. 396 | Traders zero delta about daily; gamma and vega get **limits**, because they are costly to remove | Limits by Greek, and small option books are hedged seldom or not at all |
| T28 | 18.11 | Value the book on a grid of price and volatility moves. The worst case is usually in a corner, but not always | One VaR number is not enough for options |
| T29 | 19.1–19.5 | Call and put have the same implied volatility at one strike and expiry. The smile is most stable against ln(K/F)/√T | Volatility is a surface, not one number per ticker |
| T30 | 19.6 | When volatility moves with the stock, the Black-Scholes delta is not the best hedge | Hedge delta = model delta + vega × (∂σ/∂S) |
| T31 | 19.8 | Before a known jump, implied volatility is high for good reason | "Rich" volatility before earnings is not an edge |
| T32 | 14.12; 20.3 | An American call may be exercised just before the last ex-dividend date if D > K(1 − e^(−r(T−t))) | A short call has an assignment date |
| T33 | 21.5–21.7 | The linear model fails for low-delta books; negative gamma fattens the loss tail | Simulation must be mandatory for options, not optional |
| T34 | 21.8 | Whatever the VaR method, **back-test it**: a 99% VaR should be broken on about 1% of days | The gate's number is a forecast and must be scored like one |
| T35 | 22.1–22.8 | Recent returns say more about today's volatility than old ones | An equally weighted year is slow exactly when it matters |
| T36 | 22.6 | Volatility reverts to a mean, so short maturities move more than long ones | A vega at 10 days and one at 500 days cannot simply be added |
| T37 | 3.4–3.5; 16.1 | Hedge ratio h* = ρ σ_S/σ_F; index hedge N = β V_A/V_F; protection needs β puts at a strike read from the CAPM table | Index hedges and tail protection are calculated, not chosen |
| T38 | 10.3–10.7 | Price bounds and parity need no model | A free test of every quote before it is used |
| T39 | BS 11.2 | To profit you need a view that differs from the market's, **and** it must be right | Same conclusion as T7 and DR2 |

### 6.3 The engine against the book

*Tracker, week 2: "Reproduce Hull's worked Greeks and American-option examples." All rows run on the deployed engine 0.2.0.*

| Example | Book | Engine |
|---|---|---|
| 18.1–18.7: call, S 49, K 50, r 5%, σ 20%, T 0.3846. Price, delta, gamma | 2.40, 0.522, 0.066 | 2.4005, 0.5216, 0.0655 |
| Theta per calendar day, vega per point, rho per 1% | −0.0118, 0.121, 0.0891 | −0.0118, 0.1211, 0.0891 |
| 12.7: American put, S 50, K 52, r 5%, σ 30%, T 2 (500 steps); European | 7.47; 6.76 | 7.472; 6.760 |
| 20.1: American put, S = K = 50, r 10%, σ 40%, 5 months (500 steps); European | 4.283; 4.08 | 4.284; 4.076 |
| 20.2: its delta and gamma (50 steps) | −0.415; 0.034 | −0.414; 0.0334 |
| 20.3: American futures call (100 steps) | 20.22 | 20.27, converged |
| 20.4: American currency put (100 steps) | 0.0738 | 0.0737 |
| 16.1: index call | 51.83 | 51.833 |
| Snapshot 16.1: 10-year guarantee | 169.7 | 169.70 |
| 18.9: insurance put delta at 90, 88, 92 | −0.3215, −0.3679, −0.2787 | same |
| Snapshot 11.1: 60 and 55 puts, American | 10.00, 5.44 | 10.00, 5.437 |
| 14.9: European call, two cash dividends (S reduced by their present value) | 3.67 | 3.671 |
| **14.10: American call, two cash dividends** | **3.72** | **4.26 with no dividend; 3.95 with an equal yield. Not supported** |

Also reproduced in scripts:

| Example | Book | Ours |
|---|---|---|
| Implied volatility: 16.2; 19.1; Table 19.3 (seven strikes) | 14.1%; 14.5%; 49% to 69.5% | 14.1%; matches; within 1 point |
| 14.10 and 20.5 on a tree with cash dividends | 3.72; 4.212 | 3.718; 4.214 |
| **GARCH(1,1) on the S&P 500, 2005–2010** (p. 506): α, β, log-likelihood | 0.0834, 0.9101, 10,228.2349 | 0.0834, 0.9101, **10,228.2351** |
| EWMA λ on the same data | 0.9374 | 0.9375 |
| Ljung-Box before and after GARCH | 1,566; 21.7 | 1,565; 21.6 |
| Volatility term structure, 10 to 500 days (Table 22.3) | 27.36 … 24.32 | 27.36 … 24.33 |
| Four-index portfolio variance, equal and EWMA weights (22.8) | 8,762; 40,996 | 8,761; 40,998 |

**Delta hedging in practice (Table 18.4).** Standard deviation of hedging cost ÷ option price; 40,000 paths:

| Rebalance every (weeks) | 5 | 4 | 2 | 1 | 0.5 | 0.25 |
|---|---|---|---|---|---|---|
| Delta hedge, book | 0.43 | 0.39 | 0.26 | 0.19 | 0.14 | 0.09 |
| Delta hedge, ours | 0.42 | 0.37 | 0.27 | 0.19 | 0.14 | 0.10 |
| Stop-loss "hedge", book | 1.02 | 0.93 | 0.82 | 0.77 | 0.76 | 0.76 |
| Stop-loss "hedge", ours | 1.03 | 0.98 | 0.86 | 0.81 | 0.79 | 0.78 |

A stop-loss rule never gets below about 0.7 however often it is checked. **A stop is not a hedge.**

### 6.4 Tracker build: the smile from a live chain

*Week 3: "Plot the engine's implied-vol smile from live option chains."* SPY at 729.61, last trades of 2026-12-30, out-of-the-money options with volume of 20 or more, volatility solved from the engine's American price. Rate 3.6% and dividend yield 1.1% are assumed.

| K/S | 0.85 | 0.90 | 0.95 | 0.975 | 1.00 | 1.025 | 1.05 | 1.10 |
|---|---|---|---|---|---|---|---|---|
| 30 days (143 strikes) | 29.7% | 23.2% | 18.7% | 15.9% | 14.0% | 12.3% | 11.1% | 12.4% |
| 91 days (36) | 24.9% | 22.2% | 18.4% | 16.1% | 15.9% | 14.4% | 13.0% | 11.4% |
| 182 days (10) | – | 21.1% | 18.1% | 17.6% | – | 17.1% | – | 13.5% |

1. This is Hull's equity skew (Figure 19.3): low strikes are dearer.
2. Slope against ln(K/F)/√T is −0.20, −0.26 and −0.25 at the three expiries. That is close to constant, as p. 417 says, so one curve nearly describes all of them.
3. **A supplied implied volatility cannot be taken on trust.** After the close the feed (Yahoo) showed under 5% for 90 of the 143 traded 30-day strikes. Our live source is Alpaca, not Yahoo, but our gate would accept such a number from any source.

*Limits:* last trades are not simultaneous, and the longest expiry is thin. This table stands in for the plot; the chart itself belongs to HR5.

### 6.5 Findings

| # | Finding | Evidence | Tenet | State |
|---|---|---|---|---|
| **H1** | **The gate approves large short-volatility trades when no return history is sent, and only the agent loop sends it.** UI and hedge-agent orders (`manual.py:74`) and option packages (`packages.py:106`) do not. Without history the simulated loss is skipped and only delta is charged. | Real gate, default limits, equity $100,000, **30 at-the-money SPY short straddles, 16 days: approved, VaR 1.7%.** Same order with SPY's own 250 returns: refused, VaR **23.6%**. Ten straddles: 0.6% against 7.9%. | T26, T33 | **Live path**; no order can fill until real keys are in (O13) |
| **H2** | **One small holding switches the simulation off for the whole book.** If any name has fewer than 100 returns, no name is simulated. | The same kind of short straddle: VaR $7,593; add a $100 holding of a new listing: **$1,114** | T33 | Live |
| **H3** | **The gate's VaR is broken too often.** It gives every day of the past year equal weight. | 5,032 days to 2026-12-30: exceptions on **1.57%** of days for SPY, 1.55% QQQ, 1.39% for five equal ETFs, against 1%. All fail the test (LR 14.1, 13.2, 6.9; limit 3.84). Up to 14 in one year, against 2.5 expected | T34, T35 | Live |
| **H4** | **Volatility risk is outside VaR, and there is no scenario limit on orders.** The vega limit is a fixed $20,000 per point at any account size. | Ten straddles, $100,000 equity, one day later: a 5% fall costs $13,100; with volatility at 45% it costs **$29,500**, and $23,600 even if the price has not moved | T28 | Live |
| **H5** | Names without history are treated as **uncorrelated**, at 3% a day. | Long SPY and short QQQ has the same VaR as long both ($9,870). Five unknown long positions are understated by up to 2.2 times | T33 | Live, same paths as H1 |
| **H6** | **We never compute implied volatility ourselves.** The engine's Python layer has a European solver (`vol/calibration.py`) that nothing calls, and none for American options, which are what we trade. The supplier's figure is used if positive, however absurd; if missing, the gate assumes 30% and the risk book 40%. | `gateway.rs:76`, `risk_book.py:16`; section 6.4 | T29, T38 | Live |
| **H7** | **Cash dividends are not modelled and early assignment is never checked.** | Example 14.10 above. S 100, $0.75 dividend in 3 days, 10-day call at 95: worth 5.04, engine says 5.18; the T32 test is met, so a covered call sold there can be assigned the evening before | T32 | Live |
| **H8** | **Vega is summed across expiries.** | Short 3 ten-day and long 1 hundred-day at-the-money SPY calls: raw vega **+$5** a point, with Hull's weights **−$24**. The sign is wrong | T36 | Live |
| **H9** | **The hedge delta ignores the skew.** | S&P 500 and VIX, 2005–2026: volatility falls 1.3 points per +1% in the index (correlation −0.82). Adjusting delta for it cut out-of-sample daily hedge variance by 46–60% | T30 | Live, small until option books are held |
| **H10** | **The sizer's volatility is an equal-weight 60-day average.** | One-standard-error band is ±9% (±16% at 20 days). Out of sample over five ETFs, GARCH forecasts the next 5 and 21 sessions better in **10 of 10** cases, EWMA in 9 of 10 | T35 | Live |
| **H11** | The tail-protection budget is unrelated to the exposure. | It is 2% of one day's theta, at least $25. A book short 3,000 gamma in a Crisis regime is told to spend $25 | T37 | Live, advice only |
| **H12** | Option scoring does not know about scheduled events, so it favours *selling* volatility before earnings. | No earnings or ex-dividend date is read in `option_signal.py`; B14's score adds points for high implied volatility | T31 | Live |
| **H13** | **The stress test does not run**, and could not stress options if it did. It reads a column, `cash`, that its query does not return. Behind that, it multiplies market value by a price shock and ignores the volatility and rate shocks its description names. | Called on the running API: `Stress test failed: 'cash'` (`research.py:1086`) | T28 | Live |

**Confirmed again.** B1 with Hull's own numbers: p. 381 needs 1,200 shares and p. 386 needs 14,900; our hedge agent proposes **2 and 24**.

**Caveats.**
- *H9:* VIX stands in for one option's volatility and exaggerates the gain, because part of a VIX rise is only a move along the skew. The direction is solid; the size must be re-measured on real chains.
- *H9, against the book:* p. 418 says the equity delta is *higher* than Black-Scholes. That follows if the smile keeps its shape in K/S. In the data the at-the-money level moves against the index strongly enough to make it *lower*. We follow the measurement.

### 6.6 A better VaR, tested

Hull points to the fix (p. 490, note 14: Hull & White 1998): rescale each past return to today's volatility before ranking it. SPY, 5,032 days, 99%:

| Method | Broken on | Test LR (limit 3.84) | Worst 250 days | Average VaR |
|---|---|---|---|---|
| Gate today: larger of normal and simulated, 250 days | 1.57% | **14.1 fails** | 12 | 3.28% |
| Normal only, 250 days | 2.86% | **117 fails** | 21 | – |
| EWMA and normal | 2.40% | **72 fails** | 13 | – |
| **Volatility-scaled simulation, 500 days** | **0.97%** | **0.0 passes** | 7 | 3.38% |
| Larger of today's rule and the scaled one | 0.62% | 8.7 (too cautious) | 5 | 3.94% |

It passes for the other two books as well (QQQ 1.17%, five ETFs 0.97%) and its average VaR is within 5% of today's. It simply puts the charge on the right days: on 2020-03-16 it said **15.7%** where today's rule said 4.9%; by 2020-06-30 it was lower, 6.7% against 7.8%.

**Recommendation: use the larger of the two.** It never weakens a check, and costs 15–20% more VaR budget on average. Breaks still cluster (8% chance the day after one), so the drawdown breaker stays. *Update: the faster filter in 11.4 removes most of this clustering at the same average VaR.*

### 6.7 Upgrades

**Priority A: the gate must see option risk**

**HR1. No history, no new option risk** (H1, H2, H5)
- *Principle:* The linear model fails for low-delta books (p. 490); fail closed.
- *Change:* The **gate** loads the history itself, for every underlying in the order and the book, so no caller can forget it. A name with too little history no longer disables the rest: it is simulated through a proxy. An order that adds option risk without a simulation is refused.
- *Spec:* Loss on day t = −Σᵤ [Δ$ᵤ·rᵤ,ₜ + Γ$ᵤ·(rᵤ,ₜ/0.01)²], with Δ$ = δ·S·m·qty and Γ$ = ½·Γ·(0.01·S)²·m·qty, in dollars. Daily simple returns, adjusted, at least 250 sessions. A name with a short history is simulated through a proxy: its sector ETF's (or SPY's) returns, scaled to 3% daily volatility, then again as independent of the book; charge the larger loss. Non-finite, stale (over 3 sessions) or missing: refuse, unless the order reduces risk.
- *Files:* `agent/trading/gate.py`, `executor.py`, `packages.py`, `manual.py`; engine `src/risk/stats.rs`, `gateway.rs`.
- *Accept:* The 30-straddle package is refused from **every** entry point. Adding a $100 new listing never lowers VaR. A SPY/QQQ hedge has lower VaR than long both. Stored decisions replay identically. Ships with a Postgres test.

**HR2. VaR that follows volatility and is scored daily** (H3). *Build the filter and shortfall of TFR1 and the scoring of TFR2.*
- *Principle:* 21.8 and 22.8.
- *Change:* Add the volatility-scaled simulation and charge the larger of old and new. Store each day's VaR and result, and test coverage.
- *Spec:* r*ᵢ = rᵢ·σₙ/σᵢ, where σ² ← 0.94·σ² + 0.06·r² (daily variance, no mean), started from the first 50 days. 500 sessions, minimum 250. VaR is the k-th worst loss, k = ⌈(1 − c)n − ε⌉; c in (0,1). Coverage: LR = −2 ln[(1−p)^(n−x) p^x] + 2 ln[(1−x/n)^(n−x) (x/n)^x], compared with 3.84. σᵢ = 0: refuse the name's history.
- *Files:* engine `src/risk/stats.rs`; `gate.py`, `monitor.py`, new migration.
- *Accept:* Hull's portfolio: variances 8,762 and 40,996, one-day VaR $217,757 and $471,025 at z = 2.33. The table in 6.6 is reproduced. All covariances use the same weights, so the matrix stays positive semi-definite (p. 514).
- *Benchmark:* $10m Microsoft at 2% a day gives $466,000; with $5m AT&T at 1% and ρ = 0.3, $513,129.

**HR3. A scenario limit in the gate** (H4, H13)
- *Principle:* Table 18.5.
- *Change:* Revalue the whole book after the trade on a grid; the worst loss as a share of equity is a new limit. The stress screen calls the same function.
- *Spec:* Price moves 0, ±1, ±2, ±3 daily standard deviations (SR1 volatility), plus ±10% and ±20%; for single stocks also ±30%. Volatility moves −5, 0, +10 and +25 points, scaled by maturity with HR8's weights, never below 1%. Full American repricing, one day forward. Report the worst cell, not only the corners. A failed cell refuses the order.
- *Files:* engine `src/risk/scenario.rs` (new), `gateway.rs`; `controls.py`; `api/routes/research.py`.
- *Accept:* Ten straddles show the H4 numbers. A short butterfly's worst case is found in the *middle* of the grid (p. 397). For small moves the grid agrees with delta-gamma-vega to second order.
- *Decision needed:* the limit itself. Suggested start: worst cell no more than 10% of equity, equal to the drawdown breaker.

**Priority B: correct inputs**

**HR4. Solve implied volatility ourselves, and test every quote** (H6)
- *Principle:* Bounds and parity need no model (ch. 10).
- *Change:* Rust `implied_vol(price, …, style)`, replacing the engine's Python, European-only `implied_vol_bs`, which becomes its cross-check. A supplier's figure is only compared with ours. No solution means no volatility, and then no trade; the 30% and 40% defaults go.
- *Spec:* Bracketed root search on [0.01, 5.0], at most 100 steps, price tolerance 1e-8·S. Use the bid-ask midpoint; also solve at bid and ask to report an error band. Reject before solving if: bid ≤ 0 or ask ≤ bid; American call below max(S − K, 0) or above S; American put below max(K − S, 0) or above K; or S − D − K ≤ C − P ≤ S − K·e^(−rT) fails by more than the combined half-spreads.
- *Files:* engine `src/implied_vol.rs` (new); `quotes.py`, `risk_book.py`, `options_market.py`.
- *Accept:* 14.1% (16.2), 14.5% for both call and put (19.1), Table 19.3 within 1 point. Price → volatility → price returns to 1e-6 wherever vega is material. Section 6.4's bad figures are refused.

**HR5. One smile per underlying** (T29; replaces B14's "IV rank"). *The curve itself is now GR1; the rank rule below stands.*
- *Change:* Fit and store a daily curve per expiry in x = ln(K/F)/√T. Implied-volatility rank then means today's 30-day at-the-money level against **its own past year**.
- *Spec:* Curve: GR1. For Hull's table only: linear in x between quotes, flat outside them, bilinear across expiry in volatility (as Hull does). F comes from BR3. Fewer than 5 good strikes: no curve. Rank = share of the last 252 stored days below today; under 60 days, report "not available".
- *Files:* engine; new table `iv_surface`; `option_signal.py`; Options screen.
- *Accept:* Table 19.2: 9 months at 1.05 gives 13.7%; 1.5 years at 0.925 gives 14.525%. A put is no longer "rich" merely because it is a put.

**HR6. Cash dividends and assignment** (H7; extends BR3)
- *Principle:* 14.12 and 20.3.
- *Change:* The American pricer accepts dated cash dividends. Each short call is checked for assignment before each ex-date, and the holder is warned or the position closed.
- *Spec:* S* = S − Σ Dᵢ·e^(−r·tᵢ) for ex-dates in (0, T]; build the tree on S* and add back the present value of the remaining dividends at each node before testing exercise. Volatility is that of S*. Assignment risk on ex-date t when D > K(1 − e^(−r(t' − t))), with t' the next ex-date or expiry, **and** the call is in the money. D ≥ S or an unsorted schedule: error.
- *Files:* engine `src/american.rs`; `quotes.py`; `monitor.py`; dividend calendar source.
- *Accept:* 3.67 (14.9), 3.72 (14.10), 4.21 (20.5). With no dividends it equals today's price exactly. In 14.10 the rule clears the first ex-date (0.89 > 0.50) and flags the second (0.30 < 0.50).

**HR7. One volatility forecast** (H10, O9). *SR1 is now the main forecast; this is the fallback.*
- *Principle:* 22.3–22.6.
- *Change:* Rust EWMA and GARCH(1,1) produce the volatility for a stated horizon. The sizer, HR2, HR3, BR8 and BR9 all read it. The `garch_vol` signal, broken by O9, is removed as a *directional* signal: high volatility is not a forecast of a fall.
- *Spec:* σ²ₙ = ω + α u² + β σ²; maximise Σ[−ln vᵢ − u²ᵢ/vᵢ] with α, β ≥ 0 and α + β < 1, ω set by variance targeting. Average variance over T sessions = V_L + (1 − e^(−aT))/(aT)·[V(0) − V_L], a = −ln(α + β); annual volatility = √(252 × that). At least 1,000 returns; refit monthly. If the fit fails or α + β ≥ 1: use EWMA with λ = 0.94. Under 250 returns: no forecast.
- *Files:* engine `src/vol/` (new); `risk_agent.py:293`; `signal_agent.py`, `crypto_signal.py`.
- *Accept:* α, β, log-likelihood, λ and the term structure in 6.3. Ljung-Box(15) on u²/σ² below 25 on that sample. Out-of-sample error is no worse than the 60-day average on all five ETFs.

**HR8. Vega by maturity** (H8). *Extended by TDR3.*
- *Principle:* Equation 22.15, Table 22.4.
- *Change:* The gate's vega is maturity-weighted, and its limit scales with equity.
- *Spec:* weight(T) = (1 − e^(−aT))/(aT) × σ(0)/σ(T), T in sessions; vega in $ per volatility point. Report the raw sum as well.
- *Files:* engine `src/risk/gateway.rs`, `types.rs`.
- *Accept:* 0.97, 0.92, 0.87, 0.77 and 0.33 at 10, 30, 50, 100 and 500 days. The H8 calendar shows −24, not +5. The old limit also stays, so nothing previously refused is now approved.

**Priority C: once option books are held**

**HR9. Hedge with the skew** (H9; extends BR1, BR9). *The first estimate of ∂σ/∂S is TDR2's table.*
- *Spec:* Δ = Δ_BS + (vega per 1.00 of volatility) × ∂σ/∂S, with ∂σ/∂S estimated per underlying from our own daily curves (HR5), shrunk towards 0 when data is short. |Δ| ≤ 1 per share.
- *Accept:* Out of sample on stored chains, hedge variance is lower than with Δ_BS; otherwise it is not switched on. With a flat smile it changes nothing.

**HR10. Tail protection by calculation** (H11)
- *Spec:* Contracts = β·V/(100·S₀). Strike = the index level at which the portfolio reaches its floor under CAPM. Budget = cost of those puts, shown as % of equity per year; the user chooses the floor.
- *Files:* `hedge_agent.py:tail_sleeve`, engine.
- *Accept:* Hull 16.1: $500,000, β = 2, index 1,000, r 12%, q 4%, floor $450,000, 3 months gives **10 contracts at 960**, and exactly $450,000 if the index falls to 880.

**HR11. Know the calendar** (H12). *The event formula is SR5.*
- *Spec:* Earnings, ex-dividend and macro dates per underlying. For an expiry after an event, split total variance: σ²T = σ²_base·(T − 1 day) + σ²_event (standard practice; Hull gives only the two-point example). Short-volatility cards need implied event move > our forecast event move + costs; otherwise no card.
- *Accept:* Table 19.3's two-point stock reproduces the "frown". A missing calendar removes short-volatility cards instead of assuming no event.

**HR12. Hull regression file**
- *Change:* `tests/trading_core/test_hull.py` holds every row of 6.3, with the tolerance of each printed figure. Payoff rows go to BR2: bull spread −2 to +3 (p. 239), butterfly −1 to +4 (p. 243), straddle −7 at 70, +13 at 90, +8 at 55 (p. 247), and the box that looks like free money and is not: $5.10 received against $5.26 true value (p. 244).

### 6.8 Not taken

| Topic | Why not now | Revisit when |
|---|---|---|
| Finite differences (20.8) | The lattice already agrees with published values | A pricer needs local volatility (Gatheral) |
| Extreme value theory for tails | Mentioned in a footnote; Taleb covers it properly | Done: TFR4, TFR6; not the main VaR (11.7) |
| Principal components of rates and volatility (21.9) | One underlying at a time today | The PCA book |
| Futures, swaps, credit, rate models, exotics (chapters 2, 4–9, 13, 15, 17, 23–33, not studied) | Not traded here | We trade one of them |
| Least-squares Monte Carlo (26.8) | One-factor American options are faster on a lattice | Early exercise with two or more factors |
| Portfolio insurance by trading (18.13) | It sells into falls and failed in October 1987 | Not planned |

**Limits of the book.** It explains the smile but does not fit one, and gives no evidence of a profitable strategy. Its VaR examples are normal or one-sample. Gatheral supplies the surface, Sinclair the volatility edge, Taleb the tails.

---

## 7. Book 4: Gatheral, *The Volatility Surface*

*Read: chapters 1–8, 10 and 11, except pp. 53–55. Chapter 9 (barriers) was not read: nothing here trades them. Page numbers are the printed ones.*

### 7.1 The one idea

Option prices across all strikes and expiries are one object. It must be free of arbitrage before anything is read from it. Many models fit the same surface and disagree about how it **moves**, so the surface prices what is quoted, and model disagreement is a cost on everything else.

### 7.2 Tenet ledger

| # | Where | What the book establishes | What it means here |
|---|---|---|---|
| T40 | p. xxiii | Hedging changes the width of the outcome, not its average: "no amount of clever hedging can make up for an initial mispricing" | Same as T7 and T39: the edge must exist at entry |
| T41 | 1.7, p. 11 | Work in total variance w = σ²T and y = ln(K/F) | The natural units for a surface; no rate appears |
| T42 | 1.10, p. 26 | No arbitrage means no negative vertical spread, butterfly or calendar spread. In w these are two inequalities | A test every stored surface must pass |
| T43 | 3.20 | **SVI**: five parameters per expiry fit an index smile; expiries are fitted together so that none cross | Replaces Hull's hand interpolation (HR5) |
| T44 | Tables 3.1, 3.2 | Heston fits long expiries and never the short ones | Do not use Heston at our 5-day horizon |
| T45 | Ch. 5 | Short-dated tails need jumps. A 1-day put 13.7 standard deviations away was bid; 40% of index variance is overnight | A short option can lose more overnight than any diffusion allows |
| T46 | Ch. 6 | Default risk alone creates a steep put skew | Single-stock puts carry credit risk |
| T47 | Ch. 7 | One surface cannot reveal the dynamics. **Lee:** total variance grows no faster than 2 abs(k) in the wings | Extrapolation has a hard limit |
| T48 | Ch. 8 | Volatility moves are roughly proportional to its level (lognormal). Local volatility makes future skews too flat | Shocks should scale with the level |
| T49 | Ch. 8 | A digital is −∂C/∂K, so it contains vega × skew. Ignoring that misprices the example by 12% of notional | BR4 as written is incomplete |
| T50 | Ch. 10 | The same cliquet is 3.53% in Heston and 2.55% in local volatility; the wrong, cheap model wins the deal | A "cheap" option may only mean a poor model |
| T51 | 11.4, 11.16 | Expected variance is a strip of options and needs no model. This is the VIX | We can compute our own VIX for any underlying |
| T52 | Ch. 11 | One factor explains 94% of surface moves | One volatility factor in scenarios is a fair start |

### 7.3 The engine against the book

| Check | Book | Result |
|---|---|---|
| Heston (Table 3.2) at-the-money variance, 6 / 9 / 15 / 21 months | market .0183 / .0195 / .0209 / .0220 | engine .0184 / .0193 / .0211 / .0225 |
| Same, 1 month: variance and skew | market .0123, −.1601 | .0174, −.1337: too high and too flat, as T44 says |
| Skew approximation (3.21), 1 month | close | −.1334 against the engine's −.1337 |
| Engine `heston_calibrate`, round trip on 24 synthetic prices | — | All five parameters recovered, 2.4 s |
| Jump-to-ruin put bounds, Table 6.1 | .0123 / .0244 / .0361; upper .0398 | identical |
| Goodyear, Table 6.2, volatility % by strike | 145.2, 85.8, 51.2, 43.1, 41.5, 40.9, 40.6 | 146.9, 87.0, 51.7, 43.2, 41.5, 40.9, 40.6, **only if the printed λ = .01934 is the total over the period** (.0759 a year). That also gives the stated 4.58% credit spread (4.55%) |
| Table 5.3, characteristic time | .69, .34, .33 | These equal √T*, so T* is .48, .11 and .11 years. The printed label differs from its formula |
| Digital, σ 25%, skew 3% per 10% | 12% of notional | .450 without skew, .569 with it |
| Variance strip on a flat 20% smile | .0400 | .0400000 |

### 7.4 Tracker build: an SVI surface beside the Heston fit

SPY 729.61, 30 December 2026, last trades from `yfinance` (VIX closed at 16.82). Errors are in volatility points.

| Expiry | Strikes | SVI, each alone: error | Butterfly test (must be ≥ 0) | **SVI, fitted together: error** | Test | SSVI error | Heston errors |
|---|---|---|---|---|---|---|---|
| 16 days | 132 | 0.43 | 0.007 | **0.42** | pass | 2.69 | not fitted |
| 30 days | 153 | 0.40 | **−0.161** | **0.43** | pass | 1.54 | −4.6 to +1.9 |
| 58 days | 81 | 0.42 | **−0.136** | **0.42** | pass | 0.97 | −1.6 to +1.2 |
| 91 days | 46 | 0.32 | **−0.085** | **0.33** | pass | 0.71 | −0.6 to +0.8 |
| 182 days | 24 | 0.31 | **−0.240** | **0.31** | pass | 0.87 | −1.4 to +0.4 |

- **A good fit is not enough.** Fitted one expiry at a time, four of five slices contain an arbitrage. Fitted together with the constraints, none does and accuracy is unchanged. It took 9 seconds in Python.
- **How the constraints are applied matters.** A first attempt that added expiries one by one and tested ±100% log-strikes was 5 points wrong at 182 days. The specification below is the version that worked.
- SSVI, a later three-parameter form (Gatheral and Jacquier, not in this book), cannot arbitrage but is too stiff near expiry. It is the fallback when quotes are few.
- Heston fits to 1.2 points overall with volatility-of-volatility stuck at its limit (3.0) and mean reversion of 17: numbers with no meaning.
- **Our own 30-day VIX from these trades is 16.4, against 16.82 published.** Extrapolating the unconstrained fit gave 20.6, so the strip must use traded strikes only.

*Limits:* one day, last trades that are not simultaneous. With live bid and ask the errors should fall.

### 7.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **G1** | **There is no volatility surface.** The Chain Profile shows supplier volatilities as they arrive, with no arbitrage test. | `api/routes/analytics.py:2425`; 7.4 | Live on screen |
| **G2** | **The "VIX proxy" is not the VIX.** It is 1.5 × past realised volatility. | 2005–2026: typical error 3.7 points, one day in ten over 13. **When it says "above 30", the VIX is at or below 30 on 62% of days.** | Live: `_bn_signal` trades on it |
| **G3** | **Backtest and live use different volatility.** The backtest downloads the real ^VIX. The live regime agent puts realised volatility in the field named `vix_now`. | `backtest/engine.py:91`, `regime_agent.py:188` | Live; adds to O6 |
| **G4** | **We ignore the best volatility forecast.** | Next-month variance, tested on the second half of 2005–2026: VIX explains 43%, EWMA 33%, both together 43% | Live, through HR7 |
| **G5** | **Digitals need the skew.** On SPY at 30 days an at-the-money digital is worth 0.49 without it and about 0.56–0.58 with it. | 7.4 slices | Latent; BR4 is off |
| **G6** | **Scenario shocks are fixed in points** (HR3), though moves scale with the level. | T48 | In the plan, corrected below |
| **G7** | **Three deltas for one option.** At 30 days at the money: Black-Scholes 0.508, Heston's own 0.566, minimum-variance 0.452. | Table 3.2 parameters | Settles H9 |

*G7 and H9:* Hull's "higher" delta is the model's partial derivative. The one that minimises risk also includes the volatility move that comes with the price move, and is **lower**, as H9 measured. Both are right; we hedge with the second.

### 7.6 Is there an edge in selling volatility?

The VIX against the variance that followed, monthly without overlap, 1990–2026 (443 months). Implied was above realised 84% of the time.

| Short variance, volatility points per month | Mean | t | Sharpe | Worst months |
|---|---|---|---|---|
| Before costs | 2.6 | 6.5 | 1.07 | −88, −66, −61, −38 |
| Before costs, since mid-2008 | 1.8 | 2.4 | 0.56 | the same four |
| After a 2-point cost | 0.6 | 1.5 | 0.24 | |
| After a 4-point cost | −1.4 | −3.5 | −0.58 | |

It is a real premium and also a payment for disaster: the worst drawdown took four years of average profit. Costs decide it. **It may enter only as a forecast that earns its weight, in defined-risk structures.** Sinclair takes this further (section 9).

### 7.7 Upgrades

**Priority A**

**GR1. An arbitrage-free surface** (G1; replaces the curve in HR5)
- *Principle:* (3.20) with (1.10).
- *Change:* Rust fits SVI to all expiries of an underlying together, stores it daily, and refuses to publish one that fails.
- *Spec:* w(k) = a + b{ρ(k − m) + √((k − m)² + s²)}, with k = ln(K/F). Bounds: b ≥ 0, abs(ρ) < 1, s ≥ .001. **Butterfly:** g(k) = (1 − k·w′/2w)² − (w′²/4)(1/w + ¼) + w″/2 ≥ 0, with analytic derivatives. **Calendar:** w(k, T₂) ≥ w(k, T₁) at equal k. **Wings:** b(1 + abs(ρ)) ≤ 2. Test on 201 points within ±8 at-the-money standard deviations (at most ±1). Minimise squared volatility error, each expiry with equal total weight, plus penalties raised in three steps (0.1, 1, 10). Between expiries interpolate w linearly at fixed k; no extrapolation beyond the last expiry.
- *Bad input:* out-of-the-money options only, quotes that passed HR4. Under 8 strikes in an expiry: leave it out. Under 2 expiries or 20 strikes in total: SSVI. If the final test fails by more than 1e-4 or the error exceeds 1 point: no surface, and the consumer refuses.
- *Files:* engine `src/vol/svi.rs` (new); table `iv_surface`; `api/routes/analytics.py`; Options screen (this is Hull's smile plot).
- *Accept:* Recovers known parameters to 1e-6. The 7.4 chain is stored as a fixture: error ≤ 0.5 points, no violation. A surface with a planted butterfly or calendar arbitrage is refused.

**GR2. Our own implied variance; remove the false VIX** (G2, G3)
- *Principle:* (11.16).
- *Change:* A 30-day variance index per underlying from its own chain. The proxy and the misnamed fields go. Backtest and live read the same series.
- *Spec:* σ² = (2/T)·Σ(ΔK/K²)·e^(rT)·Q(K) − (1/T)(F/K₀ − 1)². Q is the out-of-the-money midpoint, K₀ the strike at or below F, ΔK half the gap between neighbours. Stop after two zero bids in a row. Interpolate total variance to 30 days between two expiries. Under 10 strikes a side, or no strike within 2% of F: none. For history use published ^VIX (SPX), labelled as such. If no value is available, `_bn_signal` returns no signal; the default of 20 goes.
- *Files:* engine `src/vol/strip.rs`; `alpaca_data.py:67`, `signal_agent.py:184`, `regime_agent.py:188`, `backtest/engine.py`, `backtest/event_engine.py`.
- *Accept:* Flat 20% gives .0400 within strike-spacing error. The stored chain gives 16.4. The exact smile identity (11.5) agrees: σ² = σ₀² + βz² gives σ₀² + β, and a pure skew adds nothing.

**GR3. Implied volatility in the forecast** (G4; extends SR1)
- *Change:* The forecast becomes a regression on both past and implied variance.
- *Spec:* ln RV₂₁ = a + SR1's four range terms + c·ln(IV²), refitted monthly on data available then. Add half the residual variance before exponentiating. At least 60 non-overlapping months, or use SR1 alone. Names without options use SR1. For **risk** (HR2, HR3) take the larger of this and SR1 alone; for **edge** take this one.
- *Files:* engine `src/vol/`; `risk_agent.py`.
- *Accept:* Out-of-sample R² for SPY within 0.02 of 0.46 (0.43 with EWMA in place of the range terms), and never below EWMA's.

**Priority B**

**GR4. Digitals with skew** (G5; extends BR4)
- *Spec:* D = e^(−rT)[N(d₂) − √T·N′(d₂)·∂σ/∂k], with σ and ∂σ/∂k from GR1. Bounds 0 ≤ D ≤ e^(−rT). Cross-check against a call spread of ±0.1% around K. For short crypto windows without an option chain there is no skew, so widen the no-trade band by the 5th–95th percentile range of pricing error on resolved markets.
- *Files:* engine `src/black_scholes.rs`; `dreamdex_agent.py`.
- *Accept:* .450 → .569 on the book's example; UP + DOWN = e^(−rT).

**GR5. Shocks that scale, and an overnight jump** (G6, T45; extends HR3)
- *Change:* Shocks grow with the level of volatility, and short options are also tested for a move that leaves no time to hedge.
- *Spec:* Volatility shock = the larger of HR3's stated points and the same points × σ/20%, where σ is the 30-day at-the-money volatility of that underlying. **Gap test:** for every underlying with a net short option position, an instant move of ±3 daily standard deviations and of ±10%, volatility +25 points (scaled as above), no passage of time and no re-hedging; charge the worst result against HR3's limit.
- *Files:* engine `src/risk/scenario.rs`.
- *Accept:* At σ = 20% nothing changes; at 40% the shocks double. Never smaller than HR3.

**GR6. Model disagreement is a cost** (T50; extends BR8)
- *Change:* Any price that is not a direct quote is computed in two models fitted to the same surface: SVI-implied Black-Scholes and stochastic volatility with jumps.
- *Spec:* SVJ characteristic function = Heston × exp{T·λ_J[e^(iuα − u²δ²/2) − 1 − iu(e^(α + δ²/2) − 1)]}, priced by Lewis (5.6). Edge must exceed costs **plus** the difference between models.
- *Files:* engine `src/heston.rs`, `src/svj.rs` (new).
- *Accept:* λ_J = 0 equals Heston and ξ → 0 equals Merton's series, both to 1e-6. Table 5.3 skews −.133, −.135, −.133. Table 5.5 parameters give a steeper 1-month skew than Heston.

**Priority C**

**GR7. Variance premium as a forecast source** (7.6). *Entry rule: SR6.*
- *Spec:* signal = GR2 implied variance − GR3 forecast, starting at zero weight under DR3. Tradable only as spreads with a known maximum loss, inside HR3's limit. Never a naked short.
- *Files:* `agent/agency/combiner.py`, `option_signal.py`.
- *Accept:* Outcomes are recorded net of the quoted spread; weight stays 0 until shown.

**GR8. Default floor for single-stock puts** (T46)
- *Spec:* K·e^(−rT)(1 − e^(−hT)) ≤ P, with h = credit spread/(1 − R), R = 0.4. Only when a credit spread is supplied; otherwise the screen says "not checked".
- *Accept:* Tables 6.1 and 6.2 (annual h = .0759).

**GR9. Gatheral regression file:** every row of 7.3, the 7.4 fixture and the identities above, in `tests/trading_core/test_gatheral.py` and the engine's tests.

### 7.8 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Local-volatility pricing | Unrealistic future skews (T48); nothing we trade needs it | An exotic product |
| Heston as the main model | Fails at short expiries (7.4) | Only inside GR6 |
| Barriers, cliquets, Napoleons, CreditGrades | Not traded; no capital-structure data | Never by default |
| Variance and volatility swaps | Over the counter | Never by default |

**Limits of the book.** It describes prices, not where they will go. Its data are from 2005. It gives no trading rule.

---

## 8. Book 5: Jacquier & Kondratyev, *Quantum Machine Learning and Optimisation in Finance*

*Not in the original tracker; added at the owner's request. Read: the finance applications, that is chapters 3 and 4, parts of 5, 8, 9 and 10, 12.1 and 13. Circuit theory and hardware were only skimmed.*

### 8.1 The one idea

Some finance problems are hard because the choices are yes-or-no and many. Quantum hardware may one day help. **For us the value is the problem statements, not the machine.** The book is candid about this: quantum computing is "most overhyped and underestimated", its best result is not "proper evidence of quantum advantage", and fault tolerance is distant.

**Verdict: no quantum hardware, library or service.** Every problem of our size is solved exactly by ordinary code in milliseconds.

### 8.2 Tenet ledger

| # | Where | What the book establishes | What it means here |
|---|---|---|---|
| T53 | 3.3 | Choosing which assets to hold, not only how much, is a combinatorial problem | We never choose a whole book; each signal is sized alone (O3) |
| T54 | Table 3.2 | The optimiser picks 24 of 48 assets with Sharpe 4.7, against 3.8 for the best 24 taken singly | In-sample only: see 8.3 |
| T55 | Ch. 4 | Weak signals can be combined by switching each on or off, with a penalty for each one used | An alternative to our combiner; tested below |
| T56 | Tables 4.6, 8.4 | Simple models tie or win: logistic regression .88, quantum network .85 | Any new model must beat the simple one |
| T57 | Table 12.2 | An unrestricted network scores 1.00 in sample and .78 outside; a heavily restricted one .85 and .86 | Report both, always |
| T58 | Chs. 5, 9 | Scenario generators should be judged against data by a distribution test | Our random-walk fallback (O10) would fail |
| T59 | 13.4 | Robust choice: assume the worst covariance within known bounds | A proper treatment of H5 |
| T60 | 13.5 | Quantum Monte Carlo error falls as 1/N rather than 1/√N | Ordinary low-discrepancy points already do this for our problems |

### 8.3 The book's claims, tested

**Selecting assets on past Sharpe ratios.** The book's own market (48 identical assets, 12 months of data), 1,500 trials, then the *following* year:

| Portfolio of 24 | Sharpe on the data used | **Sharpe the next year** (± .03) |
|---|---|---|
| Optimised | 4.63 (book 4.7) | **1.24** |
| Best 24 singly | 3.64 (book 3.8) | **1.23** |
| Any 24 | 1.17 | **1.21** |

The optimiser found nothing, because there was nothing to find. This is the clearest demonstration in the plan of why DR2 and DR3 must come first.

**Speed.** The same problem at 60 assets (without the fixed count) takes ordinary code 1.5 ms to solve with 99% confidence. Twenty assets can be checked exhaustively in under a second, our five in microseconds.

**Combining signals.** Twelve sources, three with a real IC of 0.06. The best possible combination has IC 0.104:

| Independent outcomes | Equal weights | On/off selection (T55) | Skill-weighted | **Skill-weighted with DR3's 95% rule** |
|---|---|---|---|---|
| 250 | .052 | .035 | .046 | .004 |
| 1,000 | .052 | .041 | .070 | .056 |
| 4,000 | .052 | .049 | .093 | **.099** |

- On/off selection is worse than equal weights at every size, and still keeps 1.2 sources on average when none is real. **Not adopted.**
- DR3 is right in the long run and **costs performance early**: it is the price of not trading noise.

**Scenario generation.** S&P 500, 2009–2011: the normal distribution is rejected (distance .113, p = .006; book .121, .004). A plain bootstrap (.036) is closer than either of the book's machines (.053 and .055). But neither test sees time order, so we added it, on 2005–2026:

| | Real | Independent draws | Blocks averaging 63 days |
|---|---|---|---|
| Correlation of absolute returns, 1 day / 20 days apart | .31 / .24 | 0 / 0 | .30 / .15 |
| 1-in-100 loss over 21 days | 13.9% | 12.2% | 13.7% |
| Worst drawdown | 57% | 44% | 45% |

Blocks are clearly better, yet still understate the worst drawdown.

### 8.4 The finding that matters most: breadth

The chapter on choosing from many assets raised a question the plan had only touched (O5): **how long until we could know whether we have an edge?** DR3 needs 1,526 independent outcomes to accept a source whose measured IC is 0.05, and 569 at 0.10. Measured on weekly returns, 2016–2026:

| Universe | Average correlation | Independent bets a year | Years to prove IC 0.05 | IC 0.10 |
|---|---|---|---|---|
| **Our 5 ETFs** | .44 | 91 | **16.8** | 6.3 |
| 50 large stocks | .30 | 160 | 9.5 | 3.6 |
| **50 large stocks, market hedged** | .05 | 758 | **2.0** | **0.8** |

With five ETFs the system could not learn whether it works within any useful time. This is arithmetic, not a software fault, and no model fixes it.

**Correction after Sinclair (9.4).** An IC of .05 is too hopeful for price signals: three well-known ones measured .010 to .018. The smaller the edge, the more evidence DR3 needs, so 50 names are not enough either:

| Real IC | Outcomes needed | 5 ETFs | 50 stocks, hedged | 200 stocks | 500 stocks |
|---|---|---|---|---|---|
| .015 | 12,623 | 139 years | 16.5 | **6.2** | 3.0 |
| .02 | 7,342 | 81 | 9.6 | **3.6** | 1.7 |
| .03 | 3,538 | 39 | 4.6 | **1.7** | 0.8 |
| .05 | 1,526 | 17 | 2.0 | 0.8 | 0.4 |

The last two columns *assume* a residual correlation of .02 and .01; it must be measured. Removing the sector as well as the market brought our 50 names from .033 to about zero, so this is plausible. **Consequence:** 200 names, sector hedging, and history the signal has not seen must all be used. A single weak signal still takes years to prove on live data alone.

*Limits:* the formula assumes equal correlations. The 50 names were picked by us today and all survived, which does not affect the correlation much but would flatter any return test. An IC of 0.05 is an assumption, not a forecast; see the correction above.

### 8.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **QM1** | **The universe is too small to prove or earn an edge.** | 8.4 | Live; the largest obstacle to profitability |
| **QM2** | No step chooses the whole portfolio. | O3, 8.3 | Live |
| **QM3** | The backtest has no scenario generator: only one history, or an invented one. | O10, 8.3 | Live |
| **QM4** | There is no rule for admitting a machine-learning model. | T56, T57 | Live |
| **QM5** | Correlations are point estimates. Five long positions at 13.6% volatility are 15.0% at the edge of the 95% band. | One year of data; SPY–QQQ 60-day range .90 to .99 | Live, moderate |

### 8.6 Upgrades

**Priority A**

**QMR1. Widen the universe and hedge the market** (QM1, O5)
- *Principle:* Independent evidence a year = (252/h)·m/(1 + (m − 1)ρ̄).
- *Change:* Forecast the return of about **200** liquid US stocks **relative to market and sector**; hold offsetting SPY and sector-fund positions for the net exposures. The five ETFs stay as they are.
- *Spec:* Membership by a rule fixed in advance: the largest by 60-day median dollar volume, price > $10, two years of history, reviewed quarterly, **with past membership stored** so the backtest never uses today's list. Outcome = rᵢ − βᵢ·r_SPY − γᵢ·(r_sector − β_sector·r_SPY) over 5 sessions; β from 250 days, shrunk one third towards 1, γ shrunk one third towards 1. Costs include both legs. The effective n in DR1 uses the measured ρ̄ of these residuals (floor 0). Average residual correlation above 0.15: report it, and the evidence count falls by the formula.
- *Files:* table `universe_membership`; `orchestrator.py:84`; `signal_agent.py`, `store.py`, `risk_agent.py`, backtest.
- *Accept:* Both 8.4 tables are reproduced, with the correlation of the 200 names measured instead of assumed. Net market and sector betas after hedging are within ±0.05. A dashboard line shows, per source, the outcomes so far, those needed, and the expected date.
- *Decision needed:* yes. It changes what the system trades, needs shorting on SPY, and needs a daily data feed for 200 names. Forecasts can start without any orders.

**QMR2. Choose the whole book at once** (QM2, O3; completes DR2). *Solver, covariance and rounding now come from GOR1, FPR1 and GOR4.*
- *Principle:* 3.3, with posterior means in place of past Sharpe ratios.
- *Change:* One optimisation per cycle over all candidates and current holdings; orders are the differences.
- *Spec:* maximise wᵀm − ½·(1/f)·wᵀΣw − Σcᵢ·abs(wᵢ − w⁰ᵢ), where m = DR2's posterior mean return, f the Kelly fraction (½), Σ from FPR1, c the one-way cost. Limits from the gate as constraints. m = 0 gives no new position. Solve as in GOR1. *(The first version used coordinate descent, which reaches only 37% of the best value with 100 assets once the gross limit binds.)* Shares are fractional, so only option contracts are rounded, by GOR4.
- *Files:* engine `src/risk/portfolio.rs` (new); `risk_agent.py`.
- *Accept:* One asset with no costs equals DR2's Kelly size. Two identical assets get half each. A difference smaller than its cost gives no order. With m = 0 on random data, no orders. The gate still checks every order.

**Priority B**

**QMR3. Scenario generator for the backtest** (QM3)
- *Spec:* Stationary block bootstrap (Politis and Romano), average length 63 sessions, **the same days for all assets** so that correlation survives. Accept only if, against the source data: KS p > .05 for each asset, correlation of absolute returns at lag 1 within .05, and 21-day 1% loss within 10%. Always also show the worst real drawdown, which blocks understate. Seed stored.
- *Use:* (1) shuffle signals against outcomes in 1,000 scenarios to get the strategy's luck-only distribution; (2) a range, not a point, for every backtest figure; (3) replaces the random-walk fallback of O10, which now stops with an error.
- *Files:* `backtest/scenarios.py` (new), engine for the statistics.
- *Accept:* The table in 8.3 within sampling error. A zero-skill strategy reaches 5% significance in 5% ± 1.4% of 1,000 runs.

**QMR4. Admission rule for models** (QM4)
- *Spec:* A model may record forecasts only with a stored card: in-sample and out-of-sample score, and the same for equal weights and for logistic (or linear) regression on the same purged folds. It needs an out-of-sample score above both by one standard error, and an in-sample excess below twice the baseline's. Then it starts at zero weight, like any source.
- *Files:* `agent/agency/promotion.py`, a table `model_card`.
- *Accept:* A deliberately overfitted network (T57) is refused; the baseline itself is admitted.

**QMR5. Risk under uncertain correlation** (QM5; completes the fix for H5). *The point estimate is FPR1.*
- *Spec:* ρ± = tanh(atanh ρ ± 1.96/√(n − 3)). Upper-bound variance = Σᵢⱼ wᵢwⱼσᵢσⱼ·(ρ⁺ if wᵢwⱼ > 0, else ρ⁻). It bounds the robust optimum from above, so no semidefinite solver is needed. Names without 250 shared days: ρ⁺ = 1 and ρ⁻ = 0 (no hedge credit). The gate takes the larger of this and HR2.
- *Files:* engine `src/risk/stats.rs`, `gateway.rs`.
- *Accept:* 13.6% → 15.0% for the five long positions. Never below the point estimate. Long SPY against an unknown short gets no reduction.

**Priority C**

**QMR6. Low-discrepancy simulation** (T60)
- *Spec:* If any future pricer needs simulation, use scrambled Sobol points. On Hull's call at 4,096 paths the error is .0007 against .052 for random draws, 77 times smaller. Use the engine's analytic prices whenever they exist.
- *Accept:* That comparison, as an engine test, when first used.

### 8.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Quantum annealers, circuits, cloud services | No problem of ours needs them (8.3); every result was matched by ordinary methods | A problem ordinary solvers cannot handle in the time available |
| On/off signal selection | Loses to equal weights (8.3) | Never by default |
| Boltzmann and circuit market generators | A bootstrap fits better | If a conditional generator beats QMR3 on its own tests |
| Quantum networks and kernels | Logistic regression scored higher | Never by default |
| Quantum threats to signatures | Real for wallets one day, not a trading matter | When the chains we use publish a migration |

**Limits of the book.** Its benchmarks are small, some are in-sample, and hardware timings leave out overheads. We tested its finance claims, not its physics.

---

## 9. Book 6: Sinclair, *Volatility Trading*

*Read in full. Tracker entry: week 4. Checks run on 2026-12-31.*

### 9.1 The one idea

An option trade makes money only if our volatility forecast is better than the market's, **and** the hedging, the costs and the size do not give the gain back. "A model is not a strategy, and a strategy is not a business" (p. 63).

Four parts, all needed: a forecast, an edge against the price, cheap hedging, and size consistent with a stated goal.

### 9.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T61** | Volatility from daily closes is very noisy: with 30 closes the error is ±25%. High, low and open cut the error several times over. | Ch. 2, (2.10)–(2.17) | We store closes only for volatility. SR1 |
| **T62** | A point forecast is not enough. Place it in the range volatility has actually taken at that horizon (the **volatility cone**). | Ch. 2, Table 2.7 | SR2 |
| **T63** | Implied volatility is normally above the forecast. The gap must be large *relative to its usual size* before there is an edge. | Ch. 2 | "Implied above realised" is not a signal. SR2, SR6 |
| **T64** | The term structure reveals how big a move the market expects from a scheduled event. | (3.2)–(3.4) | SR5 |
| **T65** | Hedge when the delta leaves a band, not on a timer. The band widens with cost and narrows with gamma. | Ch. 4, (4.9) | Settles BR9. SR3 |
| **T66** | Costs change the volatility at which a trade breaks even: higher for a seller, lower for a buyer. | (4.7), (4.8) | SR4 |
| **T67** | Hedged P&L equals vega × (implied − realised) only **on average**. One trade can lose while the forecast was right. | Ch. 5, (5.7) | Judge the forecast and the P&L separately. SR9 |
| **T68** | Kelly is a ceiling. If the edge is over-estimated by half, half-Kelly is really full Kelly. | Ch. 6, Table 6.1 | SR8 |
| **T69** | Set goals, success levels and drawdown limits before trading. Close a trade when its edge is gone, not at an arbitrary loss. | Ch. 6, 7 | SR8, SR9 |
| **T70** | Prices contain traces of behaviour: under-reaction (drift), over-reaction (reversal), anchoring, overconfidence. The same errors affect whoever overrides the system. | Ch. 8 | Signals: SR7. Guards on ourselves: SR11 |

### 9.3 The book's numbers, checked

| Item | Book | Ours | |
|---|---|---|---|
| Kelly example; chance to double before halving at full Kelly (Table 6.1) | .175; .667 | .175; .667 | ✓ |
| Overlap adjustment for the cone (2.35), h = 60, n = 1,006 | 1.06 | 1.066 | ✓ |
| Years for Kelly to beat cash by 10% with 95% confidence | 157 | 158 | ✓ |
| Run of 8 wins in 100 trades at 55% | 31% | 30.7% | ✓ |
| Weekly hedging of a $10,000 option (Table 4.1) | 9,791 | 9,794 | ✓ |
| Daily hedging, same table | 9,220 | 9,444 | Close; one simulation in the book |
| Hedging error, $1,000 vega, daily (5.7) | 2,615 printed | 1,666 simulated, **1,675 by the book's own formula** | **Table 5.1 does not match (5.7)**; we use the formula |
| Leland example (4.7) | 15.9% | **18.8%** | **Misprint:** the "1 +" was dropped |

### 9.4 What we tested on real prices

**Forecasting volatility.** Share of next-month variance explained, on the second half of 2005–2026, which the fit never saw:

| | Closes only (EWMA) | Range, EWMA | **Range, four horizons (HAR)** | + VIX |
|---|---|---|---|---|
| SPY | .317 | .348 | **.393** | **.463** |
| QQQ | .355 | .364 | **.399** | – |
| XLF | .156 | .194 | **.234** | – |
| XLE | .479 | .487 | **.500** | – |
| GLD | .376 | .408 | **.410** | – |
| AAPL / JPM / XOM | .191 / .128 / .571 | .177 / .188 / .564 | **.207 / .211** / .563 | – |

HAR on the daily range is best in 7 of 8 and level in the last. The overnight gap is 31–54% of variance, so it must be included.

**Hedging by band or by clock.** Short 30-day at-the-money option, 15% volatility, cost 5 bp. Figures are % of the premium:

| Rule | Cost | Risk (standard deviation) |
|---|---|---|
| Every day | 5.6 | 19.1 |
| Eight times a day | 13.4 | 8.2 |
| **Band, risk aversion 3** | **4.9** | **13.4** |
| **Band, risk aversion 10** | **5.8** | **10.9** |

At the same cost the band removes about 40% of the risk.

**Selling volatility only when it looks dear.** SPY, by how far the VIX stood above our forecast, after 2 points of cost: −0.3, −0.6, −0.4 and **+0.5** points from the cheapest to the dearest quarter. So only the dearest quarter pays. But the worst month was between −110 and −234 points **in every quarter**: being selective improves the average and does nothing for the disaster.

**Behavioural signals from prices.** 50 large US stocks, market hedged, 2011–2026:

| Signal | IC | t | Spread before costs | Verdict |
|---|---|---|---|---|
| 5-day reversal (over-reaction) | .015 | 1.8 | 13 bp per 5 days | Breaks even at 4 bp a side; .025 in the first half, .005 in the second |
| 12-month momentum (under-reaction) | .018 | 1.8 | 21 bp a month (t 0.5) | Steady in both halves, weak |
| Low volatility | .010 | 0.6 | | Nothing |
| Drift after a jump above 3 sd | | | −3 bp in 5 days | Nothing |
| Drift after a jump above 4 sd (1,467 events) | | 2.2 | **17 bp in 5 days** | Possible, close to its cost |
| Drift after a jump above 6 sd (514 events) | | 1.9 | **29 bp in 5 days, 52 in 21** | Possible, rare |

*Limits:* today's 50 largest names all survived, which flatters every figure. Seven results were examined, so a t of 2 is not proof. Drift after earnings was **not** tested: we have no reliable earnings-date source.

**What this does to the plan.** Well-known price signals have an IC near **.015–.02**, not the .05 used in 8.4. That section is corrected.

### 9.5 Tracker build: the implied-versus-realised signal

Tracker, week 4: *"Build an implied-vs-realised volatility signal endpoint."* Specified as SR2. For SPY today:

| | Volatility |
|---|---|
| Past 21 days | 19.7% |
| Two-year cone at 21 days: lowest / 25% / middle / 75% / highest | 6.3 / 10.4 / 12.8 / 16.5 / 51.3 |
| Implied, 30 days | about 16.8% |

Recent movement is in the top quarter of its range and implied is *below* it. So options on SPY are not dear today, and there is no case for selling them.

### 9.6 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **S1** | **No implied-versus-realised signal exists**, and the field called `iv_rank` is a raw volatility, not a rank. | `api/routes/market.py:266–283` | Live on screen |
| **S2** | **Paper fills ignore the option spread.** An option fills 0.05% from its reference price, plus a 0.26% fee that is a crypto rate. Real option spreads are commonly several percent of the premium. | `agent/trading/brokers.py:13–14, 49` | Live in simulated mode: paper option profits are too good |
| **S3** | **Three cost models.** The Rust one has spread and market impact; the backtest and the paper broker use fixed percentages. | `src/risk/costs.rs`, `backtest/config.py:38`, `brokers.py:13` | Live |
| **S4** | Volatility is measured from closes only. | `risk_agent.py`, `gate.py` | Live |
| **S5** | Hedging has no band derived from cost and gamma. | `hedge_agent.py`; BR9 | Live |
| **S6** | Nothing compares the edge expected at entry with the one realised, and nothing closes a trade because its edge has gone. | Search of `agent/`, `api/` | Live |
| **S7** | Sharpe, Sortino and Calmar are shown without an error band. After one year the error on a true Sharpe of 0.5 is ±1.0. | `backtest/metrics.py:10–26` | Live |
| **S8** | No record of who overrode the system, or whether it helped. | `order_approvals` holds decisions but no score | Live |

### 9.7 Upgrades

**Priority A**

**SR1. Range-based volatility forecast** (S4, T61; amends HR7 and GR3)
- *Principle:* (2.15) plus the overnight gap; the average over several horizons captures short and long memory.
- *Change:* This replaces EWMA as the main forecast. HR7's GARCH and EWMA stay as fallbacks. GR3's EWMA term is replaced by these four.
- *Spec:* Daily variance vₜ = (ln O/C₋₁)² + ½(ln H/L)² − (2 ln 2 − 1)(ln C/O)². Regress ln(mean squared close-to-close return over the next h days) on ln of the mean of v over 1, 5, 21 and 63 days, plus ln(IV²) from GR2 where it exists. Fit on expanding data, leaving out the last h days; refit monthly; add half the residual variance before exponentiating. Annualise × 252. O, H, L, C adjusted by the same factor. **Bad input:** H < max(O, C), L > min(O, C) or a price ≤ 0: drop the day and report it; more than 5% of days dropped, or under 750 days: use HR7. Days with a scheduled event (SR5) are left out of the inputs.
- *Files:* engine `src/vol/range.rs`, `src/vol/har.rs` (new); `agent/alpaca_data.py` (keep O, H, L); `risk_agent.py`.
- *Accept:* C₋₁ 100.5, O 100, H 102, L 99, C 101 gives v = 4.322e-4. On simulated prices without a gap the variance of its error is at least 5 times smaller than from closes. The table in 9.4 within .02. Never used if it scores below EWMA on that name.

**SR2. Implied-versus-realised endpoint** (S1, T62, T63; tracker build)
- *Change:* `GET /signals/vol-premium/{ticker}`, a panel on the Options page, and the same number as a forecast source at zero weight.
- *Spec:* Returns, for 10, 21, 42 and 63 sessions: past volatility; the cone (minimum, 25%, 50%, 75%, maximum over two years of overlapping windows, variance multiplied by m = 1/(1 − h/n + (h² − 1)/(3n²))); SR1's forecast with a 50% and a 90% band from its residuals; implied volatility at that maturity (GR1). **Signal** = percentile, over the past two years, of ln(implied/forecast). Also the same percentile for SPY, and the difference, since a stock is only dear if it is dearer than the market. Verdict: "dear" at 75% or above, "cheap" at 25% or below, otherwise "nothing to do". Under 250 stored days of implied volatility: show the cone only and say so. The false `iv_rank` field is removed.
- *Files:* engine `src/vol/cone.rs`; `api/routes/options.py`, `market.py`; Options page.
- *Accept:* m = 1.066 at h 60, n 1,006. SPY's cone above is reproduced. No verdict when an event falls before expiry, unless SR5 has removed it.

**SR4. One cost model everywhere, also in volatility points** (S2, S3, T66)
- *Change:* The backtest, the paper broker, the sizer and the option scorer all call Rust `costs.rs`. Options pay the quoted half-spread.
- *Spec:* Options: buy at the ask and sell at the bid, less any improvement measured on our own fills (start at none). No two-sided quote: no fill. Per-contract fee as a setting. Break-even volatility: σ̂ = σ√(1 ± (λ/σ)·√(8/(πΔt))), + when short gamma, − when long; λ is the one-way cost as a fraction and Δt the hedging interval in years. If the bracket is ≤ 0, no trade. Total cost in points = half-spread/vega + abs(σ̂ − σ). An option trade needs forecast edge > total cost + GR6's model difference.
- *Files:* engine `src/risk/costs.rs`; `brokers.py`, `backtest/fees.py`, `option_signal.py`.
- *Accept:* σ 15%, λ 5 bp: 15.62% short and 14.35% long, hedged daily; 15.28% and 14.71% weekly. A paper round trip in an option quoted 2.00–2.10 loses at least $10 a contract. The same trade costs the same in backtest, paper and sizing.

**SR7. Behavioural price signals, tested before they are trusted** (T70, 9.4)
- *Change:* Add three sources at **zero weight**, on QMR1's universe: 5-day reversal, 12-month momentum, drift after a jump.
- *Spec:* All on returns less market and sector. *Reversal:* −(5-day return)/σ₅. *Momentum:* return from day −252 to −21, divided by its volatility. *Jump:* today's return ÷ yesterday's SR1 daily volatility; if above 4 in size, score = sign × min(size, 8)/8 for 5 sessions, otherwise 0. Rank within the day; z-scores cut at ±3. **Definitions are frozen here.** The 2011–2026 history has been looked at, so it can only rule a signal out. Weight comes from shadow outcomes, or from history not used here (years before 2011 or names outside these 50, with past membership), under DR3.
- *Files:* `agent/signal_agent.py`, `agent/agency/config.py` (`UNPROVEN_SOURCES`), migration for the new sources.
- *Accept:* 9.4's table within sampling error on the same 50 names. A source needs P(IC > 0) ≥ .95 **after** SR4's costs. Weight is 0 on day one.
- *Later:* drift after earnings, once a dated, point-in-time earnings source is chosen.

**Priority B**

**SR3. Hedge by band** (S5, T65; completes BR9)
- *Spec:* Hedge only when abs(net delta − target) > B, and then only back to the **edge** of the band. Per share of underlying: B = (3/2 · e^(−rT)·λ·S·Γ²/γ)^(1/3) (Whalley-Wilmott). λ = one-way cost as a fraction, Γ = position gamma, γ = risk aversion per dollar. Set γ from the account: γ = 10/equity (half-Kelly would be 2/equity), with 3/equity and 30/equity shown beside it. Γ and B are for the whole position; per share of a position of n shares this is the same formula with γ·n. Minimum trade: one share, and at least $1 of risk removed per $1 of cost. Floor on B: a delta that would move equity by 1 bp per 1% move. The gate's delta limit still applies above the band. Zakamouline's bands are computed for comparison only.
- *Files:* engine `src/risk/hedge_band.rs` (new); `hedge_agent.py`.
- *Accept:* S 100, σ 15%, 30 days, λ 5 bp, Γ .0927, γ = 1: B = .0864; γ = 3: .0599. λ → 0 gives B → 0. The hedging table in 9.4 within simulation error, with risk below the daily rule at equal or lower cost.

**SR5. The market's expected event move** (T64; completes HR11)
- *Spec:* Two expiries after the event, T₁ < T₂, at-the-money volatilities σ₁, σ₂ from GR1: event variance σ_E² = (σ₁² − σ₂²)·T₁T₂/(T₂ − T₁); expected absolute move = √(2/π)·σ_E. Compare with the median and the range of the last 8 or more such moves of that name. Negative σ_E²: report "no event priced". Fewer than 8 past events: show, do not score. Forward volatility between the expiries is used for SR2.
- *Files:* engine `src/vol/event.rs`; `option_signal.py`; the calendar from HR11.
- *Accept:* 45% at 18 days and 35% at 46 days gives a forward volatility of 26.7%, σ_E = 8.05% and an expected move of 6.4%.

**SR6. Sell volatility only when dear, and always with wings** (T63, 9.4; replaces GR7's entry rule)
- *Spec:* Candidate only if SR2 says "dear" at 75% or above **and** the edge exceeds SR4's cost. Structure must have a known maximum loss. Size by HR3's worst case, not by expected profit: worst loss per trade ≤ 1% of equity, all short-volatility trades together ≤ 5%. No new one within 5 sessions of expiry (TDR5) or across an event.
- *Files:* `option_signal.py`, `risk_agent.py`.
- *Accept:* No card for a naked short. No card in the three cheaper quarters. A simulated repeat of October 2008, February 2018 and March 2020 costs no more than 5%.

**SR8. State the goal and what the size implies** (T68, T69)
- *Principle:* Under Kelly fraction c, wealth behaves so that P(reach B before A) = (A^(−θ) − 1)/(A^(−θ) − B^(−θ)) and P(ever fall to A) = A^θ, where θ = 2/c − 1 and wealth starts at 1.
- *Change:* A Goals panel: target, horizon, maximum tolerable drawdown. It shows the chances above for the current fraction, and again if the true edge is **half** what we believe (c doubles).
- *Spec:* c in (0, 2). Above c = 1 the screen warns that more risk lowers growth. The panel also shows the largest c that keeps the chance of ever losing the user's limit under 5% *with the edge halved*. It is not enforced unless the user switches it on, because it is strict: a 20% limit allows 7% of Kelly and a 50% limit 19%.
- *Files:* engine `src/risk/sizing.rs`; `controls.py`; Controls page.
- *Accept:* Doubling before halving: .667, .889 and .992 at full, half and quarter Kelly. Ever halving: .500, .125, .0078. Half-Kelly with half the edge equals the full-Kelly row.

**SR9. Trade journal: expected against realised** (S6, T67, T69)
- *Spec:* At entry store: the forecast and its band, the implied volatility, expected edge in dollars, costs, thesis (BR7), and the condition that ends the trade. Daily: remaining edge = current forecast against the current price. If remaining edge < cost of closing, propose closing. At exit: realised against expected, split by TDR1. **Refused and declined trades are stored too, and scored as if taken.** Scorecards show forecast error and P&L separately.
- *Files:* migration `trade_journal`; `executor.py`, `monitor.py`; Blotter.
- *Accept:* Every order has a journal row. The sum of parts equals ledger P&L within $0.01. The book's example: $1,900 vega × 11.5 points = $21,850 expected.

**SR10. Performance figures with error bands** (S7; completes O7)
- *Spec:* Sharpe with standard error √((1 + ½SR²)/n), both per period and then annualised by the true sampling frequency. Also: hit rate, average win and loss, longest losing run against the run expected by luck, drawdown depth **and duration**. Fewer than 60 observations: show the count, not the ratio. For books with options or stops, no Sharpe on its own (TDR10).
- *Files:* `backtest/metrics.py`, `api/routes/analytics.py`, engine.
- *Accept:* For a true Sharpe of .5 the band is ±1.0, ±.5 and ±.32 after 1, 4 and 10 years. A series sampled every 5 days gives the same annual Sharpe as the daily one.

**Priority C**

**SR11. Guards against our own biases** (S8, T70)
- *Spec:* (1) The approval screen asks for the user's own estimate **before** it shows the market's or the model's. (2) Every override needs a reason and is scored against what the system would have done; monthly report. (3) A run of wins or losses is shown with the chance of such a run by luck. (4) Risk limits cannot be raised within 24 hours of a loss above 2% of equity; lowering is always allowed.
- *Files:* Controls and Approvals pages, `controls.py`, `order_approvals`.
- *Accept:* 8 wins in a row in 100 trades at 55% shows 31%. A raise inside 24 hours is refused with the reason.

**SR12. Sinclair regression file:** every ✓ row in 9.3, the Leland value 18.8% with a note on the misprint, and the values above, in `tests/trading_core/test_sinclair.py`.

### 9.8 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Corrado-Su skewed pricing | Can give negative prices; GR1 does the job | Never by default |
| Intraday volatility at 15–30 minutes | Needs a paid feed; the daily range captures most of the gain | With an intraday feed |
| Hurst exponent, year-to-year persistence tests | Need years of results | After two years of live trades |
| Betting on implied correlation | Needs option chains for every index member | Large capital only |

**Limits of the book.** It gives a method, not a proven edge, and its examples predate 2008. Costs then were higher and competition lower.

---

## 10. Book 7: Taleb, *Dynamic Hedging*

*Scanned book, read through text recognition. Read: chapters 1–11 and 13–17 in their core parts, the risk-report section of 20, and modules E and F. Not read: chapters 18–23 on barriers and exotics beyond that, and the remaining modules. Tracker entry: week 5. Checks run on 2026-12-31.*

### 10.1 The one idea

The Greeks describe an infinitely small move, and no such move ever costs anybody money. **Measure risk over the moves that actually happen, with the volatility change that comes with them, and one day and one week ahead.** A book can be flat on every Greek and still be ruined.

### 10.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T71** | Delta and gamma need a stated move size, up and down separately. An average of the two hides a risk reversal. | pp. 115–121, 133–136 | TDR2 |
| **T72** | Volatility moves with price, so the real ("shadow") gamma differs from the model's. | pp. 138–142 | TDR2; gives HR9 its data |
| **T73** | Do not add vegas of different maturities. Weight them, and look at them by time bucket. | pp. 150–161 | TDR3; extends HR8 |
| **T74** | The passage of time changes the hedge ("bleed"). Test tomorrow's book, not only today's. | pp. 191–199 | TDR6 |
| **T75** | Always know the position at the extremes: count the contracts (the **lock delta**). | pp. 204–207 | TDR4 |
| **T76** | Look at a map of strikes and dates, not at a list of Greeks. | pp. 232–236 | TDR4 |
| **T77** | At expiry the hedge can jump from nothing to everything, and assignment is not known in time ("pin risk"). | pp. 196–197, 222–224 | TDR5 |
| **T78** | Liquidity is the most serious risk. Stop orders invite the move that triggers them, and fill beyond their price. | pp. 68–76 | TDR7 |
| **T79** | A stop-loss does not change the expected result. It makes small losses more frequent. | p. 67 | Agrees with T69: no arbitrary stops |
| **T80** | Track records are mostly luck. A trader without skill spends most of the year clearly up or clearly down. Do not use Sharpe ratios for options or stop-loss strategies. | pp. 64–67 | TDR10 |
| **T81** | Value at risk rests on correlations that fail when needed. It is a short-term hedging tool, not a risk system. | pp. 445–452 | TDR8; supports HR3 |
| **T82** | Binaries cannot be hedged near expiry. Price them with the skew, keep each one small and hold many. | pp. 273–291 | TDR9; completes BR4 |
| **T83** | Some price relations must hold whatever the model. Use them to test every quote. | pp. 453–458 | Extends HR4 and GR1. TDR11 |

### 10.3 The book's numbers, checked

| Item | Book | Ours | |
|---|---|---|---|
| Up and down gamma of a 110 call at 100 (Table 8.1) | 25 / 16 | 24.8 / 15.7 | ✓ all five rows tested |
| Delta bleed over 15 days (Table 11.1) | −336 | −336 | ✓ |
| Forward volatility, 90 to 180 days; Table 9.3 | 13.84%; 14.57 … 11.51 | the same | ✓ |
| Risk of a book flat in weighted vega (Table 9.7) | $21,000 a day | $21,307 | ✓ |
| 45% bettor ahead after 30 bets; after 300 small ones | 35%; 4.6% | 35.5%; 4.6% | ✓ counting a tie as ahead |
| VaR of 1, 2, 4 positions and a cross (E.2–E.4) | 153,700; 27,944; 54,868; 154,080 | within 1% | ✓ (the book uses 248 days) |
| A quoted set of correlations that cannot exist (p. 457) | one negative eigenvalue | −1.9e-5 | ✓ |
| Profit table of the "misleading delta" (Table 7.1) | −122 at 92.5, +171 at 108.5 | **+12.2, −17.1** | **Sign and scale are for the opposite position, ten times larger** |
| Worst path for a hedged option buyer (Table 16.4) | loses $440,000 on a $190,000 premium | loses **3.3 times** the premium | Lesson holds; 0.19% of $10m is $19,000, not $190,000 |

### 10.4 What we tested on real prices

**How volatility moves with price.** S&P 500 fund and VIX, 2006–2026. This is the map the book asks for in Table 8.4:

| Day's return | Days | Average change in VIX, points | 1 day in 10 is worse than |
|---|---|---|---|
| below −5% | 20 | **+11.6** | +17.0 |
| −5 to −3% | 69 | +5.7 | +9.2 |
| −3 to −2% | 127 | +3.4 | +5.5 |
| −2 to −1% | 430 | +1.8 | +3.5 |
| ±0.5% | 2,538 | −0.1 | +0.8 |
| +1 to +2% | 544 | −1.6 | −0.3 |
| +3 to +5% | 46 | −4.7 | −1.5 |

A fall of 1% adds 1.6 points; a rise of 1% removes 1.2. HR3's +25-point shock is beyond all of these for one day, which is right for a limit. *Part of each VIX move is a slide along the skew, so these figures slightly overstate the change in any one option.*

**What that does to a hedged position.** 30-day options, 15% volatility with a normal skew, per share:

| Position, delta-hedged | 5% fall, model Greeks | **5% fall, with the volatility move** |
|---|---|---|
| Short put spread 95/90 | −0.55 | **−0.82** |
| Iron condor | −0.88 | **−1.27** |
| Risk reversal, short 95 put, long 105 call | −0.45 | **−1.20** |

The usual report understates the loss by a third to nearly two thirds.

**How volatility moves by maturity.** VIX family, 2011–2026, move relative to the 3-month index:

| | 9 days | 30 days | 3 months | 6 months | 1 year |
|---|---|---|---|---|---|
| Rule √(90/days) (p. 151) | 3.16 | 1.73 | 1.00 | .71 | .50 |
| **Measured, daily** | **2.37** | **1.51** | 1.00 | **.74** | **.55** |
| Measured, 10-day | 2.08 | 1.42 | 1.00 | .76 | .55 |

The rule is good from three months out and overstates the short end for equities.

**Expiry.** For an at-the-money short option, the loss from one ordinary (one standard deviation) day, as a share of the remaining premium: 2% with 21 days left, 5% with 10, **10% with 5, 25% with 2 and 50% with 1**.

**Do prices trend or revert?** SPY's 21-day variance is .76 of what daily variance implies, QQQ .75 (z −1.3 and −1.7, not proven); at two days .90 (z −2.5). The book's claim that the daily range is always wider than theory does **not** hold here: ratios are .99 to 1.05.

**Stops.** Random profits, 200,000 months, stop at two or four daily standard deviations: the average result stays zero within error. The tight stop raises losing months from 50% to 63%, and the average exit is **29% beyond the stop** when checked once a day.

**Luck.** A trader with no skill is ahead for under one month or over eleven months of the year 37% of the time, and for between five and seven months only 11%.

### 10.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **TD1** | **No Greek P&L attribution.** The attribution tab shows signal scores. | `OrderDetailDrawer.tsx:101`, `research.py:538` | Live; tracker build |
| **TD2** | Gamma and delta are reported at a point, with volatility fixed. | `risk_book.py`, `gateway.rs` | Live |
| **TD3** | **No rule for expiry week.** Nothing in the trading core looks at days to expiry except to parse the symbol. | Search of `agent/trading/` | Live |
| **TD4** | No check on net contracts at the extremes. | Same search | Live |
| **TD5** | The order type defaults to **market** for options and hedges. | `alpaca_client.py:121`, `executor.py:37`, `hedge_agent.py:301` | Live |
| **TD6** | No limit on how long a position would take to sell. | No volume is read in `agent/trading/` | Live |
| **TD7** | Hedged pairs get full credit for a correlation that may fail. | A .97 pair has a risk of $153,000; at .80 it is **$372,000** | Live, through VaR; QMR5 covers sampling error only |

### 10.6 Upgrades

**Priority A**

**TDR1. Greek P&L in the blotter** (TD1; tracker build)
- *Principle:* Know *why* money was made: direction, movement, volatility, time or cost.
- *Change:* Daily split per position, underlying and book, in the Blotter and in SR9's journal.
- *Spec:* From yesterday's stored state to today's: delta = Δ·dS; gamma = ½Γ·dS²; vega = vega·dσ; theta = Θ·(calendar days); carry and dividends; costs; new trades (from the fill price to the close); **unexplained** = actual − the sum. Greeks from the start of the day, σ from GR1 at that strike. When abs(dS) > 2% or abs(dσ) > 3 points, also show the exact split by full repricing (time, then price, then volatility, averaged over the six possible orders), which leaves nothing unexplained. Alert if unexplained > 10% of the day's gross P&L and > $50, on a day without a large move. Any missing mark: the row says "not available", never zero.
- *Files:* engine `src/risk/attribution.rs`; migration `position_marks` and `greek_pnl`; `monitor.py`; `api/routes/trading.py`; Blotter tab.
- *Accept:* S = K = 100, 30 days, σ 20%, r 0, one day. *Small move* (+2, −1 point): delta 1.0229, gamma .1391, vega −.1143, theta −.0381; actual 1.0163, unexplained .0068. *Large move* (−10, +15 points): the four terms give +.0399, the actual is −1.6037. The full repricing split must be shown here. Parts always sum to ledger P&L within $0.01. Ships with a Postgres test.

**TDR2. Up and down Greeks, with the volatility move** (TD2, T71, T72; completes HR9)
- *Spec:* For moves of ±1 and ±2 daily standard deviations (SR1): up-gamma = [Δ(S + h, σ + dσ(h)) − Δ(S, σ)]/h, and the same downwards, in shares per $1; plus hedged P&L at each move. dσ(h) per 1% move from a table per underlying fitted on 5 years, separately for falls and rises; SPY: +1.6 and −1.2 points at 30 days, scaled to other maturities by TDR3's weights. Single stocks without enough option history use SPY's figures × (their volatility/SPY's). Report the plain figure beside it. **The gate's gamma limit uses the worse side.**
- *Files:* engine `src/risk/shadow.rs` (new), `gateway.rs`; Risk page.
- *Accept:* Table 8.1 at five prices with dσ = 0. The table in 10.4 within .02. A risk reversal is flagged because its two gammas have opposite signs.

**TDR3. Vega by time bucket** (T73; extends HR8)
- *Spec:* Buckets 0–30, 30–60, 60–90, 90–180, 180–365 days and beyond. An option's vega spreads over buckets in proportion to time. Weights: measured per underlying where 2 years of GR1 surfaces exist; until then 2.4, 1.5, 1.0, .74, .55 at 9, 30, 91, 182 and 365 days, linear in ln(days), flat outside. The gate uses the larger of this and HR8's weighted vega. Bucket risk = √(xᵀRx), with x = vega × daily volatility move, R from history; if R has a negative eigenvalue, clip it and rescale.
- *Files:* engine `src/risk/gateway.rs`, `src/vol/`; Risk page.
- *Accept:* Table 9.7's book: weighted vega about 0 ($1,340), yet a risk of $21,300 a day. Table 9.3 forward volatilities to .01.

**TDR4. Position map and lock delta** (TD4, T75, T76)
- *Spec:* Per underlying: *up* = shares + Σ call contracts × 100; *down* = shares − Σ put contracts × 100 (signed, for all options). Shown with the dollar loss at −50% and +100%. Heat map: strikes in standard deviations (−4 to +4) by expiry, net contracts per cell; the same map one day and one week ahead, without the options that will have expired. **Gate: an order that makes *up* negative (net short calls) is refused** unless the user has turned on uncovered calls; and the loss at −50% must fit HR3's limit for single stocks.
- *Files:* engine `src/risk/topography.rs`; `gateway.rs`; Risk page.
- *Accept:* Covered call: up 0, down +100. Strangle: up −100, down +100. One-by-two ratio: up −100, down 0 (pp. 205–207).

**TDR5. Expiry-week rule** (TD3, T77; completes HR6)
- *Spec:* (1) No new short option with fewer than 5 sessions to expiry. (2) From 5 sessions, a daily alert with the loss from a one-standard-deviation day as a share of the remaining premium. (3) A short option whose strike is within 1 daily standard deviation of the price at 15:00 New York on the session before expiry: propose closing it, both legs of a spread together. (4) On expiry day nothing short may be left open within 2%. (5) After expiry, reconciliation waits for the assignment notice; until then the shares are shown as "possible" and new risk in that name is refused.
- *Files:* `agent/trading/monitor.py`, `executor.py`, `external.py`, `reconcile.py`.
- *Accept:* The ratios in 10.4 (.10 at 5 days, .25 at 2, .50 at 1). A spread at 99.9 against a 100 strike the day before expiry produces a proposal. Ships with a Postgres test.

**TDR7. Liquidity limits and order types** (TD5, TD6, T78, T79)
- *Spec:* (1) *Days to exit* = quantity/(10% of 20-day median daily volume); refuse above 1 day per name. Options: also ≤ 5% of the strike's open interest and quoted spread ≤ 10% of the midpoint. (2) Stress exit cost in HR3 = three times SR4's cost. (3) **No market orders for options.** Start with a limit at the midpoint, move to the far side in at most 4 steps over 2 minutes, then stop and ask. (4) Hedges: resting limit orders when long gamma; marketable limit within 10 bp when short gamma. (5) No resting stop orders at the broker; exits are our own rules on the monitor cycle, with the expected overshoot shown. (6) No volume or open interest: treated as zero.
- *Files:* `executor.py`, `packages.py`, `hedge_agent.py`, `alpaca_client.py`; engine gateway.
- *Accept:* An option market order from any entry point becomes a limit order or is refused. An order for 20% of daily volume is refused. Risk-reducing orders are never blocked by (1).

**Priority B**

**TDR6. Stability tests** (T74)
- *Spec:* Run HR3's grid today, in 1 day, in 5 sessions and the day after the next expiry, all delta-hedged today only. Then the volatility test: shift volatility ±5 points and see whether delta changes by more than the hedge band; and the far test: +50 points, to see whether vega changes sign. The gate uses the worst of today and 1 day; the others are shown with a flag.
- *Files:* engine `src/risk/scenario.rs`; Risk page.
- *Accept:* Table 11.1: net delta 0 → −103 → −217 → −336 after 5, 10 and 15 days (with −20 on the first). Long 1 × 110 call, short 3 × 130 calls passes at low volatility and is flagged by the far test (p. 201).

**TDR8. Correlations that fail** (TD7, T81; extends QMR5). *Still needed after FPR1: shrinkage corrects noise, not a break in the relation.*
- *Spec:* Besides VaR, two stresses with volatilities × 1.5: all correlations between holdings of the same sign move halfway to 1, and every *hedging* pair (opposite signs) falls to the lowest 60-day correlation seen in 5 years, or .5 without history. Charge the larger against HR3's limit. On screen VaR carries its error band and the words "on an ordinary day".
- *Files:* engine `src/risk/stats.rs`, `scenario.rs`.
- *Accept:* The .97 pair: $153,000 → $266,000 at .90, $372,000 at .80, $584,000 at .50, before the 1.5. A single long position changes only by 1.5.

**TDR9. Event contracts: many and small** (T82; completes BR4 and GR4)
- *Spec:* No delta hedging of binaries. Stake per contract ≤ 0.25% of equity; all contracts on one underlying and window together ≤ 1%; at least 20 independent windows a month or the source stays off. Closing window: no new contract in the last 20% of its life while the strike is within one remaining standard deviation. When the same UP/DOWN pair can be bought for less than e^(−rT) after fees, that is an arbitrage under BR7.
- *Files:* `agent/dreamdex_agent.py`, `gate.py`.
- *Accept:* 300 bets of a tenth of the size at a 45% win rate are ahead 4.6% of the time against 35.5% for 30: the simulator reproduces both, so the policy is only ever applied to a *positive* measured edge.

**TDR10. Luck bands on every track record** (T80; extends SR10 and promotion)
- *Spec:* Beside each equity curve, the 5–95% range of 1,000 QMR3 scenarios with the same trades and no skill. Share of time in profit is shown against the arcsine law. For strategies with options or stops: show skewness, worst day and the ratio of worst loss to average gain in place of a lone Sharpe ratio, and require 250 observations for promotion.
- *Files:* `api/routes/analytics.py`, `agent/agency/promotion.py`, Performance page.
- *Accept:* A zero-skill strategy lies inside its band 90% ± 2% of the time. The arcsine share is 37%, and 11% for the middle two months.

**Priority C**

**TDR11. Quote ranking tests** (T83; extends HR4)
- *Spec:* On **executable** prices (buy at ask, sell at bid): calls fall and puts rise with strike; vertical spreads cost no more than the strike gap; butterflies ≥ 0; for calls without dividends, longer is never cheaper; a straddle is worth at least any strangle inside it in expiry. A failure marks both quotes "do not use". It is **not** treated as an arbitrage until it survives 3 refreshes, SR4's costs and early exercise. Correlation matrices with a negative eigenvalue are refused.
- *Files:* engine `src/vol/quote_checks.rs`; `quotes.py`.
- *Accept:* Each rule catches one planted error and passes the stored SPY chain. The p. 457 matrix is refused.

**TDR12. Taleb regression file:** every ✓ row in 10.3 in `tests/trading_core/test_taleb_hedging.py`, with both corrected examples and why they differ.

### 10.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Barrier, lookback, Asian and compound options | Not traded | Never by default |
| Defending or triggering stops, "reverse slippage" | **Market manipulation.** Read only to protect ourselves from it | Never |
| "Bigger bets when the edge is negative" (p. 66) | With no edge the right size is zero | Never |
| GARCH is inferior to a trader's judgement (p. 103) | On our data implied volatility does beat EWMA, but together with SR1 it does best (.463) | – |
| Hedging frequency from range against close | No bias in our names (10.4) | If a name shows one |
| Shrinking VaR because prices revert | Not proven (z −1.3), and it would lower a check | Never without proof |

**Limits of the book.** It dates from 1997, with currency and pit examples. It distrusts models more than it measures them; where we could measure, we did. Its tail arguments are made rigorous in the author's later book (section 11).

---

## 11. Book 8: Taleb, *Statistical Consequences of Fat Tails*

*Read: chapters 1, 3, 6, 8–11 and 25 in their core parts; parts of 4, 15, 17, 19, 23 and 24; appendices D and E. Not read: chapters 5, 7, 12–14, 16, 18 and 20–22, and the other appendices. Tracker entry: week 6. Checks run on 2026-12-31.*

### 11.1 The one idea

In markets a few days carry most of the information about risk. An average, a volatility or a track record that has not yet met its worst day **looks better than it is**, and always in the same direction for anyone who sells insurance. So: correct for the tail that has not been seen, and arrange positions so that being wrong about it is survivable.

### 11.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T84** | The sample mean of a fat-tailed quantity settles far more slowly than the textbook rate, so more data is needed. | ch. 8 | TFR4 |
| **T85** | Fit the tail, then compute the mean from the fit ("plug-in" or shadow mean). It beats the sample mean. | ch. 9, 15, app. D | TFR4 |
| **T86** | One observation can make up most of a fourth moment. Kurtosis is then not a usable number. | pp. 51, 201 | TFR6 |
| **T87** | Beyond a large loss K, the expected loss is a fixed multiple of K, α/(α − 1), not K itself. | ch. 3, 11 | Report expected shortfall beside VaR: TFR1 |
| **T88** | One "ten sigma" day is evidence against the normal model, not bad luck. | p. 55 | TFR2 |
| **T89** | Being right often and making money are different things. Score profit, not hits. | pp. 60, ch. 11 | Agrees with DR2 |
| **T90** | Uncertainty about volatility itself fattens the tail. | ch. 17 | TFR3 |
| **T91** | A p-value is itself very random. | ch. 19 | TFR4 |
| **T92** | Far out-of-the-money options follow a power law. Price them from one liquid tail strike. | ch. 23 | TFR7 |
| **T93** | Limit the worst loss by construction and leave the rest free. That limit needs no model. | ch. 25 | TFR5 |

### 11.3 The book's numbers, checked

| Item | Book | Ours | |
|---|---|---|---|
| Ten sigma under Student-t with 2 degrees | 1 in 203 | 1 in 203 | ✓ |
| Kappa, Student-t 3, one step; to 30 | .29; .191 | .290; .191 | ✓ |
| Kappa, Student-t 4, one step | .209 | .209 | ✓ |
| Share of S&P 500's fourth moment from one day | .79 (56 years) | .83 (1985 to August 2008) | ✓ same fact |
| The same for 10,000 normal draws | .008 ± .0028 | .009 ± .0029 | ✓ |
| Expected p-value .11: how often one test shows below .05; .01 | 53%; 25% | 54%; 28% | ✓ |
| Put price ratio, formula 23.7 | – | equal to direct integration | ✓ |
| VaR and shortfall fix a normal's mean and spread (25.1) | – | both recovered to 1e-15 | ✓ |
| Student-t 3 observations that match 30 normal ones | 120 | **44** | **The book's rule uses the one-step kappa. Computed directly, the average error is equal at 44** |
| Multiple beyond K | printed as α/(1 − α) | α/(α − 1) | **Sign misprint** |
| Normal ten-sigma odds | "1 in 1.31 × 10⁻²³" | 1 in 1.31 × 10²³ | **Exponent sign misprint** |

### 11.4 What we tested on real prices

**How fat are our tails?** Tail index α from the worst 2% of days (Hill estimator); smaller is fatter, and below 4 the fourth moment does not exist:

| | SPY | QQQ | IWM | GLD | TLT | AAPL | JPM | XOM | Median of all names |
|---|---|---|---|---|---|---|---|---|---|
| Falls | 3.0 | 3.5 | 3.1 | 3.3 | 4.3 | 3.3 | 2.8 | 3.2 | **3.0** |
| Rises | 2.8 | 2.8 | 3.2 | 4.0 | 3.6 | 3.4 | 2.6 | 3.3 | – |

Standard errors are .2 to .4. Part of the fatness is only volatility changing over time. After scaling by volatility, SPY's best Student-t rises from 2.8 to 5.8 degrees, and shuffling the days makes its 21-day kurtosis fall to .6 where the real sequence keeps 2.6. **So follow volatility first, then allow for the tail that remains.**

**Tracker build: Student-t VaR with an expected-shortfall backtest.** One-day 99% VaR and 97.5% expected shortfall (ES). LR limits are 3.84. "Cluster" tests whether one break makes the next more likely. "ES ratio" is the average loss on break days over the ES forecast; it should be 1.

| SPY, 5,032 days | Average VaR | Broken | Coverage LR | Cluster LR | Worst 250 days | ES ratio |
|---|---|---|---|---|---|---|
| Gate today | 3.28% | 1.57% | **14.1 fails** | **17.5 fails** | 12 | 1.12 |
| Student-t, fixed volatility | 3.27% | 2.09% | **45.7 fails** | **23.1 fails** | 23 | 1.06 |
| Student-t, EWMA volatility | 2.87% | 1.53% | **12.3 fails** | **4.3 fails** | 8 | 1.06 |
| Extreme-value tail, EWMA volatility | 3.30% | .95% | .1 | **10.8 fails** | 6 | **1.00** |
| HR2: scaled simulation | 3.38% | .97% | .0 | **10.5 fails** | 7 | 1.05 |
| **HR2 with a faster filter that counts falls 4×** | **3.39%** | **1.05%** | **.1** | **.3** | **5** | **1.03** |

1. **The Student-t from the tracker is not good enough for the gate.** It also fails on QQQ (LR 5.7) and passes only on the five-ETF book (1.2). It is symmetric, and equity falls are not.
2. **The clustering left open in 6.6 is fixed by the volatility filter, not by the distribution.** Volatility must react faster (.90 in place of .94) and rise more after falls. This costs no extra VaR on SPY.
3. *Checked on names that were not used to choose it:*

| | Coverage failed | Clustering failed, old filter | Clustering failed, new filter |
|---|---|---|---|
| 13 other funds | 0 | 5 | **1** |
| 63 stocks | 0 | 5 | **0** |

On an equal-weight book of the stocks the cluster LR falls from 22.4 to 5.1: much better, still a fail. The tests scaled each series as a whole; scaling name by name inside a book is part of TFR1's acceptance.

**How strong is one year of testing?** Weak. With 250 days, the ES test catches a true Student-t 5 only 16% of the time, and volatility understated by 20% in 77%. A pass is not proof.

**Selling insurance looks better than it is.** Monthly variance selling on the S&P 500, 1990–2026, earned .30 per unit of premium (443 months), with a worst month of **−5.99**. With the loss tail fitted, the mean is .19 to .29 depending on the threshold. The past three years' Sharpe ratio said nothing about the next year's worst month (rank correlation .04).

A simulated premium seller with **no edge** is wrongly approved this often, at a nominal 5%:

| Tail index 2.5 | t-test | Probabilistic Sharpe ratio (PSR) | PSR with one extra tail loss added |
|---|---|---|---|
| 60 trades | **14.0%** | 2.3% | 0.0% |
| 250 trades | **10.2%** | 5.7% | 2.7% |

The price of the extra loss: a real edge is found 24% of the time rather than 34%. Plain direction forecasts are not affected (5.0 to 5.4%), so DR3 stands as written.

**What the market charges for the tail.** SPY puts, last trades on 2026-12-30 (*indicative: the market was shut and there were no quotes*). From the put at 90% of spot, the implied α is **2.0 to 2.6** from 29 to 90 days. Our measured 3.0 would underprice the puts at 75–85% by 14 to 39%. Deep puts are dear against history. That is the premium in GR7 and SR6, not a new reason to sell them.

### 11.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **TF1** | Expected shortfall is computed in the gate and **only printed in the message**; no limit reads it. | `gateway.rs`, VaR block | Live |
| **TF2** | HR2's filter leaves breaks clustered. | 10.5 on SPY, 10.4 on the ETF book | Fixed in this plan |
| **TF3** | The strategy breaker uses a normal t-test. For sources with rare large losses, its error rates are wrong in the dangerous direction. | `monitor.py`; table above | Live once SR6 trades |
| **TF4** | No tail index, extreme-value fit, Student-t VaR or VaR scoring exists in the engine. **O14 was wrong to list a Student-t VaR.** | Search of `psychic-invention` | Corrected in O14 |

### 11.6 Upgrades

**Priority A**

**TFR1. Better filter, and expected shortfall in the limit** (TF1, TF2, T87; amends HR2)
- *Principle:* VaR says where the bad days start, ES how bad they are.
- *Spec:* σ² ← .90·σ² + .10·g·r², with g = 1.6 for a fall and .4 for a rise, r the name's own daily return, started from the first 50 days. 500 sessions, minimum 250. VaR₉₉ and ES₉₇.₅ = the mean of the ⌈.025·n⌉ worst scaled losses (13 of 500). **The gate charges the largest of today's rule, VaR₉₉ and ES₉₇.₅ against the existing limit, which does not change.** σ = 0, or a missing or non-finite return: refuse the name's history.
- *Files:* engine `src/risk/stats.rs`, `gateway.rs`; `gate.py`.
- *Accept:* The SPY row above within .05 points. Clustering fails on at most 1 of the 13 funds. The ETF book is repeated with name-by-name scaling and with the whole book scaled; the one with fewer clustered breaks is built. ES ≥ VaR at the same confidence, always. For normal returns, ES₉₇.₅ = 2.338σ against VaR₉₉ = 2.326σ.

**TFR2. Score both numbers every day** (T88; completes HR2)
- *Spec:* Store each day's forecast and result for the book actually held. Kupiec LR for coverage; Christoffersen LR for independence, from the counts of break/no-break pairs (a zero count contributes 0·ln 0 = 0); for ES, Acerbi and Szekely: Z₂ = 1 − Σ(Lₜ·1[Lₜ > VaRₜ]/ESₜ)/(n·p). Critical value −.70 at 5% for 250 days. **Actions:** 6 breaks of VaR₉₉ in 250 days (4% chance if the model is right): alert. 10 breaks (.03%), or Z₂ below −1.9: charge × 1.5 until reviewed by a person. Good scores never lower the charge. Fewer than 250 days: "not enough history", never "passed".
- *Files:* engine `src/risk/backtest.rs` (new); `monitor.py`; migration `risk_forecasts`; Risk page.
- *Accept:* On simulated correct forecasts each test rejects 5% ± 1%. SPY: 14.1 for today's gate. Z₂ critical values −.70 (5%) and −1.9 (.01%). Ships with a Postgres test.

**TFR4. Evidence for strategies with rare large losses** (TF3, T84, T85, T91; extends TDR10)
- *Applies to:* any source that sells options, or whose worst loss is over 5 times its average gain.
- *Spec:* (1) Use PSR, not the t-test, in promotion and in the breaker. (2) Before computing it, add one loss that has not happened: x₉₅ = L·.05^(−1/α̂), with L the tail threshold (the median loss on real data) and α̂ = (k + 10)/(Σ ln(xᵢ/L) + 10/3) over the k losses above L, never below 1.2. (3) 250 trades at least (TDR10). (4) Expected profit used for sizing = the plug-in mean: P(loss > u)·(u + β/(1 − ξ)) for the tail, with ξ, β from a generalised Pareto fit above the median loss; ξ ≥ 1: no trade. (5) One pass is not enough: promotion needs a second pass on trades made after the first.
- *Files:* engine `src/alpha/`, `src/risk/breakers.rs`; `promotion.py`, `monitor.py`.
- *Accept:* The false-approval table within 1 point, with L set to the simulation's known threshold; then repeated with the median loss, where false approvals must stay under 5%. Variance selling, 1990–2026: mean .30 becomes .25 ± .05. Results for direction-only sources do not change.

**Priority B**

**TFR3. Student-t simulation for option books** (T90; tracker build)
- *Use:* a second opinion where volatility itself moves, not the main VaR.
- *Spec:* Joint draws of price and volatility moves: Z = √(ν/χ²_ν)·√((ν − 2)/ν)·L·ε, with ν = 4, L from the correlation of returns and volatility changes (SPY −.75 to start, then TDR2's data), 100,000 paths, stored seed, every option repriced in full one day ahead. Report VaR₉₉ and ES₉₇.₅ with their standard errors. ν ≤ 2 is an error. The larger of this and TFR1 is charged for books that hold options.
- *Files:* engine `src/risk/simulation.rs` (new).
- *Accept:* One asset with daily volatility 1.2% and ν = 4: VaR₉₉ 3.179%, ES₉₉ 4.430% (closed form), standard errors .9% and 1.3% of the value. Hedged short 30-day straddle at 100, σ 20%, daily volatility move 1.2 points: normal 0.98, **Student-t 1.37**, ES₉₇.₅ **1.61**; price moves alone give 1.18.

**TFR5. The largest possible loss, without a model** (T93)
- *Spec:* For the whole book: long shares go to 0, defined-risk options lose their maximum, short shares rise by 100%, no offsets between underlyings. Shown as a share of equity beside VaR. **Gate:** the option part may not exceed 10% of equity, and every option package must have a finite maximum loss or be covered by shares held. An owner setting, default as stated.
- *Files:* engine `src/risk/topography.rs` (with TDR4), `gateway.rs`; Risk page.
- *Accept:* An iron condor 90/95/105/110 for a 1.50 credit: 3.50 × 100 per contract. A naked call is refused. The figure does not move when volatility inputs change.

**TFR6. Tail panel** (T86)
- *Spec:* Per holding and for the book: tail index with its standard error (Hill, worst 2%, at least 40 points), the share of the fourth moment from the largest day, ES/VaR, and P&L with and without the best and worst five days. Kurtosis is no longer shown alone. Fewer than 40 tail points: use the pooled α = 3 and say so.
- *Files:* engine `src/risk/tails.rs` (new); Risk and Performance pages.
- *Accept:* The table in 11.4 within .05. 10,000 normal draws give a share of .009.

**Priority C**

**TFR7. Deep strikes without quotes** (T92; extends GR1)
- *Spec:* Below the last strike with a usable quote, with k = 1 − K/S: P(K₂)/P(K₁) = h(K₂)/h(K₁), h(K) = (k^(1−α) − 1)·α/(α − 1) − k·(k^(−α) − 1). α fitted per expiry on the last three usable strikes, kept between 1.5 and 6. Used to value and to stress held positions only, **never as a trading signal**. The higher of this and the GR1 wing is used for short positions.
- *Files:* engine `src/vol/tail.rs` (new).
- *Accept:* Put prices ratio 80 to 90 at α = 3: .2305. Refit on real quotes with the market open; implied α for SPY near 2.0–2.6.

**TFR8. Fat-tails regression file:** every ✓ row in 11.3 in `tests/trading_core/test_fat_tails.py`, plus the three corrected ones and why they differ.

### 11.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| "Do not use VaR at all" | A scored VaR passes on our data. It is one limit among several, beside HR3 and TFR5 | If TFR2 turns red |
| Buying far puts as a standing hedge | They cost more than history justifies (11.4) and lose steadily | If SR2 shows them cheap |
| Extreme-value fit as the main VaR | Same coverage as simulation, more parameters. Slightly better ES (1.00) | If ES ratio stays above 1.1 |
| Maximum-entropy portfolio (ch. 25) | Needs our views as exact constraints | Never by default |

**Limits of the book.** It is sharper on what is wrong than on what to do. Its rule for how much data is needed overstates the case in the one example we recomputed (120 against 44). Its warning against covariance is tested in section 13: for ordinary portfolios covariance still works, when shrunk.

---

## 12. Book 9: Guenin, Könemann & Tunçel, *A Gentle Introduction to Optimization*

*Read: formulations, duality (4.2, 4.3, 5.2), branch and bound (6.3) and nonlinear problems (7.1, 7.2 in part, 7.5.3, 7.6). Not studied in detail: the simplex method, graph algorithms, cutting planes and nonconvex theory. Tracker entry: week 6. Checks run on 2026-12-31.*

### 12.1 The one idea

An optimiser's answer should come with **proof that nothing better exists**. For convex problems the proof is cheap: a second set of numbers, the dual prices. They also say what each limit costs. An answer without that proof is only a suggestion.

### 12.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T94** | State the variables, the objective and the constraints first. Many problems then have a standard form. | ch. 1 | GOR1 |
| **T95** | A feasible dual solution bounds how good any answer can be; at the optimum the two meet. | Theorems 4.1, 4.3 | The certificate in GOR1 |
| **T96** | A limit that is not reached has price zero. A limit with a price is reached. | Theorems 4.5, 4.6 | GOR5 |
| **T97** | The dual price is the value of relaxing a limit by one unit. | 5.2 | GOR5 |
| **T98** | Rounding a fractional answer can miss the best whole one. Branch and bound finds it. | 6.3 | GOR4 |
| **T99** | For convex problems with an interior point, the KKT conditions are necessary and sufficient. | Theorem 7.9 | Test for every optimiser we use |
| **T100** | Without convexity, a solver finds a local answer only. | 7.1, 7.7 | GOR2 |

### 12.3 The book's numbers, checked

| Item | Book | Ours | |
|---|---|---|---|
| Tie factory, fractional | 2.8, 1.8 → 258 | the same; prices 28 and 2 | ✓ |
| Tie factory, whole ties | 4, 0 → 240 | the same | ✓ |
| Portfolio exercise ($500, return ≥ $50, least variance) | no answer printed | $78.54, $259.96, $161.50; risk $122.41 | The return limit is idle: this portfolio earns $54.57 |
| The same with return ≥ $60 | – | $58.19, $376.73, $65.09; risk $132.72 | Limit price 968 |

**The ties example corrects this plan.** QMR2 said to search the whole numbers just below and above the fractional answer. Here those give at most 230; the best is 240, and it is not among them.

### 12.4 Our optimisers, tested

**Tracker build: Kelly and mean-variance in standard form, checked with cvxpy.** 20 large US stocks, one year of daily returns, and 48 dates since 1989 for the averages:

| Function in `quant_engine` | What it should give | What it gives |
|---|---|---|
| `gmv_portfolio`, long only | Least risk | **3.5% more risk than necessary on average, 14.8% at worst.** It solves without the limit, then sets negatives to zero |
| `tangency_portfolio`, long only | Best Sharpe ratio | **85% of the best (median).** On 15% of dates the sum changes sign, and it picks the *wrong* side |
| `risk_parity_erc` | Equal risk from each (5% each) | **0% to 18%.** It converges to the least-risk portfolio. Two assets at 10% and 20% volatility: 50/50, should be 67/33 |
| `risk_parity_rrp` | A portfolio | **Always an error:** the problem is not convex as written |
| `hrp_weights` | Five identical, unrelated assets: 20% each | **7, 7, 27, 30, 30%** |
| `optimize_mvo` | Correct | ✓ meets KKT to 1e-15 |
| `kelly_single`, `kelly_multi_asset` | Correct | ✓ 0.0833 for a 45% chance at 1.5 to 1 |

GraphAlpha does not call these yet (O14), so nothing traded on them. The engine's own web app does call them.

**The Optimise page is live and wrong in two ways.** It joins return series by counting back from the last row, not by date. Stocks and crypto have different calendars, so their returns are mismatched:

| Correlation with Bitcoin since 2023 | As the page computes it | By date |
|---|---|---|
| SPY | **−.01** | **.35** |
| NVDA | .03 | .25 |

It makes Bitcoin look like a perfect diversifier. The page also shows the Sharpe ratio on the data it was fitted to. Repeating its method each quarter on five ETFs (19 years, weights up to 40%): **promised .91, delivered .54**; equal weights gave .42, and the difference is not significant (t = .65).

**Our own QMR2 solver would have failed.** Coordinate descent is exact while no shared limit binds (it matches cvxpy to 1e-9). Once the gross limit binds it stops at a corner:

| Assets, gross limit 1.0 | 20 | 100 |
|---|---|---|
| Share of the best achievable value | 76% | **37%** |

The interior-point method in GOR1 finds the optimum in every case.

**Is mean/variance Kelly good enough?** For the S&P 500 since 1985, yes: 2.33 times equity against 2.25 for true log growth. Adding a single −30% day lowers growth at half-Kelly from 6.7% to 5.6% a year, and at full Kelly from 8.7% to 5.9%. For options the approximation has no basis, because the payoff is bent and the loss can be the whole stake.

### 12.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **GO1** | **The Optimise page mismatches dates** across calendars. | `api/routes/analytics.py`, `aligned`; −.01 against .35 | Live |
| **GO2** | The page shows in-sample results as if expected, and does not check that the solver succeeded except on the frontier. | Same function; .91 against .54 | Live |
| **GO3** | The page computes portfolio numbers in Python. | Breaks "Rust holds every number" | Live |
| **GO4** | Five engine optimisers do not solve the problem they name. | Table above | Latent here; live in the engine's own app |
| **GO5** | QMR2's solver and rounding rule were wrong. | Two tests above | Fixed in this plan |

### 12.6 Upgrades

**Priority A**

**GOR2. Correct the Optimise page** (GO1–GO3)
- *Spec:* Join by calendar date and keep only days when every asset has a price; at least 250 shared days, else refuse with the names. Annualise by the observed number of shared days a year. Until GOR1 exists the results carry the label "on past data, not a forecast". Beside each: the result of the same method on the following quarters, and equal weights. A solver that reports failure returns an error, never weights. After GOR1 the page calls the engine and the Python code is deleted.
- *Files:* `api/routes/analytics.py`, `AnalyticsPanel.tsx`.
- *Accept:* SPY and Bitcoin since 2023: .35 ± .01. A target return above the largest mean gives an error, not a missing point.

**GOR1. The whole-book problem in standard form, with proof** (GO5, T94, T95, T99; **replaces QMR2's solver**)
- *Spec:* Variables: buys b, sells s, longs p, shorts q, all ≥ 0 (n each), and w = p − q = w⁰ + b − s. Maximise mᵀw − ½(1/f)·‖Lᵀw‖² − cᵀ(b + s), with Σ = LLᵀ from FPR1. Constraints: Σ(p + q) ≤ gross limit; p + q ≤ limit per name; z·‖Lᵀw‖ ≤ VaR limit (daily, z = 2.326); FPR2's factor limits. This is a second-order cone problem. Solver: the Rust crate `clarabel` (interior point; the same solver cvxpy uses), version and licence confirmed when it is added. Limit 200 iterations.
- *Proof:* accept only if status is "solved", duality gap ≤ 1e-7 of the value, and constraint and KKT errors ≤ 1e-7. Otherwise **no new positions this cycle**; reductions remain allowed. Inputs, weights, dual prices and gap are stored, so the decision replays.
- *If current holdings already break a limit:* first solve for the smallest trade that restores it, with no new positions.
- *Files:* engine `src/risk/portfolio.rs`, `Cargo.toml`; `risk_agent.py`.
- *Accept:* QMR2's acceptance tests, and: agreement with cvxpy to 1e-6 on 50 random problems of 5, 20, 50 and 200 assets; dual prices equal to finite differences to 1e-4 (reference run, 200 assets: gross price .0531 both ways); the portfolio exercise; under 3 seconds for 200 assets. The gate still checks each order, with simulation VaR in place of z.

**Priority B**

**GOR3. Kelly for options by scenarios** (T94)
- *Spec:* Maximise Σⱼ πⱼ·ln(1 + Σᵢ wᵢ·Rᵢⱼ) over scenarios j, with Rᵢⱼ the profit per dollar at risk including costs; then multiply w by f = ½. Concave, so GOR1's proof applies. Scenarios: 1,000 from QMR3, moved to have DR2's posterior mean, **plus** HR3's worst cell with probability 1/500. Refuse if 1 + wᵀR ≤ 0 in any scenario. No positive expected value: w = 0.
- *Files:* engine `src/risk/portfolio.rs`.
- *Accept:* 45% chance at 1.5 to 1: .0833 before f. S&P 500 since 1985: 2.25 ± .05. Small, nearly symmetric returns agree with GOR1 within 3%.

**GOR4. Whole contracts by branch and bound** (T98; replaces QMR2's rounding)
- *Spec:* Solve GOR1; while an option count is fractional, split into "≤ floor" and "≥ ceiling" and solve both, dropping any branch whose bound is no better than the best whole answer. At most 500 problems; then use the best whole answer found and store the remaining gap. Zero contracts is always allowed. Fallback: round towards zero.
- *Accept:* Ties: 240 at (4, 0), not 230. Never worse than rounding towards zero.

**GOR5. What each limit costs** (T96, T97)
- *Spec:* Beside each limit on the Risk page: its dual price as expected profit per year for a 10% looser limit, and zero when it is idle. Text: "information only". **No code may loosen a limit from it.** A limit with the highest price for 20 sessions is raised with the owner.
- *Files:* Risk page; `api/routes/trading.py`.
- *Accept:* Idle limits show 0. Price × a 1% change predicts the re-solved value within 5%.

**Priority C**

**GOR6. Repair or delete the engine's optimisers** (GO4, O14)
- *Spec:* `gmv_portfolio` and `tangency_portfolio` with `long_only`: solve with the limit (tangency: minimise yᵀΣy with (μ − r)ᵀy = 1, y ≥ 0, then w = y/Σy; error if no asset beats cash). `risk_parity_erc`: minimise ½yᵀΣy − (1/n)Σ ln yᵢ, w = y/Σy. `hrp_weights`: López de Prado's bisection, using each half's own inverse-variance risk. `risk_parity_rrp`: delete. "optimal_inaccurate" is a failure.
- *Files:* `python/quant_engine/optimizer/`.
- *Accept:* Two assets at 10% and 20%: 67/33 for equal risk, 80/20 for least risk. Equal risk shares to 1e-5. Five identical assets: 20% each. KKT error under 1e-6 for each.

**GOR7. Optimisation regression file:** the ✓ rows and the exercise in 12.3, in the engine's tests.

### 12.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Writing our own simplex or interior-point solver | Tested ones exist | Never |
| Cutting planes | At most about 20 option candidates | If GOR4 often reaches 500 problems |
| Shortest path, matching, flows | No such problem here | Graph Data Science book |
| Nonconvex objectives (best Sharpe under arbitrary limits) | No proof of optimality | Never for orders |

**Limits of the book.** It assumes the inputs are known. Ours are estimates, and an optimiser magnifies errors in them. That is why DR2's cautious means and FPR1's covariance come first.

---

## 13. Book 10: Conlon, Cotter & Kynigakis, *Machine Learning and Factor-Based Portfolio Optimization*

*A research paper. Main text and tables read; the appendix was not. Tracker entry: week 7. Checks run on 2026-12-31.*

### 13.1 The one idea

Many assets move because of a few common causes. Estimating those causes instead of every pair of assets gives a calmer covariance matrix. The paper's best results come from **simple** factor methods; deep networks do worse. What it leaves out is that a good plain alternative does the job as well.

### 13.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T101** | Covariance = exposures × factor covariance × exposures + each asset's own variance. | eq. 10 | FPR2, FPR3 |
| **T102** | Least-variance portfolios need no return forecast, so they test the covariance alone. | eq. 15 | The test in FPR1 |
| **T103** | Forbidding short sales works like shrinkage. | Table 10; Jagannathan & Ma 2003 | Better covariance matters most where we are short |
| **T104** | Shallow models beat deep ones here. | Table 3 | Agrees with QMR4 |
| **T105** | Most of the gain disappears once turnover is penalised. | Table 11 | Costs stay inside GOR1 |
| **T106** | The winning method depends on the assets. | Tables 12, 13 | Test on our own names, as below |

### 13.3 The paper's numbers, checked

| Item | Paper | Ours | |
|---|---|---|---|
| VaR and shortfall in Table 4 (four rows) | 6.079 / 7.817 … | the same to .002 | **They are a normal formula of mean and volatility, called "historical".** The claimed tail protection is lower volatility restated |
| "Breakeven cost in basis points", SPCA | 20.1 | formula reproduced | **Not a cost:** it divides Sharpe by turnover. The real breakeven is about 68 bp per unit of turnover |
| Certainty equivalent of equal weights, γ = 10 | −.103 | −.104 | ✓ |
| "29% less risk" | against equal weights | against the plain sample covariance it is **7%** at best | Different comparison |

With a 5 bp turnover penalty the plain sample covariance is as good as the learned factors (3.63 against 3.65 for PCA). For 49 industries the single market factor beats PCA, and for 21 style portfolios the plain sample wins. Stocks also had to have a return next month to be included, which looks ahead.

### 13.4 What we tested on real prices

63 large US stocks, monthly rebalancing, 1994–2026, least-variance portfolios, realised volatility over the following month. *The stocks were picked today, so all returns are flattered; differences in volatility between methods are not much affected.*

| Covariance, 250 days | Long only | Gap to best (95% range) | Long and short | Real over forecast risk, long and short | Turnover a month |
|---|---|---|---|---|---|
| Plain sample | 13.08% | +.14 (.07, .23) | 13.80% | 1.52 | 28% |
| **Shrunk to constant correlation** | **12.94%** | – | **12.92%** | **1.30** | 24% |
| Shrunk to identity | 13.06% | +.11 (.04, .20) | 13.10% | 1.36 | 25% |
| Market factor only | 13.50% | +.55 (.36, .75) | 14.80% | **2.08** | 16% |
| PCA, 5 factors | 13.18% | +.24 (.11, .34) | 13.35% | 1.43 | 29% |
| PCA, 5 factors, own risk by EWMA | 13.16% | +.21 (.12, .29) | 13.43% | 1.48 | 36% |
| Equal weights | 18.44% | +5.50 (4.61, 6.45) | – | – | 5% |

1. **The paper's advantage for factor covariance does not appear on our names.** Shrinking to a constant correlation is best, long only and long-short, with 250 days and with 500.
2. **Every method understates risk**, by 9% long only and 30% with shorts for the best one. The optimiser picks exactly the combinations whose risk is underestimated.
3. With one market factor, long-short risk is **twice** what the model says.
4. Lower risk did not mean a better Sharpe ratio: .68 against .82 for equal weights.

**Are statistical factors real or an effect of fat tails?** Shuffling each stock's history shows what chance alone produces. Between 3 and 7 factors exceed that in each window, so a few are real; the paper's fixed limit of 5 is reasonable here. For independent series with α = 1.5 the false factor grows (2.50 against 2.24), but at our α of 3 it does not (2.26).

**Tracker build: factor exposures in the optimiser.** Random signals on our stocks, made neutral to the market and five factors: daily risk falls from .24% to .21%, 95% of the signal is kept, and **signal per unit of risk rises 10%**. Useful, not dramatic.

**Our present universe.** 80% of the variance of an equal-weight book of SPY, QQQ, IWM, GLD and TLT is SPY. Three of the five are one position.

### 13.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **FP1** | The gate and the plan's QMR2 did not say *how* covariance is shrunk; the engine's gate uses the plain sample. | `stats.rs`, `covariance` | Live in the gate's normal VaR |
| **FP2** | `covariance` joins histories by position from the end, not by date. | Code reading; same fault as GO1 | Live if calendars differ (crypto, a halted stock) |
| **FP3** | No limit or report on factor exposure: five "diversified" holdings can be one bet. | Search; 80% above | Live |
| **FP4** | The engine's factor model crashes with one factor and understates own risk. | `IndexError`; .56 where the truth is 1 (12 observations, 5 factors) | Latent |

### 13.6 Upgrades

**Priority A**

**FPR1. The covariance matrix** (FP1, FP2, T103; completes QMR2 and GOR1)
- *Spec:* Join by date. Daily returns, 250 shared days; Ledoit and Wolf (2004) constant-correlation shrinkage: Σ = δF + (1 − δ)S, F with S's variances and the average correlation r̄, δ = clip((π̂ − ρ̂)/γ̂/T, 0, 1). Rescale to today's volatilities: Σᵢⱼ ← Σᵢⱼ·(σᵢ/sᵢ)(σⱼ/sⱼ), with σ from SR1. **For the optimiser only,** multiply Σ by b², where b is real over forecast risk of its own past books, starting at 1.3, never below 1, updated once 60 sessions exist. **In the gate:** the larger of this and today's sample figure, so no check becomes weaker. Fewer than 250 shared days: QMR5's rule (no hedge credit).
- *Files:* engine `src/risk/stats.rs`; `gate.py` sends dates with returns.
- *Accept:* Smallest eigenvalue > 0. The table above: 12.94% ± .05 and 12.92% ± .05. A series shifted by one day is refused or realigned, never used as it is. For δ = 0 it equals the sample matrix.

**FPR2. Factor limits in the optimiser** (FP3, T101; tracker build)
- *Spec:* Exposure matrix B with one row per name: beta to SPY (250 days, shrunk one third to 1), sector beta (QMR1), and, within the universe, size (ln market value), 12-1 month momentum and 60-day volatility, each ranked and scaled to mean 0, spread 1. Constraints in GOR1: abs(Bₖᵀw) ≤ limit. Defaults for the hedged stock book: market and sector .05, styles .25. For the ETF book: market beta shown with its limit off, since holding the market is the intention. SPY and sector funds are hedge instruments in the same problem, with their own costs. **A missing exposure keeps the name out of new positions**; it is not zero. Not solvable: relax nothing, reduce only.
- *Files:* engine `src/risk/portfolio.rs`; `agent/risk_agent.py`; `controls.py`.
- *Accept:* Ex-ante exposures within limits to 1e-7. Beta *realised* over the next 21 days is within ±.10 on 90% of dates; if not, the shrinkage is revisited. Signal per unit of risk rises by 10% ± 3 in the test above.

**Priority B**

**FPR3. Risk by cause** (FP3)
- *Spec:* Split book variance into market, sectors, styles and own risk: shareₖ = xₖ·(Σ_F x)ₖ/σ², with x = Bᵀw; the shares sum to 1. Warn when one factor other than the intended one exceeds 50%. Number of independent bets = 1/Σ(share²) over the principal components, on the Risk page.
- *Files:* engine `src/risk/factors.rs` (new); Risk page.
- *Accept:* Equal-weight five ETFs: SPY 80% ± 2. Shares sum to 1 within 1e-10.

**Priority C**

**FPR4. Repair the engine's factor model** (FP4)
- *Spec:* Own variance with T − K − 1 in the denominator, error if that is < 1. K = 1 handled as a 1 × 1 matrix. Intercept returned separately and not detected from the array's shape. Number of statistical factors: those whose eigenvalue exceeds the 95th percentile of 40 shuffled samples, at most 10. PCA factors are for reports; FPR1 remains the covariance.
- *Files:* `app/factors/factor_model.py`.
- *Accept:* Own variance 1 ± .05 in the simulation above. One factor works.

**FPR5. Factor regression file:** the reproduced rows in 13.3 and a stored slice of the table in 13.4.

### 13.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Autoencoders and other deep factors | The paper's own best deep models lose to shallow ones | QMR4's admission rule |
| Factor covariance as the main risk model | Worse than shrinkage on our names | At several hundred names, tested again |
| Dynamic factor correlations (DCC) | Small gain in the paper, higher turnover (36% against 24% in our simpler version) | If FPR1's b stays above 1.3 |
| Least-variance portfolio as a strategy | Lower Sharpe ratio than equal weights here | As a yardstick only |

**Limits of the paper.** One market, monthly data, 480 months. Significance is given against equal weights, not against the plain covariance, which is the comparison that matters. Our own test covers only 63 survivors.

---

## 14. Order of work

Everything in sections 4 to 13, the asset work in 14.5 and the new requirements in 15.4, in the order it will be built. Each step is a separate change with its tests, and a step is finished only when every acceptance test it names passes.

### 14.1 Where two books specify the same thing

Build the version on the left. The older entry stays in its section as the reason and as the source of its benchmarks.

| Subject | Build this | It absorbs |
|---|---|---|
| Volatility forecast | **SR1**, with implied variance (GR3) where available | HR7 (GARCH, then EWMA) as fallback |
| Volatility surface | **GR1** | HR5's curve; HR5's rank rule becomes SR2's percentile |
| Implied against realised | **SR2** | "IV rank" everywhere |
| Event moves | **SR5** with HR11's calendar | HR11's formula |
| Costs | **SR4** | The fixed percentages in the backtest and paper broker |
| When to hedge | **SR3**, simulated with BR9 | The fixed band in the hedge agent |
| How much to hedge | **BR1**, with TDR2's volatility table | HR9 |
| Vega | **TDR3**, never below HR8 | The plain sum, which stays as a second limit |
| Scenario limit | **HR3 + GR5 + TDR6 + TDR8**, one engine function | The broken stress screen (H13) |
| Selling volatility | **SR6** | GR7's entry rule |
| Event contracts | **BR4 + GR4 + TDR9** | The logistic score |
| Universe | **QMR1** as corrected in 8.4 | O5 |
| VaR and shortfall | **TFR1**, scored by TFR2 | HR2's filter; Student-t (TFR3) only for option books |
| Covariance | **FPR1** in the optimiser; the larger of it and today's in the gate | "Shrunk HR2 covariance" |
| Whole-book solver | **GOR1** with GOR4; GOR3 for options | QMR2's coordinate descent and rounding |
| Evidence for premium sellers | **TFR4** | The t-test, for those sources only |

### 14.2 Steps

| Step | Work | Builds | Why here | Done when |
|---|---|---|---|---|
| **1** | Count evidence once | DR1, NR3 (O2) | **Dated:** outcomes start to resolve on 2027-01-04 | Repeated rows change nothing |
| **2** | Gate refuses risk it cannot see | HR1, TDR4, TDR5, TDR7, AR1, NR1, NR2 (O16, O19) | The last defence approves the worst trade today | 30 straddles refused from every entry point |
| **3** | Wrong numbers a user can act on | BR1, BR2, DR4, GOR2, SR2's removal of `iv_rank` (GO1) | Small, independent, live | Hull's hedges: 1,200 and 14,900 shares |
| **4** | Sizing without evidence is zero | DR2, DR3, TFR4 (O1, O3, O4) | No order should be approved before this | A coin flip gets no bet |
| **5** | Prices, quotes and costs | AR2, BR5, BR3, BR10, HR4, HR6, TDR11, SR4, NR4 (O10, O18) | Everything later reads these | Same option, same delta on every screen |
| **6** | Volatility | HR7, GR2, SR1, GR3, GR1, HR5, HR11, SR5, SR2 | Needs clean prices | Tables 7.4 and 9.4 reproduced |
| **7** | Risk in the gate, complete | HR2 as TFR1, TFR2, FPR1, HR3, GR5, HR8, TDR2, TDR3, TDR6, TDR8, QMR5, TFR3, TFR5, NR5 | Needs the forecast from 6 | VaR broken on about 1% of days, without clusters; one scenario function |
| **8** | Backtest on the live code | BR6, QMR3, SR10, TDR10, TFR6, NR7 (O6–O9) | Makes every later claim testable | Unexplained P&L under $0.01; zero skill passes 5% of the time |
| **9** | Whole-book decisions | QMR2 as GOR1, FPR2, GOR3, GOR4, GOR5, GOR6, FPR4, AR3 (O15, O17), BR7, BR8, GR6, DR5, DR6, SR8 | Needs 4, 7 and 8 | No forecast, no order; one asset equals Kelly; every answer carries its proof |
| **10** | Breadth and signals | QMR1, FPR3, QMR4, SR7, DR7, DR8, NR6 (O5, O11, O12) | Needs costs (5) and the backtest (8) | Evidence dashboard shows a date for each source |
| **11** | Option book | BR9, SR3, HR9, TDR1, SR9, SR6, GR7, HR10, GR8, TFR7 | Needs 6, 7 and 9 | Greek P&L adds to the ledger to the cent |
| **12** | Event contracts | BR4, GR4, TDR9 | Off today; stays off until done | .450 → .569; policy limits in the gate |
| **13** | Guards on ourselves; simulation | SR11, QMR6, AR4, NR8, NR9 | Independent; last because nothing depends on it | Overrides are scored |

O13 needs the owner: real Alpaca paper keys, before step 7 can be tried with real quotes. O14 (engine methods never called) ends with QMR2 in step 9; whatever is still unused then is deleted.

The regression files HR12, GR9, SR12, TDR12, TFR8, GOR7 and FPR5 grow with the steps: each row is added in the step that builds its function.

### 14.3 How each step is built

1. **Engine first.** Numbers go into `quant_engine` with their theory tests. Then `QUANT_ENGINE_REF` is changed in all three places together (`ci.yml`, `api/Dockerfile`, `agent/Dockerfile`).
2. **Migrations** are numbered from `005`, can be applied twice, and never rewrite stored decisions. New gate inputs are part of the recorded request, so old decisions still replay: each request carries the version of its rules.
3. **Tests:** the acceptance line of each upgrade, plus the full suite. Anything in the gate, orders or ledger has a Postgres test.
4. **Switches:** every step that changes orders runs beside the old rule in shadow for at least 5 sessions, with the difference shown. Steps 1 to 4 are exceptions: they only stop wrong trades, so they apply at once.
5. **Never** loosen a limit or a test to finish a step.

### 14.4 Decisions for the owner

If nothing is said, the default is built. All are settings and can be changed later.

| Decision | Default | Where |
|---|---|---|
| Stop trading until there is evidence (changes a rule in `CLAUDE.md`) | **Yes** | DR2 |
| How slowly old evidence fades | Half after 252 sessions | DR1 |
| Largest loss allowed in the worst scenario | 10% of equity | HR3 |
| Trade 200 US stocks, hedged with SPY and sector funds | Forecast only at first; orders after a source earns weight | QMR1 |
| Short-volatility loss limits | 1% of equity per trade, 5% together | SR6 |
| Uncovered calls | Off | TDR4 |
| Largest possible loss on options, all positions together | 10% of equity | TFR5 |
| Limits on market, sector and style exposure of the stock book | .05, .05 and .25 | FPR2 |
| Trade foreign shares, currencies and futures directly | No; US-listed funds instead, until a second broker is chosen | AR4 |
| VaR model scored red | Charge × 1.5 until you review it | TFR2 |
| Risk aversion in hedging | 10/equity | SR3 |
| Drawdown limit used to cap size | Shown, not enforced | SR8 |
| Earnings and dividend calendar, option chain feed | To be chosen; features that need them stay off until then | HR6, HR11, GR1 |

**Still to come from later books:** statistical factors in depth (the PCA book); purged validation and overfitting tests (Jansen, Chan); more behavioural signals (Tulchinsky). Each will enter as an addition, not as a change to the order above.

### 14.5 Any asset, any portfolio (O15–O19)

The three portfolio books need a set of assets to choose from. These four upgrades supply it. Prefix **AR**.

**AR1. Refuse what cannot be handled** (O16, O19; Priority A)
- *Spec:* An order or an optimisation is refused, with the names and reasons, if any symbol is unknown, not in US dollars, or of a class other than US stock or fund, listed option, crypto or event contract. The class comes from the symbol's record, **never from the caller**: `=F`, `=X`, `^` and exchange suffixes (`.L`, `.T`) are refused until AR4. Optimiser: if n × cap < 1 say so and give the smallest workable cap, 1/n; weights must sum to 1 ± 1e-6, or cash is shown as its own line; nothing is dropped silently. Risk parity gets its starting point.
- *Files:* `executor.py`, `gate.py`, `api/routes/analytics.py`.
- *Accept:* `GC=F` as equity, `7203.T` and `VOD.L` are refused at every entry point. Two assets at a 25% cap: refused, "needs at least 50%". Ships with a Postgres test.

**AR2. One asset register** (O18; Priority A)
- *Spec:* Table `assets`: symbol, name, class, exchange, currency, multiplier, sector, tradable, shortable, fractionable, calendar, 20-day median dollar volume, first price date, updated. Filled daily from Alpaca's asset list (US stocks, funds and crypto). It replaces the separate lists in `risk_agent.py`, `backtest/universe.py`, `analytics.py`, `market.py` and `KG_SIGNAL_TICKERS`. A named **universe** is a saved filter or list, with its members stored by date, so that backtests use the members of that day. Status per asset: *view* (has prices), *optimise* (250 shared days), *trade* (tradable, live quote, passes TDR7's liquidity rule). A record older than 3 days: no new risk.
- *Files:* migration `assets`, `universes`, `universe_members`; `agent/trading/assets.py` (new); `api/routes/assets.py` (new).
- *Accept:* Every symbol in the old lists is found. A name added to a universe gets prices, history and a sector in sizing with no code change. Crypto is annualised on its own calendar and joined to stocks by date (GOR2: .35).

**AR3. Portfolio builder** (O15, O17; Priority B)
- *Spec:* Screen: search and filter the register, pick up to 200 assets or a universe, set limits (cap, sector, FPR2's factors, amount). Three methods: **least risk**, **equal risk** (GOR6) and **best expected growth** (GOR1). The third needs DR2's proven forecasts and gives *no positions* without them; the first two need no forecast, and the screen says they are risk choices, not predictions. Output: weights, risk by cause (FPR3), largest possible loss (TFR5), price of each limit (GOR5), costs, the result on later data beside equal weights. "Propose orders" sends target minus holdings through `Executor.submit` as `manual`, one approval for the list, sells first; the gate checks each order. Portfolios are saved, versioned, and drift is shown. An asset may be locked at a weight or excluded.
- *Files:* `api/routes/portfolio.py` (new); page `/portfolio/build` in `nav.ts`; engine from GOR1. `/portfolio/rebalance` is replaced.
- *Accept:* A mix of 5 stocks, 3 funds and Bitcoin is selected, solved and proposed; the resulting simulated positions match the target within one minimum order. If the gate refuses one order, the screen shows the portfolio that results without it. Ships with a Postgres test.

**AR4. Other markets** (O19; Priority C; needs the owner)
- *Spec:* Foreign shares, currencies, futures and bonds need three things, in this order: a broker that trades them (Alpaca does not; Interactive Brokers is the usual choice), a currency for every price and cash balance with the exchange rate stored in the decision, and multiplier, margin, expiry and roll for futures. Currency risk enters the covariance as its own asset. **Until then, use US-listed funds in dollars** for the same exposure: currencies, gold, oil, bonds, and country funds for the UK, Japan and others.
- *Accept:* Toyota at 3,627 yen and 156 yen per dollar is worth $23.25. One gold future at 3,581.40 is $358,140 of exposure.

---

### 14.6 Steps 1 to 4 as built

Differences from the specifications, and what is still open:

- **DR1:** the evidence count was replaced (see DR1). In simulation a source without skill passes the 5% test 4.1–5.9% of the time in most cases, 6.7% in the hardest one, which is outside the 5% ± 1% asked for.
- **Track records hold non-overlapping bets only.** The strategy breaker and promotion need 30 of them: about 150 sessions, or 7 months.
- **BR2 also found** a reversed sign in the short butterfly: only quotes that broke convexity could be offered. Fixed, with a regression test.
- **AR1:** a symbol the system cannot handle is refused from its form. Whether an ordinary-looking symbol exists is only checked with AR2.
- **TDR7:** open interest comes from Alpaca. Without working keys it is unknown, so option orders are refused.
- **TDR5** proposes closing a position; it never sends the order itself.
- **Settings page:** settings that belong to later steps are stored and marked as not used yet.

## 15. Solution architecture

*The same plan, seen as a solution architect sees it. The canvas in `centiwise-gateway/docs/reference/seedgraph.cypher` supplies the domains and capabilities. Its own epics and features are empty placeholders and are not used: every epic below is new and written from this plan.*

### 15.1 Rules of the mapping

```mermaid
flowchart LR
  DOM["Domain<br/>canvas"] --> SUB["Sub-domain<br/>canvas"] --> CAP["Capability<br/>canvas"]
  CAP ==>|"1 : 1"| EPIC["Epic<br/>new, from this plan"]
  EPIC --> FEAT["Feature"] --> STORY["User story"] --> AC["Acceptance criteria"]
  STORY -.->|"builds"| UP["Upgrade code<br/>formula, files, benchmark"]
  UP -.->|"rests on"| TEN["Tenet and book page"]
  AC -.->|"becomes"| TEST["Automated test"]
```

1. **One capability, one epic.** If two books improve the same capability, they share its epic.
2. **Twelve domains:** eleven horizontal ones and one core. The core is **Manage Capital Core Operations**, the canvas sector for running investments.
3. **Every upgrade belongs to exactly one user story.** The story says who needs it and why; the upgrade's own entry (sections 4 to 14) holds the formula, units, files and full acceptance test. If the two differ, the upgrade's entry wins.
4. **Every acceptance criterion becomes an automated test** that carries its number, for example `US-01.1.1 AC1`.
5. A story marked **NR** answers a need no book covers (15.4).

**Size:** 12 domains, 35 epics, 68 features, 88 user stories, 163 acceptance criteria.

### 15.2 Capability map

```mermaid
flowchart TB
  subgraph FRONT["How people meet it"]
    direction TB
    D8["<b>Digital Service Orchestration</b><br/>EP-29 Case Handling<br/>EP-30 Knowledge Base"]
    D9["<b>Digital Experience Orchestration</b><br/>EP-31 Self Service"]
    D10["<b>Digital Channels</b><br/>EP-32 Web Portals"]
    D11["<b>Digital Workspace</b><br/>EP-33 Digital Workspace Transactions"]
    D12["<b>MarCom Orchestration</b><br/>EP-34 Campaign Governance<br/>EP-35 Consent Management"]
  end
  subgraph CORE["12th domain: the core"]
    direction TB
    C0["<b>Investment Execution (Asset)</b><br/>EP-01 Pre-Investment Compliance<br/>EP-13 Listed Company Order (Public)"]
    C1["<b>Investment (Portfolio)</b><br/>EP-02 Portfolio Risk Monitoring<br/>EP-03 Portfolio Scenario Modelling<br/>EP-04 Asset Allocation<br/>EP-05 Investment Strategy Definition<br/>EP-06 Attribution Analysis Evaluation<br/>EP-07 Portfolio Performance"]
    C2["<b>Investment Optimisation (Asset)</b><br/>EP-08 Asset Risks<br/>EP-09 Asset Onboarding"]
    C3["<b>Investment Pipeline (Asset)</b><br/>EP-10 Valuations<br/>EP-11 Investment Ideas (Public)"]
    C4["<b>Investment Research (Operations)</b><br/>EP-12 Quantitative Analysis"]
    C5["<b>Investment Administration (Operations)</b><br/>EP-14 Asset Servicing & Administration"]
    C6["<b>Product & Distribution Lifecycle</b><br/>EP-15 Product Development & Deployment"]
  end
  subgraph BACK["Run and govern"]
    direction TB
    D3["<b>Digital GPRC</b><br/>EP-20 Risk Management Lifecycle<br/>EP-21 Governance Controls<br/>EP-22 Compliance Requirements"]
    D4["<b>Digital Backoffice</b><br/>EP-23 Finance Accounting"]
    D7["<b>Digital Inter-Operability & Automation</b><br/>EP-28 Adaptors & Transports"]
  end
  subgraph FOUND["Shared foundation"]
    direction TB
    D2["<b>Digital Intelligence</b><br/>EP-16 Predictive Analytics<br/>EP-17 Prescriptive Analytics<br/>EP-18 Data Quality<br/>EP-19 Cognitive Intelligence"]
    D5["<b>Digital Security</b><br/>EP-24 Data Resilience<br/>EP-25 Authentication & Authorisation"]
    D6["<b>Digital IT</b><br/>EP-26 Application Development<br/>EP-27 Application Release"]
  end
  FRONT --> CORE
  CORE --> BACK
  FOUND ==>|enables| CORE
  FOUND ==>|enables| FRONT
  FOUND ==>|enables| BACK
```

| # | Domain | Epics | Capabilities |
|---|---|---|---|
| 1 | Manage Digital Intelligence | **EP-16** Turn forecasts into honest probabilities<br>**EP-17** Test decisions on the code that trades<br>**EP-18** Count evidence once and trust only clean data<br>**EP-19** Admit a learning model only when it beats a simple one | Predictive Analytics<br>Prescriptive Analytics<br>Data Quality<br>Cognitive Intelligence |
| 2 | Manage Digital GPRC | **EP-20** Notice early when a model or a strategy stops working<br>**EP-21** Protect the owner from their own bad day<br>**EP-22** Know the rules before others use the platform | Risk Management Lifecycle<br>Governance Controls<br>Compliance Requirements |
| 3 | Manage Digital Backoffice | **EP-23** Charge one true cost everywhere | Finance Accounting |
| 4 | Manage Digital Security | **EP-24** Prove and replay every decision<br>**EP-25** Let only the owner loosen a limit | Data Resilience<br>Authentication & Authorisation |
| 5 | Manage Digital IT | **EP-26** Keep the engine faithful to theory<br>**EP-27** Release each step safely | Application Development<br>Application Release |
| 6 | Manage Digital Inter-Operability & Automation | **EP-28** Connect brokers and markets safely | Adaptors & Transports |
| 7 | Manage Digital Service Orchestration | **EP-29** Turn every alert into a case that someone closes<br>**EP-30** Explain every number where it is shown | Case Handling<br>Knowledge Base |
| 8 | Manage Digital Experience Orchestration | **EP-31** Build my own portfolio from any supported asset | Self Service |
| 9 | Manage Digital Channels | **EP-32** Show risk where decisions are made | Web Portals |
| 10 | Manage Digital Workspace | **EP-33** Learn from every trade, taken or refused | Digital Workspace Transactions |
| 11 | Manage MarCom Orchestration | **EP-34** Publish only performance claims we can prove<br>**EP-35** Ask before we contact or store | Campaign Governance<br>Consent Management |
| 12 | Manage Capital Core Operations **(core)** | **EP-01** Refuse any order whose risk cannot be seen<br>**EP-02** Measure the book's risk truthfully every day<br>**EP-03** Know the worst case before the trade<br>**EP-04** Choose the whole portfolio in one proven decision<br>**EP-05** State the purpose, the edge and the goal of every trade<br>**EP-06** Explain every dollar of profit and loss<br>**EP-07** Judge performance with its uncertainty<br>**EP-08** Hedge the right risk, at the right time, for the least cost<br>**EP-09** Make any supported asset available in one register<br>**EP-10** Value every instrument from one market view<br>**EP-11** Propose only trades with a reason to pay<br>**EP-12** Forecast volatility better than the market average<br>**EP-13** Execute at a fair price without moving the market<br>**EP-14** Handle dividends, expiry and events before they hurt<br>**EP-15** Bring event contracts back only when they are priced right | Pre-Investment Compliance<br>Portfolio Risk Monitoring<br>Portfolio Scenario Modelling<br>Asset Allocation<br>Investment Strategy Definition<br>Attribution Analysis Evaluation<br>Portfolio Performance<br>Asset Risks<br>Asset Onboarding<br>Valuations<br>Investment Ideas (Public)<br>Quantitative Analysis<br>Listed Company Order (Public)<br>Asset Servicing & Administration<br>Product Development & Deployment |

### 15.3 How the solution works

**Parts.** What exists stays; dashed parts are new.

```mermaid
flowchart TB
  U(["Trader / owner"])
  subgraph WEB["React frontend"]
    P1["Orders, Risk, Options, Controls"]
    P2["Portfolio builder"]:::new
    P3["Journal and cases"]:::new
  end
  subgraph API["FastAPI"]
    A1["Existing routes"]
    A2["assets and portfolio routes"]:::new
  end
  subgraph AG["Agent, each cycle"]
    G1["Signals and regime"] --> G2["Confidence and weights"] --> G3["Whole-book proposal"]
  end
  subgraph TC["Trading core: the only path to a broker"]
    X1["Executor"] --> X2["Gate"] --> X3["Approvals and autonomy"] --> X4["Order management"] --> X5["Ledger and reconciliation"]
  end
  subgraph RUST["quant_engine (Rust): holds every number"]
    R1["Pricing and volatility surface"]
    R2["VaR, shortfall, scenarios"]
    R3["Skill and edge"]
    R4["Optimiser with proof"]:::new
    R5["Risk scoring"]:::new
  end
  subgraph DATA["Stores"]
    D1[("Postgres: orders, ledger, decisions, assets")]
    D2[("Neo4j: theory and tenets")]
    D3[("Redis: cache")]
  end
  subgraph OUT["Outside"]
    B1["Alpaca: stocks, funds, options, crypto"]
    B2["Second broker (AR4)"]:::new
  end
  U --> WEB --> API
  A1 --> X1
  A2 --> X1
  G3 --> X1
  X2 --> R2
  X2 --> R1
  G2 --> R3
  G3 --> R4
  X5 --> R5
  X4 --> D1
  X4 --> B1
  X4 -.-> B2
  API --> D2
  API --> D3
  classDef new stroke-dasharray: 5 5,stroke-width:2px
```

**One decision, end to end.** The numbers are the epics that own each step.

```mermaid
sequenceDiagram
  autonumber
  actor T as Trader
  participant B as Builder or agent
  participant E as quant_engine
  participant X as Executor
  participant G as Gate
  participant K as Broker
  participant L as Ledger
  T->>B: Choose assets and method (EP-31) or let the agent propose
  B->>E: Forecasts (EP-12, EP-16), covariance (EP-02), costs (EP-23)
  E-->>B: Weights, limit prices and proof (EP-04)
  alt No proof or no proven forecast
    B-->>T: No new positions, with the reason
  else Proven
    B->>X: Target minus holdings, with purpose (EP-05)
    X->>G: Each order
    G->>E: VaR, shortfall, scenarios, extremes (EP-01, EP-02, EP-03)
    G->>L: Store request, rules version and decision (EP-24)
    alt Refused
      G-->>T: Reason, and the portfolio without this order
    else Approved
      G->>T: Approval, own estimate first (EP-21)
      T->>X: Approve
      X->>K: Limit order in steps (EP-13)
      K-->>L: Fills, once each
      L->>T: Journal (EP-33) and Greek P&L (EP-06)
    end
  end
```

**A forecast source's life.** Skill has to be shown before money follows.

```mermaid
stateDiagram-v2
  [*] --> Candidate: model card or frozen definition
  Candidate --> Shadow: beats simple baselines (EP-19)
  Candidate --> [*]: refused
  Shadow --> Paper: 95% chance of skill after costs (EP-16)
  Paper --> Live: promotion test, stricter for premium sellers (EP-20)
  Paper --> Shadow: breaker (EP-20)
  Live --> Shadow: breaker (EP-20)
```

**New data.** Only the tables this plan adds, and what they attach to.

```mermaid
erDiagram
  ASSETS ||--o{ UNIVERSE_MEMBERS : "belongs to, by date"
  UNIVERSES ||--o{ UNIVERSE_MEMBERS : contains
  ASSETS ||--o{ IV_SURFACE : "has daily"
  ASSETS ||--o{ POSITION_MARKS : "is marked in"
  ORDERS ||--|| TRADE_JOURNAL : explains
  RISK_DECISIONS ||--o| ORDERS : allows
  POSITION_MARKS ||--o{ GREEK_PNL : "is split into"
  RISK_FORECASTS ||--o{ RISK_CASES : "may open"
  MODEL_CARD ||--o{ SIGNAL_OUTCOMES : "admits source of"
  ASSETS {
    text symbol PK
    text asset_class
    text currency
    numeric multiplier
    text sector
    bool tradable
  }
  TRADE_JOURNAL {
    text client_order_id PK
    text thesis
    numeric expected_edge
    numeric realised
  }
  RISK_FORECASTS {
    date session PK
    numeric var_99
    numeric es_975
    numeric result
  }
  RISK_CASES {
    bigint id PK
    text kind
    text status
    text closed_reason
  }
```

### 15.4 New requirements

Needs of the eleven horizontal domains that no book covers. They are scheduled in 14.2 like every other upgrade; their acceptance criteria are in 15.5.

| Code | What | Source | Files | Step |
|---|---|---|---|---|
| **NR1** | Decisions stored with their rule version, and replayed after each upgrade | 14.3, point 2 | engine request; `gate.py`; tests | 2 |
| **NR2** | Decisions in 14.4 held as owner-only settings with name, time and reason | 14.4 | `controls.py`; Controls page | 2 |
| **NR3** | Shadow comparison and one engine version, enforced | 14.3, points 1 and 4 | CI; `shadow_comparison` | 1 |
| **NR4** | Broker connection check without showing the key | O13 | `alpaca_client.py`; Brokers screen | 5 |
| **NR5** | One case for each open alert | Alerts across the plan | migration `risk_cases`; `monitor.py` | 7 |
| **NR6** | Tenets loaded into the knowledge graph and linked to figures | Sections 4–13, Appendix A | Neo4j graph files; tooltips | 10 |
| **NR7** | Export check on performance figures | SR10, TDR10 | `api/routes/analytics.py` | 8 |
| **NR8** | Consent record for each person and purpose | "Then for others" | migration `consents` | 13 |
| **NR9** | Legal clearance register; a second client is blocked without it | "Then for others" | migration `obligations`; account opening | 13 |

NR8 and NR9 do nothing until someone other than the owner uses the platform, but must exist before that day. *What the law requires is for a lawyer in each country to say; this plan only makes sure the question is answered first.*

### 15.5 Epics, features, user stories and acceptance criteria

Roles: **owner** (decides limits and goals), **trader** (uses the platform daily; today the same person), **risk officer** (today the gate and the owner), **researcher**, **developer**, **future client**.

#### Domain 12: Manage Capital Core Operations (the core)

**EP-01. Refuse any order whose risk cannot be seen**
- *Capability:* Manage Pre-Investment Compliance · Manage Investment Execution (Asset) (`df6bf1a46f2b5a45e304afb1`)
- *Outcome:* No order reaches a broker without a full risk picture; 100% of refusals state a reason. *Gaps today:* H1, TD4, O16, O19. *Steps:* 2.

*Feature F-01.1: Risk history for every name in the book*

- **US-01.1.1** As a risk officer, I want the gate to load price history itself, so that no caller can leave a risk out. *Builds HR1.*
  - AC1: a package of 30 straddles, sent from any entry point, is refused.
  - AC2: a $100 position in a new listing never lowers the VaR of the book.
  - AC3: long SPY against short QQQ has a lower VaR than long both.

*Feature F-01.2: Position at the extremes*

- **US-01.2.1** As a risk officer, I want net contracts counted at both extremes, so that a naked short call cannot slip through. *Builds TDR4.*
  - AC1: a covered call shows up 0 and down +100; a strangle shows up −100 and down +100.
  - AC2: an order that leaves net short calls is refused while uncovered calls are off.

*Feature F-01.3: Supported assets only*

- **US-01.3.1** As a trader, I want unsupported assets refused by name and reason, so that a price in yen or a futures multiplier is never misread. *Builds AR1.*
  - AC1: `GC=F` sent as a stock, `7203.T` and `VOD.L` are refused at every entry point.
  - AC2: two assets with a 25% cap are refused with "needs at least 50%".

**EP-02. Measure the book's risk truthfully every day**
- *Capability:* Manage Portfolio Risk Monitoring · Manage Investment (Portfolio) (`f82e6285caf8ac87b95b7098`)
- *Outcome:* VaR broken on about 1% of days, with no clusters. *Gaps today:* H3, TF1, FP1, FP3. *Steps:* 7, 10.

*Feature F-02.1: VaR and expected shortfall in the limit*

- **US-02.1.1** As a risk officer, I want the limit to charge the largest of today's rule, the new VaR and expected shortfall, so that bad days cost what we said they would. *Builds HR2, TFR1.*
  - AC1: on SPY over 5,032 days, VaR is broken on 1.05% ± .05 and the cluster test is below 3.84.
  - AC2: for any book, expected shortfall is never below VaR at the same confidence.
  - AC3: no order refused by the old rule is approved by the new one.

*Feature F-02.2: Covariance that can be trusted*

- **US-02.2.1** As a risk officer, I want covariance joined by date and shrunk, so that risk is not understated. *Builds FPR1.*
  - AC1: on the stored stocks, the least-risk portfolio realises 12.94% ± .05 long only.
  - AC2: a series shifted by one day is refused or realigned.
- **US-02.2.2** As a risk officer, I want doubt about correlation charged, so that a hedge is not trusted more than its data. *Builds QMR5.*
  - AC1: five long positions go from 13.6% to 15.0%.
  - AC2: long SPY against an unknown short gets no reduction.

*Feature F-02.3: Second opinion for option books*

- **US-02.3.1** As a risk officer, I want a fat-tailed simulation of price and volatility together, so that volatility jumps are charged. *Builds TFR3.*
  - AC1: a hedged short 30-day straddle gives a 99% VaR of 1.37, against 0.98 under normal draws.
  - AC2: one asset with daily volatility 1.2% gives 3.179%.

*Feature F-02.4: Risk by cause*

- **US-02.4.1** As a trader, I want risk split by market, sector, style and own, so that I see when five holdings are one bet. *Builds FPR3.*
  - AC1: equal parts of SPY, QQQ, IWM, GLD and TLT show SPY at 80% ± 2.
  - AC2: shares add to 1.

**EP-03. Know the worst case before the trade**
- *Capability:* Mange Portfolio Scenario Modelling · Manage Investment (Portfolio) (`6c7df8f17e938d9091e8f24d`)
- *Outcome:* Worst scenario within 10% of equity. *Gaps today:* H4, H13, G6, TD7. *Steps:* 7.

*Feature F-03.1: One scenario engine for gate and screen*

- **US-03.1.1** As a risk officer, I want every order revalued on a grid of price and volatility moves, so that losses VaR cannot see still count. *Builds HR3.*
  - AC1: ten straddles on $100,000 lose $29,500 when volatility goes to 45%, and are refused.
  - AC2: a short butterfly shows its worst case inside the grid.
- **US-03.1.2** As a risk officer, I want shocks that grow with volatility, and an overnight gap test, so that a calm-day shock is not used in a storm. *Builds GR5.*
  - AC1: with volatility at 40%, the stated shock doubles.
  - AC2: a net short option position is tested at ±10% with no re-hedging.

*Feature F-03.2: Tomorrow, and failing correlations*

- **US-03.2.1** As a risk officer, I want the grid run for 1 day and 5 sessions ahead, so that a book that is safe today is not a trap tomorrow. *Builds TDR6.*
  - AC1: the net delta 0 becomes −103, −217 and −336 after 5, 10 and 15 days.
- **US-03.2.2** As a risk officer, I want hedges tested with broken correlations, so that a pair trade is not treated as riskless. *Builds TDR8.*
  - AC1: a .97 pair goes from $153,000 to $372,000 at .80.

*Feature F-03.3: Largest possible loss*

- **US-03.3.1** As an owner, I want the most I can lose, without any model, so that I can always survive being wrong. *Builds TFR5.*
  - AC1: an iron condor 90/95/105/110 sold for 1.50 shows $350 a contract.
  - AC2: the figure stays the same when volatility inputs change.

**EP-04. Choose the whole portfolio in one proven decision**
- *Capability:* Manage Asset Allocation · Manage Investment (Portfolio) (`4819d383a19431032972d83d`)
- *Outcome:* Every allocation carries proof that nothing better exists within the limits. *Gaps today:* O3, GO4, GO5, FP3. *Steps:* 9.

*Feature F-04.1: Whole-book optimiser*

- **US-04.1.1** As a trader, I want one decision over all candidates and holdings, so that orders do not pile up signal by signal. *Builds QMR2, GOR1.*
  - AC1: one asset without costs gets exactly the Kelly size; two identical assets get half each.
  - AC2: with no forecast there are no orders.
  - AC3: when the solver cannot prove its answer, no new position is opened that cycle.

*Feature F-04.2: Options sized properly*

- **US-04.2.1** As a trader, I want options sized by growth over scenarios, so that a bent payoff is not treated as a stock. *Builds GOR3.*
  - AC1: a 45% chance at 1.5 to 1 gives .0833 before the Kelly fraction.
  - AC2: any scenario that loses everything is refused.
- **US-04.2.2** As a trader, I want whole contracts chosen by branch and bound, so that rounding does not lose the best answer. *Builds GOR4.*
  - AC1: the ties example gives 240, not 230.

*Feature F-04.3: Exposure limits*

- **US-04.3.1** As a risk officer, I want market, sector and style limits inside the optimiser, so that the stock book is not a hidden market bet. *Builds FPR2.*
  - AC1: exposures are within limits to 1e-7.
  - AC2: the realised beta over the next 21 days is within ±.10 on 90% of dates.

**EP-05. State the purpose, the edge and the goal of every trade**
- *Capability:* Manage Investment Strategy Definition · Manage Investment (Portfolio) (`22b7bee26579f153603846bb`)
- *Outcome:* 100% of orders carry a declared purpose. *Gaps today:* B14, S8. *Steps:* 9.

*Feature F-05.1: Declared purpose*

- **US-05.1.1** As a trader, I want each order marked hedge, arbitrage or bet, so that each is judged by its own rule. *Builds BR7.*
  - AC1: an order without a purpose is refused.
  - AC2: a "hedge" that raises risk is refused.

*Feature F-05.2: Edge in dollars*

- **US-05.2.1** As a trader, I want each structure valued by its expected edge after costs, so that the 0–100 score no longer decides. *Builds BR8.*
  - AC1: with no view and implied equal to realised volatility, every structure has an edge of 0.
- **US-05.2.2** As a trader, I want disagreement between models charged as a cost, so that I do not trade on model noise. *Builds GR6.*
  - AC1: an option trade needs an edge above cost plus the model difference.

*Feature F-05.3: Goals*

- **US-05.3.1** As an owner, I want my target and tolerable loss turned into chances, so that I know what my size implies. *Builds SR8.*
  - AC1: doubling before halving shows .667, .889 and .992 at full, half and quarter Kelly.

**EP-06. Explain every dollar of profit and loss**
- *Capability:* Manage Attribution Analysis Evaluation · Manage Investment (Portfolio) (`d150489f1bf3cd4b8effc459`)
- *Outcome:* Unexplained P&L under 10% on ordinary days. *Gaps today:* TD1. *Steps:* 11.

*Feature F-06.1: Greek P&L in the Blotter*

- **US-06.1.1** As a trader, I want daily profit split into direction, movement, volatility, time and cost, so that I know why I made money. *Builds TDR1.*
  - AC1: the parts add to the ledger within $0.01.
  - AC2: a 10-point fall is shown by full repricing.
  - AC3: a missing mark shows "not available", never zero.

**EP-07. Judge performance with its uncertainty**
- *Capability:* Manage Portfolio Performance · Manage Investment (Portfolio) (`0ae7121eae5cc977480a3cf9`)
- *Outcome:* No performance figure without its error band. *Gaps today:* O7, S7. *Steps:* 8.

*Feature F-07.1: Figures with bands*

- **US-07.1.1** As an owner, I want every Sharpe ratio shown with its error, so that I do not trust two good months. *Builds SR10.*
  - AC1: a true Sharpe of .5 shows a band of ±1.0 after 1 year and ±.32 after 10.
  - AC2: under 60 observations, the count is shown instead.
- **US-07.1.2** As an owner, I want my curve shown beside pure luck, so that I can tell skill from chance. *Builds TDR10.*
  - AC1: a strategy without skill stays inside its 90% band 90% ± 2 of the time.

**EP-08. Hedge the right risk, at the right time, for the least cost**
- *Capability:* Manage Asset Risks · Manage Investment Optimisation (Asset) (`89f520cbbb437faa36470020`)
- *Outcome:* Lower hedge risk than the daily rule at equal or lower cost. *Gaps today:* B1, S5, TD2, H8. *Steps:* 3, 7, 11.

*Feature F-08.1: Correct hedge size*

- **US-08.1.1** As a trader, I want hedges in shares for each underlying, so that a hedge removes the risk it names. *Builds BR1.*
  - AC1: short 10 calls at delta .5 proposes buying 500 shares.
  - AC2: Hull's two examples give 1,200 and 14,900 shares.
- **US-08.1.2** As a trader, I want deltas that allow for the skew, so that hedges work when volatility moves with price. *Builds HR9.*
  - AC1: on stored chains, hedge variance is lower than with the plain delta, or the feature stays off.

*Feature F-08.2: When to hedge*

- **US-08.2.1** As a trader, I want a hedge only outside a band, so that costs do not eat the hedge. *Builds SR3.*
  - AC1: for the reference case the band is .0864, and .0599 at three times the risk aversion.
  - AC2: with zero cost the band is zero.
- **US-08.2.2** As a researcher, I want a simulator of hedging error, so that the band is tested, not assumed. *Builds BR9.*
  - AC1: error falls with the square root of the number of hedges.

*Feature F-08.3: Real-move Greeks*

- **US-08.3.1** As a risk officer, I want Greeks for up and down moves, with the volatility change, so that a risk reversal cannot hide. *Builds TDR2.*
  - AC1: the five rows of Taleb's Table 8.1 are reproduced.
  - AC2: the gate uses the worse side.
- **US-08.3.2** As a risk officer, I want vega by maturity bucket, so that calendar trades show their real risk. *Builds HR8, TDR3.*
  - AC1: the example book is flat in weighted vega but shows a risk of $21,300 a day.
  - AC2: nothing refused by the old vega limit is approved.

*Feature F-08.4: Tail protection*

- **US-08.4.1** As an owner, I want the cost of a floor under my portfolio, so that I can decide to buy insurance. *Builds HR10.*
  - AC1: $500,000 with beta 2 and a floor of $450,000 gives 10 puts at 960.

**EP-09. Make any supported asset available in one register**
- *Capability:* Manage Asset Onboarding · Manage Investment Optimisation (Asset) (`9d0e29a1ba1310a5b33e19c1`)
- *Outcome:* One register replaces five fixed lists. *Gaps today:* O5, O15, O18. *Steps:* 5, 10.

*Feature F-09.1: Asset register*

- **US-09.1.1** As a trader, I want to search every US stock, fund and crypto pair the broker offers, so that I am not limited to 8 tickers. *Builds AR2.*
  - AC1: every symbol in the old lists is found.
  - AC2: a name added to a universe is priced and sized with no code change.

*Feature F-09.2: Investable universe with history*

- **US-09.2.1** As a researcher, I want 200 liquid stocks with past membership, hedged for market and sector, so that skill can be measured in years, not decades. *Builds QMR1.*
  - AC1: net market and sector betas are within ±.05 after hedging.
  - AC2: a backtest uses the members of that day, not today's list.

**EP-10. Value every instrument from one market view**
- *Capability:* Manage Valuations · Manage Investment Pipeline (Asset) (`aa6dcfddb3b12a3e11c36186`)
- *Outcome:* The same option has the same value and delta on every screen. *Gaps today:* B4, B9, G1. *Steps:* 3, 5, 6, 11, 13.

*Feature F-10.1: One pricing context*

- **US-10.1.1** As a trader, I want one dated set of rates, dividends and prices, so that screens and gate agree. *Builds BR3.*
  - AC1: the p. 110 example gives .9712, not 1.0183.
  - AC2: a quote older than 60 seconds is refused.
- **US-10.1.2** As a trader, I want one payoff function for all structures, so that the maximum loss is always right. *Builds BR2.*
  - AC1: a short straddle shows an unlimited loss and is judged on its stress loss.
  - AC2: a bull spread shows −2 and +3.

*Feature F-10.2: Volatility surface*

- **US-10.2.1** As a trader, I want one arbitrage-free surface for each underlying, so that rich and cheap are measured the same way. *Builds HR5, GR1.*
  - AC1: the stored SPY chain fits within .5 points with no violation.
  - AC2: a surface with a planted arbitrage is refused.
- **US-10.2.2** As a risk officer, I want cautious values where no quote exists, so that deep positions are not flattered. *Builds TFR7, GR8.*
  - AC1: the ratio of the 80 to the 90 put at tail index 3 is .2305.
  - AC2: the result is never used as a signal.

*Feature F-10.3: Efficient simulation*

- **US-10.3.1** As a developer, I want evenly spread random points where simulation is needed, so that results are exact at low cost. *Builds QMR6.*
  - AC1: at 4,096 paths the error on Hull's call is .0007 against .052.

**EP-11. Propose only trades with a reason to pay**
- *Capability:* Manage Investment Ideas (Public) · Manage Investment Pipeline (Asset) (`1ff8a16c48c4c48ee859ef28`)
- *Outcome:* No short-volatility idea without dear volatility and a known maximum loss. *Gaps today:* S1, 9.4. *Steps:* 10, 11.

*Feature F-11.1: Volatility selling with discipline*

- **US-11.1.1** As a trader, I want to sell volatility only when it is dear, so that I am paid for the risk. *Builds GR7, SR6.*
  - AC1: no idea appears in the three cheaper quarters.
  - AC2: no idea appears for a naked short.
  - AC3: a repeat of October 2008, February 2018 or March 2020 costs at most 5%.

*Feature F-11.2: Behavioural price signals*

- **US-11.2.1** As a researcher, I want reversal, momentum and jump signals at zero weight, so that behaviour is captured only after it is proven. *Builds SR7.*
  - AC1: each new source has weight 0 on day one.
  - AC2: weight needs a 95% chance of skill after costs.

**EP-12. Forecast volatility better than the market average**
- *Capability:* Manage Quantitative Analysis · Manage Investment Research (Operations) (`ce1fb2a3dc41f299b30806a7`)
- *Outcome:* Out-of-sample R² for SPY of .46 ± .02. *Gaps today:* S4, G2, G4. *Steps:* 6.

*Feature F-12.1: Volatility forecast*

- **US-12.1.1** As a researcher, I want a forecast from daily ranges, with a fallback, so that every size and risk figure uses one number. *Builds HR7, SR1.*
  - AC1: the example day gives a variance of 4.322e-4.
  - AC2: the forecast is not used on a name where it scores below the simple average.
- **US-12.1.2** As a researcher, I want implied volatility included in the forecast, so that the market's own view counts. *Builds GR3.*
  - AC1: R² for SPY is within .02 of .46.

*Feature F-12.2: Implied against realised*

- **US-12.2.1** As a trader, I want a 30-day variance index from the real chain, so that the false VIX is gone. *Builds GR2.*
  - AC1: flat 20% volatility gives .0400.
  - AC2: with no chain there is no signal, never a default of 20.
- **US-12.2.2** As a trader, I want a verdict of dear or cheap with its range, so that I see whether options are worth selling. *Builds SR2.*
  - AC1: the correction factor is 1.066 at 60 days and 1,006 observations.
  - AC2: no verdict crosses an event.

*Feature F-12.3: Event moves*

- **US-12.3.1** As a trader, I want the move the market expects at an event, so that I can compare it with past moves. *Builds SR5.*
  - AC1: 45% at 18 days and 35% at 46 days gives an expected move of 6.4%.

**EP-13. Execute at a fair price without moving the market**
- *Capability:* Manage Listed Company Order (Public) · Manage Investment Execution (Asset) (`0328d9d336a123d239b145f5`)
- *Outcome:* No market order in options; exit within one day. *Gaps today:* TD5, TD6. *Steps:* 2.

*Feature F-13.1: Liquidity and order types*

- **US-13.1.1** As a trader, I want limit orders that step towards the market, so that I do not pay the full spread. *Builds TDR7.*
  - AC1: an option market order from any entry point becomes a limit order or is refused.
  - AC2: an order above one day's exit volume is refused.
  - AC3: an order that reduces risk is never blocked by this rule.

**EP-14. Handle dividends, expiry and events before they hurt**
- *Capability:* Manage Asset Servicing & Administration · Manage Investment Administration (Operations) (`6016c230168e6ff516f38def`)
- *Outcome:* No unplanned assignment. *Gaps today:* H7, H12, TD3. *Steps:* 2, 5, 6.

*Feature F-14.1: Dividends and assignment*

- **US-14.1.1** As a trader, I want dated dividends in option prices, and an assignment warning, so that I am not surprised before an ex-date. *Builds HR6.*
  - AC1: the three published values 3.67, 3.72 and 4.21 are reproduced.
  - AC2: the example flags the second ex-date, not the first.

*Feature F-14.2: Expiry week*

- **US-14.2.1** As a trader, I want an alert and a closing proposal in expiry week, so that a small short option does not become a large loss. *Builds TDR5.*
  - AC1: no new short option with fewer than 5 sessions left.
  - AC2: a short strike within one daily move the day before expiry produces a proposal to close.

*Feature F-14.3: Event calendar*

- **US-14.3.1** As a trader, I want earnings, dividend and macro dates for each name, so that I never sell into an event unknowingly. *Builds HR11.*
  - AC1: a missing calendar removes the idea instead of assuming no event.

**EP-15. Bring event contracts back only when they are priced right**
- *Capability:* Manage Product Development & Deployment · Manage Product & Distribution Lifecycle (`448dcb30116735d810764dd3`)
- *Outcome:* Off until pricing passes on resolved markets. *Gaps today:* B6, G5. *Steps:* 12.

*Feature F-15.1: Digital pricing*

- **US-15.1.1** As a trader, I want event contracts priced as digitals with skew, so that the edge is real. *Builds BR4, GR4.*
  - AC1: the exercise gives .532 and the book example moves from .450 to .569.
  - AC2: up plus down equals the discounted dollar.

*Feature F-15.2: Many small stakes*

- **US-15.2.1** As a risk officer, I want a stake cap for each contract and window, so that luck does not decide the result. *Builds TDR9.*
  - AC1: no contract exceeds .25% of equity and no window exceeds 1%.
  - AC2: the source stays off below 20 independent windows a month.

#### Domain 1: Manage Digital Intelligence

**EP-16. Turn forecasts into honest probabilities**
- *Capability:* Manage Predictive Analytics · Intelligence Infrastructure (`f03a10e2ebd598a7205d1acc`)
- *Outcome:* A coin flip gets no bet. *Gaps today:* O1, D1, D6, D12. *Steps:* 3, 4, 9, 10.

*Feature F-16.1: Confidence score*

- **US-16.1.1** As a trader, I want size taken from evidence, starting at no skill, so that the system cannot bet on hope. *Builds DR2.*
  - AC1: with no evidence there is no bet.
  - AC2: 60 outcomes averaging .10 give a confidence of .391 and no bet after costs.
- **US-16.1.2** As a researcher, I want weight only for sources with proven skill, so that noise has no vote. *Builds DR3.*
  - AC1: 400 outcomes at .10 give weight 0; 900 give .059.
- **US-16.1.3** As a researcher, I want sources combined by what each one adds, so that copies do not count twice. *Builds DR6.*
  - AC1: a duplicated source changes nothing.

*Feature F-16.2: Regime and attention*

- **US-16.2.1** As a researcher, I want the regime as a probability, so that noise is not called a trend. *Builds DR7.*
  - AC1: on random walks the probability stays at its prior.
- **US-16.2.2** As a researcher, I want unusual news volume as a source, so that crowd attention is measured. *Builds DR8.*
  - AC1: under 8 weeks of data there is no signal.
  - AC2: copies of one article count once.

*Feature F-16.3: Credit direction*

- **US-16.3.1** As a trader, I want debts to raise default risk and collateral to lower it, so that credit decisions are not reversed. *Builds DR4.*
  - AC1: ten liabilities give 40% and ten collateral items give 6.7%.

**EP-17. Test decisions on the code that trades**
- *Capability:* Manage Prescriptive Analytics · Intelligence Infrastructure (`3794d994220ccac0c5f83332`)
- *Outcome:* Backtest and live give the same signal for the same day. *Gaps today:* O6, O8. *Steps:* 8.

*Feature F-17.1: Backtest that balances*

- **US-17.1.1** As a researcher, I want the backtest to run live code and explain every cent, so that its results mean something. *Builds BR6.*
  - AC1: unexplained P&L is under $0.01 a step.
  - AC2: an all-cash test earns the risk-free rate and no more.

*Feature F-17.2: Scenario generator*

- **US-17.2.1** As a researcher, I want 1,000 realistic alternative histories, so that every result comes with a range. *Builds QMR3.*
  - AC1: a strategy without skill passes a 5% test 5% ± 1.4 of the time.
  - AC2: all assets keep the same days.

**EP-18. Count evidence once and trust only clean data**
- *Capability:* Manage Data Quality · Intelligence Infrastructure (`98fc1f2c8202730cc18c7360`)
- *Outcome:* No duplicate evidence; no filled or invented price. *Gaps today:* O2, O9, B12, H6. *Steps:* 1, 5.

*Feature F-18.1: Evidence counted once*

- **US-18.1.1** As a researcher, I want one scored forecast for each source, ticker and session, so that luck does not look like skill. *Builds DR1.*
  - AC1: repeating every row 78 times changes nothing.
  - AC2: a source without skill passes a 5% test 5% ± 1 of the time.

*Feature F-18.2: Clean prices*

- **US-18.2.1** As a researcher, I want real sessions and adjusted prices only, so that volatility is measured correctly. *Builds BR5.*
  - AC1: SPY has no Saturday rows.
  - AC2: a missing session is an error, never filled.

*Feature F-18.3: Tested quotes*

- **US-18.3.1** As a trader, I want implied volatility solved by us, and every quote tested, so that bad quotes never reach a decision. *Builds HR4.*
  - AC1: price to volatility and back agrees to 1e-6.
  - AC2: a crossed quote is refused.
- **US-18.3.2** As a trader, I want quotes that break price rules marked unusable, so that a data error is not mistaken for free money. *Builds TDR11.*
  - AC1: each rule catches one planted error and passes the stored chain.

**EP-19. Admit a learning model only when it beats a simple one**
- *Capability:* Manage Cognitive Intelligence · Intelligence Infrastructure (`47d0c36d80ad0bd7910d5e2b`)
- *Outcome:* No model records forecasts without a card. *Gaps today:* QM4. *Steps:* 10.

*Feature F-19.1: Model admission*

- **US-19.1.1** As a researcher, I want a card comparing each model with simple baselines, so that complexity has to earn its place. *Builds QMR4.*
  - AC1: an overfitted network is refused.
  - AC2: an admitted model starts at weight 0.

#### Domain 2: Manage Digital GPRC

**EP-20. Notice early when a model or a strategy stops working**
- *Capability:* Manage Risk Management Lifecycle · Manage Enterprise Risk (`9ead15a1c0ceafeed62bd788`)
- *Outcome:* False alarms under 1% however often we look. *Gaps today:* D10, TF3. *Steps:* 4, 7, 9.

*Feature F-20.1: Risk model scored daily*

- **US-20.1.1** As a risk officer, I want VaR and shortfall scored against results each day, so that a wrong model is caught. *Builds TFR2.*
  - AC1: 6 breaks in 250 days raise an alert; 10 raise the charge by half until a person reviews it.
  - AC2: fewer than 250 days shows "not enough history", never "passed".

*Feature F-20.2: Strategy breaker*

- **US-20.2.1** As a risk officer, I want a breaker that can be checked at any time, so that checking often does not cause false alarms. *Builds DR5.*
  - AC1: 1,000 looks give under 1% false alarms.
  - AC2: 100 results summing to −40 demote the strategy.

*Feature F-20.3: Evidence for premium sellers*

- **US-20.3.1** As a risk officer, I want unseen tail losses added before approval, so that selling insurance does not look like skill. *Builds TFR4.*
  - AC1: with no edge, approval stays under 5%.
  - AC2: a second pass on later trades is required.

**EP-21. Protect the owner from their own bad day**
- *Capability:* Manage Governance Controls · Manage Enterprise Governance (`9104df3bdcae6a6348eafe3c`)
- *Outcome:* Every override has a reason and a score. *Gaps today:* S8. *Steps:* 13.

*Feature F-21.1: Decision guards*

- **US-21.1.1** As an owner, I want to be asked for my estimate before I see the model's, so that I am not anchored. *Builds SR11.*
  - AC1: raising a limit within 24 hours of a loss above 2% is refused; lowering is allowed.
  - AC2: each override is scored against the system's choice.

**EP-22. Know the rules before others use the platform**
- *Capability:* Manage Compliance Requirements · Manage Enterprise Compliance (`32a00ff0d25d8b17824f947a`)
- *Outcome:* No outside money before written legal clearance. *Gaps today:* Not covered by any book. *Steps:* 13.

*Feature F-22.1: Clearance to serve others*

- **US-22.1.1** As an owner, I want a list of licences and duties for each country and service, so that I do not manage money for others unlawfully. *Builds NR9.*
  - AC1: with no signed clearance on record, a second client account cannot be opened.
  - AC2: each duty has an owner and a review date.

#### Domain 3: Manage Digital Backoffice

**EP-23. Charge one true cost everywhere**
- *Capability:* Manage Finance Accounting · Manage Finance (`9ae5cf43fd4ec7c92514bfbe`)
- *Outcome:* The same trade costs the same in backtest, paper and sizing. *Gaps today:* S2, S3. *Steps:* 5.

*Feature F-23.1: One cost model*

- **US-23.1.1** As a trader, I want spread, impact and fees from one model, so that paper profit is not fiction. *Builds SR4.*
  - AC1: a paper round trip in an option quoted 2.00–2.10 loses at least $10.
  - AC2: break-even volatility is 15.62% short and 14.35% long in the reference case.

#### Domain 4: Manage Digital Security

**EP-24. Prove and replay every decision**
- *Capability:* Manage Data Resilience · Manage Data Security (`8880817fc0c6d2154b4fbcb6`)
- *Outcome:* 100% of stored decisions replay identically. *Gaps today:* 14.3. *Steps:* 2.

*Feature F-24.1: Replay across versions*

- **US-24.1.1** As a risk officer, I want each decision stored with the version of its rules, so that an old decision can always be explained. *Builds NR1.*
  - AC1: a decision made before an upgrade replays to the same answer after it.
  - AC2: a failed audit write rejects the order.

**EP-25. Let only the owner loosen a limit**
- *Capability:* Manage Authentication & Authorisation · Manage Identity & Access Security (`91f9f8ed238ddb9f9904bb63`)
- *Outcome:* Every change of limit has a name, time and reason. *Gaps today:* 14.4. *Steps:* 2.

*Feature F-25.1: Owner settings*

- **US-25.1.1** As an owner, I want the decisions in 14.4 held as protected settings, so that no agent or client can loosen them. *Builds NR2.*
  - AC1: an agent or a non-admin key that raises a limit is refused and logged.
  - AC2: each default in 14.4 is active when nothing is set.

#### Domain 5: Manage Digital IT

**EP-26. Keep the engine faithful to theory**
- *Capability:* Manage Application Development · Manage Application Lifecycle (`44ba90f9798885b41bf8684a`)
- *Outcome:* Every published benchmark is a running test. *Gaps today:* B17, GO4, FP4. *Steps:* 5, 9.

*Feature F-26.1: Correct engine library*

- **US-26.1.1** As a developer, I want the engine's optimisers repaired or removed, so that no wrong tool is left to be used later. *Builds GOR6.*
  - AC1: two assets at 10% and 20% volatility get 67/33 at equal risk.
  - AC2: five identical assets get 20% each.
- **US-26.1.2** As a developer, I want the factor model repaired, so that own risk is not understated. *Builds FPR4.*
  - AC1: one factor works; own variance is 1 ± .05 in the simulation.
- **US-26.1.3** As a developer, I want all pricing in the engine, so that no formula lives in the frontend. *Builds BR10.*
  - AC1: no pricing formula remains in `frontend/src`.
  - AC2: batch and single prices agree to 1e-12.

*Feature F-26.2: Theory as tests*

- **US-26.2.1** As a developer, I want each book's numbers kept as a regression file, so that later changes cannot break theory. *Builds HR12, GR9, SR12, TDR12, TFR8, GOR7, FPR5.*
  - AC1: each row is added in the step that builds its function.
  - AC2: each corrected misprint has a note on why we differ.

**EP-27. Release each step safely**
- *Capability:* Manage Application Release · Manage Application Lifecycle (`3dcb9fc5f1d2bf11e3725dd9`)
- *Outcome:* No step goes live with a failed acceptance test. *Gaps today:* 14.3. *Steps:* 1.

*Feature F-27.1: Shadow first*

- **US-27.1.1** As a developer, I want new rules run beside old ones for 5 sessions, so that surprises appear before money moves. *Builds NR3.*
  - AC1: from step 5 on, a step that changes orders shows its differences for 5 sessions before it takes effect.
  - AC2: the engine version matches in all three places, or the build fails.

#### Domain 6: Manage Digital Inter-Operability & Automation

**EP-28. Connect brokers and markets safely**
- *Capability:* Manage Adaptors & Transports · Manage Integration Infrastructure (Middleware) (`8114419c285b5afaedfb5098`)
- *Outcome:* Each venue is checked before its first order. *Gaps today:* O13, O19. *Steps:* 5, 13.

*Feature F-28.1: Broker connection check*

- **US-28.1.1** As an owner, I want the broker connection tested with real paper keys, so that step 7 runs on real quotes. *Builds NR4.*
  - AC1: placeholder or invalid keys show "not connected" on the Brokers screen, and no order is tried.
  - AC2: a valid key returns a fresh SPY quote; the key is never printed or logged.

*Feature F-28.2: Other markets*

- **US-28.2.1** As an owner, I want foreign shares, currencies and futures through a second broker, so that I can reach any market I choose. *Builds AR4.*
  - AC1: Toyota at 3,627 yen and 156 yen a dollar is worth $23.25.
  - AC2: one gold future at 3,581.40 is $358,140 of exposure.

#### Domain 7: Manage Digital Service Orchestration

**EP-29. Turn every alert into a case that someone closes**
- *Capability:* Manage Case Handling · Manage Customer Care (`e4d6f00ee46048985971e006`)
- *Outcome:* No alert left without an owner. *Gaps today:* Alerts in TDR5, TFR2, GOR5 and reconciliation have no follow-up. *Steps:* 7.

*Feature F-29.1: Risk cases*

- **US-29.1.1** As an owner, I want each alert opened as a case with its evidence, so that nothing important scrolls away. *Builds NR5.*
  - AC1: a red VaR model, a ledger break or an expiry proposal opens one case, not one for each cycle.
  - AC2: a case closes only with a reason; the raised charge stays until it does.

**EP-30. Explain every number where it is shown**
- *Capability:* Manage Knowledge Base · Manage Service Delivery (`d0909ea276363a3c9aec956e`)
- *Outcome:* Every risk figure links to its tenet and source. *Gaps today:* Appendix A and T1–T106 live only in this file. *Steps:* 10.

*Feature F-30.1: Theory beside the number*

- **US-30.1.1** As a trader, I want to open the reason behind any figure, so that I learn while I trade and can challenge the model. *Builds NR6.*
  - AC1: VaR, confidence, hedge band and cost each open their tenet, formula and book page.
  - AC2: text comes from the knowledge graph; when it is missing, the screen says so.

#### Domain 8: Manage Digital Experience Orchestration

**EP-31. Build my own portfolio from any supported asset**
- *Capability:* Manage Self Service · Manage Stakeholder Experience Journey (`73d4a87574e4fb042df45c4d`)
- *Outcome:* From idea to approved orders on one screen. *Gaps today:* O15, O17, GO1, GO2. *Steps:* 3, 9.

*Feature F-31.1: Portfolio builder*

- **US-31.1.1** As a trader, I want to pick assets, set limits, choose a method and propose orders, so that I can build any supported portfolio myself. *Builds AR3.*
  - AC1: 5 stocks, 3 funds and Bitcoin are solved, approved once, and end within one minimum order of target.
  - AC2: best expected growth gives no positions until a forecast is proven.
  - AC3: if one order is refused, the resulting portfolio is shown.

*Feature F-31.2: Honest Optimise page*

- **US-31.2.1** As a trader, I want the Optimise page corrected now, so that I do not act on wrong correlations. *Builds GOR2.*
  - AC1: SPY and Bitcoin since 2023 show .35 ± .01.
  - AC2: a failed solver shows an error, never weights.

#### Domain 9: Manage Digital Channels

**EP-32. Show risk where decisions are made**
- *Capability:* Manage Web Portals · Manage Online Channels (Web) (`07b0a4d9b4391eff6c1f407b`)
- *Outcome:* Limits, tails and costs on one Risk page. *Gaps today:* Panels missing. *Steps:* 8, 9.

*Feature F-32.1: Decision panels*

- **US-32.1.1** As a trader, I want the price of each limit beside it, so that I know what a limit costs me. *Builds GOR5.*
  - AC1: a limit that is not reached shows 0.
  - AC2: no button or code loosens a limit from this figure.
- **US-32.1.2** As a trader, I want a tail panel for each holding, so that I see fat tails before they bite. *Builds TFR6.*
  - AC1: tail indices match the table in 11.4 within .05.
  - AC2: with fewer than 40 tail points, the pooled value is shown and said.

#### Domain 10: Manage Digital Workspace

**EP-33. Learn from every trade, taken or refused**
- *Capability:* Manage Digital Workspace Transactions · Manage Digital Workspace Orchestration & Experience (`fd98e95db513795059155321`)
- *Outcome:* Every order has a journal entry. *Gaps today:* S6. *Steps:* 11.

*Feature F-33.1: Trade journal*

- **US-33.1.1** As a trader, I want expected against realised for every trade, so that I improve from facts. *Builds SR9.*
  - AC1: refused and declined trades are scored as if taken.
  - AC2: when the remaining edge is below the closing cost, a close is proposed.

#### Domain 11: Manage MarCom Orchestration

**EP-34. Publish only performance claims we can prove**
- *Capability:* Manage Campaign Governance · Manage Digital MarCom Governance (`ff9c076912072a37bfd84df0`)
- *Outcome:* No published figure without its band and basis. *Gaps today:* Not covered by any book. *Steps:* 8.

*Feature F-34.1: Claims check*

- **US-34.1.1** As an owner, I want every public figure checked before it is published, so that I never mislead a future client. *Builds NR7.*
  - AC1: a claim without net-of-cost results, error band, period and paper-or-live label cannot be exported.
  - AC2: past fitted results are never exported as expected results.

**EP-35. Ask before we contact or store**
- *Capability:* Manage Consent Management · Manage Digital MarCom Intelligence (`d03beb171cb0cb30ad913507`)
- *Outcome:* No message or profile without recorded consent. *Gaps today:* Not covered by any book. *Steps:* 13.

*Feature F-35.1: Consent record*

- **US-35.1.1** As a future client, I want to give and withdraw consent for each purpose, so that my data is used only as I agreed. *Builds NR8.*
  - AC1: no marketing message is sent without consent for that purpose.
  - AC2: withdrawing stops use at once and is recorded.

### 15.6 Epics by build step

```mermaid
flowchart LR
  S1["1<br/>Evidence once"] --> S4["4<br/>No evidence,<br/>no bet"]
  S2["2<br/>Gate sees<br/>all risk"] --> S4
  S3["3<br/>Wrong numbers<br/>on screen"] --> S5["5<br/>Prices, assets,<br/>costs"]
  S4 --> S5 --> S6["6<br/>Volatility"] --> S7["7<br/>Risk complete"] --> S8["8<br/>Backtest on<br/>live code"] --> S9["9<br/>Whole book and<br/>builder"]
  S9 --> S10["10<br/>Breadth and<br/>signals"]
  S9 --> S11["11<br/>Option book"]
  S9 --> S12["12<br/>Event<br/>contracts"]
  S10 --> S13["13<br/>Other markets,<br/>other people"]
  S11 --> S13
```

| Step | Epics touched |
|---|---|
| **1** | EP-18, EP-27 |
| **2** | EP-01, EP-13, EP-14, EP-24, EP-25 |
| **3** | EP-08, EP-10, EP-16, EP-31 |
| **4** | EP-16, EP-20 |
| **5** | EP-09, EP-10, EP-14, EP-18, EP-23, EP-26, EP-28 |
| **6** | EP-10, EP-12, EP-14 |
| **7** | EP-02, EP-03, EP-08, EP-20, EP-29 |
| **8** | EP-07, EP-17, EP-32, EP-34 |
| **9** | EP-04, EP-05, EP-16, EP-20, EP-26, EP-31, EP-32 |
| **10** | EP-02, EP-09, EP-11, EP-16, EP-19, EP-30 |
| **11** | EP-06, EP-08, EP-10, EP-11, EP-33 |
| **12** | EP-15 |
| **13** | EP-10, EP-21, EP-22, EP-28, EP-35 |

An epic closes when all its stories do, so most close late. **What can be used early:** after step 4 the platform stops making unfounded trades; after step 7 its risk figures can be trusted; after step 9 any supported portfolio can be built.

### 15.7 Ready and done

- **Ready:** the upgrade's entry has its formula, units, bad-input rule, benchmark and files; earlier steps are done; any owner decision is made or its default accepted.
- **Done:** every acceptance criterion is a passing test; the full suite passes; gate, order and ledger changes have a Postgres test; stored decisions still replay; from step 5, five shadow sessions have been reviewed; the screen uses the plain name of the figure and links to its tenet (EP-30, once built).

### 15.8 Capabilities left out

These belong to the twelve domains but nothing in the plan needs them: property, fleet, operational and physical assets, human resources and procurement (Backoffice); field, voice and physical channels (Channels); IoT, robotics and blockchain (Interoperability); physical perimeter and industrial systems (Security); partner, lead and campaign delivery (Service, Experience, MarCom); fund dissolution, private agreements and creditor rights (core). They return only if the business changes, not to fill the map.

---

## 16. Book register

| Week | Book | Findings / upgrades | Main target | Status |
|---|---|---|---|---|
| 1–2 | Baxter & Rennie, *Financial Calculus* | Bn / BRn | Pricing and hedging foundations | **Done** |
| 1, 4 | Downey, *Think Bayes 2* | Dn / DRn | Skill and calibration as posteriors (O1, O2) | **Done** (both tracker entries) |
| 2–3 | Hull, *Options, Futures and Other Derivatives* | Hn / HRn | Greeks, trees, dividends, VaR, volatility | **Done** (both tracker entries) |
| 3 | Gatheral, *The Volatility Surface* | Gn / GRn | Smile, SVI, Heston calibration | **Done** |
| added | Jacquier & Kondratyev, *Quantum ML and Optimisation in Finance* | QMn / QMRn | Portfolio choice, breadth, scenarios | **Done** |
| 4 | Sinclair, *Volatility Trading* | Sn / SRn | Volatility forecasts, hedging bands | **Done** |
| 5 | Taleb, *Dynamic Hedging* | TDn / TDRn | Greek P&L, discrete hedging | **Done** (vanilla and binary options) |
| 6 | Taleb, *Statistical Consequences of Fat Tails* | TFn / TFRn | ES, tail risk | **Done** (core chapters) |
| 6 | *A Gentle Introduction to Optimization* | GOn / GORn | Portfolio sizing | **Done** |
| 7 | *ML and Factor-Based Portfolio Optimization* | FPn / FPRn | Factor exposure | **Done** |
| 7 | *From Principal Subspaces to Principal Components* | PCn / PCRn | PCA factors | Next |
| 7–8 | *Learn PostgreSQL 16*; *PostgreSQL 16 Administration Cookbook* | PGn / PGRn; PAn / PARn | Ledger performance, recovery | To do |
| 8 | *Observability Engineering*; *Learn Grafana 10.x* | OEn / OERn; GFn / GFRn | Tracing, dashboards | To do |
| 9 | Chan, *Quantitative Trading* | Cn / CRn | Backtest discipline | To do |
| 9 | Halls-Moore, *Successful Algorithmic Trading* | HMn / HMRn | Event-driven backtest on the live path | To do |
| 10 | Tulchinsky, *Finding Alphas* | TUn / TURn | Signal design, crowding | To do |
| 10 | Jansen, *ML for Algorithmic Trading* | Jn / JRn | Walk-forward, deflated Sharpe | To do |
| 11 | *Forecasting* | Fn / FRn | Naive baselines | To do |
| 11 | *Building AI Agents with LLMs, RAG and Knowledge Graphs* | AIn / AIRn | Agent tool layer | To do |
| 12 | *Graph Data Science with Python and Neo4j* | GDn / GDRn | Exposure graph | To do |
| 12 | Sutton & Barto; *Multi-Agent RL* | SBn / SBRn; MAn / MARn | When RL is justified | To do |

---

## Appendix A: why each pricer is correct

*Tracker, week 1: "one-page note on why each pricer is correct under risk-neutral pricing."*

**Common argument.** Find Q under which the discounted, dividend-reinvested stock e^(−(r−q)t)·S_t is a martingale (Girsanov changes only the drift, to r − q). Then E_t = E_Q[e^(−rT)X | F_t] is also a martingale. By the representation theorem dE = φ dZ, so holding φ of the stock and the rest in cash is self-financing and pays exactly X. Any other price is an arbitrage. A pricer is therefore correct if it computes **E_Q[e^(−rT)X] with drift r − q**.

| Pricer | Why it is correct | What proves it | Where the argument stops |
|---|---|---|---|
| **Black-Scholes** (`black_scholes.rs`) | S_T is log-normal under Q with forward S·e^((r−q)T). The code prices on S·e^(−qT), which is Merton's form and the book's p. 109 formula | Book examples in 4.3; parity; the pricing PDE | Constant volatility, no jumps |
| **American lattice** (`american.rs`) | Discrete martingale measure at each node (chapter 2), with max(continuation, exercise) giving the supremum over stopping times (p. 94) | Equals European for a call with q = 0; converged put benchmark 4.4867 | Dividends as a yield, not dated cash |
| **Monte Carlo** (`monte_carlo.rs`) | Direct sample mean of the discounted payoff under Q | Within 4 standard errors of closed form | Sampling error, which it reports |
| **FFT** (`fft_pricing*.rs`) | Same expectation, computed from the characteristic function under Q | Agrees with closed form | Grid and damping error |
| **Heston** (`heston.rs`) | Discounted stock is a martingale: φ(−i) equals the forward, and this is tested. So there is no arbitrage | Parity; tends to Black-Scholes as ξ → 0; reference value | **Incomplete:** two sources of risk, one stock. Q is not unique (Harrison-Pliska, p. 197), so parameters must be calibrated to option prices. Stock alone does not hedge it: a second option is needed |

The Heston row is the important one. Its parameters are Q-parameters: κ and θ from calibration include a volatility risk premium and must not be used as a forecast of realised volatility.
