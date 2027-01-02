# CLAUDE.md — GraphAlpha

Knowledge-graph-grounded agentic trading platform (Neo4j, FastAPI, React, Postgres, Redis).
All pricing, sizing and risk numbers come from the Rust **`quant_engine`** library
(Godwin-88/psychic-invention); this repo orchestrates agents, data and execution.

**Stack: Python + Rust only.** The C++ risk engine was removed; do not reintroduce a
second risk implementation.

## Architecture: one path to the broker

```
agents (signals, RiskAgent sizing)  ─┐
UI / API routes (AlpacaClient.place_*)├─► agent/trading/executor.py ─► gate.check (Rust gateway)
hedge agent confirm, /dreamdex/order ─┘         │  autonomy L0–L3, approvals, kill switch
                                                ▼
                  OMS (Postgres) ─► broker (Simulated / Alpaca / Kraken / DreamDEX relay)
                                                ▲
                                   fills (exactly once) ─► ledger ─► reconciliation
```

| Path | Purpose |
|------|---------|
| `agent/trading/quant.py` | The only import point for `quant_engine` (Greeks, American lattice, Kelly, VaR) |
| `agent/trading/gate.py` | Pre-trade gate: snapshot → Rust `evaluate` → `risk_decisions` row; `replay` |
| `agent/trading/executor.py` | Single submitter: validate → gate → autonomy → OMS → broker |
| `agent/trading/oms.py` | Order state machine, deterministic `client_order_id`, exactly-once fills, ledger |
| `agent/trading/controls.py` | Kill switch, versioned risk-limit overrides (with a reason), agent autonomy levels, owner settings |
| `agent/trading/market.py` | The gate's own price history, volume, open interest and NYSE sessions; callers never supply them |
| `agent/trading/assets.py` | Asset class read from the symbol; what the system cannot handle is refused |
| `agent/trading/option_orders.py` | Option market orders become limits from the midpoint to the far side, re-priced in steps |
| `agent/trading/expiry.py` | Short options in their last week, proposals to close, expired options awaiting assignment |
| `agent/trading/comparison.py` | Reads each real broker; `ok`, `break` or `unknown`; new risk needs a good comparison of the last 15 minutes |
| `agent/trading/reconcile.py` | Ledger vs broker positions; a break trips the kill switch |
| `agent/trading/manual.py` | Gated path for `AlpacaClient.place_*` (UI, hedge agent) |
| `agent/trading/packages.py` | Multi-leg options: one gate decision for the package, one broker order, a row and booked fills per leg |
| `agent/trading/events.py` | DreamDEX event contracts: `EC:<hash>:U|D` symbols, relay quotes (Trading markets only), `DreamdexBroker` |
| `agent/trading/external.py` | Admin bookings outside the OMS: `adopt` broker-only positions (transfer), `settle` expiries/resolutions |
| `agent/trading/monitor.py` | Every cycle: portfolio breaker latches the kill switch; strategy breaker (Bonferroni t-test, net of costs) demotes to shadow |
| `agent/trading/marks.py` | The book at market: exit prices from the gate's quotes, `position_marks`, net worth, high-water mark, day start |
| `agent/trading/backups.py` | Replays restored decisions, backup alarms, no trading after a restore before a clean comparison |
| `infra/postgres/backup/` | `archive.sh`, `backup.sh` (nightly, weekly restore test), `restore.sh`; see `docs/runbook_backups.md` |
| `agent/trading/routes.py` | Where paper orders go (Settings): shares/options and crypto each have one route; it changes only with an empty book |
| `agent/trading/practice.py` | Practice brokers behind the executor: Tradier sandbox, Binance testnet, Bybit testnet/demo, OKX demo |
| `common/connectors/` | Every outside service: `registry.py` (list and fields), `store.py` (encrypted values, `env()` lookup), `checks.py`, `llm.py` (the one AI client), `venues.py` (signed practice-broker calls) |
| `api/routes/settings.py` | `/api/settings/*`: the owner account, connectors, AI choice, order routes; `infra/relay/boot.mjs` hands relays their settings |
| `infra/postgres/migrations/roles.sql` | The four logins and their rights; run by `start.sh` as administrator, before and after the migrations |
| `infra/postgres/postgresql.conf` | Every server setting that differs from the default, with its reason |
| `infra/postgres/migrations/012_ledger_checks.sql` | Known states, quantities and classes; the order state machine as a trigger |
| `infra/postgres/migrations/013_evidence_entries.sql` | `evidence_entries`, `evidence_checks` |
| `infra/postgres/migrations/016_assets.sql` | `assets`, `universes`, `universe_members` |
| `infra/postgres/migrations/015_prices.sql` | `price_bars`, `corporate_actions` (never changed, only closed), `price_loads`, `price_issues`, `price_confirmations` |
| `infra/postgres/migrations/014_system_events.sql` | Events, daily totals, cycle outcome and error, alarms and messages, `promise_state` |
| `infra/postgres/migrations/011_comparison_state.sql` | State, venue and reason of each comparison with a broker |
| `infra/postgres/migrations/009_connectors.sql` | `connector_settings`, `connector_choices`, `connector_log` |
| `agent/trading/evidence.py` | EvidenceChain in Postgres, one row for each entry; checked whole every day and after a restore |
| `agent/trading/prices.py` | Our own daily prices as traded and as known (`load`, `table`, `closes`, `as_of`), splits and dividends, held prices, `annualise` |
| `agent/trading/register.py`, `api/routes/assets.py` | The asset register (class, sector, currency, tradable) and universes with dated members; "Agent" is what the agent may open positions in |
| `infra/postgres/migrations/017_screener.sql` | `asset_stats`, `asset_venues`, `screener_runs` |
| `agent/trading/screener.py` | Every name measured once a day (returns, volatility, beta, volume) and the exchanges' pairs; hourly, beside the cycles; live prices for the rows on the screen |
| `agent/trading/causes.py`, `infra/postgres/migrations/028_factors.sql` | Protect → Risk → By cause: shares of the risk by cause, linked names that are one bet, components tied to yesterday's. Shown only; no limit reads it |
| `agent/trading/formulas.py`, `infra/postgres/migrations/027_formulas.sql`, `graph/schema/quality_extension.cypher` | Graph formulas by rule or engine function, each with a worked example; what each said per session |
| `scripts/tenets.py`, `graph/schema/tenets.cypher` | The plan's principles as graph nodes, written from the plan |
| `agent/trading/where.py` | What buying a coin costs at each exchange now: order book, fee, in dollars |
| `agent/trading/pricing_context.py`, `common/treasury.py`, `infra/postgres/migrations/018_rates.sql` | What an option is priced with: the Treasury rate of its expiry, each cash dividend, our own volatility, and the tests of its quote |
| `agent/trading/vol.py`, `infra/postgres/migrations/021_volatility.sql` | One volatility forecast per name and horizon (sizes), the day's surface and 30-day index stored in the last half hour, implied against expected |
| `agent/trading/regimes.py`, `agent/regime_agent.py` | Calm, nervous, crisis as probabilities (hidden Markov model, fitted each January, each session stored once); the direction is a separate label |
| `agent/trading/scores.py`, `cases.py`, `infra/postgres/migrations/023_risk_record.sql` | The risk figure written down before each session and scored after it; cases stay open until a person closes them with a reason |
| `agent/contracts.py` | One message form for all agents (`ok`, `nothing to say`, `failed`, `late`), a card for each, and `missing`: whose silence stops new bets |
| `agent/trading/agenda.py`, `agent/macro_calendar.py`, `infra/postgres/migrations/022_calendar.sql` | Fed decisions, price and jobs reports, company results; the move options expect of results, and whether volatility may be sold over them |
| `agent/trading/news.py`, `news_agent.py`, `infra/postgres/migrations/019_news.sql` | News store: `first_seen_at` is the only time a test may use; novelty, copies, scores |
| `common/reader.py`, `agent/trading/names.py` | The one model call that sees outside text (no tools, fixed fields); which names a text or the user means |
| `agent/theory.py`, `evals/retrieval.py`, `agent/theory_measured.json` | The page of theory for a question: words and a local vector model, joined by rank; the measure decides whether the chat may cite |
| `agent/runs.py`, `infra/postgres/migrations/029_theory.sql` | One question to the chat: 60 s, daily limits, second model, stop, its record; `agent_tests` decides whether a model may draft orders |
| `graph/schema/figures.cypher` | Each figure of the screen with its principles and formula (the "Why?" of the information mark); the same terms as `REASONS` in `glossary.ts` |
| `agent/answers.py` | Each number of an answer against the source it cites; false claims of a trade; the chat's calculator |
| `agent/trading/edges.py`, `infra/postgres/migrations/020_graph_edges.sql` | Links between companies with dates: `at(conn, t)` is what was known at t |
| `agent/trading/costs.py` | The only price list for trading costs: sizing, scoring, paper fills, backtests |
| `common/clock.py`, `agent/trading/sandbox.py`, `past.py` | Time as the code sees it; a ledger of its own for a test (login role `ga_test`); prices, rates and regimes as known on a past day |
| `backtest/` | `signals_past.py` (signals of the 200 stocks on past years), `run.py` (the worker), `loop.py` (each past session through the live agents, gate and OMS), `judge.py` (luck, attempts, closed days), `replay_day.py` (each evening: the day decided again), `environment.py` (the practice world for learning agents) |
| `agent/trading/whole_book.py`, `infra/postgres/migrations/025_whole_book.sql` | All names sized in one problem with its proof; `book_plans` replay; price of each limit, what each source brings |
| `agent/trading/breadth.py`, `proof.py`, `infra/postgres/migrations/026_breadth.sql` | 200 stocks forecast against market and sector without orders; what each source's record proves, what it needs and when |
| `agent/trading/thesis.py` | What an order is: `bet`, `exit`, `hedge`, `arbitrage`; a claim that does not hold is refused; results by kind |
| `agent/trading/ideas.py`, `api/routes/ideas.py`, `frontend/src/components/ideas/`, `infra/postgres/migrations/034_ideas.sql` | Research → Ideas: one idea from the sentence over test and orders to the lesson, and its next step by fixed rules (also on Today) |
| `agent/trading/days.py`, `infra/postgres/migrations/030_option_book.sql` | The book at the end of each session; its result by cause, adding up to the ledger to the cent (Results → Days) |
| `agent/trading/journal.py` | Each order with what it promised and what came, refused ones too; option positions whose edge is gone |
| `agent/trading/premium.py`, `skew.py`, `far.py`, `protection.py` | Proof for selling volatility; delta with the smile; careful value of far puts; index puts for a floor under the book |
| `agent/trading/digitals.py`, `agent/dreamdex_agent.py`, `infra/postgres/migrations/031_event_contracts.sql` | Event contracts as digitals from live minutes; one forecast for each market, scored at its end; the rule buys only once that record proves it |
| `agent/trading/overrides.py`, `infra/postgres/migrations/032_guards.sql` | Guards on ourselves: the own estimate before the platform's, a reason and a score for each own decision, no limit loosened after a loss |
| `common/others.py` | Duties, legal clearances and consents; a trigger on `users` refuses a second account without them |
| `agent/trading/option_edge.py` | What an option structure is worth to us after costs and the doubt between two models; how many sets |
| `agent/trading/builder.py`, `api/routes/portfolio.py`, `frontend/src/components/portfolios/` | Invest → Portfolios: least risk, equal risk, best expected growth; versions, drift, orders as `manual` |
| `agent/trading/loss_plan.py` | Where each signal is halved and stopped, written before it trades and loosened only out of a loss |
| `agent/trading/corporate.py` | Splits, dividends and interest of a book that no real broker keeps |
| `agent/trading/cycle_inputs.py`, `steps.py` | What a cycle saw, kept 90 days; each decision of an order's price or hedge with its probability and reward |
| `agent/trading/performance.py` | What the book earned with its errors, the range of luck, its tails; `claim` refuses what may not be shown to others |
| `infra/postgres/migrations/024_backtests.sql` | Tests, their days and orders, `cycle_inputs`, `replay_days`, loss plans, decision steps |
| `agent/trading/option_view.py`, `frontend/src/components/options/` | Invest → Options: a set of contracts before it is ordered; the position is in the address (`legs=`) |
| `agent/trading/book_view.py`, `frontend/src/components/book/`, `components/orders/` | Holdings, Risk, Orders, Approvals, Order checks. `/trading/book` reads our own books only |
| `frontend/src/components/assets/`, `AssetsPage.tsx` | Invest → Assets: list, filters, one name, compare, portfolio; the state is in the address |
| `common/events.py` | One event for each step (`trace`, `span`); never blocks or changes an order; new body fields go in `FIELDS` |
| `agent/trading/health.py`, `promises.py`, `alarms.py` | Parts and their age; five promises with failure budgets; alarms, e-mail and the daily "all is well" (watched by the API's process) |
| `api/routes/operate.py` | `/operate/*`: health, events, causes, traces, alarms |
| `infra/grafana/` | Three dashboards as files, read with `ga_read`; `tests/trading_core/test_dashboards.py` runs every query |
| `common/db.py` | The one pool to Postgres: `connect()` (10 s a statement), `reports()` (30 s), limits, `Busy` |
| `api/routes/trading.py` | `/trading/*`: controls, approvals, orders, reconcile, replay, `positions/adopt` (dry-run first), `positions/settle` (admin key) |
| `infra/postgres/migrations/002_trading_core.sql` | Trading tables |
| `agent/trading/learned.py`, `infra/postgres/migrations/033_learning.sql` | Learned corrections to theory and their five gates; which correction applies today (theory whenever anything is missing); Research → Learning |
| `research/` | The only place with PyTorch, in its own image (`./start.sh --with research`): `graph_net/` (network over linked companies, its ladder), `rl/train.py` (corrections), `quarterly.py` |
| `agent/research_team.py`, `evals/research_team.py` | Researcher, critic and tester: a proposed rule ends as a candidate at weight 0; the team is off until it beats one researcher |
| `infra/postgres/migrations/005_evidence_once.sql` | One scored forecast per source, ticker and session |
| `infra/postgres/migrations/006_owner_settings.sql` | Owner settings and a reason for every limit change |
| `infra/postgres/migrations/007_marks_and_cash.sql` | Marks, `cash_entries` (their sum is the balance), `pending_fills`, reason and outside capital per `portfolio_state` row |
| `infra/postgres/migrations/008_backups.sql` | `backup_runs` |
| `infra/postgres/migrations/004_tier1.sql` | Settlement fills at 0; `signal_outcomes.cost` and `.excluded` (apply by hand to an existing database) |

**Invariants (do not break):**
- Nothing calls `AlpacaClient._submit_*` or a broker except the executor and the
  gated multi-leg path in `packages.py`. `/dreamdex/order` is an executor venue
  (`DREAMDEX_FROZEN` still refuses first); `tests/trading_core/test_tier1_execution.py`
  fails if it bypasses the gate.
- A held event contract needs a relay quote for every later order: settle resolved
  markets (`/trading/positions/settle`) or the gate refuses new risk (fail closed).
- Sizing is Kelly net of costs (`size_with_costs`); track records, promotion and the
  strategy breaker are net of each prediction's recorded cost; IC and calibration
  are gross (the sizer charges costs once).
- A risk screen never draws defaults: `/agent/risk` returns 503 with the reason.
- Text never becomes a graph command: values are Cypher parameters, labels and relation
  names go through `common.graph.label()` / `rel_type()`, and `get_db()` is read-only
  (Neo4j refuses writes); writers ask for `get_db(write=True)`. `tests/test_graph_safety.py`
  fails the build otherwise. `/graph/edit` needs an admin key.
- The model with tools never sees text written by strangers: `common/reader.py` turns it into fixed fields, `fe_agent.OUTSIDE`
  holds a tool's result to them. `prefill_order` needs a user trade request on a name the user wrote or the page shows.
- The chat asks a model only through `runs.answer`. A failure of the provider ends in "not available", never in a number or a scripted answer. Changing `SYSTEM` or `TOOL_SPECS` asks for new tests.
- A search that cannot be made raises `theory.NoIndex`; an empty list means that nothing fits. Theory is cited only while `theory.may_cite()`.
- Every number in a chat answer is checked by `answers.check`; a new tool returns its numbers as fields, not in prose.
- Whoever changes positions or cash takes `lock(conn, LEDGER)` before the first read; order of locks:
  order row, `GATE`, `LEDGER`. Cash moves only through `oms.move_cash`. A fill is never dropped
  (`oms.book_reported`), and the broker is never asked twice.
- The gate reads, decides and accepts in one short transaction under `GATE`. Quotes and history are loaded
  before it (`Executor.quotes_for`), never inside. Orders on their way count at their worst combination.
- An unknown net worth is never "no loss": no new risk, exits pass, the breaker waits.
- Money put in or taken out is entered with `external.move_capital`, or it reads as profit or loss.
- Keys of outside services are read with `common.connectors.env()` / `values()` at the moment of use, never with
  `os.getenv` or at import: the Settings page comes first, `.env` second, and a change must work without a restart.
  A new service is one entry in `registry.py` plus a check. AI calls go through `connectors.llm`.
- Secrets are stored encrypted or not at all, and no API answer, log or error contains one. A secret is never reused
  with a changed address.
- The Settings page cannot turn on real money: practice routes only, `venues.py` accepts practice hosts only, and a
  chain address must report the test network's id. Live mode ignores the routes.
- A practice account's own coins are the `baseline`; reconciliation compares the ledger with what came after it.
- Live trading needs both `ALPACA_LIVE=true` and `TRADING_ALLOW_LIVE=true`.
- Every decision is stored with its full request and must replay identically.
- The platform logs in as `ga_app`, which can only add rows to the record (`risk_decisions`, `order_events`, `fills`,
  `cash_entries`, `evidence_entries`, …): correct with a new row. A new table of that kind goes on the list in
  `infra/postgres/migrations/roles.sql`; tests that tamper use `db_roles.as_admin`.
- Before a release with a migration: `scripts/rehearse_migrations.sh` (the newest backup, every migration twice).
- Daily prices are downloaded only in `prices.py`; everyone else reads the store. Missing prices are an error, never an invented series.
  Finished days only; `today=True` adds the running day for a price now, never for a forecast or a test. Several names are joined by date.
- No list of tickers or sectors in code: `register.agent_names()`, `register.sectors()`, `register.members(conn, name, on=day)`. The gate refuses new risk
  in a name that is unknown, not in dollars, not traded by the broker, or whose record is over 3 days old.
- `asset_stats` and `where.py` are for choosing only: no order, size, limit or backtest reads them (`prices`, `market.context` do that).
- An exchange's fee is in `where.FEES` only when its own page states it; otherwise it is None and the page says so.
- A cycle ends `ok`, `failed` or `unknown` (old prices) and is always stored. A step that everything rests on goes in `Orchestrator.NEEDED`.
- An agent is asked through `contracts.Team.ask` (own thread, own time limit). A failure is raised, never returned as an empty list:
  a missing voice that can change a bet means no new bet in that cycle. Every figure has its unit on the card.
- The gate charges the largest of all VaR methods times `scores.charge`; a good record never lowers a charge. New gate checks count from
  `RULES` 5 on, so old decisions still replay. An exit is never refused for a scenario, correlation, vega or option-loss limit.
- An alarm ends by itself, its case does not. `risk_forecasts` and `risk_results` only take new rows.
- An unknown market state is "Unknown", never "Neutral": no strategy is active and no bet is made. `regime_states`, `regime_models` and `iv_surface` only take new rows; a past day is never computed again.
- A graph formula has a `rule` or an `engine_function`, `units`, `test_inputs` and `test_value`; `tests/test_graph_quality.py` computes each. Graph files: no circle of `PREREQ_OF`, no link to a name that is absent.
- Mean reversion is claimed only by `portfolio.reversion` (against random walks), never by a fixed limit of a statistic.
- The time is read with `common.clock`, never with `time.time()` or `now()` of the database in anything a decision rests on: a test over the past runs
  the same code at another time. `tests/test_time_honesty.py` fails otherwise. There is no second backtest engine and none may come.
- A signal that lacks its data raises `NoSignal`; it never answers 0. Prices of several names are joined by date: a fund has no Sunday.
- `breadth.py` makes no order. A forecast is made before the next close or not at all; a past study (`signals_past.py`) can rule a signal out, never in.
- A source named `model:…` records nothing without an admitted card (`promotion.admit`). `proof.explained` may lower a weight, never raise it.
- The sizer solves the whole book at once. Without a proof (`whole_book.solve` raises) nothing is opened. A stored plan replays identically.
- Options are hedged at the edge of the engine's band (`quant_engine.hedging.advise`), never to zero and never on a timer. A hedge is a proposal.
- A day's split that lacks an input is null with its reason; its parts always add up to `pnl`. `day_results` and `trade_journal` only take new rows.
- Volatility is sold only while `premium.may_sell` says yes, and its size follows the largest possible loss of the set, never the margin.
- `far.py` and `protection.py` are to look at: no order, limit or mark reads them.
- An event contract needs its window, a live price and a complete run of minutes; without them no value and no new risk. The gate (rules 6) caps
  each contract and each window for everyone. A market marked `synthetic` is never valued, scored or ordered.
- A route that sends a person's own order calls `overrides.given(reason)` first. A list or view of orders goes through `overrides.close`, so that nothing of the
  platform's view is seen before the own estimate. A new limit or setting gets its direction in `overrides` (looser or tighter).
- Anything that contacts or profiles a person asks `others.consent` at the moment of use.
- A limit's price is information only: no code loosens a limit from it.
- Every `OrderIntent` names its thesis. A new order source passes the true one; `exit` and `hedge` are checked, not believed.
- An idea has no weight anywhere: `ideas.py` sends, sizes and changes nothing. Its text stands once a test or an order rests on it, an order older than the idea is refused, and `ideas`/`idea_steps` only take new rows.
- `builder.py` never sends by itself: `propose` needs the admin key, goes through `Executor.submit`, and never sells what the agent opened.
- Targets, not trades: the sizer says what should be held, and the order is the difference from what is held and on its way.
- The last days of a signal family are closed (`judge.locked`) and can be opened once. A result of fitting is never called an expectation.
- A loss plan is loosened only while its signal is not losing, and no signal reaches real money without one.
- A learned rule is a bounded correction to a formula, never a direction or a size. It acts only through `learned.correction`, which answers with theory on any doubt; a gate
  is judged once; real money is opened by the owner alone (`learned.let_live`). PyTorch is never imported outside `research/`: what leaves is weights, and the engine calculates.
- `research_team.py` names nothing that sends an order; each proposal, refused or not, is a row in `trial_log`.
- Learning agents train in the engine's simulator (`learning.hedge_scores`) or `environment.py` only, never on the last two years, and `open_for_training` must pass first.
- Every performance figure stands with its error or says that it is too early; under 60 days there is no Sharpe ratio (250 with options).
- No date of an event is guessed. `agenda.coming` raises `Unknown`; whoever sells volatility asks `agenda.sells_event` first, and an unknown calendar refuses.
- A volatility is not a direction, and past volatility is never called the VIX. "Dear" or "cheap" needs 250 stored days of the name's own implied volatility.
- An option without its rate, dividends or a two-sided quote has no Greeks and takes no new risk; nothing falls back to a default volatility.
- `book_view` must give the gate's numbers (`test_book_view.py` compares them). A figure that is not known is `null` with its reason, never 0.
- A route never reports a fill price without a fill, nor a preview without a real price.
- An alarm's text has no balance and no position in it. A new rule goes in `alarms.wrong` and in the drill (`test_events_alarms.py`).
- An Alpaca client is made only inside `alpaca_keys.bounded(...)`: the library has no time limit, and one dropped connection would stop the agent.
- Nobody opens a connection except `common/db.py`. No broker call, download or long calculation inside `connect()`:
  the server ends a transaction that waits 15 s. A change of `oms.TRANSITIONS` needs the same change in a migration
  (`order_transitions()`); `test_ledger_rules.py` compares them.
- A net worth that cannot be read raises; nothing assumes a starting capital. Without the database no cycle runs.
- A broker read gives a value or raises `common.connectors.BrokerUnavailable`; never an empty list, zero cash or a zero
  price. A comparison that could not be made is `unknown`: no break, no kill switch, and no check either.
- The agent container holds `agent/` as `/app`, so nothing there is importable as `agent.x`: give every such import its
  plain name as the way out (`tests/test_agent_layout.py`).
- The gate loads its own market data (`market.context`). New risk is refused without
  usable history, with uncovered calls (owner setting), in the last week of a short
  option, or when the position cannot be sold within a day; an exit is never refused
  for these. The request's `context.rules` keeps old decisions replayable.
- Owner settings change only with an admin key and a reason; refusals are recorded.
- Options are hedged in their own underlying (`quant.gateway.hedge`); an unknown delta
  means no hedge order.
- Unknown agents are L0 (advisory); `manual` is L3; `orchestrator` is L1 by default.
- A failure to read controls or write the audit row rejects the order (fail closed).

## Agency layer: from forecasts to one calibrated bet

```
signals (strategies, KG formulas) + headline sentiment ─► agent/agency/combiner.py
   weight = proven skill (IC, Rust alpha.evidence, partially pooled by regime), 0 below 95% confidence
   Rust alpha.combine → score + agreement;  Rust alpha.edge → expected net edge and its uncertainty
        ─► RiskAgent (Kelly on the net edge) ─► Executor (gate) ─► order payload carries the rationale
every forecast ─► signal_outcomes ─► resolved after SIGNAL_HORIZON_DAYS sessions ─► skill, calibration,
                                                       KG ACTIVATED_BY.skill_ic, promotion track record
```

| Path | Purpose |
|------|---------|
| `agent/agency/combiner.py` | Pure: ensemble per ticker, P(win), rationale |
| `agent/agency/store.py` | `signal_outcomes`: record, resolve, skill states, calibration buckets |
| `agent/agency/promotion.py` | shadow → paper → live via Rust `alpha.promotion` (PSR/DSR over all trials, purged folds); stored and replayable |
| `agent/agency/feedback.py` | Learned skill onto `ACTIVATED_BY` edges; the regime agent drops a strategy with `skill_n_eff ≥ 30` and `skill_ic < 0` |
| `agent/fe_agent.py` | Chat agent: the model picks tools (ReAct), step/tool budgets, citation and execution-claim checks |
| `evals/fe_agent_eval.py` | 60 cases, each asked five times, with fixed tool data; `python -m evals.fe_agent_eval --keep` with a key |
| `infra/postgres/migrations/003_agency.sql` | Agency tables |

**Invariants:** a source with no demonstrated skill (prior IC 0: `news_sentiment`,
`llm_sentiment`) has weight 0 until its outcomes show skill, as has every other source; **no evidence
means no bet**; one forecast per source, ticker and session is scored, close to close;
a source with rare large losses (`AGENCY_OPTION_SELLERS`, or a worst loss over 5 times
its average gain) needs a positive mean with its tail fitted, and two promotion passes; live mode trades only `live` strategies;
demotion is always allowed; the agency step failing means no orders that cycle.

## Frontend navigation (drill-down)

Eight menus follow the user's work: Today, Workspace, Invest, Protect, Research, Results, Operate, Settings.
Every level is a path segment: `/<menu>/<page>/<entity>` (e.g. `/invest/approvals/<client_order_id>`,
`/protect/limits`, `/research/graph/Strategy/<node>`, `/workspace/<id>/<chart>`).
- Menus, pages and old addresses live in `frontend/src/lib/nav.ts` (`MENUS`, `PLACES`, `locate`, `sectionUrl`,
  `redirectFor`); the sidebar, breadcrumbs and links are built from it. Never write a page's path by hand.
  Old addresses must keep working. A page not built yet is listed as planned with its step.
- Pages use `useSubview` / `useDrillDown` / `useSpot`; `go(sub, entity)` pushes history, so Back walks up.
- An open item keeps its list on the left (`Split`, `NarrowList`): list, view, edit from left to right.
- Pages name an entity crumb with `useCrumbLabel(path, label)` (ticker, node name, title).
- Every metric, column and card title stands in `<Term>`, `<Stat>` or `<Block>` (`components/info/Info.tsx`), and every page has a guide:
  four explanations each (novice, competent, expert, master) in `frontend/src/lib/glossary.ts`; `tests/test_frontend_terms.py` checks it.
- The menu and the list beside an open item can be put away (`Sidebar`, `Split`). A page fills its width: no lone card on an empty screen.
- A step reworks the existing page it belongs to; a new page only where none can hold it.
- No view state that the user can navigate to is held only in `useState`.
- Wrap a panel in `ErrorBoundary`, so one failing panel does not empty the page.

## Workspace (charts)

A workspace holds at most six charts. The page sets symbol, period and source; a linked chart follows it, an
unlinked one keeps its own, and each line may name its own source and series (`[source:]CODE[@field]`).

| Path | Purpose |
|------|---------|
| `common/chart_shapes.py` | Pure shapes: renko, point and figure, profiles, correlation, rotation |
| `api/chart_feeds.py` | Sources (Yahoo, Kraken, Alpaca, Treasury, FRED, ledger), the line grammar, currencies |
| `api/routes/charts.py` | `/charts/catalog`, `/charts/data`, `/charts/workspaces` |
| `frontend/src/components/workspace/` | The page, own SVG charts, edit pane; colours are the `--chart-*` tokens |
| `infra/postgres/migrations/010_workspaces.sql` | `chart_workspaces` |
| `api/option_history.py` | Price, implied volatility and Greeks of one contract per day (`option:<OCC>@delta`), and Greeks by strike; engine numbers only |
| `frontend/src/lib/chartInfo.ts` | The information mark of each chart: how to read its type, and what its series shows now, at four levels |
| `frontend/src/components/workspace/OpenInWorkspace.tsx` | The way from any picture of a name's prices to its workspace: `/workspace?focus=SPY`, `&about=options`, or contracts |

- Charts are for looking only: no order, size or limit reads a chart feed.
- Wherever prices of an asset are drawn or a contract is listed stands `OpenInWorkspace`; it opens the workspace of that name and makes it once ("By asset" in the menu).
- A new chart type gets its four texts and its reading in `chartInfo.ts`; `tests/test_frontend_terms.py` checks the texts.
- A chart that cannot be drawn answers `unavailable` with the reason; never a stand-in figure.
- One scale per pane; compared lines share dates; a price starts at 100, a yield keeps its percent in its own pane.
- Implied volatility comes from the engine (`quant.implied_forward`, `quant.implied_vol`), not from a data vendor.

## Commands

```bash
# Whole stack in Docker (Linux): checks, .env, build, databases, migrations, graph, apps
./start.sh                  # --with dreamdex,monitoring | --rebuild | stop | status | logs | reset

# Tests (trading core needs Postgres; other suites are hermetic)
TEST_DATABASE_URL=postgresql://postgres@localhost:5432/postgres python -m pytest tests -q
REQUIRE_POSTGRES_TESTS=1 ...   # make missing Postgres a failure (CI sets this)

# quant_engine for local dev: build at the pinned ref (see .github/workflows/ci.yml)
git clone https://github.com/Godwin-88/psychic-invention && cd psychic-invention
git checkout <QUANT_ENGINE_REF> && maturin build --release && pip install target/wheels/*.whl
```

Engine pin: `QUANT_ENGINE_REF` in `.github/workflows/ci.yml`, `api/Dockerfile` and
`agent/Dockerfile` must match (`tests/test_quant_engine_pin.py`). To upgrade the engine,
change all three together and run the full suite.

Env: `TRADING_ADMIN_KEYS` (admin API), `CREDENTIALS_MASTER_KEY` (encrypts saved connectors; created by `start.sh`), `TRADING_HALT_ON_RECON_BREAK` (default true),
`ALPACA_PAPER_REAL_FILLS`, `COST_*` (what a trade costs, see `agent/trading/costs.py`).

`start.sh` applies every file in `infra/postgres/migrations/` on each start, so a
migration must be idempotent (`IF NOT EXISTS`, guarded `ALTER`s). Graph files must be
too: `MERGE` a constrained node on its key only and set the rest with `ON CREATE SET`
(a `MERGE` with extra properties fails on the uniqueness constraint when the node exists).

Browser tests are in `frontend/e2e/` (`npm run e2e` with `E2E_URL` and a throwaway `E2E_DATABASE_URL`); CI runs them on a fresh database. A new way through several pages gets one.
An information mark is a button: never inside a `<label>`.

CI runs every file under `tests/` (`tests/conftest.py` sets the `api/` and `agent/`
import roots as the Dockerfiles do). Do not add `--ignore`s; fix the test.

## Quant Engineering Standard (mandatory)

This is a pricing and risk engine that real orders depend on. Every change to a model,
a risk check, sizing or anything that turns numbers into orders meets this bar. "The tests
pass" is not the bar; "the engine agrees with the theory" is.

### 1. Cite the theory
- State the result being implemented and where it comes from (book, chapter, paper) in the
  doc comment: e.g. "Merton (1973): price(S, q) = price(S·e^(−qT), 0)", "Hull ch. 21".
- State conventions explicitly: units of every Greek (vega/rho per 1 vol-point, theta per
  calendar day), day count, compounding, sign conventions, $-delta vs share delta,
  contract multiplier.
- Reference reading list (the canon this repo is checked against): Baxter & Rennie
  *Financial Calculus*; Hull *Options, Futures and Other Derivatives*; Gatheral
  *The Volatility Surface*; Taleb *Dynamic Hedging* and *Statistical Consequences of Fat
  Tails*; Sinclair *Volatility Trading*; Chan *Quantitative Trading*.

### 2. Test against known results, not snapshots
Every model change ships tests from these families (see
`tests/trading_core/test_quant_parity.py` here and `app/tests/test_theory_reading_list.py` in psychic-invention for the pattern):
- **Closed-form benchmarks**: published worked examples (Hull's examples to the printed
  precision).
- **Identities to machine precision**: put-call parity with dividends, Δc − Δp = e^(−qT),
  the BS PDE Θ + (r−q)SΔ + ½σ²S²Γ = rV, vega = Γ·S²·σ·T.
- **No-arbitrage bounds**: price bounds, monotone and convex in strike (butterflies ≥ 0),
  Breeden-Litzenberger density integrates to 1, calendar monotonicity.
- **Limiting cases**: σ → 0, deep ITM/OTM, T → 0, Heston ξ → 0 equals BS, American call
  with q = 0 equals European.
- **Cross-method agreement**: analytic vs finite differences vs FFT vs Monte Carlo
  (MC within k standard errors, with k and the false-alarm rate stated).
- **Risk models**: VaR homogeneity and sign symmetry, perfect hedge → 0, subadditivity
  where it should hold; fat-tailed data must show historical VaR > Gaussian and ES ≥ VaR.
- Tolerances are justified in the test (O(h²) FD error, tree convergence, MC error), never
  loosened to make a test pass without explaining why.

### 3. Numerics
- No catastrophic cancellation: rewrite differences of near-equal quantities
  analytically (e.g. Heston: (b − d)/ξ² = −(iu + u²)/(b + d), complex log1p).
- No unbounded loops: every iterative or adaptive routine has an iteration or evaluation
  budget and reports non-convergence instead of hanging.
- Validate inputs at the boundary (finite, positive where required, confidence in (0,1));
  a pricer returns an error, never NaN silently.
- Quantile indices: guard floating error (⌈(1−c)·n − ε⌉).

### 4. Risk decisions fail closed and are replayable
- Missing, stale or crossed market data, missing history, an unavailable control store,
  or a failed audit write → reject, with the reason.
- Decisions are pure functions of a recorded request (no wall clock or I/O inside); the
  request is stored and replay must give an identical decision.
- Charge the risk the model can miss: VaR is the larger of parametric and delta-gamma
  historical simulation, so fat tails and short convexity are both charged.
- Sizing: no information → no bet (Kelly fraction continuous at zero); fractional
  Kelly by default because p is estimated.

### 5. Process
- Rust holds every number and every risk decision; Python orchestrates and does I/O.
- A model change without a theory test is incomplete. A bug found by a theory test gets a
  regression test named after the failure.
- Never weaken a check, skip a test, or widen a limit to get green.

### 6. Trading specifics (GraphAlpha)
- New order sources go through `Executor.submit`; never add a second submitter.
- Risk numbers come from `agent/trading/quant.py`; do not re-implement Greeks, VaR or
  Kelly in Python.
- Any change to the gate, OMS or ledger ships a Postgres test in `tests/trading_core/`.
