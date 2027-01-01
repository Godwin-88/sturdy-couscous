// Why a figure of the screen is worked out as it is (plan NR6): its principles and its formula. `term` is its key in frontend/src/lib/glossary.ts.
CREATE CONSTRAINT figure_term IF NOT EXISTS FOR (g:Figure) REQUIRE g.term IS UNIQUE;
CREATE FULLTEXT INDEX theory_text IF NOT EXISTS FOR (n:Concept|Tenet|Section) ON EACH [n.name, n.definition, n.here, n.title, n.body] OPTIONS {indexConfig: {`fulltext.analyzer`: 'english'}};
DROP INDEX ref_concept_fulltext IF EXISTS;
DROP INDEX ref_section_fulltext IF EXISTS;
DROP INDEX ref_section_vector IF EXISTS;

// Three formulas that the screen needs; each with its worked example.
MERGE (f:Formula {id: 'f_var_normal'}) SET f.name = 'Value at risk, normal', f.expression = 'VaR = z · standard deviation · value', f.rule = 'z * deviation * value', f.units = 'dollars', f.test_inputs = '{"z":2.326,"deviation":0.02,"value":10000000}', f.test_value = 465200, f.test_within = 1, f.source = 'Hull, Options, Futures and Other Derivatives, 8th ed., chapter 21: Microsoft, 2% a day on $10 million, 99%. The platform charges the largest of this, past days and the fitted tail';
MERGE (f:Formula {id: 'f_trade_cost'}) SET f.name = 'Cost of a trade, one side', f.expression = 'cost = half the spread + k · daily volatility · √(quantity / volume of a day) + fee', f.engine_function = 'trade_cost', f.units = 'share of the value', f.test_inputs = '{"price":100,"quantity":10000,"volatility_day":0.02,"volume_day":1000000,"half_spread_bps":5,"fee_bps":0.5}', f.test_value = 0.00255, f.test_within = 1e-09, f.source = 'Almgren, Thum, Hauptmann and Li (2005), Direct Estimation of Equity Market Impact; square root with k = 1';
MERGE (f:Formula {id: 'f_hedge_band'}) SET f.name = 'Hedge band', f.expression = 'B = (3/2 · e^(−rT) · cost · S · Γ² / γ)^(1/3); hedge when abs(net delta) > B, back to B', f.rule = null, f.engine_function = 'hedge_band', f.units = 'shares', f.test_inputs = '{"S":100,"gamma":0.0927,"cost":0.0005,"risk_aversion":1,"r":0,"T":0.0821917808}', f.test_value = 0.0864, f.test_within = 5e-5, f.source = 'Whalley and Wilmott (1997), Mathematical Finance 7, 307–324; Sinclair, Volatility Trading, ch. 4';

UNWIND [
  {term: 'loss on a bad day', tenets: ['T34', 'T81', 'T85'], formulas: ['f_var_normal', 'f_expected_shortfall']},
  {term: 'worst past day', tenets: ['T34', 'T88'], formulas: ['f_expected_shortfall']},
  {term: 'p(skill)', tenets: ['T14', 'T18', 'T20'], formulas: ['f_bayes_rule']},
  {term: 'mean p(win)', tenets: ['T13', 'T14', 'T25'], formulas: ['f_bayes_rule']},
  {term: 'chance it is luck', tenets: ['T20', 'T80', 'T91'], formulas: ['f_sharpe']},
  {term: 'deflated sharpe', tenets: ['T20', 'T156'], formulas: ['f_sharpe']},
  {term: 'hedge band', tenets: ['T65', 'T26', 'T27'], formulas: ['f_hedge_band']},
  {term: 'costs', tenets: ['T128', 'T147', 'T148'], formulas: ['f_trade_cost']},
  {term: 'expected cost', tenets: ['T128', 'T148'], formulas: ['f_trade_cost']},
  {term: 'cost in and out', tenets: ['T66', 'T128'], formulas: ['f_trade_cost']},
  {term: 'cost in the model', tenets: ['T128', 'T129'], formulas: ['f_trade_cost']},
  {term: 'kelly', tenets: ['T68', 'T131'], formulas: ['f_kelly']},
  {term: 'size', tenets: ['T68', 'T131'], formulas: ['f_kelly']},
  {term: 'held by the plan', tenets: ['T94', 'T68'], formulas: ['f_kelly']},
  {term: 'sharpe ratio', tenets: ['T80', 'T156'], formulas: ['f_sharpe']},
  {term: 'sharpe', tenets: ['T80', 'T156'], formulas: ['f_sharpe']},
  {term: 'delta', tenets: ['T3', 'T30', 'T71'], formulas: ['f_delta']},
  {term: 'gamma', tenets: ['T26', 'T71', 'T72'], formulas: ['f_gamma']},
  {term: 'theta', tenets: ['T26', 'T74'], formulas: ['f_theta']},
  {term: 'vega', tenets: ['T27', 'T73'], formulas: ['f_vega']},
  {term: 'implied volatility', tenets: ['T29', 'T31', 'T63'], formulas: ['f_bs_call']},
  {term: 'market beta at most', tenets: ['T37', 'T101'], formulas: ['f_factor_beta']},
  {term: 'book beta', tenets: ['T37', 'T101'], formulas: ['f_factor_beta']},
  {term: 'beta', tenets: ['T37', 'T101'], formulas: ['f_factor_beta']},
  {term: 'by cause', tenets: ['T101', 'T107'], formulas: ['f_absorption_ratio']},
  {term: 'sectors move together', tenets: ['T149'], formulas: ['f_mean_correlation']},
  {term: 'correlation left', tenets: ['T149'], formulas: ['f_mean_correlation']},
  {term: 'worst fall', tenets: ['T138', 'T153'], formulas: []},
  {term: 'time under water', tenets: ['T138'], formulas: []},
  {term: 'loss plan', tenets: ['T152', 'T132'], formulas: []},
  {term: 'price of each limit', tenets: ['T96', 'T97'], formulas: []},
  {term: 'worst result of a large move', tenets: ['T28', 'T93'], formulas: []},
  {term: 'largest possible loss', tenets: ['T93', 'T75'], formulas: []},
  {term: 'tail index of losses', tenets: ['T84', 'T85', 'T87'], formulas: []},
  {term: 'do the chances come true?', tenets: ['T165'], formulas: []},
  {term: 'slope of the forecast', tenets: ['T162'], formulas: []},
  {term: 'volatility', tenets: ['T5', 'T61', 'T35'], formulas: ['f_garch11']},
  {term: 'market volatility a year', tenets: ['T5', 'T61'], formulas: ['f_garch11']},
  {term: 'market state', tenets: ['T186'], formulas: []},
  {term: 'attention', tenets: ['T21', 'T154'], formulas: []},
  {term: 'net worth', tenets: ['T155'], formulas: []},
  {term: 'expected live', tenets: ['T134', 'T20'], formulas: []}
] AS row
MERGE (g:Figure {term: row.term})
SET g.first = row.tenets
WITH g, row
OPTIONAL MATCH (g)-[old:RESTS_ON|HAS_FORMULA]->()
DELETE old
WITH DISTINCT g, row
UNWIND row.tenets AS t
MATCH (p:Tenet {id: t})
MERGE (g)-[:RESTS_ON]->(p)
WITH DISTINCT g, row
UNWIND row.formulas AS f
MATCH (x:Formula {id: f})
MERGE (g)-[:HAS_FORMULA]->(x);
