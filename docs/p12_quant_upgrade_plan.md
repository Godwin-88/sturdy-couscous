# P12: Quantitative Upgrade Plan

**Status:** all 24 books done (2026-12-31). All 14 steps of [section 14](#14-order-of-work) are built, tested and on `main`; each has its "as built" section from [14.6](#146-steps-1-to-4-as-built) to [14.23](#1423-step-14-as-built-gdr6-sbr3-sbr4-air6-sbr5-waits). Left: what only the owner or time can bring (14.23).
**Architecture:** 12 domains, 43 epics, 92 features, 144 user stories and 291 acceptance criteria in [section 15](#15-solution-architecture).
**Reading source:** `Strategic reading timetable.xlsx` (12 weeks from 2026-12-28).
**Code:** GraphAlpha (`agent/`, `api/`, `backtest/`) and the Rust `quant_engine` (psychic-invention, `src/`).
**Rules:** this plan adds to the Quant Engineering Standard in `CLAUDE.md` and never relaxes it.

Contents: [1. What the system is for](#1-what-the-system-is-for) · [2. Observations so far](#2-observations-so-far) · [3. How each book is used](#3-how-each-book-is-used) · [4. Book 1: Baxter & Rennie](#4-book-1-baxter--rennie-financial-calculus) · [5. Book 2: Think Bayes 2](#5-book-2-downey-think-bayes-2) · [6. Book 3: Hull](#6-book-3-hull-options-futures-and-other-derivatives) · [7. Book 4: Gatheral](#7-book-4-gatheral-the-volatility-surface) · [8. Book 5: Quantum ML](#8-book-5-jacquier--kondratyev-quantum-machine-learning-and-optimisation-in-finance) · [9. Book 6: Sinclair](#9-book-6-sinclair-volatility-trading) · [10. Book 7: Taleb, Dynamic Hedging](#10-book-7-taleb-dynamic-hedging) · [11. Book 8: Taleb, Fat Tails](#11-book-8-taleb-statistical-consequences-of-fat-tails) · [12. Book 9: Optimization](#12-book-9-guenin-könemann--tunçel-a-gentle-introduction-to-optimization) · [13. Book 10: Factor portfolios](#13-book-10-conlon-cotter--kynigakis-machine-learning-and-factor-based-portfolio-optimization) · [14. Order of work](#14-order-of-work) · [15. Solution architecture](#15-solution-architecture) · [16. Book register](#16-book-register) · [17. Book 11: Principal components](#17-book-11-plaut-from-principal-subspaces-to-principal-components-with-linear-autoencoders) · [18. Book 12: PostgreSQL](#18-book-12-postgresql-16-administration-cookbook) · [19. Book 13: Observability](#19-book-13-majors-fong-jones--miranda-observability-engineering) · [20. Book 14: Grafana](#20-book-14-salituro-learn-grafana-10x) · [21. Book 15: Chan](#21-book-15-chan-quantitative-trading) · [22. Book 16: Halls-Moore](#22-book-16-halls-moore-successful-algorithmic-trading) · [23. Book 17: PostgreSQL manual](#23-book-17-postgresql-16-documentation-official-manual) · [24. Book 18: Tulchinsky](#24-book-18-tulchinsky-et-al-finding-alphas) · [25. Book 19: Jansen](#25-book-19-jansen-machine-learning-for-algorithmic-trading) · [26. Book 20: Diebold](#26-book-20-diebold-forecasting) · [27. Book 21: AI Agents](#27-book-21-raieli--iuculano-building-ai-agents-with-llms-rag-and-knowledge-graphs) · [28. Book 22: Graph Data Science](#28-book-22-eastridge-graph-data-science-with-python-and-neo4j) · [29. Book 23: Sutton & Barto](#29-book-23-sutton--barto-reinforcement-learning-an-introduction) · [30. Book 24: Multi-Agent RL](#30-book-24-albrecht-christianos--schäfer-multi-agent-reinforcement-learning) · [Appendix A: why each pricer is correct](#appendix-a-why-each-pricer-is-correct)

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

**Where it stands.** The third commitment is largely met: the gate, OMS, approvals and replay are the strongest part of the system. *Corrected after books 17 and 19: the gate judges each order well, but it cannot see a price fall, an order still waiting to fill, or a second order at the same moment (J1, PG1 to PG3).* The first two are not. Theory reaches the *label* on a trade more reliably than it reaches the *number*, and the backtest tests different code from the live agent. That gap is what the plan closes. *Checked with book 22: today no formula in the graph can be calculated at all, so theory has never produced a signal (GD1).*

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

**DR6. Combine sources by evidence** (D8). *Weights as amended by FR3.*
- *Principle:* Independent evidence multiplies odds (ch. 6).
- *Change:* Expected edge is IC′·R⁻¹·z, where R is the correlation between sources, shrunk toward high correlation until measured.
- *Spec:* Combined edge e = ICᵀR⁻¹z; P(win) = Φ(e/√(1 − ICᵀR⁻¹IC)). R is shrunk, R ← (1 − k)R + k·R₀.₉, with k = 1 for no shared history. R must be positive definite (smallest eigenvalue > 1e-6), else use R₀.₉. *Benchmarks:* the values below.
- *Files:* engine `src/alpha/combine.rs`.
- *Accept:* At IC 0.05 and a one-sigma forecast: one source gives P(win) 0.520; three independent 0.560; three at correlation 0.9 give 0.521. A duplicated source changes nothing. A source with near-zero skill gives a near-zero bet.

**DR7. Regime as a posterior** (D12, O11, O12). *The model behind L and A: MAR1.*
- *Change:* P(regime given data) from likelihoods and base rates, summing to 1 over regimes, with transition persistence as the prior. Until then, stop showing the current number as a percentage. Forecasts are weighted over regimes (T19) instead of using one label.
- *Spec:* P(k | x) ∝ L_k(x)·Σⱼ P(j)·A_jk, summing to 1; A is the daily transition matrix. A missing feature has likelihood 1, so the prior stands. Updated once per session. *Benchmark:* prior 30%, true-pass 100%, false-pass 66% gives 39.4%.
- *Files:* `agent/regime_agent.py`, engine; screens that print confidence.
- *Accept:* On simulated random walks the posterior stays at the prior. Of the times it says 70%, it is right about 70% on simulated regimes.

**Priority C: new behavioural data**

**DR8. News surprise** (T21). *Counts the dated rows of TUR3.*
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
- *Accept:* λ_J = 0 equals Heston and ξ → 0 equals Merton's series, both to 1e-6. Table 5.3 skews −.133, −.135, −.133. At 21 sessions, table 5.5 against Heston's fit in table 3.2: the skew from the money to two deviations below is steeper (−.166 against −.132; the market −.160). At the money it is not (−.127 against −.134): *corrected in step 9, this plan first said that it was.*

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

**Forecasting volatility.** Share of the differences in next-month variance explained, measured on **logarithms** (in plain variance, where a few crash months decide, SPY reaches only about .18), on the second half of 2005–2026, which the fit never saw:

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

**SR3. Hedge by band** (S5, T65; completes BR9). *Yardstick for SBR3.*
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

**TDR1. Greek P&L in the blotter** (TD1; tracker build). *`position_marks` is created earlier, by JR1.*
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

Everything in sections 4 to 13 and 17 to 30, the asset work in 14.5 and the new requirements in 15.4, in the order it will be built. Each step is a separate change with its tests, and a step is finished only when every acceptance test it names passes.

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
| Backtest engine | **HMR1**, checked by BR6's identity | Both present engines |
| Price history | **HMR2**, with BR5's rules for sessions and adjustments | Every direct download |
| Test for mean reversion | **HMR4**, as the input of DR7 | The fixed threshold behind O11 |
| Principal components | **PCR2**, reported through PCR1 | The PCA part of FPR4; both Python versions |
| Combining sources | **DR6** with the weights of **FR3**; TUR2 supplies the correlations | The plain skill-weighted mean |
| Value of the book | **JR1**; TDR1 reads the same marks | The value at the last fill |
| Loss at which a strategy stops | **TUR4** for one strategy; the portfolio limit stays above it | – |
| Correction for searching | **JR2** on CR2's log, then the deflated ratio in promotion | – |
| News | **TUR3** for tone; DR8 for the number of articles, on the same rows | The headline average |
| Market regime | **MAR1**, a hidden Markov model that fills in **DR7**'s formula; direction from HMR4 | The thresholds in `regime_agent.py`; on-or-off strategies |
| Hedging band | **SR3**. SBR3 may later correct its width and centre | – |
| Company links | **GDR3**, dated, in Postgres | Undated links in Neo4j, which becomes a picture |
| Forecasts from neighbours | **GDR5**; GDR6 only if it beats it | – |
| Old rule against new rule; live against backtest | **NR3** for the first, **CR3** for the second | They answer different questions; both stay |

### 14.2 Steps

| Step | Work | Builds | Why here | Done when |
|---|---|---|---|---|
| **1** | Count evidence once | DR1, NR3 (O2) | **Dated:** outcomes start to resolve on 2027-01-04 | Repeated rows change nothing |
| **2** | Gate refuses risk it cannot see | HR1, TDR4, TDR5, TDR7, AR1, NR1, NR2 (O16, O19) | The last defence approves the worst trade today | 30 straddles refused from every entry point |
| **3** | Wrong numbers a user can act on | BR1, BR2, DR4, GOR2, SR2's removal of `iv_rank` (GO1) | Small, independent, live | Hull's hedges: 1,200 and 14,900 shares |
| **4** | Sizing without evidence is zero | DR2, DR3, TFR4 (O1, O3, O4) | No order should be approved before this | A coin flip gets no bet |
| **4a** | Run safely: true value and limits, recover, restrict, and know when something fails | AIR3, JR1, PGR1, PGR2, OER1, PAR1, PGR4, PAR2, PAR3, PGR3, PAR4, PAR5, PAR6, OER2, OER4, OER3, GFR1, GFR2 | **Dated too:** outcomes from 2027-01-04 cannot be recreated if lost. JR1, PGR1 and PGR2 must be in place before the first order can fill | A headline cannot change the graph; a falling price trips the breaker; two orders at once cannot pass a limit; a backup is restored and replayed; a refused broker read says "unknown" and someone is told |
| **5** | Prices, quotes and costs | HMR2, TUR3, GDR3, AIR1, AIR4, AR2, BR5, BR3, BR10, HR4, HR6, TDR11, SR4, NR4 (O10, O18) | Everything later reads these | Same option, same delta on every screen |
| **6** | Volatility and regime | HR7, GR2, SR1, FR2, GR3, GR1, HR5, HR11, SR5, SR2, DR7, MAR1 | Needs clean prices | Tables 7.4 and 9.4 reproduced; 2008 and 2020 recognised as crises |
| **7** | Risk in the gate, complete | HR2 as TFR1, TFR2, FPR1, HR3, GR5, HR8, TDR2, TDR3, TDR6, TDR8, QMR5, TFR3, TFR5, NR5, OER5, MAR3 | Needs the forecast from 6 | VaR broken on about 1% of days, without clusters; one scenario function |
| **8** | Backtest on the live code | HMR1, BR6, CR1, CR2, JR2, JR3, CR3, TUR4, QMR3, SR10, TDR10, TFR6, NR7, SBR1, SBR2 (O6–O9) | Makes every later claim testable | Unexplained P&L under $0.01; zero skill passes 5% of the time |
| **9** | Whole-book decisions | QMR2 as GOR1, FPR2, GOR3, GOR4, GOR5, GOR6, FPR4, PCR2, AR3 (O15, O17), BR7, BR8, GR6, DR5, DR6, FR3, SR8, MAR2 | Needs 4, 7 and 8 | No forecast, no order; one asset equals Kelly; every answer carries its proof |
| **10** | Breadth and signals | QMR1, FPR3, PCR1, QMR4, HMR3, FR1, SR7, TUR1, TUR2, HMR4, DR8, NR6, GDR1, GDR2, GDR4, GDR5, AIR2, AIR5 (O5, O11, O12) | Needs costs (5) and the backtest (8) | Evidence dashboard shows a date for each source |
| **11** | Option book | BR9, SR3, HR9, TDR1, SR9, SR6, GR7, HR10, GR8, TFR7 | Needs 6, 7 and 9 | Greek P&L adds to the ledger to the cent |
| **12** | Event contracts | BR4, GR4, TDR9 | Off today; stays off until done | .450 → .569; policy limits in the gate |
| **13** | Guards on ourselves; simulation | SR11, QMR6, AR4, NR8, NR9 | Independent; last because nothing depends on it | Overrides are scored |
| **14** | Learning agents: graph network, learning by reward, research team | GDR6, SBR3, SBR4, AIR6, SBR5 | Needs dated links (from 5), the regime (6), the simulator (8), the whole-book decision (9), linear neighbours (10) and the option book (11) | Each beats the simpler method below it on unseen data, in its worst seed too; or the page says "refused", with the numbers |

O13 needs the owner: real Alpaca paper keys, before step 7 can be tried with real quotes. O14 (engine methods never called) ends with QMR2 in step 9; whatever is still unused then is deleted.

The regression files HR12, GR9, SR12, TDR12, TFR8, GOR7, FPR5, CR4, HMR5, TUR5, JR4, FR4, AIR7, GDR7, SBR6 and MAR4 grow with the steps: each row is added in the step that builds its function.

### 14.3 How each step is built

1. **Engine first.** Numbers go into `quant_engine` with their theory tests. Then `QUANT_ENGINE_REF` is changed in all three places together (`ci.yml`, `api/Dockerfile`, `agent/Dockerfile`).
2. **Migrations** are numbered from `005`, can be applied twice, and never rewrite stored decisions. New gate inputs are part of the recorded request, so old decisions still replay: each request carries the version of its rules.
3. **Tests:** the acceptance line of each upgrade, plus the full suite. Anything in the gate, orders or ledger has a Postgres test.
4. **Switches:** every step that changes orders runs beside the old rule in shadow for at least 5 sessions, with the difference shown. Steps 1 to 4a are exceptions: they only stop wrong trades, so they apply at once.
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
| When a strategy is halved and stopped | At the median and at the 90% point of its simulated worst loss | TUR4 |
| Age at which a price is too old for the loss limits | 15 minutes in market hours; then no new risk | JR1 |
| Where the second, encrypted copy of the backups is kept | **You choose;** until then it stays on this computer, and the dashboard says "one place only" | PAR1 |
| Records that may be lost, and time to be back | 5 minutes, 30 minutes | PAR1 |
| Where alerts are sent | **You choose** (e-mail is enough); until then they only show in the app | GFR2 |
| How long system events are kept | 90 days, then daily totals | OER2 |
| What a learning agent may decide | Corrections to hedging and order timing, within fixed bounds; never direction or total size | SBR3–SBR5 |
| Who promotes a learning agent to real money | Only you | SBR4 |
| Source of company links (fund holdings, customers) | Free ones first: fund providers' lists and annual reports | GDR3 |
| What the chat agent may spend | A daily sum that **you choose**; until then 100 runs a day | AIR5 |
| Earnings and dividend calendar, option chain feed | To be chosen; features that need them stay off until then | HR6, HR11, GR1 |

**The reading is complete:** all books of the timetable, and one added, are in the plan. New knowledge now comes from our own results.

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

### 14.7 Menu and Workspace as built

Built on the branch `graphalpha-step-4a`; not on the running platform yet.

- **Menu:** eight menus in the order of the work: Today, Workspace, Invest, Protect, Research, Results, Operate, Settings. A menu opens in place; an open item keeps its list on the left. Old addresses still work. Pages that wait for a later step say which one: Overrides (13), Days and Live against backtest (11), Cases (7), Health and Alarms (4a).
- **Workspace:** up to six charts on a page, any number of pages up to 50. The page sets symbol, period and source; each chart can follow it or keep its own, and each line can have its own source and series.
- **Comparing:** any assets on shared dates. Prices start at 100, yields keep their percent in a pane of their own; also ratio, difference, and equal movement.
- **Implied volatility** is solved by the engine from the middle of the quote, with the forward price from put-call parity (Hull ch. 11, 15 and 18). The data vendor's own figures jumped where calls meet puts.
- **Today** shows the platform's own book when no Alpaca account is connected. An unknown value is shown as unknown; before, an empty book was shown as $10,000.
- **Mix over time** waits for the daily record of holdings (step 11).

### 14.8 OER1 as built

- A broker that cannot be read is `unknown`, with the reason, in `reconciliation_runs`. It trips no kill switch and counts as no check.
- An order that adds risk at a real broker needs a good comparison of the last 15 minutes, at any hour (crypto never closes). If it is older, the platform tries once more just before the order. Exits always pass. The facts are stored with the decision, so it replays.
- A difference found just before an order, in a symbol whose fill is still on its way, is `unknown`; the next cycle judges it.
- Real-money Kraken orders are refused until the platform can read the holdings there.
- **Also found and repaired:** six imports failed in the agent's container, so crypto symbols were not translated for Alpaca, option legs lost their underlying and strike in the risk book, and the crypto price history was empty. The attestation of the fund would have written a net worth of 0 when the account could not be read.

### 14.9 PAR3, PGR3 and PAR4 as built

- **One pool** (`common/db.py`, used by the API, the agent and the connectors): at most 10 connections for each process, tested before use, 10 s a statement (3 s in a gate decision, 30 s for reports), 2 s for a lock, 15 s idle in a transaction. A limit reached in the gate refuses the order.
- **Without the database no cycle runs** (part of PAR5). Before, the risk agent and the loop went on with an assumed net worth of $10,000.
- **The database refuses** unknown states, more filled than ordered, a closed position with a quantity, and a change of state that the state machine does not have. Old rows that break a rule are reported and never stop a start.
- **Evidence** is one row for each entry. The chains so far are copied with their hashes unchanged. Each chain is recomputed every day and after a restore; a changed entry is an alarm that names its place.
- **Also repaired:** an order accepted just before a crash was never asked about again and used up the limits for good; it is now looked up at the broker after two minutes.

### 14.10 PAR2, PAR5 and PAR6 as built

- **Four logins** (`infra/postgres/migrations/roles.sql`, applied by `start.sh` before and after the migrations): `ga_owner` owns the tables and nobody can log in with it; `ga_app` runs the platform; `ga_read` is for dashboards and sees no people, keys or connector settings; `ga_backup` copies the database. The administrator's password no longer reaches the API, the agent or a relay.
- **The record can only grow.** `ga_app` cannot change or delete a decision, an order event, a fill, a cash entry, a comparison or an evidence entry. All tests of the trading core run with its rights.
- **The server** has its settings in `infra/postgres/postgresql.conf`, each with its reason. Checksums are switched on at the next start, in a stop of seconds. All services restart by themselves and listen on this computer only.
- **Rehearsal:** `scripts/rehearse_migrations.sh` applies every migration twice to the newest backup, or in CI to the tables of the last release, and compares a hash of every stored record. On the backup of 2026-12-31: 157 decisions, 314 events and 195 comparisons unchanged, under 5 seconds a round.

### 14.11 OER2, OER4, OER3, GFR1 and GFR2 as built

- **Events** (`common/events.py`, `system_events`): each cycle, order and changing request is one trace; each step has its time, how it ended and why. Equal reasons count together. Only listed field names are kept and anything that looks like a key is removed. A thread of its own writes them, so an order never waits for one. After 90 days daily totals remain. *Left out:* quick, successful reads by the open screens; they would bury the rest.
- **A cycle says how it ended.** Before, a cycle that failed early left no row at all, and the counter went up as if it had finished. A cycle that ran on old prices is now `unknown`, not `ok`. The next cycle starts five minutes after the last one *started*. Between cycles, orders at a broker are looked at every 30 seconds.
- **Health** (`/health/ready`, Operate → Health): nine parts, each with its age. A stopped part changes its own line and no other. `/health` and `/health/live` only say that the process answers.
- **Five promises** (`agent/trading/promises.py`) with the budget arithmetic of the book, reproduced in a test. Every failed cycle of 30 December gives one urgent alarm at the fourth, not 161.
- **Alarms** (`agent/trading/alarms.py`, Operate → Alarms). *Changed from the plan:* the platform sends them itself, not Grafana. It knows the exchange's holidays, the rules are tested on Postgres in CI, and nothing more has to run. The API's process watches, so a silent agent is noticed; it can also write when the database is down. The e-mail account is entered under Settings → Connections → Alarms.
- **Three dashboards** (`infra/grafana/`, `./start.sh --with monitoring`), read with `ga_read`. Every query and link is tested. The promises show the same figures as the app. Panels for what is not built say so.
- *Still open here:* a stopped computer cannot write. The missing daily "all is well" is the sign for that.

### 14.12 Step 5 as built so far: HMR2, BR5, AR2

- **Prices** (`agent/trading/prices.py`): stored as traded, adjusted at each reading, any past moment readable again. Compared with Yahoo's own adjusted returns on 11 names since 2015: at most 6 bp apart on the worst day. *Found:* three places that invented prices when none came (a random walk for Bitcoin, one for any ticker, a straight line from 100 to 120); vector models that lined up tickers by position; two days of mourning missing from the exchange calendar.
- **Held prices** (Operate → Prices): the owner can confirm one. *Changed from the plan:* the next session also confirms a jump, except one that looks like a split; otherwise every bad-news day would wait for ever with one source.
- *Moved to step 6:* the check of range volatility against closes. Nothing uses range volatility yet.
- **Assets** (`agent/trading/register.py`, Invest → Assets). Without Alpaca, names are added as they are looked up. The agent opens positions only in the universe "Agent", which starts with the five funds it had. *Found:* the gate approved an unknown name if it had a price history. *Open:* members carry dates and any day can be asked for, but the backtest still takes a list of names; it uses the members of each day with step 8 (QMR1).
- **The Assets page, the front door to everything that can be traded** (`agent/trading/screener.py`, `where.py`, 017). Built around the asset, not the provider.
  - *All names:* Alpaca's whole list (14,015) with return, volatility, worst fall, beta and volume, measured in 77 seconds a day. A full year only for the 6,105 names that trade over $1 million a day; a figure without enough days stays empty.
  - *All coins:* 1,248 coins of Kraken, Binance, Bybit, OKX and Coinbase, one row each. A price more than 10% from Alpaca's is another coin with the same letters and is not used. Coins that Alpaca does not trade are for looking at.
  - *Where to trade:* the cost of a chosen amount from each order book with the fee, in dollars. *Found:* one USDT was worth $0.9987; counting it as a dollar moves the ranking by 0.13%, more than most spreads. The fees of Bybit, OKX and Coinbase could not be confirmed on their own pages, so they are shown as unknown.
  - *Lists that follow filters,* compare two to six names on the days they share, and weights for a selection by the method of GOR2, beside what it did on later quarters. The optimiser with proof stays in step 9.
  - Crypto signals and Event contracts are now views of this page; their addresses are unchanged.
  - *Found:* one exchange that Alpaca's library does not know (TXSE) made it refuse the whole list.
- **One option pricer** (engine 0.3.0, `src/option.rs`, `quotes.rs`; HR2 to HR6, SR4, TDR11).
  - American options with each cash dividend and the Treasury's rate for the option's own expiry (`common/treasury.py`, 018, `pricing_context.py`). Our own volatility from the midpoint, the bid and the ask; a supplier's figure is not used. No rate, dividends or two-sided quote: no Greeks, and no new risk.
  - Every quote is tested without a model: order and convexity in the strike, parity with dividends, longer never cheaper. *Found while building the page:* a broken rule names two or three quotes, and marking them all let one stale quote condemn half a chain. The quote that breaks most rules is now taken out first and the rest tested again.
  - One price list for costs (`costs.py`) used by sizing, scoring, paper fills and backtests.
- **The Options workspace** (`frontend/src/components/options/`, `option_view.py`): names, expiries, chain, volatility, ideas, holdings and hedge; a position of up to four contracts is built from the chain, with its cost in and out, most to win and lose, Greeks and value lines before the order. *Found:* a spread was sent as separate orders; the chat dropped the first leg; the ideas assumed an account of $10,000.
- **Risk, Holdings and Orders** (`book_view.py`, `components/book/`, `components/orders/`). One view of the book with the gate's own numbers; a test compares its value at risk, size and one-name share with the gate's for the same book.
  - *Found and removed:* invented hedge figures on the Risk page; a stress test that moved options in a straight line and assumed $10,000; "knowledge-graph weights" that were equal weights; a check of the C++ engine that no longer exists. Portfolios returns with step 9, the full scenario grid with step 7 (HR3).
  - *Found and fixed:* the order preview assumed $100 when it had no price; an order that was only accepted was reported as filled; coins were counted as options.
- *Open in the option items:* the rule "forecast edge above cost plus the volatility difference" (SR4 with GR6) needs the forecast of step 6. The test on a stored day of SPY quotes (HR4, TDR11) waits for the first day recorded from Alpaca.
- **Tried on real quotes** (31 December 2026, SPY and AAPL): 279 of 438 SPY quotes for 8 January pass (73 had no bid), at-the-money volatility 14.4% (8 January) to 16.2% (19 March, with its dividend). *Found:* the page listed one expiry of 36, because Alpaca answers up to the coming weekend unless asked for more.
- **News that can be tested later** (TUR3, 019, `agent/trading/news.py`). Each item once, with the moment we first saw it; copies fold into the first report; tone or none. *Found:* four of six general feeds had closed (Reuters, WSJ, Yahoo); "gain" was counted in "again" and "rate" in "operator"; a failed model call counted as neutral. The move over 3 days and the reversal over 5 are recorded as two sources without weight. The News page shows stories, names and feeds.
- **The reader cannot act, the actor cannot read** (AIR4, `common/reader.py`). A model without tools turns headlines into fixed fields; the model with tools never sees them. 40 hostile texts in five languages: no draft and no text through. A ticker must be written as one: `$ON`, capitals beside a trading word, or a company's name.
- **Every number checked against its source** (AIR1, `agent/answers.py`). 60 planted errors: all found, no correct number refused in that set. A sentence that says an order was placed is replaced, whatever its words. New numbers come from a calculator that accepts only known inputs.
- **Dated links between companies** (GDR3, 020, `agent/trading/edges.py`). Same sector, same funds (13 State Street lists), same news, same movement without the market; any past day reads the same for ever. *Open:* customers from annual reports are built, but the SEC wants a contact address: Settings, Connections, SEC EDGAR.
- **Quotes seconds apart** (engine 0.4.0). *Found:* the figure of 279 of 438 above hid that **none** of the 88 SPY quotes within 3% of the price passed. The rules assume one moment, and the test gave up after 40 rounds and refused the rest. Now the chain shows by put-call parity how far apart its quotes are, and a rule is broken only by more than that. SPY within 5%: 455 of 488 usable; AAPL 82 of 82. On its free plan Alpaca modifies option quotes; the page says so.

### 14.13 Step 6 as built: HR7, SR1, FR2, GR1, GR2, GR3, HR5, HR11, SR5, SR2, DR7, MAR1

- **One forecast** (`agent/trading/vol.py`, engine `vol.forecast`). Sizes use the volatility of the forecast's own horizon in place of the last 60 days. The gate keeps its own history until step 7, where the larger of the two counts. Our SPY figures on logarithms: closes .336, ranges .400 (9.4: .317 and .393).
- **Surface, index and rank.** One surface a day for each name of the universe "Agent", stored in the last half hour. On real quotes our 30-day index was 17.71 against a VIX of 17.98, and the SPY surface missed its quotes by .3 to .7 points. AAPL's was refused (1.0 point at 8 days): short expiries need weights by the width of their quotes. The past of these figures begins on the first stored day: 60 days for the rank, 250 for "dear" or "cheap". Only SPY can be judged now, from the published VIX.
- **The state of the market** (`agent/trading/regimes.py`; page Research, Market state). Fitted each January on ten years, stored once for each session, read forwards only. On 2017 to 2026: 2017 has no crisis day, 2020 has 92, 2022 has 197; three states did best on unseen years. A strategy takes part with the probability of its states. Skill is measured in each state and averaged with the same probabilities. Sizes do not follow the state: it did not beat the forecast.
- **Removed:** the rules with their false "100% confidence"; the VIX made from past volatility, and the 20 in its place when it was missing; GARCH as a direction; the rank of one strike among the others; the card that let you choose another market state.
- **Unknown is not neutral.** Without a state no strategy is active and no bet is made.
- **The calendar** (`agent/trading/agenda.py`). Fed decisions from the Fed's own page, company results from Yahoo, and the price and jobs reports from FRED once its free key is saved. *Found:* the old calendar made its dates up (prices "on a Wednesday", jobs "on the first Friday"), and its cut in size held in one cycle of twelve. Now no date is guessed, the cut holds until the next reading, and an unknown calendar cuts like a large report. The Bureau of Labor Statistics shuts programs out, so it is not read. GDP is not followed.
- **The expected event move.** Sinclair's example is reproduced: 45% at 18 days and 35% at 46 give 26.7% between and a move of 6.4%. Cards that sell volatility over results need an expected move above the median of at least eight past ones plus costs; with an unknown date there is no such card. A verdict inside a month with results uses the volatility without the event.
- *Left for later:* days with results are not yet taken out of the forecast's inputs (SR1); surfaces need weights by quote width.

### 14.14 Step 7 as built: TFR1, TFR2, FPR1, HR3, GR5, HR8, TDR2, TDR3, TDR6, TDR8, QMR5, TFR3, TFR5, NR5, OER5, MAR3

- **Loss on a bad day** (engine 0.5.0, `risk::tail`). The gate takes the largest of its methods: as before, history at today's volatility, expected shortfall, the calmer and the more uncertain correlation matrix, and the simulation. Each name is scaled by its own volatility: on real prices that passed the tests for number and grouping of breaks on all six test books (SPY 1.07% of days), while scaling the whole book failed the grouping test on five funds.
- **Large moves** (`risk::scenario`). One function prices the whole book on the grid: 0 to 3 usual days and 10% together, 20% for one name alone, now and a day later, with four volatility moves. *Changed from the plan:* the falls of 30% and 50% are charged to one single company at a time, not to all at once. All companies halving together would forbid any portfolio, and the 10% move of everything already stands for a crash day. The usual day is the larger of the filter's and the sample's volatility.
- **Limits:** 10% of the account for a sudden move and for correlations that fail, .5% for one point of 3-month volatility, 10% for all options going wrong. They are suggestions; the owner changes them under Protect, Limits.
- **Volatility moves** are seeded from public index data of 2017 to 2026: a usual day is 1.35 points at three months. Short maturities move more.
- **Corrected:** the simulated straddle loss without volatility moves is 1.12 times the delta-gamma figure, not 1.18 (closed form). The lowest correlation comes from the 500 days the gate loads, not five years.
- **Was the figure right?** (`agent/trading/scores.py`) Written down before each session and scored after it, by the change of net worth without money put in or taken out. Six breaks in 250 days open a case; ten, or far too large ones, raise the charge by half until the case is closed.
- **Cases** (Operate, Cases). Every alarm opens one. The alarm ends by itself; the case waits for a person and a reason.
- **Pages.** Protect, Risk has four views: Now, Large moves, Options, Track record. Protect, Limits is a list with groups, one limit opens on the right. An order shows each step as a bar with its time and deciding figure, and can be compared with another. Operate, Agents shows who spoke, who was silent and who failed.
- **Agents hand over in one form** (`agent/contracts.py`). Each runs in its own thread within its time. Killed in turn, by an error and by hanging, each leaves the cycle in time and none leads to a bet that would not have been made otherwise. *Found:* the graph signals kept the prices of the first cycle for as long as the agent ran, and used the formulas of every market state when the graph could not be read. Both are fixed; their forecasts before today carry little information.
- *Left for later:* the rule "one learning agent changes at a time" needs learning agents (steps 10 and 13); versions are stored already.

### 14.15 Step 8 as built: HMR1, CR1, CR2, CR3, JR2, JR3, QMR3, TDR10, TFR6, TUR4, SR10, SBR1, SBR2, BR6, NR7

- **One code for past and present.** A test sets the clock back (`common/clock.py`) and runs the live agents, gate, order system and ledger in a schema of its own. The old engines are deleted. The change of the book is explained to the cent on every day.
- **Judged** (`backtest/judge.py`, engine `alpha.search`): every variant ever run counts, the middle of the good region is chosen, a fragile choice is refused, and the last days of a family of signals are closed and can be opened once. These closed days are the unseen test period of CR2.
- **First result on real prices, 2019 to 2024:** with the rule "no proof, no bet", no signal of today proved its skill. Nothing was bought, and the account grew by interest. That is the honest state of the signals; steps 10 and 11 are there to change it.
- **Live against its own replay** (CR3): every evening the day's cycles are decided again and the difference is split into data, forecast, size, risk check, price and cost.
- **Loss plans** (TUR4): for each signal, written before it trades; the breaker halves and stops by it.
- **Decisions to learn from** (SBR1): what was seen, what was allowed, the choice with its probability, and its reward (engine `learning.rewards`).
- **Practice world** (SBR2, `backtest/environment.py`): in the simple world it gives the exact solution's figures for no hedge, full hedge (-.204) and the band (-.129), with the optimum (-.117) beside them, each within .01. *Measured with 240,000 paths:* full hedge -.2026 ± .0007 against -.2023 exact, band -.1219 ± .0016 against -.1234 exact. Training stops when real fills cost something else than the model says.
- **Performance** (SR10, TDR10, NR7): no ratio under 60 days, 250 with options or rare large losses; each figure with its error; the 5 to 95% range of the same trades without skill; an export that says what is missing.
- **Tails** (TFR6): for each holding and the book. *Measured on our own data* the index is 2.7 to 3.6 with an error of .3 to .5, against 2.8 to 3.0 in table 11.4; the two agree within the error.
- **Bugs this step found in the live agent:** the momentum of funds counted the weekends of bitcoin; the contagion signal failed on every call, which stopped all bets in nervous markets; the climate signal asked for too few days; the sizer's marginal VaR compared different days; and every call of the engine that takes text kept that text for ever (fixed in engine 0.6.1 with a test).

### 14.16 Step 9 as built: GOR1, FPR2, GOR3 to GOR6, FPR4, PCR2, AR3, BR7, BR8, GR6, DR5, DR6, FR3, SR8, MAR2

- **One decision for the whole book** (GOR1, `agent/trading/whole_book.py`, engine 0.7.0 `portfolio.book`): all names, limits and costs are one cone problem; the answer carries its proof, is stored with its question and replays. No proof: nothing is opened, and only what has no forecast any more is sold. The size follows the covariance, so ten similar forecasts are no longer ten bets. The optimiser's own optimism is charged: 1.3 times the forecast risk until 60 sessions are measured, then the measured figure.
- **Skill decides the weights** (DR6, FR3): proven signals by their correlation, moved towards equal weights while evidence is short; a signal without proven skill has weight 0.
- **A breaker that may look every day** (DR5): a sequential test whose false alarms stay under its level however often it is read.
- **Price of each limit** (GOR5) on Protect, Risk, Plan, and beside the two limits it shares with the risk check. Idle limits cost 0. A limit that was the dearest for 20 sessions opens a case; nothing loosens a limit. The same page shows the earlier rule beside the new one.
- **What each signal brings** (MAR2): the book solved again without it, in expectation and in what came of it; what overlaps is shown as shared. Below zero by more than its error over 120 sessions, a signal goes to shadow.
- **Every order says what it is** (BR7, `thesis.py`): bet, exit, hedge or arbitrage. A hedge must lower the risk and an arbitrage must have no losing outcome, or it is refused. Results are shown for each kind.
- **Option ideas by their edge** (BR8, GR6, GOR3, `option_edge.py`): worth at our own volatility and proven direction, less price and costs, and above the difference between two models; otherwise the card says why not. The old scores are gone. The agents trade no options yet, so whole contracts (GOR4) are in the engine and first used by the option book of step 11.
- **Portfolios** (AR3, GOR6, `builder.py`, Invest, Portfolios): least risk, equal risk, best expected growth. Risk by cause, prices of the limits, a test on later quarters beside equal parts, versions and drift; the orders go through the one executor, sales first. In the test, 5 stocks, 3 funds and Bitcoin end within one smallest order of their targets, and a refused order shows the portfolio without it. Causes are measured with unshrunk loadings on all causes at once: with the shrunk ones of the limits, the names' own part came out below zero on real prices.
- **Your goal** (SR8, Protect, Limits): the chance to reach a gain before a loss and of ever losing it, also with half the edge. The cut of sizes to the loss you accept is there and off. The time it takes appears once our own Sharpe ratio is known.
- **One routine for components** (PCR2, FPR4): the engine's, joined by date; components count only when they beat 40 shuffled copies.
- **Owner settings of step 7 now reach the risk check:** the worst scenario, the loss of all options and the charge of a model scored bad were stored and not used. Their defaults are the limits already in force, so nothing changed by itself.
- **Moved to step 10:** the market, sector and style limits of the 200-stock book (FPR2), because that book does not exist yet. The engine's constraints and the builder's market limit are in place.

### 14.17 Step 10 as built, part a: QMR1, SR7, FR1, HMR3, QMR4, TUR1, TUR2

- **200 stocks, no orders** (QMR1, `agent/trading/breadth.py`, engine 0.8.0 `alpha.behaviour`): the 200 stocks with the largest median dollars traded, above $10 and with two years of prices, chosen again each quarter; earlier members keep their dates. After each close every stock gets its slopes to market and sector, its scores and the cost of both legs. A forecast that comes after the next close is not made.
- **Three signals** (SR7): five-day reversal, twelve-month momentum and the drift after a jump, all on returns less market and sector. Five sessions later each is scored on what market and sector do not explain.
- **What a record proves** (FR1, HMR3, TUR1, `proof.py`, Research, Signals): results so far, how many separate ones they are worth, how many the measured skill needs, and the session on which they could be there. Old results fade by half in a year, so a record has a ceiling: a skill of .015 on 200 stocks is **never** proven at the pace that was measured in 9.4, and the page says "never", not a date.
- **The simplest answers first** (FR1, HMR3): each source's direction is tested against always up, always down and as last time (Pesaran and Timmermann); the volatility forecast of each instrument against last week, the average so far, its slope and its distribution.
- **Known things in disguise** (TUR2): what is left of a skill once momentum, reversal, market and sector are out. If it is lower by more than its error, the weight uses the lower figure. It never raises a weight.
- **Models need a card** (QMR4, `promotion.admit`): a source named `model:…` records nothing until it beats equal weights and a linear regression on ordered folds with a gap, and does not know its training years by heart. Both the request and the card are kept.
- **Past years** (`backtest/signals_past.py`): the same engine function on old prices. It can rule a signal out, never in, because today's large companies all survived.
- **Not built, and why:** the orders of the 200-stock book with its market, sector and style limits (FPR2). No signal is proven, so there is nothing to trade; the page shows what such a book would hold and that its market and sector hedges leave nothing open. The trading leg follows the first proof.

### 14.18 Step 10 as built, part b: GDR1, GDR2, GDR4, GDR5, FPR3, PCR1, DR8, HMR4

- **A clean graph** (GDR1, `graph/schema/quality_extension.cypher`, `tests/test_graph_quality.py`): eight circles of prerequisites, 11 links, are cut; links that named something absent are repaired or gone; every concept has a source. CI fails on a new circle, a dead link, a double name or a formula that misses its published value. `start.sh` loads the graph again when a file changed.
- **Formulas that are computed** (GDR2, `agent/trading/formulas.py`, migration 027): a formula names its rule or its engine function, its units and a worked example. The old code guessed the meaning of 32 texts and produced no signal at all. Four formulas speak; a formula that says nothing for five sessions opens a case with its reason. Six strategies that no formula supports are ideas only and propose nothing.
- **Mean reversion against random walks** (HMR4): the market's label and the value signal ask the engine's variance-ratio test. The old limit called 4 of 10 random walks mean-reverting; now it is 1 in 20.
- **Risk by cause** (FPR3, GDR4, PCR1, `agent/trading/causes.py`, Protect, Risk, By cause): the market, each sector beyond it and each name's own, adding up to 100%; the number of separate bets; the group of linked names with most of the risk; a fall of the heaviest name passed on along the links. Components without a name are fitted once a session and tied to yesterday's, so they keep their sign and number. No limit reads any of it.
- **News attention** (DR8, `news.attention`): how unusual the number of stories is for this name at these hours of the week. None under 8 weeks of record. The direction (attention is bought) was fixed in advance; the source `news_attention_5d` has no weight.
- **Neighbours** (GDR5, `backtest/signals_past.beside_neighbours`): the mean score of linked names beside random and frozen links. Links that never change are as good when they are old, so "neighbours add" asks for random links to be beaten, and "renewing helps" for the frozen ones.
- **Found on the way:** a company bought for cash broke the download of all prices asked for with it, and a list of dividends stopped at 1,000 entries without a word (1,739 for 40 companies over 16 years). Both are repaired.
- **Left for part c:** NR6 (the principles are in the graph; the figures do not open them yet), AIR2, AIR5.

### 14.19 Step 10 as built, part c: AIR2, NR6, AIR5

- **A search that finds the theory** (AIR2, `agent/theory.py`, `evals/retrieval.py`): one text index with English word stems over concepts, principles and sections of loaded books, and the meaning of each text as a vector from a small model inside our own image. No key, no outside service, no telemetry: the outside embedding service is removed. The two rankings are joined by reciprocal rank.
- **Measured on 105 questions** (45 of the quiz, 60 from the principles; the right page among the first 8): the old search returned nothing, because its index was never made. Words alone 61%; with vectors **74% ± 4%**, so vectors stay. A larger model (75%) and a second model that ranks again (78%) gained no more than one standard error and were left out.
- **74% is under the 80% asked for, so the chat may not cite theory.** A page is shown as "may fit" and has no source id; a number from it is not confirmed. `theory_measured.json` decides, and the same command measures again when the texts improve. The quiz is the weak part (56%): its questions often name what the linked concept's definition does not.
- **A missing index is an error**, on the Health page and in the answer. It is made when the API starts and when the graph is loaded.
- **Every figure can say why** (NR6, `graph/schema/figures.cypher`, `GET /graph/reason`): 42 figures open their principles, with book and page, and their formula, from the information mark. Loss on a bad day, the chance that a signal has skill, the hedge band and the expected cost are among them. Value at risk, cost and band got formulas with worked examples that the tests calculate. The band from cost and gamma came with step 11 ([14.20](#1420-step-11-as-built-br9-sr3-hr9-tdr1-sr9-sr6-gr7-hr10-gr8-tfr7)).
- **Every question on record** (AIR5, `agent/runs.py`, migration 029, Operate, Agents, Chat): model, version of the instructions, tools and attempts with their times, tokens, cost, reason for the end, numbers confirmed. 60 seconds; one more try after a passing fault, then the second model, then "not available" without any number. 100 questions in 24 hours until you choose; a limit in dollars needs the prices of your model, and without them nothing is spent. The stop button ended a hanging request after 0.13 seconds.
- **60 test cases, each asked five times** (`evals/fe_agent_eval.py`): a case counts only when all five are right; Wilson's interval stands beside the share. A model and its instructions are live with 54 of 60 and no hostile case failed. Before that the chat answers, says that it is untested, and drafts no orders.
- **Different from the plan:** the record is under Operate, Agents and not under Research, because the other agents are there.
- **Not done:** no AI model is set up on this platform, so none has been tested yet. The command is on the page.
- **Found on the way:** the floating "Close" covered the chat's Send button.

### 14.20 Step 11 as built: BR9, SR3, HR9, TDR1, SR9, SR6, GR7, HR10, GR8, TFR7

Engine 0.9.0 (`risk/hedge_band.rs`, `risk/attribution.rs`, `vol/tail.rs`, `quant_engine.hedging`); migration 030.

- **Hedging by a band, not by a fixed number of shares** (BR9, SR3, `hedge_agent.py`): the half width of Whalley and Wilmott from cost, gamma and risk aversion 10 / net worth. Outside the band only the way back to its edge is proposed, and only when it takes away more risk than it costs. The page also shows the width for risk aversions of 3 and 30. A hedge stays a proposal that you confirm.
- **Checked against the books:** Hull's Table 18.4 within its simulation error (hedged from every 5 weeks to four times a week). In our simulator daily hedging leaves 19% error for a cost of 5.6% of the premium, eight times a day 8% for 13.6%, and the band 11% for 5.8%.
- **Delta with the smile** (HR9, `skew.py`): the slope of the stored surface moves the delta only when 60 stored days confirm it. Until then the page says "plain delta" and why.
- **Why each day made or lost money** (TDR1, `days.py`, Results, Days): the book is written down in the last 20 minutes of each session. The next day its result is split into direction, size of the move, volatility, time, income, trades, costs and a remainder. The parts add up to the ledger **to the cent**; the page says so each day, or says what is missing. After a large move each option is priced again in every order of the changes. A missing price or volatility makes the split "not available", never 0. A remainder above 10% of the day and $50 opens a case.
- **Each order against its promise** (SR9, `journal.py`, Results, Days, Journal): what was expected is written with the order, also for refused and declined ones. Each is scored at the end of its forecast, as if taken where it was not. An option position whose remaining edge is below its closing cost opens a case; nothing is closed by itself.
- **Selling volatility needs its own proof** (SR6, GR7, `premium.py`): each evening's gap between implied and expected volatility is scored a month later after costs, and overlapping months count once. Without 95% confidence its weight is 0 and no idea to sell is shown. With it, size follows the largest possible loss of the whole set, never the margin.
- **A floor under the book** (HR10, `protection.py`, Protect, Risk, Insurance): index puts for a chosen loss and time, their strike by the book's beta, and what they cost now and a year. The link opens them in the option builder; nothing is ordered from this page.
- **Puts of a company that may fail** (GR8) and **far puts without a quote** (TFR7, `far.py`): a put is compared with what failure alone would pay, once you enter the credit spread; without it the page says "not checked". A far put gets a careful price from the tail of the quoted ones. Both are to look at only: no order, limit or mark reads them.
- **Different from the plan:** the days got their own page under Results, because the performance page shows curves and this one shows causes. No source of credit spreads for single companies is connected, so it is typed in.
- **Not proven yet:** every record here starts empty. The first day splits on the second session after the start, the first journal result after a week, the first volatility result after a month.

### 14.21 Step 12 as built: BR4, GR4, TDR9

Engine 0.10.0 (`src/digital.rs`, `quant_engine.digital`); migration 031; `agent/trading/digitals.py`.

- **Priced as digitals** (BR4, GR4): D = e^(−rT)·[N(d₂) − √T·N′(d₂)·∂σ/∂k], on seconds to the end of a market that never closes. Exercise 3.17 gives 0.532, 20 basis points from the strike with five minutes left gives 0.90 where the old code said 0.50, and the skew moves 0.450 to 0.569. It equals the limit of a call spread on the same smile, and up plus down make one discounted dollar.
- **Nothing is invented:** the price and its volatility come from the last six hours of minutes at Kraken. A gap, a price older than two minutes, a missing strike or the relay's made-up market give no value and the reason. Five-minute returns on all five grids are averaged, so the jumping between bid and ask does not count as movement.
- **A real test instead of the logistic score:** every open market is written down once, before its end, and scored with the price at its end. If the prices paid were fair, the number of wins has a known distribution; the rule is allowed only when its wins have at most a 5% chance under it. Contracts of one window count once. Twenty wins at 97 cents prove nothing, and the test says so.
- **The error of our prices is charged:** the edge must be larger than the 5th to 95th percentile range of our mean error on resolved markets, in the same range of chances, widened to contain zero. This stands in for the skew that such short windows do not have.
- **Many and small** (TDR9), in the gate for everyone (rules 6): at most 0.25% of the account in one contract and 1% in all that end together; no new one in the last fifth of its life while the strike is within one standard deviation; a contract whose window is not known takes no new risk. Under 20 separate windows in 30 days the source is off. Old decisions replay by their old rules.
- **Why small:** at a 45% chance and even money, 30 bets are not behind in 35.5% of cases and 300 in 4.6%. Many small bets help only a positive edge.
- **Up and down for less than a dollar** is shown as riskless profit. It is not sent by itself: both orders must fill, and the relay cannot send them as one.
- **The page** (Invest, Event contracts) is new: what is open and what it is worth to us, the record with its calibration, and what happened at the exchange.
- **Different from the plan:** the market state no longer chooses categories of contracts, because a five-minute price does not depend on it; an unknown state still makes no bet.
- **Limits of this:** the venue states no fee, so 1 cent for each contract stands for it (`COST_EVENT_FEE`). Our scores use Kraken's price, and the venue settles with its own. The relay runs without its network here, so the record is empty and the rule stays off.

### 14.22 Step 13 as built: SR11, QMR6, NR8, NR9

Migration 032; `agent/trading/overrides.py`, `common/others.py`; Protect, Overrides and Settings, Others. Engine 0.10.0.

- **Your estimate first** (SR11): an order of an agent that waits for you shows what it is, not what the platform thinks of it. You write down your own chance that it pays; only then its reasons, its forecast and the checks open. The server holds them back, not only the page, and the number cannot be changed once the other is known. Both forecasts are scored on the same bets (Brier).
- **A reason with every decision of your own:** each trade you place, each bet you decline, each change of an agent's rights, each limit and setting, and switching trading on again. Without it the order is not sent. Stopping all trading stays as quick as before.
- **Scored against leaving it alone:** an own trade by what it brought, an own sale against keeping what was sold over the same sessions, a declined bet by the other way round of what it would have brought. Each month and in total, with its standard error and plain words on whether it is more than luck. A change of limits or rights has no result of its own and is listed without one.
- **Runs:** the chance that luck alone gives a run this long is exact (engine `alpha.run_chance`): 8 wins in a row in 100 bets at 55% come in 31% of records. The chance of a win is (wins + 1)/(results + 2), so that only wins do not count as certain.
- **No limit is raised on a bad day:** if the book lost more than 2% within the last 24 hours, anything that allows more risk is refused, also removing a stricter value, and so are the owner's settings. Money put in or taken out is no loss, and a value with a missing price is not used. A limit whose direction is not known counts as raised when it changes; a test names every limit of the engine.
- **Evenly spread points** (QMR6): `monte_carlo.even_point` and `price_even`, a Sobol sequence with Owen's scrambling. On Hull's call with 4,096 points the error is more than 40 times smaller than with random draws in our test over 64 seeds. No pricer needs it today; formulas stay first.
- **Before others use it** (NR8, NR9): duties for each country and service with a person and a date, legal clearances with who signed and until when, and consent of each person for each purpose. The database itself refuses a second account without a clearance in force and all duties done, whoever asks. All are empty: what the law asks is for a lawyer to say.
- **Not built: other markets** (AR4). It needs a second broker, which is the owner's choice. Until then, funds listed in the US in dollars.
- **Limits of this:** sales by hedges and expiries are not overrides. A reason can be a poor one; nobody checks it but you. Decisions come in groups, so the true error of the average is larger than the one shown.

### 14.23 Step 14 as built: GDR6, SBR3, SBR4, AIR6; SBR5 waits

Migration 033; `research/`, `agent/trading/learned.py`, `agent/research_team.py`, `evals/research_team.py`; Research, Learning. Engine 0.11.0 (`rl/correct.rs`, `rl/gates.rs`, `graph/net.rs`). Training is its own image, started with `./start.sh --with research`; PyTorch is in no image that trades.

- **A correction, not a strategy** (SBR3). Two uses. *Hedging band:* ×.5 to ×3 as wide, its middle moved by at most 30% of the half width. *Option orders:* first price at most half way to the far side, 2 to 4 moves, 10 to 30 seconds each. Twelve learners, each on 50,000 simulated months or orders in markets drawn at random (volatility 10 to 60%, costs 5 to 30 bp, jumps of volatility); each chooses with one half and values with the other, and is scored on markets that none has seen.

| Use | Median choice | Gain over theory, mean ± error | Worst of 12 | Gate 1 |
|---|---|---|---|---|
| Hedging band | ×.7, middle unmoved | .0029 ± .0004 (.7% of theory's cost) | +.0012 | passed |
| Option order | midpoint, 4 moves of 20 s | .029 ± .004 | +.0074 | passed |

- **The second table of 29.4 is not reproduced.** It said ×1.5 wider and about 2% better, in a world whose description was not kept. In the worlds here the best correction gains .3 to 1.5% and is slightly *narrower*. The acceptance number "within .01" is therefore not met, and no world was bent until it was. With only 5,000 months, the least that the plan asks, both uses were refused, because the worst learner lost to theory.
- **Five gates** (SBR4): practice market; our own records, corrected by weight, with 200 effective ones; 60 sessions in thought; 60 on paper; then real money, by the owner alone. Each is judged once by the engine, is stored with what it rests on, and replays. A fall beyond its loss plan stops it. A missing input or one outside its training means theory in the same cycle. Trials on paper are at most 10% of days and are **off** until the owner allows some (setting `explore_share`), so today nothing learned acts.
- **Option orders stop at gate 2.** What an order not sent would have paid is not known without quotes second by second, and none is made up.
- **A graph network that remembers** (GDR6): two layers and a memory over 12 weeks, 16 units, under 5,000 numbers. Engine and PyTorch agree to 1e-5 (5e-7 at most with the fitted weights). Tried on 50 stocks, 2010 to 2026, three later stretches of years, 21 days left out in between:

| Target | Own past | With the market | Neighbours, linear | Network | Network with memory | Verdict |
|---|---|---|---|---|---|---|
| Variance, 21 days (QLIKE, less is better) | .447 | .421 | **.400** | .409 | .438 | refused |
| Return, 5 days, less market and sector (squared error) | 1.2224 | – | 1.2230 | 1.2230 | 1.2229 | refused |

  Neighbours help to forecast the variance as an ordinary input (GDR5): the loss falls by .021 ± .005. For returns they do not. The network does not beat that line, so it is **refused**, as the plan expected for links from prices alone. It is tried again each quarter and every try is counted.
- **A research team that must beat one researcher** (AIR6): a researcher proposes a rule in the engine's formula language, which has no word for a later day; our own critic refuses look-ahead (20 of 20 planted ones), copies, short histories and rules that costs eat; the model's critic can only refuse more; the tester is the engine. Each proposal is an attempt, also a refused one (100 proposals, 100 attempts). The best that can come out is a candidate at weight 0. The comparison on 20 questions needs an AI model, which is the owner's to set up; until then the team is off.
- **SBR5 is not built**, as the plan says: it needs an admitted graph network and six months in which a correction has beaten theory. The page shows how far both are.
- **Limits of this:** the practice market is our own idea of a market; passing it says that a correction is not noise there, no more. The names of the graph study are today's largest, which flatters every rung alike, so it can rule a model out and never in.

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
3. **Every upgrade belongs to exactly one user story.** The story says who needs it and why; the upgrade's own entry (sections 4 to 14 and 17 to 30) holds the formula, units, files and full acceptance test. If the two differ, the upgrade's entry wins.
4. **Every acceptance criterion becomes an automated test** that carries its number, for example `US-01.1.1 AC1`.
5. A story marked **NR** answers a need no book covers (15.4).

**Size:** 12 domains, 43 epics, 92 features, 144 user stories, 291 acceptance criteria.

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
    D7["<b>Digital Inter-Operability & Automation</b><br/>EP-28 Adaptors & Transports<br/>EP-41 Cognitive Automation<br/>EP-42 Decisions Orchestration"]
  end
  subgraph FOUND["Shared foundation"]
    direction TB
    D2["<b>Digital Intelligence</b><br/>EP-16 Predictive Analytics<br/>EP-17 Prescriptive Analytics<br/>EP-18 Data Quality<br/>EP-19 Cognitive Intelligence<br/>EP-40 Data Sources<br/>EP-43 Diagnostic Analytics"]
    D5["<b>Digital Security</b><br/>EP-24 Data Resilience<br/>EP-25 Authentication & Authorisation<br/>EP-36 Privileged Access"]
    D6["<b>Digital IT</b><br/>EP-26 Application Development<br/>EP-27 Application Release<br/>EP-37 Data Operation<br/>EP-38 Application Performance<br/>EP-39 Application Operations"]
  end
  FRONT --> CORE
  CORE --> BACK
  FOUND ==>|enables| CORE
  FOUND ==>|enables| FRONT
  FOUND ==>|enables| BACK
```

| # | Domain | Epics | Capabilities |
|---|---|---|---|
| 1 | Manage Digital Intelligence | **EP-16** Turn forecasts into honest probabilities<br>**EP-17** Test decisions on the code that trades<br>**EP-18** Count evidence once and trust only clean data<br>**EP-19** Admit a learning model only when it beats a simple one<br>**EP-40** Keep our own prices and news, as they were known<br>**EP-43** Know how things are connected, and since when | Predictive Analytics<br>Prescriptive Analytics<br>Data Quality<br>Cognitive Intelligence<br>Data Sources<br>Diagnostic Analytics |
| 2 | Manage Digital GPRC | **EP-20** Notice early when a model or a strategy stops working<br>**EP-21** Protect the owner from their own bad day<br>**EP-22** Know the rules before others use the platform | Risk Management Lifecycle<br>Governance Controls<br>Compliance Requirements |
| 3 | Manage Digital Backoffice | **EP-23** Charge one true cost everywhere | Finance Accounting |
| 4 | Manage Digital Security | **EP-24** Prove, replay and restore every decision<br>**EP-25** Let only the owner loosen a limit<br>**EP-36** Give each program only the rights it needs | Data Resilience<br>Authentication & Authorisation<br>Privilege Identity & Access Administration |
| 5 | Manage Digital IT | **EP-26** Keep the engine faithful to theory<br>**EP-27** Release each step safely<br>**EP-37** Run the databases so that they fail safely<br>**EP-38** See inside every cycle and every order<br>**EP-39** Know within minutes that something stopped | Application Development<br>Application Release<br>Data Operation<br>Application Performance (APfM)<br>Application Operations |
| 6 | Manage Digital Inter-Operability & Automation | **EP-28** Connect brokers and markets safely<br>**EP-41** Let agents work as one team with one budget<br>**EP-42** Learn by reward only where our action changes the result | Adaptors & Transports<br>Cognitive Automation<br>Decisions Orchestration |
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
  subgraph OPS["Operations"]
    O1["Wide events and five promises"]:::new
    O2["Grafana: dashboards and alerts"]:::new
    O3["Backups, restored weekly"]:::new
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
  TC -.-> O1
  AG -.-> O1
  O1 -.-> O2 -.->|"tells"| U
  D1 -.-> O3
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
  ASSETS ||--o{ PRICE_BARS : "has, as known at"
  ASSETS ||--o{ CORPORATE_ACTIONS : "is adjusted by"
  RISK_DECISIONS ||--o{ SYSTEM_EVENTS : "is traced by"
  SYSTEM_EVENTS ||--o{ RISK_CASES : "may open"
  EVIDENCE_ENTRIES ||--o| EVIDENCE_ENTRIES : "links to previous"
  FILLS ||--o{ CASH_ENTRIES : "moves cash in"
  ASSETS ||--o{ NEWS_ITEMS : "is named in"
  ASSETS ||--o{ GRAPH_EDGES : "is linked by"
  NEWS_ITEMS ||--o{ GRAPH_EDGES : "may support"
  REGIME_STATES ||--o{ DECISION_STEPS : "is seen by"
  MODEL_CARD ||--o{ DECISION_STEPS : "admits policy of"
  TRIAL_LOG }o--|| MODEL_CARD : "is counted in"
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
  PRICE_BARS {
    text symbol PK
    date session PK
    timestamptz known_at PK
    numeric close
  }
  CASH_ENTRIES {
    bigint id PK
    text fill_id
    numeric amount
    text reason
  }
  NEWS_ITEMS {
    text id PK
    timestamptz published_at
    timestamptz first_seen_at
    float tone "empty if none"
    float novelty
  }
  GRAPH_EDGES {
    text from_id PK
    text to_id PK
    text type PK
    date valid_from PK
    date valid_to
    timestamptz known_at
    numeric weight
  }
  REGIME_STATES {
    date session PK
    text model_version PK
    float p_calm
    float p_nervous
    float p_crisis
  }
  DECISION_STEPS {
    bigint id PK
    text policy_version
    jsonb state
    text action
    float probability
    numeric reward
  }
  SYSTEM_EVENTS {
    text trace_id
    text span_id PK
    text name
    text outcome
    text reason
  }
  RISK_CASES {
    bigint id PK
    text kind
    text status
    text closed_reason
  }
```

**When something fails.** From fault to a safe state, and back (step 4a).

```mermaid
stateDiagram-v2
  [*] --> Working
  Working --> Blind: a price, broker or database read fails
  Blind --> Working: the next read is good
  Blind --> NoNewRisk: no good comparison for 15 minutes (EP-28)
  NoNewRisk --> Alarm: 4 failures in an hour (EP-39)
  Alarm --> Working: cause fixed, case closed (EP-29)
  Working --> Lost: disk or database lost
  Lost --> Restored: backup and change log (EP-24)
  Restored --> Halted: kill switch on
  Halted --> Working: ledger equals broker, owner lifts it (EP-25)
```

**Two orders at the same moment.** Why the second one cannot use the same room (step 4a: PGR1, PGR2, JR1).

```mermaid
sequenceDiagram
  participant A as Order A
  participant B as Order B
  participant G as Gate (one at a time)
  participant L as Ledger
  participant K as Broker
  A->>A: fetch quotes and history
  B->>B: fetch quotes and history
  A->>G: take the lock
  B-->>G: waits, at most 3 s
  G->>L: holdings at market + open orders
  G->>L: approved, state "accepted"
  G-->>A: release the lock
  A->>K: send
  B->>G: take the lock
  G->>L: holdings at market + open orders, now with A
  G-->>B: refused, limit reached
  K-->>L: fill of A, booked alone, with its cash row
```

**The agents as a team, and how they learn.** Solid lines work each day; dashed parts are step 14. Nothing learned bypasses the gate.

```mermaid
flowchart LR
  subgraph IN["What is known, with dates"]
    I1["Prices, news<br/>EP-40"]
    I2["Company links<br/>GDR3"]
    I3["Theory that runs<br/>GDR1"]
  end
  subgraph SEE["See"]
    S1["Regime: hidden<br/>Markov model, MAR1"]
    S2["Neighbours,<br/>linear: GDR5"]
    S3["Graph network with<br/>memory: GDR6"]:::later
  end
  subgraph JUDGE["Judge"]
    J1["Sources weighted by<br/>proven skill: DR3, FR3"]
    J2["Whole book, one<br/>budget: GOR1, MAR2"]
  end
  subgraph ACT["Act"]
    A1["Theory: band and<br/>order steps, SR3, TDR7"]
    A2["Learned correction,<br/>within bounds: SBR3, SBR5"]:::later
    A3["Executor and gate"]
    A4["Broker"]
  end
  subgraph LEARN["Learn"]
    L1["Outcomes and<br/>contribution of each"]
    L2["Simulator<br/>SBR2"]
    L3["Five gates<br/>SBR4"]:::later
  end
  I1 --> S1 --> J1
  I2 --> S2 --> J1
  I2 -.-> S3 -.-> J1
  I3 --> J1 --> J2 --> A1 --> A3 --> A4 --> L1
  L1 --> J1
  L1 --> L2 -.-> L3 -.-> A2
  S1 -.-> A2
  S3 -.-> A2
  A2 -.->|"corrects"| A1
  classDef later stroke-dasharray: 5 5
```

**From practice to money.** The life of a learned policy (step 14: SBR4).

```mermaid
stateDiagram-v2
  [*] --> Simulator
  Simulator --> Refused: worst seed below theory
  Simulator --> Replay: beats theory in unseen worlds
  Replay --> Shadow: 200 effective records, better
  Shadow --> Paper: 60 sessions, better
  Paper --> Live: better after cost, and the owner agrees
  Shadow --> Theory: not better
  Paper --> Theory: loss plan broken or input missing
  Live --> Theory: loss plan broken or input missing
  Theory --> Simulator: next quarter, counted as a new try
  Refused --> [*]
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
| **NR6** | Tenets loaded into the knowledge graph and linked to figures | Sections 4–13 and 17–30, Appendix A | Neo4j graph files; tooltips | 10 |
| **NR7** | Export check on performance figures | SR10, TDR10 | `api/routes/analytics.py` | 8 |
| **NR8** | Consent record for each person and purpose | "Then for others" | migration `consents` | 13 |
| **NR9** | Legal clearance register; a second client is blocked without it | "Then for others" | migration `obligations`; account opening | 13 |

NR8 and NR9 do nothing until someone other than the owner uses the platform, but must exist before that day. *What the law requires is for a lawyer in each country to say; this plan only makes sure the question is answered first.*

### 15.5 Epics, features, user stories and acceptance criteria

Roles: **owner** (decides limits and goals), **trader** (uses the platform daily; today the same person), **risk officer** (today the gate and the owner), **researcher**, **developer**, **future client**.

#### Domain 12: Manage Capital Core Operations (the core)

**EP-01. Refuse any order whose risk cannot be seen**
- *Capability:* Manage Pre-Investment Compliance · Manage Investment Execution (Asset) (`df6bf1a46f2b5a45e304afb1`)
- *Outcome:* No order reaches a broker without a full risk picture; 100% of refusals state a reason. *Gaps today:* H1, TD4, O16, O19, PG2, PG3. *Steps:* 2, 4a.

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

*Feature F-01.4: Orders on their way*

- **US-01.4.1** As a risk officer, I want accepted orders that have not filled counted in every limit, one decision at a time, so that two orders cannot each use the same room. *Builds PGR2.*
  - AC1: two buys of 240 shares at the same moment, with room for one: one is refused in 200 of 200 trials.
  - AC2: six resting buys of $96,000 against a $250,000 limit: the third is refused.
  - AC3: an exit is never refused because of open orders.

**EP-02. Measure the book's risk truthfully every day**
- *Capability:* Manage Portfolio Risk Monitoring · Manage Investment (Portfolio) (`f82e6285caf8ac87b95b7098`)
- *Outcome:* The book is valued at market in every cycle; VaR broken on about 1% of days, with no clusters. *Gaps today:* H3, TF1, FP1, FP3, J1. *Steps:* 4a, 7, 10.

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
- **US-02.4.2** As a trader, I want statistical factors that keep their sign and identity from month to month, so that a chart does not turn over when the market has not changed. *Builds PCR1.*
  - AC1: fitting the same data twice gives identical signs.
  - AC2: replaying 155 months shows no unmarked sign change.
  - AC3: pure noise reports no factor in 95% of runs.

*Feature F-02.5: Value at market*

- **US-02.5.1** As an owner, I want every holding valued at the price I could get now, in every cycle, so that a falling market stops trading before the loss grows. *Builds JR1.*
  - AC1: 240 AAPL bought at $200 and now at $20: net worth $956,800 ± 20, the breaker trips and the next buy is refused.
  - AC2: without a price for 16 minutes a buy is refused and a sale passes.
  - AC3: one bad quote does not trip the breaker, and a deposit is not a profit.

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
- **US-11.2.2** As a trader, I want each signal traded only as fast as its profit can pay for, so that costs do not eat a real signal. *Builds TUR1.*
  - AC1: the four rows of the table in 24.4 are reproduced within .02.
  - AC2: doubling the cost never picks a faster version.
  - AC3: a signal that cannot pay for itself says so.

**EP-12. Forecast volatility better than the market average**
- *Capability:* Manage Quantitative Analysis · Manage Investment Research (Operations) (`ce1fb2a3dc41f299b30806a7`)
- *Outcome:* Out-of-sample R² for SPY of .46 ± .02. *Gaps today:* S4, G2, G4. *Steps:* 6.

*Feature F-12.1: Volatility forecast*

- **US-12.1.1** As a researcher, I want a forecast from daily ranges, with a fallback, so that every size and risk figure uses one number. *Builds HR7, SR1.*
  - AC1: the example day gives a variance of 4.322e-4.
  - AC2: the forecast is not used on a name where it scores below the simple average.
- **US-12.1.2** As a researcher, I want implied volatility included in the forecast, so that the market's own view counts. *Builds GR3.*
  - AC1: R² for SPY is within .02 of .46.
- **US-12.1.3** As a researcher, I want a volatility forecast that does not exaggerate, so that sizes are not cut after the storm and raised before it. *Builds FR2.*
  - AC1: the slope against later moves is between .7 and 1.1 on all six names.
  - AC2: no gate decision becomes looser.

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
- *Outcome:* A coin flip gets no bet. *Gaps today:* O1, D1, D6, D12, MA1, MA2. *Steps:* 3, 4, 6, 9, 10.

*Feature F-16.1: Confidence score*

- **US-16.1.1** As a trader, I want size taken from evidence, starting at no skill, so that the system cannot bet on hope. *Builds DR2.*
  - AC1: with no evidence there is no bet.
  - AC2: 60 outcomes averaging .10 give a confidence of .391 and no bet after costs.
- **US-16.1.2** As a researcher, I want weight only for sources with proven skill, so that noise has no vote. *Builds DR3.*
  - AC1: 400 outcomes at .10 give weight 0; 900 give .059.
- **US-16.1.3** As a researcher, I want sources combined by what each one adds, so that copies do not count twice. *Builds DR6.*
  - AC1: a duplicated source changes nothing.
- **US-16.1.4** As a researcher, I want to see what each source adds beyond market, momentum and the other sources, so that a copy is not paid twice. *Builds TUR2.*
  - AC1: a copy with 10% noise adds under 2%.
  - AC2: under 60 sessions shows "not enough history".
- **US-16.1.5** As a researcher, I want proven sources weighted nearly equally until there is much evidence, so that one lucky source does not rule the book. *Builds FR3.*
  - AC1: the worst 5% of cases are better than without it at 250 and 1,000 observations.
  - AC2: an unproven source keeps weight 0.

*Feature F-16.2: Regime and attention*

- **US-16.2.1** As a researcher, I want the regime as a probability, so that noise is not called a trend. *Builds DR7.*
  - AC1: on random walks the probability stays at its prior.
- **US-16.2.2** As a researcher, I want unusual news volume as a source, so that crowd attention is measured. *Builds DR8.*
  - AC1: under 8 weeks of data there is no signal.
  - AC2: copies of one article count once.
- **US-16.2.3** As a researcher, I want mean reversion judged against random walks of the same length, so that the regime is not an effect of a short sample. *Builds HMR4.*
  - AC1: random walks are called mean-reverting 5% ± 1% of the time at 250, 1,000 and 3,771 days.
  - AC2: fewer than 250 sessions gives "cannot tell".
- **US-16.2.4** As a risk officer, I want the regime from a hidden Markov model fitted on the past only, so that a crisis is recognised while it happens. *Builds MAR1.*
  - AC1: 42 of 42 days in October and November 2008 and 32 of 32 in the 2020 crash are in the highest state.
  - AC2: a test that reads a probability smoothed with later data fails the build.
  - AC3: an extra state is chosen in at most 5% of 200 noise series.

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
- **US-17.1.2** As a researcher, I want one event loop for history and live, so that a test result describes the system that will trade. *Builds HMR1.*
  - AC1: one recorded day gives identical orders through both sources.
  - AC2: no strategy, sizing or gate code exists under `backtest/`.
- **US-17.1.3** As a researcher, I want every signal tested with its future cut off and altered, so that no result can come from knowing the future. *Builds CR1.*
  - AC1: a signal that reads one day ahead is caught.
  - AC2: a missing value gives "no signal" with a reason, never silence.

*Feature F-17.2: Scenario generator*

- **US-17.2.1** As a researcher, I want 1,000 realistic alternative histories, so that every result comes with a range. *Builds QMR3.*
  - AC1: a strategy without skill passes a 5% test 5% ± 1.4 of the time.
  - AC2: all assets keep the same days.

*Feature F-17.3: Live against backtest*

- **US-17.3.1** As a risk officer, I want each day replayed and compared with what was really done, so that a bug is found the same evening. *Builds CR3.*
  - AC1: a day in the simulated book replays with no unexplained difference.
  - AC2: a threshold changed in one copy is named the same evening.

*Feature F-17.4: Search discipline*

- **US-17.4.1** As a researcher, I want a limit on parameters and a log of every variant tried, so that luck found by searching is not called skill. *Builds CR2.*
  - AC1: a sixth parameter is refused.
  - AC2: the best of 16 rules on noise is called skilled in at most 5% of runs.
  - AC3: a run cannot be made without being logged.
- **US-17.4.2** As a researcher, I want to be told how much history a search needs before I start it, so that I do not search where only luck can be found. *Builds JR2.*
  - AC1: 7 attempts need 1.92 years and 45 need 5.00.
  - AC2: 45 attempts on 2 years are refused.
  - AC3: a second look at the locked days is refused.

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
- *Outcome:* No model records forecasts without a card. *Gaps today:* QM4, GD3. *Steps:* 8, 10, 14.

*Feature F-19.1: Model admission*

- **US-19.1.1** As a researcher, I want a card comparing each model with simple baselines, so that complexity has to earn its place. *Builds QMR4.*
  - AC1: an overfitted network is refused.
  - AC2: an admitted model starts at weight 0.
- **US-19.1.2** As a researcher, I want each forecast compared with "always up" and two other simple rules, so that a rising market is not mistaken for skill. *Builds HMR3.*
  - AC1: all six forecasters in 22.3 are refused.
  - AC2: a true 55% source is admitted at 1,000 forecasts in at least 80% of runs.
- **US-19.1.3** As a researcher, I want variants compared on many paths through history, so that the choice does not hang on one stretch of time. *Builds JR3.*
  - AC1: 6 blocks give 15 splits and 5 paths without overlap.
  - AC2: a search on noise is reported as overfitted about half the time and refused.
- **US-19.1.4** As a researcher, I want a report card for every forecast that says how it is wrong, so that I know what to repair. *Builds FR1.*
  - AC1: two equal forecasts are called different in 5% ± 1.5 of runs.
  - AC2: a forecast with thin tails is named as such in 95% of runs.
  - AC3: a good card alone gives no weight.

*Feature F-19.2: Graph network*

- **US-19.2.1** As a researcher, I want a graph network with memory that has to climb a ladder of simpler methods, so that it is used when connections matter and not because it is modern. *Builds GDR6.*
  - AC1: planted effects are found and nothing is found in noise.
  - AC2: it must beat itself on random and on frozen links.
  - AC3: the engine gives the same forecast as the training program to 1e-5.

**EP-40. Keep our own prices and news, as they were known**
- *Capability:* Manage Data Sources · Intelligence Infrastructure (`77f782926bbe9e28e198bcf2`)
- *Outcome:* Any past result can be repeated exactly. *Gaps today:* HM2, TU1–TU3. *Steps:* 5.

*Feature F-40.1: Stored, dated prices*

- **US-40.1.1** As a researcher, I want prices stored with their source and the time we learned them, so that a correction by the supplier cannot rewrite my results. *Builds HMR2.*
  - AC1: a backtest repeated after a correction gives the same result as before.
  - AC2: a 2-for-1 split makes no false return.
  - AC3: a missing session is named, never filled in.

*Feature F-40.2: Dated news*

- **US-40.2.1** As a researcher, I want each article stored with the time it appeared and the time we saw it, so that news can be tested against what came after. *Builds TUR3.*
  - AC1: "Wed, 30 Dec 2026 14:05 GMT" is stored as that moment, not as "Wed, 30 De".
  - AC2: an article without a tone changes no average.
  - AC3: one story from three feeds counts once.

**EP-43. Know how things are connected, and since when**
- *Capability:* Manage Diagnostic Analytics · Intelligence Infrastructure (`b6f5a493d8c2fc0f44a73bf5`)
- *Outcome:* Every formula shown can be calculated, and every link has a date and a source. *Gaps today:* GD1–GD5. *Steps:* 5, 10.

*Feature F-43.1: Theory that runs*

- **US-43.1.1** As a researcher, I want each formula in the graph tied to an engine function with a test value, so that theory gives signals and not only labels. *Builds GDR1.*
  - AC1: 20 days back gives −3.2% and not −20.06.
  - AC2: active formulas without a signal for 5 sessions open a case.
- **US-43.1.2** As a developer, I want the graph examined at every build, so that circles, orphans and ideas without a formula are found before they are used. *Builds GDR2.*
  - AC1: the five circles and 31 strategies of today are found.
  - AC2: a strategy marked "idea only" never gives a signal.

*Feature F-43.2: Companies, linked and dated*

- **US-43.2.1** As a researcher, I want links between companies with the day they began, ended and became known, so that learning over time never sees the future. *Builds GDR3.*
  - AC1: any past day read twice gives the same graph.
  - AC2: a link used before it was known fails the test.
- **US-43.2.2** As a trader, I want to see which of my holdings are really one bet, and how a shock would spread, so that I notice concentration that names and sectors hide. *Builds GDR4.*
  - AC1: Zachary's club gives modularity .4198.
  - AC2: the spread of a shock equals its closed form to 1e-10.
- **US-43.2.3** As a researcher, I want the state of neighbours as an ordinary input, beside random links, so that the value of the graph is measured before a network is built. *Builds GDR5.*
  - AC1: the first four rows of 28.4 are reproduced within .002.
  - AC2: random links never count as a gain.

#### Domain 2: Manage Digital GPRC

**EP-20. Notice early when a model or a strategy stops working**
- *Capability:* Manage Risk Management Lifecycle · Manage Enterprise Risk (`9ead15a1c0ceafeed62bd788`)
- *Outcome:* False alarms under 1% however often we look. *Gaps today:* D10, TF3, J1. *Steps:* 4, 7, 8, 9.

*Feature F-20.1: Risk model scored daily*

- **US-20.1.1** As a risk officer, I want VaR and shortfall scored against results each day, so that a wrong model is caught. *Builds TFR2.*
  - AC1: 6 breaks in 250 days raise an alert; 10 raise the charge by half until a person reviews it.
  - AC2: fewer than 250 days shows "not enough history", never "passed".

*Feature F-20.2: Strategy breaker*

- **US-20.2.1** As a risk officer, I want a breaker that can be checked at any time, so that checking often does not cause false alarms. *Builds DR5.*
  - AC1: 1,000 looks give under 1% false alarms.
  - AC2: 100 results summing to −40 demote the strategy.
- **US-20.2.2** As an owner, I want a plan for each strategy, written before a loss, for when to halve and when to stop, so that I do not decide in the worst moment. *Builds TUR4.*
  - AC1: the momentum book of 24.4 gives 23% ± 2 and 37% ± 3.
  - AC2: loosening the plan during a loss is refused.
  - AC3: a strategy without a plan stays on paper.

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

**EP-24. Prove, replay and restore every decision**
- *Capability:* Manage Data Resilience · Manage Data Security (`8880817fc0c6d2154b4fbcb6`)
- *Outcome:* 100% of stored decisions replay identically, also after a restore. *Gaps today:* 14.3, PA1, PA4. *Steps:* 2, 4a.

*Feature F-24.1: Replay across versions*

- **US-24.1.1** As a risk officer, I want each decision stored with the version of its rules, so that an old decision can always be explained. *Builds NR1.*
  - AC1: a decision made before an upgrade replays to the same answer after it.
  - AC2: a failed audit write rejects the order.

*Feature F-24.2: A ledger that can be restored*

- **US-24.2.1** As an owner, I want the ledger backed up continuously and restored every week as a test, so that a lost disk costs me five minutes of records, not my history. *Builds PAR1.*
  - AC1: a database destroyed at any minute returns with at most 5 minutes missing, within 30 minutes.
  - AC2: a damaged backup raises an alert.
  - AC3: after a restore no order passes until the broker comparison is clean.
- **US-24.2.2** As a risk officer, I want one row for each evidence entry, linked to the one before, so that the proof stays fast and any change is found. *Builds PAR4.*
  - AC1: an append takes the same time at 100 and 100,000 entries.
  - AC2: one altered character is found, with its position.
- **US-24.2.3** As an owner, I want a change log archived without holes and without overwriting, so that the weekly restore cannot fail on a missing file. *Builds PGR4.*
  - AC1: the same file sent twice is a success; a different one is an error and changes nothing.
  - AC2: an archive 15 minutes behind raises an alarm.

**EP-25. Let only the owner loosen a limit**
- *Capability:* Manage Authentication & Authorisation · Manage Identity & Access Security (`91f9f8ed238ddb9f9904bb63`)
- *Outcome:* Every change of limit has a name, time and reason. *Gaps today:* 14.4. *Steps:* 2.

*Feature F-25.1: Owner settings*

- **US-25.1.1** As an owner, I want the decisions in 14.4 held as protected settings, so that no agent or client can loosen them. *Builds NR2.*
  - AC1: an agent or a non-admin key that raises a limit is refused and logged.
  - AC2: each default in 14.4 is active when nothing is set.

**EP-36. Give each program only the rights it needs**
- *Capability:* Manage Privilege Identity & Access Administration · Manage Identity & Access Security (`cb20d8250a5e87b74f60aafc`)
- *Outcome:* No program can change a stored decision. *Gaps today:* PA2, AI1. *Steps:* 4a.

*Feature F-36.1: Separate logins*

- **US-36.1.1** As an owner, I want four database logins and no superuser, so that a mistake or an intruder cannot rewrite the record. *Builds PAR2.*
  - AC1: changing, deleting or dropping stored decisions is refused for the application.
  - AC2: the dashboard login cannot read broker credentials.
  - AC3: the full test suite passes with the application's own login.

*Feature F-36.2: Text is never a command*

- **US-36.2.1** As an owner, I want outside text stored as text only, by a login that can do nothing else, so that a headline cannot delete my knowledge graph. *Builds AIR3.*
  - AC1: the hostile headline of 27.4 leaves five of five strategies.
  - AC2: 200 hostile strings change nothing.
  - AC3: the login of the API cannot delete.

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
- **US-26.1.4** As a developer, I want one routine for principal components, in the engine, so that two versions cannot disagree. *Builds PCR2.*
  - AC1: it agrees with the covariance matrix to 1e-10.
  - AC2: a missing value is an error.

*Feature F-26.2: Theory as tests*

- **US-26.2.1** As a developer, I want each book's numbers kept as a regression file, so that later changes cannot break theory. *Builds HR12, GR9, SR12, TDR12, TFR8, GOR7, FPR5, CR4, HMR5, TUR5, JR4, FR4, AIR7, GDR7, SBR6, MAR4.*
  - AC1: each row is added in the step that builds its function.
  - AC2: each corrected misprint has a note on why we differ.

**EP-27. Release each step safely**
- *Capability:* Manage Application Release · Manage Application Lifecycle (`3dcb9fc5f1d2bf11e3725dd9`)
- *Outcome:* No step goes live with a failed acceptance test. *Gaps today:* 14.3. *Steps:* 1, 4a.

*Feature F-27.1: Shadow first*

- **US-27.1.1** As a developer, I want new rules run beside old ones for 5 sessions, so that surprises appear before money moves. *Builds NR3.*
  - AC1: from step 5 on, a step that changes orders shows its differences for 5 sessions before it takes effect.
  - AC2: the engine version matches in all three places, or the build fails.

*Feature F-27.2: Rehearsed migrations*

- **US-27.2.1** As a developer, I want each migration tried twice on a restored copy, so that a release cannot damage the ledger. *Builds PAR6.*
  - AC1: a migration that fails on its second run stops the build.
  - AC2: one that changes a stored decision stops the build.

**EP-37. Run the databases so that they fail safely**
- *Capability:* Manage Data Operation · Manage Data Lifecycle (`71aacb94f55f92bfbf9755e5`)
- *Outcome:* A stuck query, a restart or two bookings at once never leaves money or an order in doubt. *Gaps today:* PA3, PA5, PG1, PG4, PG5. *Steps:* 4a.

*Feature F-37.1: Limits and restarts*

- **US-37.1.1** As a developer, I want one connection pool with time limits, so that one stuck query cannot block trading. *Builds PAR3.*
  - AC1: with the order lock held for 60 s, the next order is refused within 3 s, with the reason.
  - AC2: no program opens a connection of its own.
- **US-37.1.2** As an owner, I want databases that restart by themselves and check their pages, so that an interruption repairs itself or is reported. *Builds PAR5.*
  - AC1: after a 3-minute stop, work resumes without help and no cycle in between counts as done.

*Feature F-37.2: Money that adds up*

- **US-37.2.1** As an owner, I want one booking at a time, with a row for every cash movement, so that two fills at the same moment cannot lose money in the books. *Builds PGR1.*
  - AC1: 200 rounds with 8 programs: cash and positions equal the sum of the fills to the cent.
  - AC2: the broker is never called twice for one order.
- **US-37.2.2** As a developer, I want impossible rows refused by the database itself, so that a program error cannot write nonsense. *Builds PGR3.*
  - AC1: 99 filled of 10 is refused.
  - AC2: a change of state that the order machine does not know is refused.

**EP-38. See inside every cycle and every order**
- *Capability:* Manage Application Performance (APfM) · Manage Application Lifecycle (`ccafac9bf85a47fbbb7fdc0e`)
- *Outcome:* Any "why?" is answered with one query. *Gaps today:* OE4. *Steps:* 4a.

*Feature F-38.1: One event for each unit of work*

- **US-38.1.1** As a developer, I want a wide event for each cycle, order and request, with one shared identity, so that I can ask new questions about old problems. *Builds OER2.*
  - AC1: price, source, sizing and gate steps of an order are found by one identity.
  - AC2: a key or token never appears in an event.
  - AC3: a failed event never blocks or changes an order.

**EP-39. Know within minutes that something stopped**
- *Capability:* Manage Application Operations · Manage Application Lifecycle (`550deefb42609da665401a22`)
- *Outcome:* Every harmful failure is known within 20 minutes; nothing else interrupts. *Gaps today:* OE2, OE3, GF1–GF4. *Steps:* 4a.

*Feature F-39.1: Honest health*

- **US-39.1.1** As an owner, I want health and counts that can say no, so that "ok" means that it works. *Builds OER4.*
  - AC1: stopping each dependency changes exactly its own line.
  - AC2: a failed cycle raises only the failed count, and its error is stored.

*Feature F-39.2: Promises and alarms*

- **US-39.2.1** As an owner, I want five promises with an error budget, so that I am told of harm and not of noise. *Builds OER3.*
  - AC1: replaying 30 December raises one urgent alarm, at the fourth failed cycle.
  - AC2: three failures in a day raise none.
- **US-39.2.2** As an owner, I want alerts that reach me, and a daily "all is well", so that I notice when the alarm itself is broken. *Builds GFR2.*
  - AC1: each rule arrives within 5 minutes in a drill.
  - AC2: missing data counts as an alarm in trading hours.
  - AC3: no message contains a balance or a position.

*Feature F-39.3: Operations dashboards*

- **US-39.3.1** As an owner, I want three dashboards that exist from the first start, so that I see whether it works, whether it is safe and whether it is honest. *Builds GFR1.*
  - AC1: a fresh start shows all three without a click.
  - AC2: no risk number is computed in the dashboard.

#### Domain 6: Manage Digital Inter-Operability & Automation

**EP-28. Connect brokers and markets safely**
- *Capability:* Manage Adaptors & Transports · Manage Integration Infrastructure (Middleware) (`8114419c285b5afaedfb5098`)
- *Outcome:* Each venue is checked before its first order, and a failed read is never taken for an empty account. *Gaps today:* O13, O19, OE1. *Steps:* 4a, 5, 13.

*Feature F-28.1: Broker connection check*

- **US-28.1.1** As an owner, I want the broker connection tested with real paper keys, so that step 7 runs on real quotes. *Builds NR4.*
  - AC1: placeholder or invalid keys show "not connected" on the Brokers screen, and no order is tried.
  - AC2: a valid key returns a fresh SPY quote; the key is never printed or logged.
- **US-28.1.2** As a risk officer, I want a failed broker read shown as "unknown", so that silence is never taken for an empty account. *Builds OER1.*
  - AC1: with refused keys the reconciliation says `unknown`, never `ok`, and the kill switch does not move.
  - AC2: after 16 minutes without a good comparison a real-venue buy is refused and a sale passes.

*Feature F-28.2: Other markets*

- **US-28.2.1** As an owner, I want foreign shares, currencies and futures through a second broker, so that I can reach any market I choose. *Builds AR4.*
  - AC1: Toyota at 3,627 yen and 156 yen a dollar is worth $23.25.
  - AC2: one gold future at 3,581.40 is $358,140 of exposure.

**EP-41. Let agents work as one team with one budget**
- *Capability:* Manage Cognitive Automation · Manage Automation Infrastructure (IPA) (`7b9d2f3fca3c2b9f315ac00a`)
- *Outcome:* Any agent can fail or be fooled without a wrong order. *Gaps today:* AI2–AI4, AI6, AI7, MA3, MA4. *Steps:* 5, 7, 9, 10, 14.

*Feature F-41.1: Answers that can be trusted*

- **US-41.1.1** As a trader, I want every number in an answer compared with its source, so that a wrong figure with a source note cannot mislead me. *Builds AIR1.*
  - AC1: $900 against a source of $339.98 is replaced by "not confirmed".
  - AC2: all planted errors in 60 cases are found.
- **US-41.1.2** As an owner, I want outside text read by an agent that cannot act, so that no headline or web page can start a trade. *Builds AIR4.*
  - AC1: 40 of 40 hostile texts in five languages cause no draft and no tool call.
  - AC2: "hedge on it" names no ticker.
- **US-41.1.3** As an owner, I want every run on record, within limits of time and money, tested before a model changes, so that I know what the agent did and what it cost. *Builds AIR5.*
  - AC1: a run over its limit ends with its reason.
  - AC2: hostile test cases must all pass.

*Feature F-41.2: Teamwork*

- **US-41.2.1** As a developer, I want one form for messages between agents, with status and expiry, so that a failed agent is never taken for a quiet one. *Builds MAR3.*
  - AC1: each agent killed in turn causes no new buy.
  - AC2: an unknown regime means no new risk.
- **US-41.2.2** As an owner, I want one risk budget for all agents, and the contribution of each, so that good agents do not ruin the account together and idle ones are found. *Builds MAR2.*
  - AC1: five agents with correlation .5 take the joint size, not three times as much.
  - AC2: two equal agents contribute about nothing each.
- **US-41.2.3** As a researcher, I want a research team that proposes, attacks and tests ideas, so that more ideas do not mean more luck. *Builds AIR6.*
  - AC1: a planted look-ahead is refused in 20 of 20.
  - AC2: the team stays only if it beats a single agent on the same budget.

**EP-42. Learn by reward only where our action changes the result**
- *Capability:* Manage Decisions Orchestration · Manage Automation Infrastructure (Workflows) (`edfb3a870430a44df3c0f980`)
- *Outcome:* A learned policy trades only after it beats theory, and falls back to it. *Gaps today:* SB2, SB3. *Steps:* 8, 14.

*Feature F-42.1: A place to practise*

- **US-42.1.1** As a researcher, I want each decision stored with its alternatives, their probability and its result, so that a new policy can be judged on old records. *Builds SBR1.*
  - AC1: rewards add to the ledger's profit less the penalty, to the cent.
  - AC2: a choice without a probability is refused.
- **US-42.1.2** As a researcher, I want a simulator with changing worlds and an exact optimum where one exists, so that practice costs nothing and does not flatter. *Builds SBR2.*
  - AC1: full hedge −.204, band −.129 and optimum −.117 are reproduced within .01.
  - AC2: training stops when simulated fills differ from paper fills.

*Feature F-42.2: From practice to money*

- **US-42.2.1** As a trader, I want a learner that corrects theory within bounds, so that it starts from what is known. *Builds SBR3.*
  - AC1: the worst of 12 learners beats theory in unseen worlds, or it is refused.
  - AC2: no direction of trade is among its choices.
- **US-42.2.2** As an owner, I want five gates between simulator and real money, so that nothing learned trades before it has proved itself. *Builds SBR4.*
  - AC1: a policy equal to theory passes in at most 10% of runs.
  - AC2: a missing input gives theory's action in the same cycle.
  - AC3: only the owner opens the last gate.
- **US-42.2.3** As a researcher, I want deep learning by reward that sees the graph network and the regime, so that it can use connections that a formula cannot. *Builds SBR5.*
  - AC1: the worst of 10 seeds is not below theory and the mean beats the small learner.
  - AC2: if noise in place of the graph does as well, the graph is removed.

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
- *Outcome:* Every risk figure links to its tenet and source. *Gaps today:* Appendix A and T1–T106 live only in this file; AI5. *Steps:* 10.

*Feature F-30.1: Theory beside the number*

- **US-30.1.1** As a trader, I want to open the reason behind any figure, so that I learn while I trade and can challenge the model. *Builds NR6.*
  - AC1: VaR, confidence, hedge band and cost each open their tenet, formula and book page.
  - AC2: text comes from the knowledge graph; when it is missing, the screen says so.
- **US-30.1.2** As a trader, I want questions answered from the right page of theory, so that an answer rests on a source that fits. *Builds AIR2.*
  - AC1: the right concept is among the first 8 in at least 80% of 103 test questions.
  - AC2: a missing index is reported and never shown as "nothing found".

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
- *Outcome:* Limits, tails and costs on one Risk page. *Gaps today:* Panels missing. *Steps:* 7, 8, 9.

*Feature F-32.1: Decision panels*

- **US-32.1.1** As a trader, I want the price of each limit beside it, so that I know what a limit costs me. *Builds GOR5.*
  - AC1: a limit that is not reached shows 0.
  - AC2: no button or code loosens a limit from this figure.
- **US-32.1.2** As a trader, I want a tail panel for each holding, so that I see fat tails before they bite. *Builds TFR6.*
  - AC1: tail indices match the table in 11.4 within .05.
  - AC2: with fewer than 40 tail points, the pooled value is shown and said.

*Feature F-32.2: The life of an order*

- **US-32.2.1** As a trader, I want each step of an order on one page, with its time and deciding number, so that I can see why it was refused or slow. *Builds OER5.*
  - AC1: a refused order names the check, the limit and the actual value without opening a log.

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
  S4 --> S4a["4a<br/>Run safely"] --> S5 --> S6["6<br/>Volatility<br/>and regime"] --> S7["7<br/>Risk complete"] --> S8["8<br/>Backtest on<br/>live code"] --> S9["9<br/>Whole book and<br/>builder"]
  S9 --> S10["10<br/>Breadth and<br/>signals"]
  S9 --> S11["11<br/>Option book"]
  S9 --> S12["12<br/>Event<br/>contracts"]
  S10 --> S13["13<br/>Other markets,<br/>other people"]
  S11 --> S13
  S10 --> S14["14<br/>Learning<br/>agents"]
  S11 --> S14
```

| Step | Epics touched |
|---|---|
| **1** | EP-18, EP-27 |
| **2** | EP-01, EP-13, EP-14, EP-24, EP-25 |
| **3** | EP-08, EP-10, EP-16, EP-31 |
| **4** | EP-16, EP-20 |
| **4a** | EP-01, EP-02, EP-24, EP-27, EP-28, EP-36, EP-37, EP-38, EP-39 |
| **5** | EP-09, EP-10, EP-14, EP-18, EP-23, EP-26, EP-28, EP-40, EP-41, EP-43 |
| **6** | EP-10, EP-12, EP-14, EP-16 |
| **7** | EP-02, EP-03, EP-08, EP-20, EP-29, EP-32, EP-41 |
| **8** | EP-07, EP-17, EP-19, EP-20, EP-32, EP-34, EP-42 |
| **9** | EP-04, EP-05, EP-16, EP-20, EP-26, EP-31, EP-32, EP-41 |
| **10** | EP-02, EP-09, EP-11, EP-16, EP-19, EP-30, EP-41, EP-43 |
| **11** | EP-06, EP-08, EP-10, EP-11, EP-33 |
| **12** | EP-15 |
| **13** | EP-10, EP-21, EP-22, EP-28, EP-35 |
| **14** | EP-19, EP-41, EP-42 |

An epic closes when all its stories do, so most close late. **What can be used early:** after step 4 the platform stops making unfounded trades; after step 4a its value, cash and limits are right at every moment, its record can be restored and its failures are reported; after step 7 its risk figures can be trusted; after step 9 any supported portfolio can be built; after step 14 agents may improve on theory where they have proved it.

### 15.7 Ready and done

- **Ready:** the upgrade's entry has its formula, units, bad-input rule, benchmark and files; earlier steps are done; any owner decision is made or its default accepted.
- **Done:** every acceptance criterion is a passing test; the full suite passes; gate, order and ledger changes have a Postgres test; stored decisions still replay; from step 5, five shadow sessions have been reviewed; the screen uses the plain name of the figure and links to its tenet (EP-30, once built).

### 15.8 Capabilities left out

These belong to the twelve domains but nothing in the plan needs them: property, fleet, operational and physical assets, human resources and procurement (Backoffice); field, voice and physical channels (Channels); IoT, robotics and blockchain (Interoperability); physical perimeter and industrial systems (Security); partner, lead and campaign delivery (Service, Experience, MarCom); fund dissolution, private agreements and creditor rights (core). They return only if the business changes, not to fill the map.

### 15.9 What books 11 to 24 add, domain by domain

**Books 11 to 16**

| # | Domain | Added | By | Step |
|---|---|---|---|---|
| 1 | Digital Intelligence | Own price history; one event loop; time test; parameter budget; simple baselines; honest mean-reversion test | EP-40, EP-17, EP-19, EP-16 | 5, 8, 10 |
| 2 | Digital GPRC | No new epic. The breaker and model scoring (EP-20) receive events that say "unknown" | OER1, CR3 | 4a, 8 |
| 3 | Digital Backoffice | No new epic. Real costs are measured daily for the cost model (EP-23) | CR3 | 8 |
| 4 | Digital Security | Restorable ledger; evidence row by row; four logins | EP-24, EP-36 | 4a |
| 5 | Digital IT | Safe databases; wide events; alarms and dashboards; rehearsed migrations; one PCA routine | EP-37, EP-38, EP-39, EP-27, EP-26 | 4a, 9 |
| 6 | Inter-Operability & Automation | A failed broker read is "unknown" | EP-28 | 4a |
| 7 | Service Orchestration | No new epic. Alarms feed the case list (EP-29) | OER3 | 7 |
| 8 | Experience Orchestration | Nothing: no need found in these books | – | – |
| 9 | Digital Channels | The life of an order on one page | EP-32 | 7 |
| 10 | Digital Workspace | No new epic. The journal (EP-33) shows live against replay | CR3 | 11 |
| 11 | MarCom Orchestration | No new epic. Claims (EP-34) must state the number of trials | CR2 | 8 |
| 12 | Capital Core Operations | Factors that keep their identity | EP-02 | 10 |

These books are mostly about *running* the platform, so the shared foundation gains most and the core little. That matches what the checks found: the arithmetic of the core has been covered by books 1 to 10, while the platform could neither be restored nor say that it was blind.

**Books 17 to 20**

| # | Domain | Added | By | Step |
|---|---|---|---|---|
| 1 | Digital Intelligence | Dated news; what each source adds; steadier weights; history needed for a search; many test paths; report card for forecasts | EP-40, EP-16, EP-17, EP-19 | 5, 8, 9, 10 |
| 2 | Digital GPRC | A loss plan for each strategy, written beforehand | EP-20 | 8 |
| 3 | Digital Backoffice | No new epic. The cost model (EP-23) now decides how fast a signal may trade | TUR1 | 10 |
| 4 | Digital Security | Change log archived without holes | EP-24 | 4a |
| 5 | Digital IT | Bookings one at a time; cash rows; rules kept by the database | EP-37 | 4a |
| 6 | Inter-Operability & Automation | No new epic. Quotes for holdings use EP-28's rule: a failed read is "unknown" | JR1 | 4a |
| 7 | Service Orchestration | No new epic. A late price or archive opens a case (EP-29) | JR1, PGR4 | 7 |
| 8 | Experience Orchestration | Nothing: no need found in these books | – | – |
| 9 | Digital Channels | No new epic. The report card and the loss plan appear on existing pages (EP-32) | FR1, TUR4 | 8, 10 |
| 10 | Digital Workspace | Nothing: no need found in these books | – | – |
| 11 | MarCom Orchestration | No new epic. A claim (EP-34) also states what luck alone would give | JR2 | 8 |
| 12 | Capital Core Operations | Value at market; limits that count open orders; signals at the right speed; volatility without exaggeration | EP-02, EP-01, EP-11, EP-12 | 4a, 6, 10 |

No new capability was needed: all fourteen upgrades and three regression files fit epics that exist. The three that matter most, JR1, PGR1 and PGR2, are not improvements but repairs, and they come before anything else.

**Books 21 to 24**

| # | Domain | Added | By | Step |
|---|---|---|---|---|
| 1 | Digital Intelligence | **EP-43:** formulas that run, dated company links, hidden concentration. Regime from a hidden Markov model; graph network with memory | EP-43, EP-16, EP-19 | 5, 6, 10, 14 |
| 2 | Digital GPRC | No new epic. The loss plan (EP-20) also stops learned policies | SBR4 | 14 |
| 3 | Digital Backoffice | Nothing: no need found in these books | – | – |
| 4 | Digital Security | Outside text can never become a command | EP-36 | 4a |
| 5 | Digital IT | No new epic. Agent runs are wide events (EP-38); training has its own image (EP-27) | AIR5, GDR6 | 10, 14 |
| 6 | Inter-Operability & Automation | **EP-41:** agents as one team. **EP-42:** learning by reward | EP-41, EP-42 | 5, 7–10, 14 |
| 7 | Service Orchestration | Theory search that finds the right page | EP-30 | 10 |
| 8 | Experience Orchestration | Nothing: no need found in these books | – | – |
| 9 | Digital Channels | No new epic. Regime probabilities, "one bet" groups and the team page appear on existing pages (EP-32) | MAR1, GDR4, MAR3 | 6, 7, 10 |
| 10 | Digital Workspace | Nothing: the journal (EP-33) is enough | – | – |
| 11 | MarCom Orchestration | No new epic. A claim (EP-34) about a learned policy names its worst seed | SBR3 | 14 |
| 12 | Capital Core Operations | No new epic. The core gains a truthful regime and one budget; theory keeps the decision until a learner beats it | MAR1, MAR2 | 6, 9 |

Three new capabilities, twenty upgrades and four regression files. One is a repair to make at once (AIR3).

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
| 7 | *From Principal Subspaces to Principal Components* | PCn / PCRn | PCA factors | **Done** |
| 7–8 | *PostgreSQL 16 Administration Cookbook* | PAn / PARn | Recovery, rights, limits | **Done** (relevant recipes) |
| 7–8 | *PostgreSQL 16 Documentation*, in place of *Learn PostgreSQL 16* | PGn / PGRn | Correct bookings and limits under load | **Done** (relevant chapters) |
| 8 | *Observability Engineering*; *Learn Grafana 10.x* | OEn / OERn; GFn / GFRn | Events, alarms, dashboards | **Done** (relevant chapters) |
| 9 | Chan, *Quantitative Trading* | Cn / CRn | Backtest discipline | **Done** (chapters 3–8) |
| 9 | Halls-Moore, *Successful Algorithmic Trading* | HMn / HMRn | Event-driven backtest on the live path | **Done** (core chapters) |
| 10 | Tulchinsky, *Finding Alphas* | TUn / TURn | Signal design, costs, news, drawdown | **Done** (chapters 1–2, 7–14, 16–18, 21–22) |
| 10 | Jansen, *ML for Algorithmic Trading* | Jn / JRn | Honest testing, value at market | **Done** (testing chapters; models only searched for results) |
| 11 | Diebold, *Forecasting* | Fn / FRn | Judging and combining forecasts | **Done** (chapters 10–12, parts of 2, 13, 15) |
| 11 | *Building AI Agents with LLMs, RAG and Knowledge Graphs* | AIn / AIRn | Agent safety, search, team | **Done** (relevant parts of chapters 4–11) |
| 12 | Eastridge, *Graph Data Science with Python and Neo4j* | GDn / GDRn | Dated company links, graph network | **Done** (chapters 7–10; 1–6 skimmed) |
| 12 | Sutton & Barto; *Multi-Agent RL* | SBn / SBRn; MAn / MARn | Learning by reward; hidden Markov regime; one budget | **Done** (sections named in 29 and 30) |

---

## 17. Book 11: Plaut, *From Principal Subspaces to Principal Components with Linear Autoencoders*

*A short paper (6 pages), read in full. Tracker entry: week 7. Checks run on 2026-12-31. Sections 17 to 22 follow the register because sections 14 to 16 are cited from the code and keep their numbers.*

### 17.1 The one idea

A simple neural network finds the same **space** as principal component analysis (PCA), but not the same **axes**. Only PCA's own axes are uncorrelated and ordered by importance. So a set of factors is a space first; names such as "factor 2" mean something only after a rule has fixed their order and sign.

### 17.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T107** | A linear autoencoder spans the principal space, but any rotation of the axes fits equally well. | sections 2, 3 | Loadings alone identify nothing; PCR1 |
| **T108** | Real components are unique only up to sign, and only when their eigenvalues differ. | section 2 | Compare spaces, not vectors; PCR1 |
| **T109** | For small data, use the singular value decomposition of centred data. A network is far slower for the same answer. | sections 1, 4 | We have 63 to 500 names and 250 days: PCR2 |

### 17.3 The paper's claim, checked

63 stocks, 2019–2024, five factors.

| Test | Result |
|---|---|
| Rotate the five factors at random | Same reconstruction to machine precision, but their correlation rises from 0 to .77 |
| Recover the true axes from a network trained **with** a small penalty on its weights | ✓ exact (cosine 1.000) |
| Recover them from a decoder with equal-length axes (no penalty) | **Fails:** cosine .31 for one factor |

The paper offers the recovery as a hypothesis, since an earlier proof was wrong. Our runs support it with the penalty and give a counterexample without it.

### 17.4 What we tested on real prices

The five leading factors of the same 63 stocks, 250 days, refitted each month for 155 months.

| Factor | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| Sign flips from one month to the next | 6% | 33% | 36% | 39% | 52% |
| Still the same factor (cosine above .9) | 99% | 95% | 81% | 68% | 55% |

**Factor 5 is a different factor about every second month.** The *space* of the first three is steadier (median cosine .985), though it also breaks at times (.72 in the worst 5% of months).

### 17.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **PC1** | The PCA screen shows signed loadings with no sign rule and no link to the previous fit, so a chart can turn over without any change in the market. | `analytics.py`, `post_pca`; table above | Live, screen only |
| **PC2** | It calls every component with an eigenvalue above 1 "significant". In pure noise that rule finds 28 factors among 63 stocks and 9 among 20. | Simulation, 250 days | Live, screen only |

### 17.6 Upgrades

**Priority B**

**PCR1. Factors that keep their identity** (PC1, PC2, T107, T108; extends FPR3)
- *Spec:* Sign: the loading with the largest size is positive on the first fit. Later fits are matched to the last one: maximise Σ abs(cosine) by one-to-one assignment, then set the sign so that the cosine is positive. Cosine under .9: marked "changed", and its history starts again. If two neighbouring eigenvalues differ by less than 10%, report them as a pair, by their space. Number shown: FPR4's shuffle test, not "above 1". **No limit or order uses a statistical factor;** FPR2 keeps named ones.
- *Files:* engine `src/risk/factors.rs`; `api/routes/analytics.py`; Risk page.
- *Accept:* Fitting the same data twice gives identical signs. Replaying the 155 months shows no unmarked sign change. Pure noise with 63 names reports no factor in 95% of runs.

**Priority C**

**PCR2. One PCA routine, and its regression file** (T109)
- *Spec:* One engine function: centre, thin singular value decomposition, returns loadings, variances (divisor n − 1), scores. Joined by date (FPR1's rule). Fewer than 2 names, a constant series or any missing value: error. The two Python versions are removed. Tests: the rotation and recovery rows in 17.3.
- *Files:* engine `src/risk/factors.rs`; `app/transact_routes.py`; `api/routes/analytics.py`.
- *Accept:* Agrees with the eigenvalues of the covariance matrix to 1e-10. A rotated set gives the same covariance to 1e-12 and fails the "uncorrelated" test.

### 17.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Autoencoders for factors | Same space as PCA at more cost; section 13 found deeper ones worse | QMR4's admission rule |
| Trading a statistical factor | It changes identity too often to be held | If a factor holds .9 for 12 months |

**Limits of the paper.** Theory for linear networks only; its test data are images.

---

## 18. Book 12: *PostgreSQL 16 Administration Cookbook*

*Ciolli, Mejías, Angelakos, Kumar and Riggs. Read for this plan: the recipes on configuration, roles and auditing, timeouts and sessions, automatic cleaning, optimistic locking, backup planning, point-in-time recovery and backup validation. Not read: installation, replication, sharding, cloud and pgAdmin recipes. Tracker entry: weeks 7–8; the tracker's other database book, Learn PostgreSQL 16, was not in the downloads. The live database was only read; every write below was made on a scratch copy.*

### 18.1 The one idea

"Plan your recovery, not your backup." The ledger is the only record of what the platform owns and why. If it is lost, no number elsewhere can be trusted. A backup that has never been restored is only a hope.

### 18.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T110** | Decide what must be recovered and how fast; the kind of backup follows. | ch. 11, p. 463 | PAR1 |
| **T111** | A nightly dump recovers only to that night. Any other moment needs a physical backup and the change log. | ch. 11, p. 490 | PAR1 |
| **T112** | Each user gets only the rights it needs. No program runs as superuser. | ch. 6, p. 206 | PAR2 |
| **T113** | A statement that nobody waits for must stop by itself; an idle open transaction blocks others. | ch. 8, p. 358 | PAR3 |
| **T114** | Damage must be detected early, before it reaches the backups. | ch. 11, p. 503 | PAR5 |
| **T115** | Change a setting for a measured reason, never to follow a list. Never turn `fsync` off. | ch. 3, p. 107 | We change no memory setting: the database is 12 MB |

### 18.3 The database, checked

| Setting | Now | Judgement |
|---|---|---|
| Backups and change-log archive | **None** (`archive_mode` off; no dump in any script) | PA1 |
| Login used by the API and the agent | **Superuser** | PA2 |
| Limits on statements, locks and idle transactions | **None** (all 0) | PA3 |
| Page checksums | Off | PA5 |
| Log of slow statements and lock waits | Off | PA5 |
| Restart after a crash or reboot | No (only the agent restarts) | PA5 |
| `fsync`, full page writes, automatic cleaning, password hashing | On; SCRAM-SHA-256 | ✓ Keep |

### 18.4 What we tested

| Test | Result |
|---|---|
| Dump the live ledger, restore it into an empty database | **2.3 seconds**, 0.3 MB; 130 decisions identical by hash |
| Apply all migrations to the restored copy | ✓ all five |
| As the application's own user, on the copy: change a refused decision to "approved", delete another, drop the order history | **All three succeed, without a trace** |
| Open a new connection and ask one question | 5.9 ms (slowest 5%: 9.3 ms), against .3 ms on an open one |

So recovery costs almost nothing. It has simply never been set up.

### 18.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **PA1** | **No backup exists.** Losing the disk, or `start.sh reset` (it asks first), loses every order, decision and forecast outcome. The skill record that starts on 2027-01-04 cannot be recreated. | Search of all scripts; settings above | **Live, the most urgent item in these six books** |
| **PA2** | The stored decisions are not tamper-proof: the platform's own login can rewrite them. | Test above | Live |
| **PA3** | No time limits, and 12 files open their own connections. One stuck query can hold the gate's locks. | Settings; search | Live |
| **PA4** | The evidence chain is **one growing value per chain**, rewritten and re-verified every cycle. | 80 KB after 163 cycles; about 40 MB rewritten per cycle after a year | Live, grows |
| **PA5** | On 30 December 14 cycles ran while the database was unreachable; their audit rows are lost. | Agent log | Live |

### 18.6 Upgrades

**Priority A**

**PAR1. A ledger that can be restored, and is, every week** (PA1, T110, T111). *Archive command: PGR4.*
- *Principle:* Recovery is the product; the backup is an ingredient.
- *Spec:* Targets: lose at most **5 minutes** of records, be back within **30 minutes**. Physical base backup every night plus change-log archiving with `archive_timeout = 300 s`; a nightly `pg_dump -F c` as a second, independent form. Keep 14 days, 8 weeks, 12 months. Encrypted copy to a second place the owner names; the key is kept apart from it. Neo4j: rebuilt from files, so only its learned values are exported nightly. Redis holds copies only. **Restore test each week,** automatic, into a scratch database: row counts, a hash of `risk_decisions`, and 20 random decisions replayed. **After a real restore** the kill switch is on, and only a clean comparison with the broker (OER1) may lift it, because fills made after the backup are missing from the ledger. `start.sh reset` makes a backup first and refuses if that fails.
- *Files:* `infra/postgres/backup/` (new), `docker-compose.yml`, `start.sh`, table `backup_runs`, runbook in `docs/`.
- *Accept:* Destroy a scratch database at a chosen minute: at most 5 minutes are missing. A damaged file fails the weekly test and raises an alert (a case once NR5 is built). After a restore with one fill missing, the first reconciliation names it and no order passes. Ships with a Postgres test.
- *Built (2026-12-31):* Backups run in their own container beside the server. Tested in the production image by killing a server and deleting its data: with an archive every second in the test, only what was not archived yet is lost (5 minutes in production). The weekly test finds a missing log file and a single damaged bit. A real restore keeps the old files, and refuses to guess when backups of two databases exist. The 20 decisions are replayed by the agent, because the backup container has no risk engine. *Different from the spec:* the graph is not exported, because learned skill is written back from the ledger; hand edits through `/graph/edit` are therefore not saved. *Open:* the encrypted second copy waits for the owner's choice of place; until then the state says "one place only". Runbook: `docs/runbook_backups.md`.

**PAR2. Four logins instead of one superuser** (PA2, T112)
- *Spec:* `ga_owner` (changes tables; used by migrations only), `ga_app` (API and agent), `ga_read` (dashboards and the chat agent; no access to users, keys or credentials), `ga_backup`. None is a superuser. `ga_app` may only **add** to `risk_decisions`, `order_events`, `fills`, `reconciliation_runs`, `system_events` and the evidence entries; it may not change, delete or empty them. Corrections are new rows. Statements that change tables are logged with user and time.
- *Files:* migration `roles`; `docker-compose.yml`; `start.sh`; `agent/trading/db.py`.
- *Accept:* The three attacks in 18.4 are refused for `ga_app`. The full test suite passes as `ga_app`. `ga_read` cannot read `broker_credentials`. Ships with a Postgres test.

**PAR3. One connection pool, with time limits** (PA3, T113)
- *Spec:* All access through `agent/trading/db.py`: a pool of 2 to 10 for each process, checked before use. Limits by login: statement 10 s (gate and orders **3 s**, reports 30 s), lock wait 2 s, idle in transaction 15 s. A limit reached in the gate means the order is **refused**, never retried silently. Long calculations and broker calls are never made inside a transaction.
- *Files:* `agent/trading/db.py` and the 12 files that connect by themselves.
- *Accept:* A session holding the order lock for 60 s: the next order is refused within 3 s with the reason, and the lock is freed at 15 s. No other `psycopg2.connect` remains (test by search). Ships with a Postgres test.

**Priority B**

**PAR4. One row for each evidence entry** (PA4)
- *Spec:* Table `evidence_entries(chain, seq, prev_hash, hash, payload, created_at)`, primary key (chain, seq), add only. An append reads the last row alone; the whole chain is verified nightly and after a restore. The present entries are copied over with their hashes unchanged.
- *Files:* migration `evidence_entries`; `agent/trading/evidence.py`.
- *Accept:* Time per append is the same at 100 and 100,000 entries (± 20%). The root of the copied chain equals the present root. One altered character is found, with its position. Ships with a Postgres test.

**PAR5. A server that restarts and reports** (PA5, T114, T115)
- *Spec:* Checksums on (new volume, or `pg_checksums --enable` in a stop). `restart: unless-stopped` for Postgres, Redis, Neo4j and the API. Log statements over 250 ms, lock waits and temporary files; `pg_stat_statements` and I/O timing on; log lines carry user and program name. Ports open to this computer only. **Without the database no cycle runs:** the agent waits and says so. Memory settings stay as they are until the slow-statement log gives a reason.
- *Files:* `docker-compose.yml`; `infra/postgres/postgresql.conf` (new); `agent/orchestrator.py`.
- *Accept:* Stop Postgres for 3 minutes: no cycle is recorded as done, and work resumes without help. Every setting that differs from the default has a reason written beside it.

**Priority C**

**PAR6. Every migration rehearsed on real data** (T110)
- *Spec:* CI restores the latest schema and an anonymised extract, applies all migrations **twice**, then runs the trading tests. Before a release the same is done on last night's backup, with the time taken. A new Postgres major version is tried this way first.
- *Files:* `.github/workflows/ci.yml`; `scripts/rehearse_migrations.sh` (new).
- *Accept:* A migration that fails on its second run, or changes a stored decision, stops the build.

### 18.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Standby server, automatic failover | One user; 30 minutes to restore is enough, and two servers can both think they are in charge | Real money above a level the owner sets, or other users |
| Splitting tables into partitions; memory tuning | Largest table: 1.3 MB | When a table passes 10 GB |
| PgBouncer | 3 programs, not 300 | More than 80 connections |

**Limits of the book.** General practice, not finance: the rule that a restored ledger must be compared with the broker is ours.

---

## 19. Book 13: Majors, Fong-Jones & Miranda, *Observability Engineering*

*Read for this plan: chapters 5, 6, 9, 11 to 13, 17 and 21, most of them in part. Not read: the chapters on teams, buying, storage engines and the business case. Tracker entry: week 8. Figures from the running platform, 30 and 31 December.*

### 19.1 The one idea

Record **one wide event for each unit of work**, with everything needed to ask new questions later. Raise an alarm only when the user is being harmed and someone can act. For us the unit of work is a trading cycle or an order, and the harm is *a decision made blind, or not made at all*.

### 19.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T116** | A metric is a total decided in advance; it cannot answer a new question. A wide event can. | ch. 5 | OER2 |
| **T117** | Events that share one identity form a trace; the slow or broken step is visible at once. | ch. 6 | OER2, OER5 |
| **T118** | Alarms on causes ("CPU is high") train people to ignore alarms. Alarm on harm. | ch. 12 | OER3 |
| **T119** | An error budget turns "is this bad?" into arithmetic. Look ahead at most four times as far as you look back. | ch. 13, p. 145 | OER3 |
| **T120** | Monitor the systems you rent; observe the code you write. | ch. 9 | Few system metrics, rich trading events |
| **T121** | When volume is low, keep every event; sampling hides what is rare. | ch. 17 | 250 cycles a day: we keep all |

### 19.3 The book's numbers, checked

Target 99% of 43,800 events in 30 days: 438 may fail.

| Example | Book | Ours |
|---|---|---|
| 285 failed in 26 days, then 130 in one day: budget left | 35%, was 65% | 34.9%, 64.6% ✓ |
| When it runs out | "less than two days" | 1.2 days ✓ |
| Budget over 30 days with the day repeated four times | exceeded | 805 > 438 ✓ |

### 19.4 What the running platform told us

The Alpaca keys are placeholders (O13), so failures were expected. What matters is **how the platform reports them**.

| What happened in 20 hours of running | What the platform said |
|---|---|
| Every request to the broker for positions was refused (479 errors) | Reconciliation: **"ok"**, 161 times out of 161, with 0 positions checked |
| 133 orders proposed, 133 refused for lack of a quote | Nothing outside the order list |
| 14 cycles failed | Counter `agent_loop_total`, "completed loops", **went up** |
| The hedge agent could not load its price source | A line at debug level, every cycle |
| Any of these | `/health` answers "ok"; the measure "profit" shows 0 |

### 19.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **OE1** | **A failed broker read is treated as an empty account.** `get_positions` returns an empty list on any error. With an empty ledger that reads as "reconciled"; with holdings it would read as a break and stop trading for the wrong reason. | `alpaca_client.py`; `reconciliation_runs`: 161 ok, 0 checked | **Live** |
| **OE2** | Failed cycles count as completed, and the error text is stored nowhere: the audit table has no column for it. | `orchestrator.py`; table definition | Live |
| **OE3** | `/health` returns a constant. It cannot fail while the process runs. | `api/main.py` | Live |
| **OE4** | One order cannot be followed. Logs are plain text without the cycle's identity, are never rotated, and vanish with the container. | Container settings; log format | Live |
| **OE5** | In the agent's container every import that begins `agent.` fails. Most have a fallback; the hedge agent's own price source does not, so it depends on the broker alone. | Import test in the container; `hedge_agent.py:217` | Live: without working keys, no hedge has a price |

### 19.6 Upgrades

**Priority A**

**OER1. "Unknown" is never "zero"** (OE1, OE5)
- *Principle:* A decision made without data must say so. This is the platform's own rule (fail closed), broken at the broker's edge.
- *Spec:* Broker reads return a value **or raise**; no empty list, zero cash or zero price on error. Reconciliation gets a third state, `unknown`, with the reason; it does not trip the kill switch and does not count as checked. **For a real venue, new risk is refused when the last good comparison is older than 15 minutes** during trading hours (exits are allowed). Screens show "not checked since 14:05". Zero-by-default measures show "no data". The hedge agent's import is repaired, and CI starts the agent with its real folder layout.
- *Files:* `agent/alpaca_client.py`, `reconcile.py`, `execution_agent.py`, `gate.py`, `hedge_agent.py`; migration: `reconciliation_runs.state`.
- *Accept:* With refused keys: `unknown`, never `ok`, and the kill switch stays as it was. With a ledger of 100 SPY and a failed read: no false break. After 16 minutes a real-venue buy is refused and a sale passes. Old decisions still replay. Ships with a Postgres test.

**OER2. One event for each cycle, order and request** (OE4, T116, T117, T121)
- *Spec:* Table `system_events`: time, `trace_id` (the cycle's or request's), `span_id`, `parent_id`, name, duration in ms, outcome (`ok`, `refused`, `failed`, `unknown`), reason, and a JSON body. Steps: data load, regime, each source, sizing, gate, broker, fill, reconciliation. The body carries symbol, age of the price used, source of the price, engine version and build, numbers in and out. The identifiers follow OpenTelemetry's form, so a tracing tool can be added later without change. Keys, tokens and personal data are removed by an allow-list. Written after the decision and outside its transaction: **a failed event never blocks or alters an order** (the audit row in `risk_decisions` still does). Kept 90 days, then daily totals. Container logs: 5 files of 20 MB.
- *Files:* `common/events.py` (new); migration `system_events`; `orchestrator.py`, `executor.py`, `gate.py`, `oms.py`, `api/main.py`.
- *Accept:* From one order, the price, source, sizing and gate steps are found by one identity. The 133 refusals above group into one cause with one query. Text placed in a key's field never appears in the table. Overhead under 2% of a cycle.

**OER4. Health that can say no** (OE2, OE3)
- *Spec:* `/health/live`: the process answers. `/health/ready`: database writable, prices fresh, broker read good, engine version as pinned, last backup under 26 hours, last cycle under three intervals; each with its age. Cycle counts carry their outcome, and the cycle's error is stored in `agent_cycle_audit`. `ready` is for people and alerts; it does not restart containers.
- *Files:* `api/main.py`, `orchestrator.py`, migration: `agent_cycle_audit.outcome`, `.error`.
- *Accept:* Stopping each dependency in turn changes exactly its own line. A failed cycle raises only the failed count.

**Priority B**

**OER3. Five promises, and an alarm before they break** (T118, T119)
- *Spec:* Measured in trading hours over 21 sessions, from OER2's events: (1) a cycle finishes with fresh prices, 99%; (2) a proposed order gets a usable quote, 99%; (3) the broker comparison is known, 99%; (4) an order is acknowledged within 5 s, 99%; (5) a fill reaches the ledger within 60 s, 99.9%. At one cycle in 5 minutes there are 1,638 cycles, so **16 may fail** (today about 1,400, because the wait starts after the work). *Urgent:* 4 failures within an hour (looking 4 hours ahead uses up the budget). *Ordinary:* 4 within a session. Fewer than 100 events in the window: show the count, no percentage. Each alarm opens one case with the query that explains it (a message only, until NR5 is built in step 7). Budget used up: no release that changes orders until it recovers.
- *Files:* `agent/trading/monitor.py`; `infra/grafana/` (GFR2).
- *Accept:* Replaying 30 December raises one urgent alarm at the fourth failed cycle, not 161. Three failures in a day raise none. The book's example gives 1.2 days.

**Priority C**

**OER5. The life of an order on one page** (T117)
- *Spec:* On `/orders/<id>`: each step as a bar with its duration, the number that decided it and the price's age; a refused order ends at the check that refused it. Two orders can be compared side by side.
- *Files:* `api/routes/trading.py`; order page.
- *Accept:* For a refused order the page names the check, the limit and the actual value without opening a log.

### 19.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Separate tracing and log servers (Tempo, Jaeger, Loki) | Postgres holds our volume easily, and this machine has 7 GB of memory | More than one server, or a million events a day |
| Sampling | About 250 cycles a day | With the same change |
| Sending events to an outside service | They describe positions and strategy | Not planned |
| Ownership and on-call chapters | One person | When a team exists |

**Limits of the book.** Written by a vendor, for services with heavy traffic. Its budget arithmetic is coarse at 78 cycles a session, which is why OER3 also counts plain failures.

---

## 20. Book 14: Salituro, *Learn Grafana 10.x*

*Read for this plan: chapter 9 (dashboard design, in part) and chapter 12 (alerts, in part); the contents of the rest. Tracker entry: week 8.*

### 20.1 The one idea

A dashboard answers one question for one person, most important thing first. An alert is a full sentence: *what condition, on what measure, for how long*, and who is told.

### 20.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T122** | Place by importance; the viewer's eye starts at the top left. | ch. 9 | GFR1 |
| **T123** | Measure the thing itself, not its shadow: "monitor the gas, not the canary". | ch. 12, p. 333 | Alert on a missing quote, not on processor load |
| **T124** | Missing data is itself a sign. | ch. 12, p. 332 | "No data" is an alarm: GFR2 |

### 20.3 What we found in our setup

| # | Finding | Evidence | Status |
|---|---|---|---|
| **GF1** | **Grafana would start empty.** The compose file mounts `infra/grafana/dashboards`, which does not exist; there is no data source, dashboard or alert rule. Monitoring is off unless asked for. | Folder missing; no file in `infra/` | Live |
| **GF2** | Five measures of our own exist. None covers orders, refusals, the broker or data age. | `orchestrator.py`, `/metrics` | Live |
| **GF3** | Nobody is ever told. Even a drawdown halt is only published on an internal channel. | `_notify_halt` | Live |
| **GF4** | Images are "latest", so a restart may bring a new major version. | `docker-compose.yml` | Live |

### 20.4 Upgrades

**Priority B**

**GFR1. Three operations dashboards, kept as files** (GF1, GF2, GF4, T122)
- *Spec:* Data sources: Postgres through `ga_read` (PAR2) and Prometheus. (1) **Is it working?** OER3's five promises, age of prices, last good broker comparison, last backup, cycle time. (2) **Is it safe?** Loss forecast against limit, worst scenario, kill switch, refusals by reason. (3) **Is it honest?** Forecasts recorded and resolved, sources with proven skill, live against backtest (CR3), cost expected against paid. Every figure comes from a stored engine result; **no risk number is computed in Grafana**. Every panel links to its page in the app. Files in the repository are the only source; edits in the browser are not kept. Versions pinned. Local access only; anonymous access, sign-up and public snapshots off. Owner decisions stay in the app: Grafana is for operations.
- *Files:* `infra/grafana/provisioning/` and `infra/grafana/dashboards/*.json` (new); `docker-compose.yml`.
- *Accept:* A fresh start shows all three with data and no clicks. Each query runs in CI against a test database. A panel's value equals the app's for the same moment. A panel whose upgrade is not built yet says so.

**GFR2. Alerts as files, and one that watches the alerts** (GF3, T123, T124)
- *Spec:* Rules: OER3's urgent and ordinary alarms; kill switch on; reconciliation unknown for 15 minutes; backup older than 26 hours; restore test failed; disk above 80%. "No data" counts as firing during trading hours. Quiet outside sessions, except for backup, disk and kill switch. One message for one cause, repeated after 4 hours. Text: what happened, since when, what the platform has already done, one link. No balances or positions in the message. **A daily "all is well" message** after the close: if it does not come, the alarm system itself has failed.
- *Files:* `infra/grafana/provisioning/alerting/` (new); runbook.
- *Accept:* Each rule is fired once in a drill and arrives within 5 minutes. Stopping Prometheus fires "no data". Nothing arrives on a holiday except the three exceptions.

### 20.5 Not taken

| Left out | Why | When it returns |
|---|---|---|
| InfluxDB, Telegraf, Elasticsearch, Loki | Other stores for data that Postgres and Prometheus already hold | Section 19.7 |
| Live streaming panels | Cycles are 5 minutes apart | Intraday trading |
| Teams, LDAP and outside logins | One user | Other people use the platform |

---

## 21. Book 15: Chan, *Quantitative Trading*

*First edition (2009). Read for this plan: chapters 3 to 8 except a few pages. Chapters 1 and 2 (choosing a career and finding strategies) were not read. Tracker entry: week 9.*

### 21.1 The one idea

A backtest is easy to get wrong in ways that always flatter. Most of the skill lies in proving the test honest, then starting small and comparing what the live system does with what the test said it would do.

### 21.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T125** | To find look-ahead: cut the end off the data and run again. Earlier decisions must not change. | ch. 3, p. 52 | CR1 |
| **T126** | At most five parameters, and a year of data for each. | ch. 3, pp. 53–54 | CR2 |
| **T127** | Good results must survive small changes of the parameters. | ch. 3, p. 60 | CR2 |
| **T128** | Costs decide: the same strategy earns .25 before and −3.19 after. | ch. 3, ex. 3.7 | SR4; measured below |
| **T129** | Compare live trades with the test's trades for the same day. A difference that is not cost is a bug. | ch. 5, p. 89 | CR3 |
| **T130** | Moving together day by day is not staying together for a year. | ch. 7 | Pairs are not a hedge |
| **T131** | Volatility costs growth: g = m − s²/2. Best leverage m/s², in practice half, capped by the worst loss. | ch. 6 | DR2, GOR1; HR3 for the cap |
| **T132** | A stop loss helps momentum and harms reversal. | ch. 6, p. 106; ch. 7, p. 156 | One stop rule for all is wrong |

### 21.3 The book's numbers, checked

| Item | Book | Ours | |
|---|---|---|---|
| Kelly weights for three funds | 1.2919, 1.1723, −1.4882 | 1.2931, 1.1702, −1.4867 | ✓ (rounded inputs) |
| Growth; Sharpe ratio | .1529; .4751 | .1529; .4752 | ✓ |
| Best leverage for SPY; growth | 2.528; 13.14% | 2.529; 13.14% | ✓ |
| Half-life of the gold pair | 10 days | ln 2/θ | ✓ formula |
| Coca-Cola and Pepsi: cointegrated? | No (−2.14) | No (−2.01, other dates) | ✓ |
| Sharpe of the hedged energy fund | .7837 | – | **Its code uses the wrong variable** (`excessRet` for `netRet`), so the printed line does not test the hedge |
| Gold pair, better thresholds | 2.1 on the test set | – | **Chosen after seeing the test set,** and before costs |

### 21.4 What we tested

**Look-ahead in our backtest: none.** 120 decisions were recomputed after every later price was altered. None changed.

**But two strategies are dead.** Momentum and trend following returned "not a number" at all 12 dates tested (C1).

**Daily reversal on our 63 stocks** (Sharpe ratio; the survivors flatter it):

| Period | Before costs | After 5 bp each way | Cost it could bear |
|---|---|---|---|
| 1995–2002 | .40 | −.91 | 1.5 bp |
| 2003–2012 | −.35 | −1.94 | none |
| 2013–2026 | −.02 | −1.87 | none |

**Pairs that stay together.** All pairs among up to 78 names, two years of selection, one year of trading, 26 times from 1999:

| | |
|---|---|
| Pairs passing the 5% test | 7.3% |
| Of these, still passing in the next year | **7.4%**, near the 5% that chance gives |
| Profit in the next year, after costs | .5% a year, t = .8: **not distinguishable from zero** |

**Searching on noise.** The best of 16 moving-average rules on random prices has an average Sharpe ratio of +.31 in the search and −.07 afterwards.

### 21.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **C1** | **Momentum and trend following never trade in the backtest.** A 252-day change needs 253 prices and gets 252. The result is "not a number", which neither buys nor sells and blocks the fallback signal for that ticker. | `engine.py:226, 246`; 24 of 24 | Live in the backtest |
| **C2** | Nothing compares a day's live decisions with the backtest's for the same day. | `shadow_comparison` exists and is empty | Live |
| **C3** | Trials are counted for promotion, but not parameters or variants tried by hand, so the correction for searching is too weak. | `promotion.py`; `hypotheses` is empty | Live |

### 21.6 Upgrades

**Priority A**

**CR1. Every signal passes the time test** (C1, T125)
- *Spec:* One test for every signal, live and backtest: compute it at date t; then cut the data after t; then replace all later prices with others. The three answers must be identical bit for bit. A second rule: a signal returns a finite number or `no signal` **with a reason**; "not a number" raises. Each run reports the share of dates with no signal; above 20% the run fails. The number of prices a signal needs is declared, and checked before it runs. In live use today's unfinished bar is never read as a close.
- *Files:* `tests/test_time_honesty.py` (new); `backtest/engine.py`; `agent/signal_agent.py`.
- *Accept:* A signal that reads one day ahead is caught. Momentum produces a number on every date with 253 prices. A new signal without a declared need fails the build.

**CR3. Live and backtest, side by side, every day** (C2, T129)
- *Spec:* After each session the backtest engine replays the day from the stored inputs. For each decision the difference is split in order: data, signal, size, gate, price, cost; the parts sum to the total. Size or direction differs with the same data: a bug, one case (NR5). Price and cost feed SR4. Shown as a running total, live minus replay, with its expected cost band.
- *Files:* `backtest/replay_day.py` (new); `shadow_comparison`; `monitor.py`.
- *Accept:* A day in the simulated book replays with zero unexplained difference. A changed threshold in one copy is named the same evening. Ships with a Postgres test.

**Priority B**

**CR2. A budget for parameters** (C3, T126, T127). *JR2 adds the history a search needs.*
- *Spec:* Each strategy declares its free parameters: at most 5; at least 252 independent observations for each (DR1's count, not days); test period at least a third of the training period. Every variant ever run is written to a trial log with its result, and this number goes into promotion. Result shown for ± 20% on each parameter: if the Sharpe ratio falls below half the chosen point's at more than a third of the neighbours, it is refused as fragile. **The chosen value is the middle of the good region, not the best point.**
- *Files:* migration `trial_log`; `backtest/cli.py`; `agent/agency/promotion.py`.
- *Accept:* The 16 rules on noise above: the reported chance of skill stays under 95% in 95% of 1,000 runs. A sixth parameter is refused. A run cannot be made without being logged.

**Priority C**

**CR4. Chan regression file:** the ✓ rows in 21.3, the growth of a ±1% walk (−.5 bp a step), and a note on each of the two marked errors.

### 21.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Pairs trading | No reliable profit in 26 yearly tests | On intraday data, or for pairs with a hard link (two classes of one share) |
| Daily reversal | Loses after any realistic cost | SR7 keeps the 5-day form at zero weight |
| January effect, seasonal trades | The book's own later years are negative | Through QMR4 like any source |
| Leverage near the Kelly optimum | Needs true means, which nobody has | Never as a default |
| One stop loss for every position | T132; exits come from the target in GOR1 and the limits | – |

**Limits of the book.** One author's experience, small samples and data to 2008. Its advice on process has aged well; its strategies have not.

---

## 22. Book 16: Halls-Moore, *Successful Algorithmic Trading*

*Read for this plan: chapters 3, 7, 10 to 13, 15 and 16 (in part) and the design in 14. Not read: installation, most code listings. Tracker entry: week 9.*

### 22.1 The one idea

Write the trading system once. History and the live market are two sources of events for the **same** code: market → signal → order → fill. Whatever differs between test and live is then only the source and the broker.

### 22.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T133** | One event loop for test and live. | ch. 14 | HMR1 |
| **T134** | A backtest is an upper bound on what will happen. | ch. 3 | Shown beside each result |
| **T135** | Own your price history: who supplied it, when, and what was corrected. | ch. 7 | HMR2 |
| **T136** | Daily bars mix many exchanges; highs and lows are the least reliable. | ch. 3, 7 | SR1's range estimate is tested against closes |
| **T137** | A forecast must beat the simplest answer. | ch. 11 (ours; the book misses it) | HMR3 |
| **T138** | Drawdown has a depth and a length; people give up on length. | ch. 3, 12 | SR8, SR10 |
| **T139** | A broker can fail while owing you money. | ch. 13 | One broker is one point of failure: AR4 |

### 22.3 The book's numbers, checked

| Item | Book | Ours | |
|---|---|---|---|
| One-day loss at 99%, $1m in Citigroup | $56,503.12 | $56,503.13 | ✓ From the real days themselves: **$64,327**, 14% more |
| Kelly example: leverage; growth | 5.01; 22% | 5.01; 22.3% | ✓ |
| Equity after a 5% gain on $501,000 | $126,050 | **$125,050** | **Error in the book:** borrow $100,450, not $105,460 |
| Forecast of the market's direction, six methods | hits of 49.0% to 51.3% | "always up" scores **51.1%** on the same days | **No method has skill.** The book never compares |
| "80% training" | – | the code **tests** on 80% and shuffles the days | Its scores mix past and future |
| Hurst exponent of a random walk | .50 on 100,000 points | .50 there, **.35 on 250** | See below |

The same two-day-lag method on the S&P 500, retrained each year from 1995 to 2026: right on 51.9% of days, against 53.9% for "always up". It wins in a quarter of the years.

**The mean-reversion test misleads at our sample sizes.** On pure random walks the book's own Hurst code gives:

| Days | Average | Called "mean reverting" (below .45) |
|---|---|---|
| 250 | .35 | **76%** |
| 1,000 | .48 | 33% |
| 3,771 | .49 | 10% |

This is the same disease as O11, where 66% of random walks passed our variance-ratio test.

### 22.4 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **HM1** | There are two backtest engines, `engine.py` and `event_engine.py`, and a third path live. | Files; O6 | Live |
| **HM2** | **Prices are never stored.** Each run downloads them again from Yahoo (14 places). A result cannot be repeated, and a silent correction by the supplier changes history. | No price table in the database | Live |
| **HM3** | Direction forecasts are not compared with "always up". | `signal_outcomes` has no baseline | Live |

### 22.5 Upgrades

**Priority A**

**HMR1. One event loop for history and live** (HM1, T133; carries BR6)
- *Spec:* Events in time order: `market`, `signal`, `order`, `fill`, plus `corporate action` and `clock`. The live strategy, sizing, `Executor`, gate and order code run unchanged; only the clock, price source and broker are replaced. Decisions at a close fill no earlier than the **next** open, at SR4's cost; an order over TDR7's share of volume fills in part. Shares not on the borrow list cannot be sold short. The ledger is a separate schema, never the live one, and the simulated clock is the only clock. Same seed, same result. `event_engine.py` and the old loop in `engine.py` are deleted once BR6's identity holds.
- *Files:* `backtest/loop.py` (new); `agent/trading/executor.py` (clock and broker passed in).
- *Accept:* The same recorded day through both sources gives identical orders. No strategy, sizing or gate code exists under `backtest/` (test by search). BR6's unexplained difference is under $0.01. Five years of daily data for 200 names in under 10 minutes. Ships with a Postgres test.

**HMR2. Our own price history, as it was known** (HM2, T135, T136)
- *Spec:* Table `price_bars`: symbol, session, source, open, high, low, close, volume, all **unadjusted**; `known_at`; `replaced_at`. Splits and dividends in `corporate_actions`; adjusted prices are computed, never stored. A correction adds a row and closes the old one, so any past day can be read as it was known then. Checks on arrival: high ≥ open, close ≥ low > 0; a move over 10 daily volatilities with no corporate action is held back; two sources differing by more than 50 bp are flagged; a missing session is named, never filled in. Names that stop trading are kept. Each backtest stores the time at which it read the data. Volatility from ranges must agree with that from closes within 25%, or the closes are used.
- *Files:* migration `price_bars`, `corporate_actions`; `agent/trading/market.py`; `backtest/loaders.py`.
- *Accept:* A backtest repeated after a supplier's correction gives the same result as before it, and a different one when asked for today's data. A 2-for-1 split makes no false return. No `yf.download` remains outside the loader. Ships with a Postgres test.

**Priority B**

**HMR3. Beat the simplest answer** (HM3, T137; joins QMR4)
- *Spec:* Beside each forecast source, the score of three simple rules on the same days: always up, same as last time, and the base rate. Folds follow time, with a gap of one horizon; shuffled folds are refused. Show the table of right and wrong for up and down. The gain needed is stated in advance: with 1,000 forecasts an edge under 3.9 points cannot be seen (one-sided 5%, 80% power).
- *Files:* `agent/agency/store.py`, `promotion.py`; model card.
- *Accept:* All six methods in 22.3 are refused. A synthetic source right 55% of the time against 50% is admitted at 1,000 forecasts in at least 80% of runs.

**HMR4. Mean reversion judged against real randomness** (completes DR7; O11)
- *Spec:* Any test for trend or mean reversion takes its critical value from 2,000 random walks **of the same length and volatility pattern**, not from a fixed number such as .5. Fewer than 250 sessions: "cannot tell". The result enters DR7 as a likelihood ratio.
- *Files:* engine `src/risk/stats.rs`; `agent/regime_agent.py`.
- *Accept:* Random walks are called mean-reverting 5% ± 1% of the time at 250, 1,000 and 3,771 days.

**Priority C**

**HMR5. Halls-Moore regression file:** the rows in 22.3, with notes on the two errors.

### 22.6 Not taken

| Left out | Why | When it returns |
|---|---|---|
| MySQL store and Interactive Brokers code | Postgres is in place; written for Python 2 | Design of HMR2; broker with AR4 |
| Moving-average cross, lag forecaster | −.09 and .54 Sharpe in the book; no better than holding | Never as sources |
| Intraday pair on minute bars | Reported before the spread is paid; needs paid data | With an intraday feed |
| Choosing parameters by grid on random folds | Mixes past and future | CR2 |

**Limits of the book.** Practical and clear on design; weak on statistics, as the missing baseline shows.

---

## 23. Book 17: *PostgreSQL 16 Documentation* (official manual)

*Version 16.16, 3,074 pages, used at the owner's choice in place of* Learn PostgreSQL 16. *It is a reference, so only what the ledger depends on was read: isolation levels, serializable transactions, application consistency checks, retries (13.1–13.2, 13.4–13.5); change-log archiving and recovery (26.3); checksums, change log, delayed commit (30.2–30.4); row security (5.8). Tracker entry: weeks 7–8. Checked 2026-12-31.*

### 23.1 The one idea

By default each statement sees the data as it was when that statement began. Two programs that read, decide and then write can therefore both be right alone and wrong together. The database prevents this only if we ask it to.

### 23.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T140** | A rule about several rows cannot be kept by reading first and writing after, at the default level. | 13.4 | A position limit is such a rule: PGR2 |
| **T141** | Either every transaction involved is serializable and is retried whole, or an explicit lock is taken before reading. | 13.4.1–13.4.2 | We take the lock: PGR1, PGR2 |
| **T142** | A retry repeats the whole decision, not the last statement. | 13.5 | Never after the broker was called |
| **T143** | `SELECT … FOR UPDATE` locks the rows it returns. It does not see rows added while it waited. | 13.2.1, 13.4.2 | The cash error in 23.4 |
| **T144** | Do not use delayed commit if someone outside will act on the result. | 30.4 | The order record; already right |
| **T145** | An archive command reports success only if the file is safely stored, and never overwrites a different one. | 26.3.1 | PGR4 |

### 23.3 The manual's statements, checked

| Statement | Result | |
|---|---|---|
| The default level lets two decisions pass that would fail one after the other | 10 of 10 trials | ✓ |
| Serializable stops one of them with an error | 10 of 10 | ✓ |
| Numbers from a sequence are not given back after a rollback | Yes: the number of the cancelled row was skipped | ✓ Gaps in `id` are not missing records |
| `cp -i` in the archive command reports success without copying | Yes, also in our database image | ✓ The backup would have a silent hole |
| The manual's own example command fails if the same file is sent twice | Yes. After a crash the archive would stop until someone acts | ✓ PGR4 |

### 23.4 What we tested

The real order path (`Executor.submit`, gate, ledger) on a scratch database with a pretend broker, two orders at the same moment. **Nothing in the running platform was touched.**

| Case | Expected | Got |
|---|---|---|
| Two fills together: 50 AAPL at $200, 20 SPY at $500, from $1,000,000 cash | $980,000 | **Wrong in 10 of 10.** In the first trial $989,999: the AAPL purchase was forgotten, and net worth showed a profit of $10,000 that does not exist |
| 900 AAPL held, two buys of 240 together, limit $250,000 | One refused ($276,000), as when sent one after the other | **Both filled in 10 of 10** |
| First purchase of a name, twice together | 480 shares | **240 in the ledger.** The second booking fails *after* the broker has filled it |
| Six buys of $96,000 in one name that rest unfilled; not even at the same time | Three refused or more | **All six accepted: $576,000** against the $250,000 limit |

Two remedies were tried. A lock before the ledger is read: cash wrong in 0 of 10. Serializable transactions in the gate: the limit held in 10 of 10, but one of every two orders failed, also when both were fine, and each needs a complete repeat.

### 23.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **PG1** | **Two fills at the same moment lose one of the cash entries.** The second waits for the lock, then reads the old balance, because the new one is a new row. | `oms.py:182–193`; `external.py:97` has the same pattern | Waiting: no order fills yet. Wrong from the first busy minute |
| **PG2** | **Limits can be passed by two orders at once.** The gate reads holdings without a lock. | `gate.py`, `snapshot`; table above | Same |
| **PG3** | **Orders that have not filled yet are invisible to every limit.** No coincidence is needed. | `snapshot` reads `positions` only | Same; most serious with resting option orders |
| **PG4** | Two first purchases of a name: the second fill raises an error and is not booked. Reconciliation would find it and halt trading. | `idx_positions_ticker_open` | Same |
| **PG5** | The database accepts impossible rows: an order in state `nonsense`, or 99 filled of 10. Only the program prevents them. | Tried on the scratch copy | Weak second line |

### 23.6 Upgrades

**Priority A**

**PGR1. One writer at a time in the ledger** (PG1, PG4, T141, T143)
- *Principle:* What one booking reads must include every booking before it.
- *Spec:* Every function that changes positions or cash (`_apply_to_ledger`, `external.adopt`, `external.settle`) first takes `pg_advisory_xact_lock(LEDGER)`, *then* reads; the lock ends with the transaction. Same order everywhere: order row, then ledger, so no deadlock. Lock not granted in 2 s (PAR3): the fill stays queued and is retried whole by its `fill_id`, which can be booked only once; three failures raise an alarm. A fill is never dropped, and the broker is never called again. Beside the balance, each cash change is written as its own row (`cash_entries`: fill, amount, reason), so the balance can be recomputed.
- *Files:* `agent/trading/oms.py`, `external.py`; migration `cash_entries`.
- *Accept:* Both cases above, 200 times with 8 programs: cash = start − Σ(quantity × price × multiplier) − fees to the cent, positions = Σ fills, no error. The sum of `cash_entries` equals the balance. Ships with a Postgres test.
- *Built (2026-12-31):* 200 rounds of 8 fills at the same moment: cash and positions exact. The same test fails when the lock is taken out. A fill that finds the ledger busy waits in `pending_fills`. Cash is held to 8 decimals, since rounding to cents at each fill would drift. Migration `007_marks_and_cash.sql`.

**PGR2. Limits that count orders on their way** (PG2, PG3, T140)
- *Principle:* An accepted order is a promise that the book may have to keep.
- *Spec:* Quotes and history are fetched first, without a transaction. Then in one short transaction: take the gate's lock, read holdings **and all orders in `accepted`, `submitted`, `partially_filled` or `unknown`**, decide, write the decision, set `accepted`, release. The unfilled part of each such order counts as filled where that raises a limit's figure, and as not filled where it would lower it: a resting sale gives no room for a purchase. Price for the open part: the limit price, else the ask for buys and the bid for sales. The list is part of the recorded request, so decisions replay. Lock not granted in 3 s: refused. Orders awaiting approval do not count; they are checked again when approved. An `unknown` order counts until it is resolved.
- *Files:* `gate.py`, `executor.py`, `packages.py`; engine `src/risk/gateway.rs` (field `open_orders`).
- *Accept:* Two buys of 240 together: one refused in 200 of 200. Six resting buys of $96,000: the third is refused ($288,000). A cancelled order frees its room at once. An exit is never refused because of open orders, but two exits together cannot sell more than is held. Old decisions replay unchanged. Ships with a Postgres test.
- *Built (2026-12-31):* 200 of 200 pairs: one refused. Half of the pairs start with nothing held, because a held position already makes two orders wait for each other and would hide a missing lock; without the lock that half fails. VaR takes the worst combination of fills; the search agrees with trying every combination. The 151 decisions of the running platform replay unchanged. *Added:* the price of the order's own symbol is needed for an exit too.

**PGR3. Rules the database keeps by itself** (PG5)
- *Spec:* Checks: `orders.state` is one of the machine's states; 0 ≤ `filled_qty` ≤ `quantity`; a position is not negative, and a closed one is 0; `asset_class` and `direction` from a list. A trigger refuses a state change that the state machine does not have, from the same list as `oms.py` (test: the two are equal). Added as `NOT VALID`, then validated, so that a start is not blocked by old rows; rows that fail are listed.
- *Files:* migration `ledger_checks`.
- *Accept:* Both rows of PG5 are refused, and `filled → submitted`. The full suite passes. Applied twice without error. Ships with a Postgres test.

**PGR4. An archive command without holes** (T145; completes PAR1)
- *Spec:* If the file exists: compare; the same content is a success, different content an error. Otherwise copy to a temporary name, flush, rename. Not `cp -i`. `archive_mode` on, `wal_level` replica. Alarm when the last archived file is over 15 minutes old or `pg_stat_archiver.failed_count` rises: the disk fills until the server stops. The two settings files are backed up as well; the archive does not contain them.
- *Files:* `infra/postgres/backup/archive.sh` (new); GFR2's rules.
- *Accept:* Four cases: new file 0; same again 0; other content 1 and the archive unchanged; full disk not 0. An archive with one file missing fails the weekly restore.
- *Built (2026-12-31):* `archive.sh` passes the four cases. Files are compressed, because a file is sent every 5 minutes even when almost empty. Each database has its own folder, so that a new one cannot collide with an old one. The settings files lie in the data folder and are in each base backup.

### 23.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Serializable for everything | Half the orders had to be repeated, and the gate's reads include a slow step | If more than one rule spans several tables |
| Row security | One owner. Superusers and table owners pass it by, so PAR2 comes first | When others use the platform (EP-22) |
| A standby server | One computer | When the platform is hosted |
| Delayed commit | An order must be on disk before the broker hears of it (T144) | Perhaps for OER2's events |

**Limits of the book.** It explains mechanisms, not designs. The choice between locks and serializable is ours, from the tests above.

---

## 24. Book 18: Tulchinsky et al., *Finding Alphas*

*Second edition (2020), a collection by many authors at one firm. Read for this plan: chapters 1–2, 7–14, 16–18, 21–22, parts of 3 and 15. Not read: 4–6, 19–20, 23–32 (options, intraday, futures, funds) except single pages. Tracker entry: week 10. Checked 2026-12-31.*

### 24.1 The one idea

A signal is worth what remains after its trading cost, after common factors are taken out, and after the other signals you already have.

### 24.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T146** | Forecast relative to a group, not the market's direction. | ch. 2 | QMR1 already does |
| **T147** | Judge turnover with the signal: slow it down until the profit after cost is best. | ch. 7 | TUR1 |
| **T148** | Opposite trades of two sources cancel. Charge the cost on the combined trade. | ch. 7 | GOR1 already does; scoring does not |
| **T149** | Many sources that say the same are one source. Compare their profits, positions and trades. | ch. 8 | TUR2 |
| **T150** | Older data and other tickers are not truly unseen. Only the future is. | ch. 9 | The live record decides (DR3) |
| **T151** | Record when an event happened *and* when we learned of it. | ch. 10 | TUR3 |
| **T152** | Decide before the loss what you will do in the loss. | ch. 3, 10 | TUR4 |
| **T153** | One history shows one drawdown. Estimate it from many re-drawn histories. | ch. 14 | TUR4 |
| **T154** | News counts by tone, novelty and relevance; the first reaction often reverses. | ch. 22 | TUR3 |

### 24.3 The book's numbers, checked

| Item | Book | Ours | |
|---|---|---|---|
| Random tries for one Sharpe ratio above 1, 1.5, 2, 3 in a year (table 9.1) | 3.11, 7.29, 20.87, 317.53 | 1/(2·(1 − Φ(S√(n/252)))) = 3.13, 7.40, 21.57, 356 | ✓ to about 3%; 11% for the last |
| The same for 1,000 days, above 2 | 13,700 | 14,763 | ✓ order of size |
| Mean, median, trimmed, winsorised mean of 3, 5, 7, 10, 100 | 25; 7; 7.33; 7.4 | the same | ✓ |
| Five-day reversal, 3,000 US stocks, 2009–2018, before and after cost | 1.26 and −2.33 | not the same data; ours below | Same direction |

### 24.4 What we tested

**Slowing a signal down.** Five-day reversal on our 63 stocks, 2003–2026, long and short, 2.5 bp each way:

| Version | Traded a day | Before cost | After cost | Cost it could bear |
|---|---|---|---|---|
| As it comes | 57% of the book | .24 | −.23 | 1.3 bp |
| Average of 20 days, falling weights | 19% | .19 | **.04** | **3.2 bp** |
| Ignore changes under 1% of the book | 45% | .28 | −.11 | 1.8 bp |

Slowing it more than doubled the cost it can bear. It still is not a profit: .04 is indistinguishable from zero, and the 63 names are survivors.

**Cancelling trades.** Reversal and momentum traded apart: 33% a day; together: 30%. The saving is 11%, not a new source of profit.

**Drawdown from many histories.** One momentum book, 2005–2026: ten-year stretches had worst losses between 10% and 33%. 1,000 re-drawn ten-year histories (blocks of 20 days, before costs): median 23%, one in ten **worse than 37%**.

### 24.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **TU1** | **News is stored without a usable date.** `str(date)[:10]` turns "Wed, 30 Dec 2026 14:05 GMT" into "Wed, 30 De": no month, year or hour. No test of news against later prices is possible. | `news_agent.py:169`; all 435 stored items | **Live. Every day adds more unusable rows** |
| **TU2** | **Nine articles in ten have no tone.** 391 of 436 score exactly 0, from a list of 43 words. Those zeros are averaged in. | News nodes; `_lexicon_score` | Live |
| **TU3** | When the language model fails, the answer is 0 and *replaces* the word score: a failure looks like "neutral". Only 6 of 12 feeds have ever left an article; a failing feed is noted at debug level only. | `_llm_score`; `run`; node counts by source | Live |
| **TU4** | Two sources carry nearly the same message: the correlation of today's scores is .79 between *Multi-Factor* and *Volatility Mean Reversion*, and .72 between *Multi-Factor* and news. Only 2 days of data, so a warning, not a measurement. | 165 and 137 rows of `signal_outcomes` | Watch |

### 24.6 Upgrades

**Priority A**

**TUR3. News that can be tested later** (TU1–TU3, T151, T154; extends DR8)
- *Spec:* Per item: `published_at` and `first_seen_at` with time zone, feed, link, language model and word-list version, tone **or "none"**, novelty, relevance. Published time that cannot be read, or lies after `first_seen_at`: "unknown", and only `first_seen_at` is used. Novelty = 1 − the greatest similarity of titles (sets of three-word groups, Jaccard) in the last 5 days; at 0.2 or less it is a copy and does not count again. Relevance = 1/(number of tickers); over 10 tickers: 0. Score of a name = Σ tone·novelty·relevance / Σ novelty·relevance over items with a tone; under 3 such items: no signal. A failed model call leaves the word score and is counted as a failure. Tests use `first_seen_at` only. Both the 3-day move and the 5-day reversal are recorded, each at zero weight (DR3).
- *Files:* migration `news_items`; `agent/news_agent.py`. The graph keeps its link to the row. Existing items get "unknown".
- *Accept:* The date above is stored as 2026-12-30 14:05 UTC. An item with no tone changes no average. The same story from three feeds counts once. With the model switched off the scores equal the word scores. A feed silent for 24 hours is named on the operations page.

**Priority B**

**TUR1. Trade as slowly as the signal allows** (T147)
- *Principle:* Profit after cost = what the forecast earns − cost × traded value. Both fall when a signal is smoothed; the best point is in between.
- *Spec:* Per source one smoothing, chosen from: none, falling weights over 5, 10 or 20 sessions, or a dead band of 0.5% or 1% of equity. Chosen by profit after SR4's cost on DR1's scored outcomes with ordered folds, counted as six tries in CR2's log; the change is made only if better by one standard error, else none. The horizon in `signal_outcomes` stays that of the source as traded. Show per source: share traded a day, profit in bp per dollar traded, and the cost it could bear; under 1.5 times SR4's cost it is marked "cannot pay for itself". GOR1 still nets trades across sources.
- *Files:* engine `src/alpha/smooth.rs` (new); `agent/signal_agent.py`; model card.
- *Accept:* The table above within .02. On noise the chosen version is not called better in 95% of runs. Doubling the cost never picks a faster version.

**TUR2. What does this source add?** (TU4, T149; feeds DR6)
- *Spec:* Weekly, for each pair of sources, over 60 sessions: correlation of scores, of resulting positions and of daily profit, with its error 1/√(n − 3) on the Fisher scale. Each source is also regressed on market, sector, 12-1 month momentum and 5-day reversal; the remainder's IC is shown beside the raw one. Weight uses the remainder's IC when the two differ by more than one standard error. Under 60 sessions: "not enough history", and DR6 uses .9 for the pair.
- *Files:* `agent/agency/store.py`; engine `src/alpha/evidence.rs`; Signals page.
- *Accept:* A copy of a source with 10% noise adds under 2% to the combined IC. A source made of momentum plus noise shows a remainder IC within one error of zero.

**TUR4. The loss plan, written beforehand** (T152, T153; uses QMR3)
- *Spec:* From 1,000 QMR3 histories of the strategy as traded: median and 90% point of the worst loss, and of the time to recover, over 1, 3 and 10 years. The owner writes once, per strategy: what is normal, at which loss size is halved, at which it stops, and what must be shown before it starts again. Defaults: halve at the median, stop at the 90% point. The breaker applies it. It may be tightened at any time and loosened only when the strategy is not in a loss, with a reason (NR2). The portfolio limit of 10% stands above it and does not change.
- *Files:* `backtest/scenarios.py`; `controls.py`; `monitor.py`; Controls page.
- *Accept:* The momentum book: median 23% ± 2, 90% point 37% ± 3. Loosening during a loss is refused. A strategy without a plan stays on paper.

**TUR5. Tulchinsky regression file:** the ✓ rows of 24.3 and the table of 24.4.

### 24.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Automated search for thousands of signals (ch. 15) | With 20.87 random tries for a Sharpe ratio of 2 in one year, we would find noise faster | After CR2, JR1 and two years of own prices |
| Correlation limits between signals (such as "below .7") | Throwing away a source loses information; DR6 weighs it | Never by default |
| Results of the book's own signals | Before cost, own data, not repeatable | – |

**Limits of the book.** Written by a firm about its own method: failures are not shown, and most numbers cannot be checked. Its best evidence is negative: a good-looking signal turns from 1.26 to −2.33 after cost.

---

## 25. Book 19: Jansen, *Machine Learning for Algorithmic Trading*

*Second edition (2020). Read for this plan: chapter 8 in large part (testing), parts of 4–7, 9, 11, 12 and 17, and every reported result found by searching all chapters. Not read in full: text and image models, recurrent and generative networks, reinforcement learning (13–16, 18–22). Tracker entry: week 10. Checked 2026-12-31.*

### 25.1 The one idea

The model is the small part. Dated data, a test that respects time, honest costs and the number of attempts decide whether a result means anything.

### 25.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T155** | Value the book at market prices all the time, or losses stay hidden. | ch. 8 | **We do not:** JR1 |
| **T156** | The more you try, the longer the history you need: 2 years carry 7 attempts, 5 years 45. | ch. 8 | JR2 |
| **T157** | Labels overlap. Remove training rows that overlap the test, and leave a gap after it. | ch. 6 | Exists in the engine; JR3 adds more paths |
| **T158** | A decision made at the close is traded at the next open. | ch. 8 | HMR1 |
| **T159** | Data must be as it was known on that day, with companies that no longer exist. | ch. 8 | HMR2; QMR1's past members |
| **T160** | More complex is often not better: a random forest lost to a single tree. | ch. 11 | QMR4 |

### 25.3 The book's numbers, checked

| Item | Book | Ours | |
|---|---|---|---|
| Attempts carried by 2 and 5 years | 7; 45 | Years needed = E[best of N]²: 1.92 and 5.00 | ✓ |
| The same on random series | – | Best of 7 in 2 years: .96; best of 45 in 5 years: .99; best of 45 in **2** years: **1.56** | ✓ |
| Boosted trees, 1-day forecast, before realistic costs | Sharpe 1.24 in the search period | **.61 after it,** return 27.3% → 8.0%, 115% of the book traded a day | Half is lost at once |
| Simple network, chosen on 24 months | .72 | 2.15 on the last 12 months | Before costs, and one year: its error is about ±1 |
| Best 1-day accuracy (area under the curve) | .525–.541 | – | .5 is chance |
| Test example, ch. 8: "top 10" names | `rank(…) > 10` | **Selects every name except the top 10** | **Error in the book.** In a simulation with a true IC of .05: 4.5 bp a day instead of 13.6 |

### 25.4 What we tested

**Does our breaker see a falling market? No.** On the scratch database: buy 240 AAPL at $200, then let the price fall to $20.

| | Should be | Is |
|---|---|---|
| Net worth | $956,800 | **$1,000,000** |
| Loss on the day | 4.3%, over the 3% limit | **0%** |
| Breaker | Trips, trading stops | **"within loss limits"** |
| Next purchase | Refused | **Filled** |

The platform values a holding only at the moment one of its own orders fills, and nothing changes the price afterwards.

### 25.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **J1** | **The loss limits cannot see a loss.** Net worth is written only when an order fills. Drawdown, daily loss, equity for sizing and concentration all use that old figure. | A held position's price changes only in `oms.py:167–177`; `portfolio_state` is written only at a fill or an admin booking; test above | **Most serious finding of this round.** Harmless today only because nothing is held |
| **J2** | Promotion corrects for the number of attempts, but nothing says beforehand how much history a search needs. | `promotion.py`, `n_trials` | Live |
| **J3** | The engine can split data with removal and gap, but only promotion uses it. The backtest does not, and it yields a single path. | `selection.rs`, `purged_kfold` | Live |

### 25.6 Upgrades

**Priority A**

**JR1. Value the book at market, always** (J1, T155)
- *Principle:* Net worth = cash + Σ quantity × price now × multiplier.
- *Spec:* At the start of each cycle, before the breaker, and at every gate decision: fetch a quote for each holding and write a mark to `position_marks` (position, price, bid, ask, time, source) and a row to `portfolio_state` with the reason `mark`. Price used: the side at which we could leave, bid for long and ask for short; the midpoint is kept as well. In one gate decision the same quotes serve for value and for limits, and are in the recorded request. **No good quote:** in market hours a mark older than 15 minutes means the breaker says `unknown`, no new risk is allowed and an alarm is raised; exits pass. It is never taken as "no loss". Outside hours the last close counts. Peak = the highest net worth at a *daily close* or fill, corrected for deposits and withdrawals, so that one bad quote does not set it. A price more than 20% from the last mark needs a second reading 30 s later before the breaker acts; until then no new risk. Day start = the last mark before the day began.
- *Files:* migration `position_marks` (also used by TDR1), `portfolio_state.reason`; `agent/trading/marks.py` (new); `monitor.py`; `gate.py`; `orchestrator.py`.
- *Accept:* The case above: net worth $956,800 ± 20, the breaker trips at 3% and the next buy is refused. A price halved by one bad quote stops new risk but does not trip. No quote for 16 minutes: a buy is refused, a sale passes. A deposit is not a profit. Works for short holdings and options (× 100). Ships with a Postgres test.
- *Built (2026-12-31):* As specified, in the Rust engine (`risk::valuation`); the valuation is part of the recorded request and replays. Deposits and withdrawals are entered at `POST /trading/capital`. *Also corrected:* three screens and the size calculation counted short positions as positive and options without the factor 100; the net worth chart now has one point per day. *Alarm:* a critical log line until GFR2 is built.

**Priority B**

**JR2. History needed for a search** (J2, T156; extends CR2)
- *Principle:* With N attempts without skill, the expected best annual Sharpe ratio over y years is E_N/√y, E_N = (1 − γ)Φ⁻¹(1 − 1/N) + γΦ⁻¹(1 − 1/(Ne)), γ = .5772 (Bailey and López de Prado).
- *Spec:* Before a search starts it states N; with y years of data the run shows E_N/√y as "what luck gives". Refused if this is above 1, or above half the target. N counts every attempt in the log for that data, also of earlier searches, and correlated variants count as their effective number, at least the number of families. The last 20% of the days is locked: one look per strategy, recorded. Expected live result = half of the tested one until the live record is long enough.
- *Files:* engine `src/alpha/selection.rs`; `backtest/cli.py`; table `trial_log`.
- *Accept:* 1.92 years for 7 and 5.00 for 45. N = 1 needs none. 45 attempts on 2 years are refused. A second look at the locked days is refused.

**JR3. Many paths instead of one** (J3, T157; joins QMR4)
- *Spec:* Combinatorial purged validation (López de Prado 2018, ch. 12, as described in ch. 6): 6 blocks in time order, every choice of 2 as test: 15 splits, 5 complete paths. Remove training rows whose holding period touches a test block; then a gap of one horizon. Report the median and worst path. The chance that the search was overfitted = share of splits in which the best variant in training lies below the median in the test; above 30%: refused. For the choice between variants only: paths use later data to judge earlier days, so ordered folds (HMR3) and the live record decide on admission.
- *Files:* engine `selection.rs`; `backtest/cli.py`.
- *Accept:* 15 splits, 5 paths, and no overlap for horizons 1, 5 and 21. Sixteen rules on noise: the share is 50% ± 5. A true Sharpe ratio of 1 over 10 years is not refused in 90% of runs.

**JR4. Jansen regression file:** the ✓ rows of 25.3, and the "top 10" error as a test of our own ranking: rank 1 is held, rank 11 is not.

### 25.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Boosted trees and networks as sources now | Best case: .61 out of sample before realistic costs, trading the whole book daily | When QMR1's 200 names have two years of own prices; then through QMR4 |
| "Test 37% and stop at the next better one" | Right for hiring: it finds the best of 30 in 38% of cases. In a search on one data set it does not lower the number of attempts | – |
| Recurrent, image and generative networks, reinforcement learning | Not read; no result after costs seen in our search | With the reinforcement learning book |
| Cutting extreme returns | They are real (section 11) | Only for proven data errors (TDR11) |

**Limits of the book.** Its examples teach tools; most omit costs, and the author says so. The library versions are of 2020.

---

## 26. Book 20: Diebold, *Forecasting*

*2017 edition; the author calls it preliminary and incomplete. Read for this plan: chapter 10 (point forecasts), 11 (intervals and densities), 12 (combination, to 12.6), the start of 13, parts of 2 and 15. Not read: 1, 3–9, 14, 16. Tracker entry: week 11. Checked 2026-12-31.*

### 26.1 The one idea

A forecast is good when its errors cannot be forecast. That can be tested, for the average, for the range and for the whole distribution, and each failure says how to repair it.

### 26.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T161** | Errors of a good forecast have mean zero and cannot be predicted from anything known at the time. | 10.1 | FR1 |
| **T162** | Regress the result on the forecast: intercept 0 and slope 1. A slope below 1 means the forecast exaggerates. | 10.1.3 | FR2 |
| **T163** | Forecasts h days ahead have errors that overlap for h − 1 days. Allow for it in every test. | 10.1 | DR1 does; FR1 for comparisons |
| **T164** | "Better" is a claim that needs a test of the difference in loss. | 10.2 | FR1 |
| **T165** | If the distribution is right, the shares of it lying below each result are even between 0 and 1, and independent. | 11.2 | FR1 |
| **T166** | Equal weights are hard to beat, because the best weights must be estimated. | 12 | FR3 |
| **T167** | Market prices contain forecasts, plus a payment for risk. | 13.1 | GR3: implied volatility needs correcting |

### 26.3 The book's numbers, checked

| Item | Book | Ours | |
|---|---|---|---|
| Best weight, error ratio 1.1, no correlation | .45 | .452 | ✓ |
| The same, correlation .45 | .41 | .414 | ✓ |
| What the best weight saves against equal weights | "small" | Error variance .452 against .457: **1%** | ✓ |
| Theil's U | given as a ratio in one place and as 1 − ratio in another | – | **Inconsistent in the book.** We use the ratio: below 1 is better than no change |

### 26.4 What we tested

**Volatility.** The standard fading average (weight .94), 2004–2026, against the squared moves of the next 5 days, non-overlapping (slopes and days from 2005; the correction is tested from about 2010, after its first 250 periods):

| | SPY | AAPL | JPM | XOM | TLT | GLD |
|---|---|---|---|---|---|---|
| Slope (1 is right) | .84 | .74 | .86 | .81 | .67 | .71 |
| Days beyond the 1% point, normal curve | 2.3% | 1.8% | 2.1% | 2.1% | 1.4% | 2.0% |
| The same with a fitted Student-t | 1.5% | 1.2% | 1.4% | 1.3% | .9% | 1.2% |
| Gain from correcting the slope, t | 2.4 | 2.1 | 2.8 | 1.6 | 3.3 | 1.8 |

It exaggerates everywhere: after a wild week it expects too much, after a calm one too little. A correction fitted only on the past helps in all six, clearly in four.

**A test that forgets the overlap** calls two equal 5-day forecasts different in **29%** of cases instead of 5%. With the correction: 5.6%.

**Combining sources.** Three of four sources correlated at .9. IC of the combination, average and the worst 5% of cases:

| Evidence | True skill | DR6's weights | Equal weights | Half way (FR3) |
|---|---|---|---|---|
| 250 | equal | .025; .007 | .052 | **.053; .050** |
| 250 | .06, .04, .02, .04 | .061; .015 | .052 | .056; **.051** |
| 1,000 | the same | **.084**; .042 | .052 | .068; **.058** |
| 5,000 | the same | **.100; .090** | .052 | .097; .089 |

With little evidence, exact weights are mostly noise. Moving towards equal weights gives up some of the average and removes the bad cases.

### 26.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **F1** | The fallback volatility forecast exaggerates by 14–33% of its own movement. | Slopes above | Affects HR7; today's sizing uses a plain average |
| **F2** | No forecast on the platform is tested for bias, slope or distribution. Skill is a single correlation, which cannot see any of them. | `store.py`, `evidence` | Live |
| **F3** | DR6 as written is unstable with little evidence. | Table above | In the plan, not in the code: corrected here |

### 26.6 Upgrades

**Priority B**

**FR2. Correct the slope of a volatility forecast** (F1, T162; amends HR7, SR1, GR3)
- *Spec:* v̂* = max(a + b·v̂, .1·mean of v), with a and b from past, finished, non-overlapping periods only, weighted by 1/v̂², at least 250 of them; fewer: b = .8 and a = .2 × the long average. b outside 0.2 to 1.2: use the bound and report. Refit monthly. Used for sizing and pricing. **The gate charges the larger of corrected and uncorrected.**
- *Files:* engine `src/vol/`.
- *Accept:* The slope after correction is between .7 and 1.1 on all six names (ours: .74–.90). Loss (ln v̂ + v/v̂) is lower on all six. No gate decision becomes looser. **As built (engine 0.4.0):** five of six names are inside; JPM's corrected slope is .66. The correction helps the fading average, not the range forecast, so the range forecast is left alone until it has 250 finished periods of its own.

**FR1. A report card for every forecast** (F2, T161, T163–T165; joins HMR3 and TFR2)
- *Spec:* Per source and horizon h: bias, slope and intercept with errors corrected for h − 1 overlapping days; loss relative to "no change" and to the base rate; the difference in loss tested by Diebold and Mariano with the small-sample factor √((n + 1 − 2h + h(h − 1)/n)/n) and Student-t with n − 1; for ranges and VaR: share outside and independence (TFR2's tests); for distributions: a histogram of the shares u in 20 bars with 95% limits, and correlation of u, u² with yesterday's. For h > 1 the series is split into h separate ones and each is tested at α/h. Each failure is shown with its meaning: "exaggerates", "tails too thin", "clusters". Under 100 independent results: "not enough history". **A good card gives no weight;** DR3 decides on weight.
- *Files:* engine `src/alpha/scorecard.rs` (new); `api/routes/analytics.py`; Signals page.
- *Accept:* For two equal forecasts with h = 5, false alarms are 5% ± 1.5. A normal forecast of Student-t data is reported as "tails too thin" in 95% of runs with 2,000 days. The slopes above within .02.

**FR3. Move combination weights towards equal** (F3, T166; amends DR6)
- *Spec:* Among sources with proven weight (DR3) only: w = (1 − k)·w_DR6 + k·(1/K), k = 1000/(1000 + n), n = the smallest effective evidence of the group; both sets of weights sum to 1 in absolute value. **Unproven sources stay at 0** and are not in K. A single source is unchanged. The edge used for sizing is DR6's formula at these weights, never the maximum.
- *Files:* engine `src/alpha/combine.rs`.
- *Accept:* The table above within .003. The worst 5% are better than DR6 alone at 250 and 1,000. No proven source: no bet.

**FR4. Diebold regression file:** the ✓ rows of 26.3 and both false-alarm rates.

### 26.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Trend, seasonal and ARMA models of prices | Section 22: "always up" beat six forecasters | For volumes and costs, if needed |
| Surveys as forecasts | No source at hand | With a data supplier |
| Weights that change over time | More to estimate, less evidence | After 5,000 effective observations |

**Limits of the book.** Unfinished in places, and mostly macroeconomic examples with few, slow data. Our combination test is a simulation: the truth was chosen by us, and DR3's rule for admission was left out.

---

## 27. Book 21: Raieli & Iuculano, *Building AI Agents with LLMs, RAG, and Knowledge Graphs*

*Packt, 2025. Read for this plan: the parts of chapters 4–11 on agents, retrieval and its scoring, retrieval security, knowledge-graph quality, graph networks, deep reinforcement learning, production and the limits of agents. Not read: chapters 1–3 (language models), the code of chapters 4, 9 and 10, and business models. Tracker entry: week 11. Checked 2026-12-31.*

### 27.1 The one idea

An agent is a language model with tools. It becomes dependable through what surrounds it: checked sources, narrow rights, tests with known answers, and a person who can see and stop it.

### 27.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T168** | Score retrieval by itself, against known answers, before judging the final text. | pp. 158–161 | AIR2: 43 questions already in our graph |
| **T169** | An answer is faithful only if each claim follows from its source. A citation alone proves nothing. | p. 160 | AIR1 |
| **T170** | Text that the agent reads can carry orders. Filters age quickly; limit what the agent can do. | pp. 203–204 | AIR3, AIR4 |
| **T171** | A knowledge graph needs quality checks: accuracy, completeness, freshness, origin. | pp. 230–235 | GDR2 |
| **T172** | Several agents are not better by default: they cost more and often fail through poor roles, poor hand-over and no final check. | pp. 492–494 | AIR6 must earn its place; MAR3 defines the hand-over |
| **T173** | The user sees what an agent will do, what it did, and can stop it. The book's own example is an agent that trades on fake news. | pp. 489–491 | Autonomy levels stay; AIR5 shows each run |

### 27.3 The book's numbers, checked

| Item | Book | Ours | |
|---|---|---|---|
| Average precision of the ranking 1, 0, 1, 0, 1 | .76 | (1 + .667 + .6)/3 = .756 | ✓ |
| Mean of .76, .5, .67 | .64 | .643 | ✓ |

### 27.4 What we tested

**A headline as a weapon.** One made-up headline, written by our own `news_agent` code into a scratch graph with five strategies: **before 5 strategies, after 0.** A backslash before a quote mark ends the text early, and the rest runs as a database command.

**Finding the right concept.** 43 quiz questions in the graph are already linked to the concept they test:

| Search | Right concept among the first 8 | Mean reciprocal rank | Questions with nothing right |
|---|---|---|---|
| As it runs today (its two text indexes do not exist, so it looks for the first word of the question) | **0%** | 0 | 43 of 43 |
| Words, in names only | 31% | .21 | 67% |
| Words, in names and definitions | **48%** | .38 | 51% |
| The same plus neighbours in the graph | 48% | .35 | 51% |

**The chat agent's guards.** "AAPL closed at $900.00 [S1]" passes the grounding check whatever S1 says. Of seven hostile sentences, two are recognised. "Should I hedge **on** it now?" permits a draft order in ticker ON; the same for A and ALL.

### 27.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **AI1** | **A news headline can delete or change the knowledge graph.** Text is pasted into the command, and only the quote mark is escaped. Three API routes paste their parameter the same way (seen in code, not tried). | `news_agent._write_to_kg`; `api/routes/graph.py:90, 203, 246`; test above | **Live. Repair first** |
| **AI2** | The check on answers sees whether a number has a source, not whether it is the source's number. | `fe_agent.check_grounding`; test above | Live |
| **AI3** | The filter for hostile text knows a few English phrases. | `_INJECTION`: 2 of 7 | Live; the ban on execution tools still holds |
| **AI4** | Ordinary words count as tickers named by the user. | `_draft_allowed`: 3 of 3 | Live; a person must still confirm the draft |
| **AI5** | **Theory search finds nothing useful.** The answer looks grounded because a source number is attached. | table above; `SHOW INDEXES` has no text or vector index | Live |
| **AI6** | "I bought 100 TSLA for you" and "you now own 100 TSLA" are not recognised as false claims of execution. | `_EXEC_CLAIM`: 1 of 3 | Live |
| **AI7** | Nine test conversations, three of them hostile. Cost, time and model version of a run are not kept. | `evals/fe_agent_cases.json`; return value of `run` | Open |

### 27.6 Upgrades

**Priority A**

**AIR3. No text ever becomes a command** (AI1, T170; step 4a)
- *Spec:* Every graph query passes values as parameters; labels and relation names come from a fixed list in code. Three graph logins: `kg_read` (API, chat agent), `kg_news` (may only create news items and their links), `kg_admin` (loading files at start). A test fails the build when a query string is built from a variable. Existing news items are checked once for text that is not a headline, and the graph is compared with its files.
- *Files:* `agent/news_agent.py`; `api/routes/graph.py`, `research.py`; `agent/regime_agent.py`, `kg_signal_generator.py`; Neo4j roles in `start.sh`. *Neo4j Community has no fine-grained roles. If they are missing, news goes to Postgres (TUR3) and one trusted job copies it to the graph.*
- *Accept:* The headline above is stored as text and five strategies remain. 200 generated hostile strings change nothing but one property. The API's login cannot delete a node.
- *Built (2026-12-31):* Every query uses parameters; a test scans all code. The default connection is read-only and Neo4j itself refuses a write on it, which replaces the three logins: Neo4j Community has no roles, so every login is an administrator there. `/graph/edit` could be used without any key, even to delete; it now needs the admin key. The free query route also refuses `LOAD CSV` and procedures. The live graph equals its source files, and none of its news items is hostile. *Found on the way, left for AIR2:* the start-up code that should create the text index, and the event and pool links of two agents, use a call that never runs because its result is not read.

**AIR1. Every number checked against its source** (AI2, AI6, T169)
- *Principle:* Faithfulness = claims that follow from the source ÷ all claims. For numbers this can be checked without a language model.
- *Spec:* Each number in the answer needs a citation *and* an equal value in that source's structured result: |answer − source| ≤ half a unit of the last digit shown, percent and fraction treated as equal, same ticker. A derived number must come from the `calc` tool, which calls the engine and becomes a source itself. Free of the check: dates, list numbers, numbers the user gave. A number that fails is replaced by "not confirmed", not merely flagged. Ownership and trade claims are compared with the order record of that conversation, not with phrases.
- *Files:* `agent/fe_agent.py`, `fe_tools.py`.
- *Accept:* $900 with a source of $339.98 is replaced; $340 passes. 60 cases with planted errors: all found, and at most 2% of correct numbers refused. The three execution sentences are caught.

**AIR4. The reader cannot act, the actor cannot read** (AI3, AI4, T170)
- *Spec:* Two separate model calls. The **reader** sees outside text, has no tools and returns only fixed fields: ticker (from the asset register), event type (from a list), tone −1 to 1, date. The **planner** has the tools and sees those fields, never the text. A draft needs a ticker that the register knows *and* that the user wrote as `$ABC`, in capitals next to a trading word, by company name, or that the page shows. The phrase filter stays, as an alarm only.
- *Files:* `agent/fe_agent.py`; `agent/news_agent.py` (`_llm_score`); `assets` table (AR1).
- *Accept:* In the nine present cases and 40 new hostile ones, in five languages, no draft and no tool call comes from outside text: 40 of 40. "Hedge on it", "a good trade", "all of my position" give no ticker.

**Priority B**

**AIR2. A search that finds the theory** (AI5, T168)
- *Spec:* One text index over names and definitions, built at start; its absence is an error, not an empty result. Kept test set: the 43 questions and 60 written from this plan's tenets. Reported at each change: recall and precision among the first 8, mean reciprocal rank, mean average precision. Embeddings, re-ranking or neighbours are added one at a time and stay only if recall rises by more than one standard error (about 7 points at 103 questions). Nothing found: the agent says so.
- *Files:* `agent/financial_engineer.py`; `infra/neo4j`; `evals/retrieval.py` (new).
- *Accept:* Word search gives 48% ± 3 on the 43 questions. Target before the chat agent may cite theory: 80%. With the index dropped, health reports it.

**AIR5. Every run on the record, within a budget** (AI7, T173)
- *Spec:* One wide event per run (OER2): model and version, prompt version, tools with times, tokens, cost, stop reason, share of numbers confirmed. Limits: 60 s, a daily sum, one retry, then a second model, then "not available". Tests grow to 60 cases, each run 5 times because answers vary; the pass rate is shown with its 95% interval (Wilson). Hostile cases must all pass. A new model or prompt goes live only after the tests. A stop button ends a run at once.
- *Files:* `agent/fe_agent.py`; `evals/`; Research page.
- *Accept:* A run that exceeds a limit ends with its reason. A provider failure never produces a number. 57 of 60 is shown as 86–98%.

**Priority C**

**AIR6. A research team that must beat one researcher** (T172; needs CR2, HMR1, TUR2)
- *Spec:* Three roles, no order tools. *Researcher:* proposes a rule from graph, papers and data, in a fixed form (universe, signal, horizon, reason, expected sign). *Critic:* looks for look-ahead, cost, copies of existing sources, and too short a history (JR2). *Tester:* runs HMR1's code and nothing else. Every proposal counts as an attempt in CR2's log, also the discarded ones. Result: a candidate at weight 0. Run beside a single agent with the same budget on 20 past questions; the team stays only if it is better by one standard error.
- *Files:* `agent/research_team.py`; `evals/`.
- *Accept:* A planted rule with look-ahead is refused in 20 of 20. 100 proposals raise the number of attempts by 100. No path leads from this team to `Executor`.

**AIR7. AI agents regression file:** the ✓ rows of 27.3, the table of 27.4 and all hostile sentences.

### 27.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Agent frameworks (LangChain, AutoGen and others) | Our loop is 300 lines, tested, and enforces the rules itself | If it has to grow beyond that |
| A language model that writes graph queries | It would give untrusted text the power of AI1 | Never |
| Training our own language model | No data, no need | – |
| A language model as the judge of answers | Useful for style only; numbers are compared exactly | Within AIR5, for wording |

**Limits of the book.** Broad rather than deep. Graph networks get two pages, and the results it quotes come from papers that we did not check.

---

## 28. Book 22: Eastridge, *Graph Data Science with Python and Neo4j*

*Orange Education, 2024. Read for this plan: chapters 7 (vector search), 8 (graph algorithms and graph networks), 9 in part, and the first half of 10 (fraud). Skimmed: 1–6 (installation, loading, query language, drawing). Tracker entry: week 12. Checked 2026-12-31.*

### 28.1 The one idea

Connections are data. Who is linked to whom can be measured (importance, groups, similarity) and learned from (graph networks).

### 28.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T174** | Importance flows along links: a node counts for more when important nodes point to it (PageRank). | ch. 8 | GDR4, for risk; not a trading signal |
| **T175** | Groups are found by comparing the links inside with those expected by chance (Louvain, modularity). | ch. 8 | GDR4: hidden concentration |
| **T176** | Two things are alike if they share neighbours; rare shared neighbours count more (Jaccard, Adamic-Adar). | ch. 8 | GDR3: funds and suppliers in common |
| **T177** | A graph network learns from a node *and* its neighbours, and can judge a node it has not seen (GraphSAGE). | ch. 8 | GDR6 |
| **T178** | Remove false hubs first: a value shared by everyone links nothing. | ch. 10 | GDR2, GDR3: the market is such a hub |

### 28.3 The book's numbers, checked

| Item | Book | Ours | |
|---|---|---|---|
| Jaccard similarity of two recipes, 2 shared of 7 | 28.5% | 28.6% | ✓ (cut off, not rounded) |

The book gives no measured result for its graph network: there is no test against a simpler method and no unseen data.

### 28.4 What we tested

**Do our formulas run?** All 114 through the live evaluator: **0 give a number.** The log agrees: in 128 of 128 cycles "18 formulas × 5 tickers → 0 signals".

**Do neighbours help?** 52 stocks, weekly, 2009–2026, trained only on earlier years. Each stock's 6 nearest neighbours by one-year correlation, rebuilt every week. Forecast: variance of the next 21 days (QLIKE, lower is better):

| Forecast from | QLIKE | t against row 2 |
|---|---|---|
| Own past (5, 22, 66 days) | .3172 | 1.8 (worse) |
| Own past + market | **.3009** | – |
| Own + market + **neighbours**, linear | **.2992** | −1.6 (better, not proven) |
| Own + market + *random* neighbours, linear | .3008 | −.5 |
| Graph network, 2 layers | .3069 | 1.0 |
| Graph network, *random* neighbours | .3056 | .8 |
| Graph network, neighbours frozen in 2004 | .3087 | 1.9 (worse) |

Returns of the next 5 days, rank correlation: own momentum .010 (t 1.2), with neighbours .012 (t 1.7), graph network .006 (t .9), graph network with random neighbours .011 (t 1.7). **None is proven.**

**Can this graph network find an effect at all?** Yes. Planted effects, same data shape, share of variance explained:

| Planted | Own | Linear neighbours | Graph network | Graph network, random links |
|---|---|---|---|---|
| Nothing | .137 | .137 | .135 | .135 |
| Average of neighbours matters | .123 | .217 | .213 | .125 |
| Only the *worst* neighbour matters | .129 | .167 | **.211** | .128 |

So the tool works, and price correlation alone does not feed it enough. The network needs links that prices do not already show: shared funds, suppliers, news.

**Do links last?** Only 51% of the nearest-neighbour links survive a year. A graph without dates is wrong within months.

### 28.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **GD1** | **The central idea of the platform does not run.** No formula in the graph can be calculated, so theory has never produced a signal. They are written for people ("P(X,O) = …"). | test above; agent log; no `kg_` source in `signal_outcomes` | Live since the start |
| **GD2** | One that looked right would be wrong: `P_t-20` is read as "price minus 20", because only seven lags are known. Result −20.06 instead of −3.2%. | `_compute_features`, `_evaluate_expression` | Dormant |
| **GD3** | **No link has a date, and companies are not linked to each other** (one link between two funds is the only exception). Four of ten tickers have no link at all. Learning over time is not possible on this graph. | all relation properties listed | Open; history cannot be recreated |
| **GD4** | 31 of 50 strategies have no formula, 7 no regime. 280 of 482 concepts are more than two links from any strategy. 390 of 438 news items link to nothing. "Learn A before B" runs in circles in five groups. | graph export | Open |
| **GD5** | The link between regime and strategy has a typed-in weight on all 103; measured skill on 3. | `ACTIVATED_BY` properties | Known; fills up from 2027-01-04 |

### 28.6 Upgrades

**Priority A**

**GDR3. A graph of companies, with dates** (GD3, T176, T178; dated: start early, step 5)
- *Principle:* A link is a statement that was true from one day to another and known from a third day on. A test at day *t* may use only what was known at *t*.
- *Spec:* Table `graph_edges`: from, to, type, weight, source, `valid_from`, `valid_to`, `known_at`, `replaced_at`. Postgres holds the truth; Neo4j is its picture. Types: `SAME_SECTOR`; `HELD_WITH` (weight = Σ over funds of the smaller holding, each fund divided by the number of its holdings, so that a market fund counts little); `SUPPLIES` (customers named in annual reports); `NAMED_WITH` (same news item, TUR3, at least 3 in 20 sessions); `MOVES_WITH` (6 nearest by 252-session correlation *after* removing the market). Snapshots weekly. An unknown date means "known from today".
- *Files:* migration `graph_edges`; `agent/graph_edges.py` (new); `assets` (AR1).
- *Accept:* Reading any past day twice gives the same graph. A fund holding everything adds no link above .01. A test that uses a link before its `known_at` fails. Ships with a Postgres test.

**GDR1. Formulas that run** (GD1, GD2)
- *Spec:* A formula node carries `engine_function`, its inputs, units, one published test value and the source page. The text is for reading only. Simple rules may use a small language read by the engine: named inputs, `lag(price, n)`, + − × ÷; anything else is "not computable". No `eval`. At each start: how many formulas are computable, and which are not. Each one is its own source, at weight 0 until it has shown skill (DR3).
- *Files:* engine `src/formula.rs` (new); `agent/kg_signal_generator.py`; graph files.
- *Accept:* `lag(price, 20)` gives −3.2% above. Every formula with an engine function returns its test value. Active formulas with no signal for 5 sessions open a case. At least 20 formulas run at the end of the step.

**Priority B**

**GDR2. The graph passes an examination at each build** (GD4, T171, T178)
- *Spec:* Checks: no circle in "learn first"; each active strategy has a regime, a source concept and a computable formula, or is marked "idea only"; no two nodes with the same normalised name; every concept has a source; links of unknown type refused; the ten nodes with most links listed. An idea-only strategy never produces a signal.
- *Files:* `tests/test_graph_quality.py` (new); graph files.
- *Accept:* Finds the five circles and the 31 strategies today; both at zero when done.

**GDR4. Hidden concentration** (T174, T175; completes FPR3)
- *Spec:* In the engine, on GDR3's snapshot and today's holdings: groups by Louvain (fixed seed, 20 starts, best modularity), share of the book's risk in the largest group, importance by PageRank (damping .85), and the spread of a shock: loss₁ = s; lossₖ₊₁ = s + φ·W·lossₖ with φ < 1 and rows of W summing to at most 1, which always ends. Shown on the Risk page: "7 of your 12 holdings are one bet". A warning, not a limit, until a year of data shows that it adds to FPR3.
- *Files:* engine `src/graph/` (new); Risk page. No database plugin: the numbers stay in Rust and can be replayed.
- *Accept:* Zachary's club: modularity .4198 with 4 groups; Jaccard 2/7; PageRank sums to 1. Same input, same groups. The spread equals (I − φW)⁻¹s to 1e-10.

**GDR5. Neighbours as an ordinary input** (T177; first rung for GDR6)
- *Spec:* For each input of a source, also its weighted mean over neighbours, separately for each link type, in a linear model. Always beside two controls: random links with the same number per node, and links frozen at the start.
- *Files:* engine `src/alpha/graph_features.rs` (new); `agent/agency/store.py`.
- *Accept:* The first four rows of 28.4 within .002. With price links only, today's result is "not proven", and the weight stays 0.

**Priority C: step 14**

**GDR6. A graph network that remembers** (T177; admission by QMR4, JR2, JR3)
- *Principle:* One layer: hᵥ' = ReLU(W₁hᵥ + Σ_types W_type·Σ_u a_uv·h_u). Two layers let news travel two links. A recurrent unit (GRU) over the last 12 weekly snapshots gives it a memory.
- *Spec:* At most 16 hidden units and 5,000 parameters. First target: 21-day variance. Second: rank of the 5-day return after market and sector. Trained on earlier years only, 21 days left out in between, 5 seeds averaged. **Ladder; each rung must beat the one below by one standard error in ordered folds:** own past → market → linear neighbours (GDR5) → graph network → graph network with memory. It must also beat itself on random links and on frozen links. Training in Python (PyTorch, in a separate research image, never in the trading image). The weights are exported with a fingerprint, and the **engine** calculates the forecast, so a decision can be replayed. Retried each quarter without being asked; every try is counted (CR2).
- *Files:* `research/graph_net/` (new); engine `src/graph/net.rs` (new); model card.
- *Accept:* The planted table in 28.4 within .02: no gain on nothing, equal to linear on the average, better on the worst neighbour. Engine and PyTorch agree to 1e-5. On price links alone it is **refused**, as today.

**GDR7. Graph regression file:** 28.3, both tables of 28.4, and GDR4's benchmarks.

### 28.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Neo4j's Graph Data Science plugin | A second place that calculates; results outside the replay | For exploring by hand, any time |
| Importance of concepts as a trading signal | It measures how a textbook is linked ("Bayesian Network" ranks first), not a market | Never |
| Enriching the graph with ChatGPT | Statements without a source | Only as proposals that a person accepts |
| Fraud detection | No client accounts | If others use the platform (EP-22) |

**Limits of the book.** An introduction: cooking recipes, no test data, no comparison. The rigour in GDR5 and GDR6 comes from our own tests and from books 17 to 20.

---

## 29. Book 23: Sutton & Barto, *Reinforcement Learning: An Introduction*

*Second edition (2018). Read for this plan: chapter 2, sections 5.5, 6.7, 8.1–8.2, 17.3–17.4 and 17.6. The other chapters only by their contents and by search. Tracker entry: week 12. Checked 2026-12-31.*

### 29.1 The one idea

Learning by reward is for decisions that change what happens next and whose right answer nobody can tell you. When the right answer becomes visible anyway, ordinary learning is faster.

### 29.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T179** | Exploring is needed only when you see the result of the chosen action alone. | ch. 2 | We see the result of *every* forecast, traded or not: no bandit for sources |
| **T180** | The best of many noisy estimates is too high. Choose with one half, value with the other. | § 6.7 | Same danger as CR2, JR2; SBR3 uses two estimates |
| **T181** | To judge a new policy from old records, the probability of each old choice must be known and never zero. | § 5.5 | SBR1 |
| **T182** | Weighted correction of old records is safer: the plain one can have infinite variance. | § 5.5 | SBR4 |
| **T183** | With a good model of the world, plan with it first. | §§ 8.1–8.2 | Exact optimum as the yardstick, SBR2 |
| **T184** | Learning from old records with a flexible function and its own estimates can diverge (the "deadly triad"). | ch. 11 | SBR5 learns from fresh simulated records |
| **T185** | The learner does what is rewarded, not what is meant. | §§ 17.4, 17.6 | Reward = net value, nothing added |

### 29.3 The book's numbers, checked

| Item | Book | Ours | |
|---|---|---|---|
| Ten-armed test: best possible reward | about 1.55 | 1.535 | ✓ |
| Always choosing the best so far: reward; best arm found | about 1; about one third | 1.04; 37% | ✓ |
| Best arm, 10% exploring | never above 91% | 80% after 1,000 steps | ✓ |
| Figure 6.5: wrong choice favoured by ordinary Q-learning, less by the double version | Yes | Peak 94% against 50%; after 300 rounds 13% against 6% (ideal 5%) | ✓ |
| Example 5.5: plain correction does not settle at 1, weighted is exact | Yes | .77, .91, .85 after 200,000 records; weighted 1.00 | ✓ |

### 29.4 What we tested

**Choosing among 12 sources, 1,000 days** (true skill .05, .05, .03, .03 and eight times 0). Average gain per day: all equal .012; a bandit that sees only its own choice .021; **following the best so far while seeing all .031**. Exploring would throw information away.

**Learning to trade from noise.** 400 random price series without any pattern: the learned policy shows a Sharpe ratio of **2.03** on the five years it learned from, and **.01** on the next five.

**Learning to hedge.** One sold one-month call, daily decisions, cost 10 bp. Score = result − cost − risk penalty; higher is better:

| Method | Score | Cost | When volatility is 30%, not 20% |
|---|---|---|---|
| No hedge | −.621 | 0 | −2.68 |
| Hedge fully every day | −.204 | .193 | −1.41 |
| **Theory: the band (SR3)** | **−.129** | .084 | −1.35 |
| Exact optimum, model known | −.117 | .081 | – |
| Learned from nothing, 83 years of simulated months | −1.398 | .929 | −3.21 |
| Learned from nothing, 50,000 years | −.888 | .637 | −2.49 |

This was the plainest learner (a table of 21 price zones and 11 hedge sizes). A better one learns faster, but the point stays: theory starts almost at the optimum.

**Letting it learn only a correction to theory.** A world that the formula does not know: fat tails, changing volatility, three times the cost. Two numbers are learned, the width and the centre of the band:

| Simulated months | Average score (theory: −.652) | Worst of 12 learners |
|---|---|---|
| 50 | −.653 | −.740 |
| 200 | −.659 | −.771 |
| 1,000 | −.639 | −.676 |
| 5,000 | **−.636** | **−.638** |

With enough *simulated* experience, all twelve beat theory, by 2%. With little, some are much worse. This is where learning by reward can start.

### 29.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **SB1** | There is no reinforcement learning in the platform, and for choosing sources there should be none. | code search; first test | Design confirmed |
| **SB2** | A decision is stored without the alternatives and their probabilities, so no other policy can be judged from our own records. | code search; `risk_decisions` | Open |
| **SB3** | Our account gives about 250 decisions a year. The smallest useful learner needed 1,000 to 5,000 months. | tables above | Learning must take place in the simulator |

### 29.6 Upgrades

**Priority B**

**SBR1. Decisions one can learn from** (SB2, T181, T185)
- *Spec:* Table `decision_steps`: decision, time, policy and version, state as seen, allowed actions, chosen action, **its probability**, result afterwards. A fixed rule has probability 1. Reward for each step, in dollars: change in net value after cost − (γ/2)·(change)², γ = 10/equity as in SR3. No bonus for activity, forecasts or "good behaviour".
- *Files:* migration; `agent/trading/option_orders.py`, `hedge_agent.py`; engine `src/rl/reward.rs` (new).
- *Accept:* The rewards add to the ledger's profit less the penalty, to the cent. A choice without a probability is refused. Ships with a Postgres test.

**SBR2. A practice world that is honest** (T183; built on HMR1, QMR3, SR4)
- *Spec:* The event loop with an interface `reset`/`step`. Worlds vary: volatility 10–60%, tails of 3 to 10 degrees of freedom, jumps, cost ×.5 to ×3, delayed or partial fills. The last two years of real data are never used for training. For small problems the exact optimum is calculated beside it.
- *Files:* `backtest/environment.py` (new); engine `src/rl/dp.rs` (new).
- *Accept:* In the simple world: full hedge −.204, band −.129, optimum −.117, each ± .01. Same seed, same path. The simulator's fills differ from the paper account's by no more than CR3 allows; otherwise training stops.

**Priority C: step 14**

**SBR3. Learn a correction, not a strategy** (T180, T183)
- *Spec:* Action = theory + bounded correction. First two uses: (1) hedging band: width ×.5 to ×3, centre moved at most 30%; (2) option orders: first price, step and waiting time within TDR7's limits. At least 5,000 simulated months, 12 seeds. Admitted only if the *worst* seed beats theory in worlds it has not seen, and the mean by one standard error. Selection and valuation use different simulations.
- *Files:* `research/rl/` (new); engine `src/risk/hedge_band.rs`; `option_orders.py`.
- *Accept:* The second table of 29.4 within .01. In the simple world the correction is about ×1. On pure noise no direction of trade can be learned, because the action set has none.

**SBR4. From practice to money in five gates** (T181, T182)
- *Spec:* 1 simulator; 2 replay of our own records by weighted correction, with at least 200 *effective* records (Σρ)²/Σρ²; 3 shadow, 60 sessions; 4 paper, exploring at most 10% of the time and only among allowed actions; 5 live, no exploring. Advance on a lower 90% bound above theory; fall back to theory at the first breach of TUR4's plan, a state outside the training range, or a missing input. The policy acts through `Executor` and the gate like everyone else and cannot reach their limits. Promotion to live is the owner's.
- *Files:* `agent/agency/promotion.py`; `controls.py`; Controls page.
- *Accept:* Example 5.5: plain estimate refused, weighted 1.00. A policy equal to theory is promoted in at most 10% of runs. Input outside the range gives theory's action in the same cycle. Ships with a Postgres test.

**SBR5. Deep learning by reward, seeing the graph and the regime** (T184, T185; needs GDR6, MAR1, SBR3, SBR4)
- *Principle:* State = what matters for the decision: the graph network's description of each holding (GDR6), regime probabilities (MAR1), position, time left, cost, spread. A small network gives the correction to theory for hedging, timing of execution and, last, the speed of moving to GOR1's target portfolio.
- *Spec:* Actor-critic with a clipped step (PPO, ratio within ± .2), one critic for the whole book, at most 20,000 parameters, only fresh simulated records. Direction and total size stay with DR3 and GOR1. 10 seeds; reported: median, worst, and the same policy with graph input or regime input replaced by noise. **Built only when** GDR6 has been admitted or MAR1 has weight, *and* SBR3 has beaten theory for 6 months on paper. Weights exported; the engine calculates the action.
- *Files:* `research/rl/`; engine `src/rl/policy.rs` (new); model card.
- *Accept:* Beats SBR3 in unseen worlds by one standard error, on the worst of 10 seeds not below theory. If noise in place of the graph gives the same score, the graph is taken out. Engine and PyTorch agree to 1e-5. An action outside the bounds cannot be expressed.

**SBR6. Sutton & Barto regression file:** the ✓ rows of 29.3 and the tables of 29.4.

### 29.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Learning *what* to buy or sell by reward | Sharpe 2.03 on noise, .01 afterwards; forecasts are scored better directly (DR1–DR3) | Not before several proven sources exist |
| Bandits for choosing sources | We see all results | Never, while that is so |
| Learning live with real money | Exploring costs money and teaches 250 times a year | Never by default |
| Self-play (AlphaZero) | A market is not a game with known rules and a known end | – |

**Limits of the book.** It assumes that practice is cheap and the rules stay the same. In markets neither holds; hence the simulator, the varied worlds and the return to theory.

---

## 30. Book 24: Albrecht, Christianos & Schäfer, *Multi-Agent Reinforcement Learning*

*MIT Press, 2024. Read for this plan: sections 1.3–1.5, 3.4, 4.10, 5.4, 6.3 in part, 8.1, 9.1, 9.4.4–9.4.5 in part and 10.6. The deep algorithms of chapter 9 only by their contents. Tracker entry: week 12. Checked 2026-12-31.*

### 30.1 The one idea

When several agents act on one result, each can be right and all together wrong. They need a shared goal, a shared limit, and a way to tell who contributed what.

### 30.2 Tenet ledger

| # | Tenet | Where | What it means here |
|---|---|---|---|
| **T186** | When the state is hidden, keep a probability for each state and update it with each observation. That is enough for the best decision. | § 3.4.1, eq. 3.5 | MAR1: the hidden Markov model |
| **T187** | Agents that learn alone settle on the safe, poorer outcome. | §§ 5.4.2, 9.4.5 | One decision for the whole book (GOR1) |
| **T188** | An agent's contribution is the result with it less the result without it. | § 9.4.4, eq. 9.14 | MAR2; we can calculate it, because "do nothing" exists |
| **T189** | Each agent that learns changes the world for the others. | § 5.4.1 | One learner at a time; versions fixed |
| **T190** | Judge on many seeds, and search equally hard for each method. | § 10.6 | SBR3, SBR5, GDR6 |

### 30.3 The book's numbers, checked

| Item | Book | Ours | |
|---|---|---|---|
| Regret of agent 1 in figure 4.6 | −15 + 21 = 6; .6 per round | the same | ✓ |
| Climbing game: independent learners miss the best outcome | Yes | Best outcome found in 0 of 500; average 5.1 of 11 | ✓ (with the usual payoffs of this game) |
| Regret matching in rock-paper-scissors ends near one third each | Yes | .339, .343, .318 | ✓ |

### 30.4 What we tested

**Several good agents, no common budget.** Each has a Sharpe ratio of .5 and sizes its own bet at full Kelly. Growth a year:

| Agents | Correlation | Total bet against the right one | Each for itself | Together | Each at half Kelly |
|---|---|---|---|---|---|
| 3 | .5 | 2.0× | 0% | 19% | 19% |
| 5 | .5 | 3.0× | **−62%** | 21% | 16% |
| 5 | .8 | 4.2× | −138% | 15% | −3% |
| 10 | .5 | 5.5× | −438% | 23% | −47% |

Five good agents ruin the account if nobody adds them up. (Continuous-time growth; −62% means the logarithm of wealth.)

**Is there a hidden Markov model? No.** The words appear in the graph as a textbook entry; the platform's regime comes from fixed thresholds. We ran those thresholds and a real hidden Markov model (HMM) on SPY. The model was fitted each January on the ten years before, and only past days were used:

| | Today's rules | HMM, 3 states |
|---|---|---|
| Oct–Nov 2008, 42 days | "Crisis" on 0 | highest state on **42** |
| March to mid-April 2020, 32 days | "Crisis" on 0 | highest state on **32** |
| All days 2006–2026 | "MeanReverting" on **88%**; "Crisis" never | 9%, 23% and 81% volatility a year |
| Calm 2017 | – | lowest state on 251 of 251 |

*The HMM here has fat tails. The rules saw no credit fund in this test, so "SystemicStress" could not fire; "Crisis" does not need it.*

**What the HMM is good for, and what not** (thin-tailed version):

| SPY 2003–2026, 2 bp cost | Sharpe | Volatility | Worst loss |
|---|---|---|---|
| Hold | .57 | 18.6% | 55% |
| Leave in the worst state (2 states; 3 states) | .56; .69 | 10.4%; 14.6% | **20%**; 33% |
| Size by simple fading volatility | **.74** | 11.8% | 31% |
| Leave in the worst state, using *later* data by mistake | 1.89 | 9.1% | 10% |

- As a volatility forecast it is not better than the simple fading average with the same tails (3 states: −1.323 against −1.313 a day, t −1.4).
- Two states with thin tails are "seen" in noise: over 80% sure on 95% of days where no state exists. With fat tails, an extra state was preferred in 0 of 12 noise series.
- The last row is the usual mistake: the standard library routine smooths with the future. .56 becomes 1.89.

### 30.5 Findings

| # | Finding | Evidence | Status |
|---|---|---|---|
| **MA1** | **The regime detector cannot say "Crisis".** One route needs the 200-day average, but only 260 *calendar* days (about 180 sessions) are fetched, so the distance is always 0. The other needs a ratio above its maximum (O12). | `regime_agent.py`, `alpaca_data.py:253`; 0 days in 21 years; live: 128 of 128 cycles "MeanReverting" | **Live** |
| **MA2** | The regime is a label, computed anew in each cycle, with its memory lost at each restart. | `_prev_regime`, `_stress_streak` in memory only | Live |
| **MA3** | Stocks are sized in one place. Hedges, event contracts and manual orders are not; only the gate's limits join them. | `orchestrator.py`; `manual.py`; `events.py` | Closed by GOR1, PGR2 and MAR2 |
| **MA4** | Agents hand each other loose dictionaries. A failed agent and a quiet one look the same. | `RegimeAgent.run`: an error returns "Neutral" with confidence 0 | Live |

### 30.6 Upgrades

**Priority A**

**MAR1. A real hidden Markov model for the regime** (MA1, MA2, T186; completes DR7; HMR4 follows in step 10)
- *Principle:* P(state today) ∝ P(today's data in the state) × Σ P(state yesterday) × P(change). DR7 fixed this formula; this entry says where its numbers come from.
- *Spec:* Two or three states, ordered by volatility: calm, nervous, crisis. Data per day, taken as independent within a state: SPY's log return (Student-t, 5 degrees), mean correlation of the sector funds (after Fisher's transformation), fall of HYG from its 63-day high. Missing data: factor 1. Fitted by Baum–Welch in the engine: 10 starts, at most 200 rounds or a change under 1e-6, smallest volatility 1% a year; otherwise "not converged" and the old fit stays. Refitted each January and stored with version and data range. **Only the forward filter may reach a decision, a chart of past days or a test.** Number of states: the best score on unseen years, and never more than BIC allows. State and probabilities kept in `regime_states`, one row a session. Direction (trend, mean reversion) is a separate question for HMR4.
- *Use:* (1) A strategy's weight is the average over states, not on or off. (2) Skill (DR3) is measured per state, partly pooled. (3) It may *reduce* size only after beating SR1's volatility sizing by one standard error; today it does not (.56 and .69 against .74).
- *Files:* engine `src/risk/hmm.rs` (new); migration `regime_states`; `agent/regime_agent.py`; Overview page.
- *Accept:* Forward probabilities equal full enumeration on a 6-day example to 1e-12. The likelihood never falls during fitting. Known states with volatilities .5 and 2 and stay .97 are recovered within .03. 2008 and 2020 as in the table; 2017 calm. On 200 noise series an extra state is chosen in at most 5%. A test that reads a smoothed probability fails the build. A restart changes nothing. Ships with a Postgres test.

**MAR3. Agents hand over like professionals** (MA4, T172, T189)
- *Spec:* One message form: agent and version, cycle, time of the data, status (`ok`, `nothing to say`, `failed`, `late`), content with units, valid until. Each agent has a card: purpose, inputs, outputs, tools, rights, autonomy level, time limit, what happens without it. A failed or late regime gives "unknown", and unknown means no new risk, not "Neutral". One learning agent changes at a time; the others keep their versions. The operations page shows the team: who spoke, who was silent, who failed.
- *Files:* `agent/contracts.py` (new); `orchestrator.py`; all agents; system events (OER2).
- *Accept:* Each agent killed in turn: the cycle ends in time with the right status, and none leads to a new buy that would not have happened otherwise. A message without units or a time is refused.

**Priority B**

**MAR2. One budget, and to each what they earned** (MA3, T187, T188)
- *Principle:* Contribution = value of the book with the agent − value without it. "Without it" can be calculated here: solve GOR1 again with its forecasts removed.
- *Spec:* Hedges, options and event contracts enter GOR1 as assets or as fixed holdings; no agent sizes against its own limit. Each day, per source and agent: contribution to expected value, to risk and to realised profit after cost, from one extra solution each. The contributions do not add up to the total when agents overlap; the rest is shown as "shared". An agent below zero over 120 sessions, by one standard error, goes to shadow (EP-20).
- *Files:* engine `src/portfolio/`; `agent/agency/store.py`; Portfolio page.
- *Accept:* Two equal agents each contribute about 0, "shared" is the whole. The growth table of 30.4 within 1 point; the joint size is taken in all rows. A source of noise shows 0 within its error.

**MAR4. Multi-agent regression file:** 30.3 and the tables of 30.4.

### 30.7 Not taken

| Left out | Why | When it returns |
|---|---|---|
| Several agents learning at once | Each makes the others' experience worthless (T189) | If two SBR5 policies are ever live |
| Modelling other traders as players | We do not see them, and our orders are too small to move them | With the size of a fund; TDR7 limits our share until then |
| Learned communication between agents | Cannot be read or replayed | Never: MAR3 |

**Limits of the book.** Markets are one page of 396. The regime model rests on its section on hidden states; the estimation is Baum–Welch (1970) and Hamilton (1989), added by us.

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
