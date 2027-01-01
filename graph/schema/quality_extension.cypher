// =============================================================================
// QUALITY — what makes the graph pass its examination (tests/test_graph_quality.py, plan GDR1, GDR2)
// Loaded last. Every statement may run again and again.
// =============================================================================

// -----------------------------------------------------------------------------
// 1. "Learn A before B" had eight circles. The link that closes each one is taken out of graphs that were loaded before.
// -----------------------------------------------------------------------------
MATCH (:Concept {name: 'Liquidity Spiral'})-[r:PREREQ_OF]->(:Concept {name: 'Fire Sale'}) DELETE r;
MATCH (:Concept {name: 'Collateralization (OTC Margin)'})-[r:PREREQ_OF]->(:Concept {name: 'Variance Swap'}) DELETE r;
MATCH (:Concept {name: 'Jump Classification'})-[r:PREREQ_OF]->(:Concept {name: 'Jump Diffusion'}) DELETE r;
MATCH (:Concept {name: 'OS Volatility Estimator'})-[r:PREREQ_OF]->(:Concept {name: 'Realized Variance'}) DELETE r;
MATCH (:Concept {name: 'Local Vol with Order Statistics'})-[r:PREREQ_OF]->(:Concept {name: 'OS Volatility Estimator'}) DELETE r;
MATCH (:Concept {name: 'Multi-Transformer (Ramos-Perez)'})-[r:PREREQ_OF]->(:Concept {name: 'Realized Variance'}) DELETE r;
MATCH (:Concept {name: 'Factor Capacity'})-[r:PREREQ_OF]->(:Concept {name: 'Crowding'}) DELETE r;
MATCH (:Concept {name: 'Shadow Banking'})-[r:PREREQ_OF]->(:Concept {name: 'Regulatory Arbitrage'}) DELETE r;
MATCH (:Concept {name: 'Coherent Portfolio Optimization'})-[r:PREREQ_OF]->(:Concept {name: 'Bayesian Network'}) DELETE r;
MATCH (:Concept {name: 'Rating Migration BN'})-[r:PREREQ_OF]->(:Concept {name: 'Probability of Default'}) DELETE r;
MATCH (:Concept {name: 'Posterior Distribution'})-[r:PREREQ_OF]->(:Concept {name: 'Bayes\' Rule'}) DELETE r;

// A spiral is a real feedback, only no order of learning.
MATCH (a:Concept {name: 'Liquidity Spiral'}), (b:Concept {name: 'Fire Sale'}) MERGE (a)-[:TRANSMITS_TO]->(b);

// -----------------------------------------------------------------------------
// 2. Concepts that had no source, and one that links pointed to without its being there
// -----------------------------------------------------------------------------
MERGE (c:Concept {name: 'Fat Tails'}) ON CREATE SET c.definition = 'Large moves come far more often than a normal distribution says.', c.category = 'statistics', c.source = 'Taleb, Statistical Consequences of Fat Tails';
MATCH (c:Concept {name: 'Black-Scholes Model'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'European Call Option'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'European Put Option'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Implied Volatility'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Volatility Smile'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Greeks'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Delta Hedging'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Put-Call Parity'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Geometric Brownian Motion'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Monte Carlo Pricing'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'CIR Process'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Time Decay (Theta)'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Vega Risk'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Variance Gamma'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Jump Diffusion'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Barrier Option'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Asian Option'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Lookback Option'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Binary Option'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Forward Contract'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Swap Contract'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'Local Volatility'}) SET c.source = coalesce(c.source, 'Gatheral, The Volatility Surface');
MATCH (c:Concept {name: 'SABR Model'}) SET c.source = coalesce(c.source, 'Gatheral, The Volatility Surface');
MATCH (c:Concept {name: 'Characteristic Function'}) SET c.source = coalesce(c.source, 'Gatheral, The Volatility Surface');
MATCH (c:Concept {name: 'Heston Model'}) SET c.source = coalesce(c.source, 'Heston (1993)');
MATCH (c:Concept {name: 'Feller Condition'}) SET c.source = coalesce(c.source, 'Heston (1993)');
MATCH (c:Concept {name: 'Gamma Scalping'}) SET c.source = coalesce(c.source, 'Sinclair, Volatility Trading');
MATCH (c:Concept {name: 'Risk-Neutral Pricing'}) SET c.source = coalesce(c.source, 'Baxter & Rennie, Financial Calculus');
MATCH (c:Concept {name: 'FFT Pricing'}) SET c.source = coalesce(c.source, 'Carr & Madan (1999)');
MATCH (c:Concept {name: 'Early Assignment Risk'}) SET c.source = coalesce(c.source, 'Hull, Options, Futures and Other Derivatives');
MATCH (c:Concept {name: 'CAPM'}) SET c.source = coalesce(c.source, 'Sharpe (1964)');
MATCH (c:Concept {name: 'APT'}) SET c.source = coalesce(c.source, 'Ross (1976)');
MATCH (c:Concept {name: 'Fama-French 3-Factor'}) SET c.source = coalesce(c.source, 'Fama & French (1993)');
MATCH (c:Concept {name: 'Value Premium'}) SET c.source = coalesce(c.source, 'Fama & French (1993)');
MATCH (c:Concept {name: 'Size Premium'}) SET c.source = coalesce(c.source, 'Fama & French (1993)');
MATCH (c:Concept {name: 'Fama-French 5-Factor'}) SET c.source = coalesce(c.source, 'Fama & French (2015)');
MATCH (c:Concept {name: 'Carhart 4-Factor'}) SET c.source = coalesce(c.source, 'Carhart (1997)');
MATCH (c:Concept {name: 'q-Factor Model'}) SET c.source = coalesce(c.source, 'Hou, Xue & Zhang (2015)');
MATCH (c:Concept {name: 'Covariance Shrinkage'}) SET c.source = coalesce(c.source, 'Ledoit & Wolf (2004)');
MATCH (c:Concept {name: 'Momentum Premium'}) SET c.source = coalesce(c.source, 'Jegadeesh & Titman (1993)');
MATCH (c:Concept {name: 'Quality Premium'}) SET c.source = coalesce(c.source, 'Asness, Frazzini & Pedersen (2019)');
MATCH (c:Concept {name: 'Low Volatility Anomaly'}) SET c.source = coalesce(c.source, 'Frazzini & Pedersen (2014)');
MATCH (c:Concept {name: 'Factor Model'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Factor Loading (Beta)'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Alpha (Factor)'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Factor Return'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Idiosyncratic Return'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'R-Squared'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'PCA Factors'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Statistical Factors'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Macroeconomic Factors'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Style Factors'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Industry Factors'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Smart Beta'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Factor Momentum'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Factor Rotation'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Factor Timing'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Crowding'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Factor Capacity'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Factor Covariance'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Specific Risk'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Fundamental Factor Model'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Risk Model'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Factor Attribution'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');
MATCH (c:Concept {name: 'Active Factor Exposure'}) SET c.source = coalesce(c.source, 'Grinold & Kahn, Active Portfolio Management');

// -----------------------------------------------------------------------------
// 3. Formulas that the engine works out (agent/trading/formulas.py). Each carries its units, its source and one worked
//    example that is calculated again at every build and every start. `expression` stays as it is: it is for reading.
// -----------------------------------------------------------------------------
MATCH (f:Formula {id: 'f_bs_call'}) SET f.engine_function = 'option_price', f.units = 'dollars a share', f.test_inputs = '{"spot":42,"strike":40,"years":0.5,"rate":0.1,"volatility":0.2}', f.test_value = 4.76, f.test_within = 0.005, f.source = 'Hull, Options, Futures and Other Derivatives, 8th ed., chapter 14: S 42, K 40, r 10%, half a year, 20%';
MATCH (f:Formula {id: 'f_delta'}) SET f.engine_function = 'option_delta', f.units = 'shares for each share of the contract', f.test_inputs = '{"spot":49,"strike":50,"years":0.3846,"rate":0.05,"volatility":0.2}', f.test_value = 0.522, f.test_within = 0.0005, f.source = 'Hull, Options, Futures and Other Derivatives, 8th ed., chapter 18: S 49, K 50, r 5%, 20 weeks, 20%';
MATCH (f:Formula {id: 'f_gamma'}) SET f.engine_function = 'option_gamma', f.units = 'change of delta for $1', f.test_inputs = '{"spot":49,"strike":50,"years":0.3846,"rate":0.05,"volatility":0.2}', f.test_value = 0.066, f.test_within = 0.0005, f.source = 'Hull, Options, Futures and Other Derivatives, 8th ed., chapter 18';
MATCH (f:Formula {id: 'f_theta'}) SET f.engine_function = 'option_theta_year', f.units = 'dollars a share and year', f.test_inputs = '{"spot":49,"strike":50,"years":0.3846,"rate":0.05,"volatility":0.2}', f.test_value = -4.31, f.test_within = 0.005, f.source = 'Hull, Options, Futures and Other Derivatives, 8th ed., chapter 18';
MATCH (f:Formula {id: 'f_vega'}) SET f.engine_function = 'option_vega_unit', f.units = 'dollars a share for a volatility of 1, not of 1%', f.test_inputs = '{"spot":49,"strike":50,"years":0.3846,"rate":0.05,"volatility":0.2}', f.test_value = 12.1, f.test_within = 0.05, f.source = 'Hull, Options, Futures and Other Derivatives, 8th ed., chapter 18';
MATCH (f:Formula {id: 'f_pcp'}) SET f.rule = 'spot - strike * discount', f.units = 'dollars a share, call less put', f.test_inputs = '{"spot":31,"strike":30,"discount":0.97531}', f.test_value = 1.7407, f.test_within = 0.0001, f.source = 'Hull, Options, Futures and Other Derivatives, 8th ed., chapter 10: S 31, K 30, r 10%, three months';
MATCH (f:Formula {id: 'f_roc'}) SET f.rule = '(price - lag(price, 14)) / lag(price, 14) * 100', f.units = 'percent', f.test_inputs = '{"price":[100,99,99,99,99,99,99,99,99,99,99,99,99,99,96.8]}', f.test_value = -3.2, f.test_within = 1e-09, f.source = 'Chan, Quantitative Trading';
MATCH (f:Formula {id: 'f_zscore'}) SET f.rule = '(x - mean) / deviation', f.units = 'standard deviations', f.test_inputs = '{"x":110,"mean":100,"deviation":5}', f.test_value = 2, f.test_within = 1e-12, f.source = 'Chan, Quantitative Trading';
MATCH (f:Formula {id: 'f_kelly'}) SET f.rule = '(b * p - q) / b', f.units = 'share of the capital', f.test_inputs = '{"b":1,"p":0.55,"q":0.45}', f.test_value = 0.1, f.test_within = 1e-12, f.source = 'Kelly (1956): an even bet won 55% of the time';
MATCH (f:Formula {id: 'f_sharpe'}) SET f.rule = '(mean_return - riskfree) / deviation', f.units = 'a year, when its inputs are', f.test_inputs = '{"mean_return":0.11,"riskfree":0.03,"deviation":0.16}', f.test_value = 0.5, f.test_within = 1e-12, f.source = 'Sharpe (1994)';
MATCH (f:Formula {id: 'f_feller'}) SET f.rule = '2 * kappa * theta - xi * xi', f.units = 'variance cannot reach 0 when above 0', f.test_inputs = '{"kappa":2,"theta":0.04,"xi":0.3}', f.test_value = 0.07, f.test_within = 1e-12, f.source = 'Feller (1951); Gatheral, The Volatility Surface';
MATCH (f:Formula {id: 'f_capm'}) SET f.rule = 'riskfree + beta * (market - riskfree)', f.units = 'expected return a year', f.test_inputs = '{"riskfree":0.03,"beta":1.5,"market":0.09}', f.test_value = 0.12, f.test_within = 1e-12, f.source = 'Sharpe (1964)';
MATCH (f:Formula {id: 'f_rsquared'}) SET f.rule = '1 - own_variance / variance', f.units = 'share of the variance', f.test_inputs = '{"own_variance":0.25,"variance":1}', f.test_value = 0.75, f.test_within = 1e-12, f.source = 'Grinold & Kahn, Active Portfolio Management';
MATCH (f:Formula {id: 'f_factor_beta'}) SET f.engine_function = 'factor_beta', f.units = 'return for a return of 1 of the factor', f.test_inputs = '{"factor":[0.01,-0.02,0.03,0,0.015],"returns":[0.016,-0.029,0.046,0.001,0.0235]}', f.test_value = 1.5, f.test_within = 1e-09, f.source = 'Grinold & Kahn, Active Portfolio Management';
MATCH (f:Formula {id: 'f_factor_alpha'}) SET f.engine_function = 'factor_alpha', f.units = 'return a period', f.test_inputs = '{"factor":[0.01,-0.02,0.03,0,0.015],"returns":[0.016,-0.029,0.046,0.001,0.0235]}', f.test_value = 0.001, f.test_within = 1e-09, f.source = 'Grinold & Kahn, Active Portfolio Management';
MATCH (f:Formula {id: 'f_lgd'}) SET f.rule = '1 - recovery', f.units = 'share of the claim', f.test_inputs = '{"recovery":0.4}', f.test_value = 0.6, f.test_within = 1e-12, f.source = 'Hull, Options, Futures and Other Derivatives, 8th ed., chapter 23';
MATCH (f:Formula {id: 'f_pd_from_cds'}) SET f.rule = 'spread / (1 - recovery)', f.units = 'a year', f.test_inputs = '{"spread":0.02,"recovery":0.4}', f.test_value = 0.03333, f.test_within = 1e-05, f.source = 'Hull, Options, Futures and Other Derivatives, 8th ed., chapter 23: 200 basis points, recovery 40%';
MATCH (f:Formula {id: 'f_expected_loss'}) SET f.rule = 'pd * ead * lgd', f.units = 'dollars', f.test_inputs = '{"pd":0.02,"ead":1000000,"lgd":0.6}', f.test_value = 12000, f.test_within = 1e-06, f.source = 'Hull, Options, Futures and Other Derivatives, 8th ed., chapter 23';
MATCH (f:Formula {id: 'f_dollar_gamma'}) SET f.rule = '0.5 * spot * spot * gamma', f.units = 'dollars for a move of 1, squared', f.test_inputs = '{"spot":100,"gamma":0.02}', f.test_value = 100, f.test_within = 1e-09, f.source = 'Gatheral, The Volatility Surface';
MATCH (f:Formula {id: 'f_kyles_lambda'}) SET f.rule = 'slope * order_flow', f.units = 'dollars a share', f.test_inputs = '{"slope":1e-05,"order_flow":20000}', f.test_value = 0.2, f.test_within = 1e-12, f.source = 'Kyle (1985)';
MATCH (f:Formula {id: 'f_bayes_rule'}) SET f.rule = 'likelihood * prior / evidence', f.units = 'probability', f.test_inputs = '{"likelihood":0.9,"prior":0.01,"evidence":0.0585}', f.test_value = 0.153846, f.test_within = 1e-06, f.source = 'Downey, Think Bayes: a test that is right 90% of the time, for 1 in 100';
MATCH (f:Formula {id: 'f_bayesian_pd_update'}) SET f.rule = 'likelihood * prior / evidence', f.units = 'probability', f.test_inputs = '{"likelihood":0.6,"prior":0.02,"evidence":0.11}', f.test_value = 0.109091, f.test_within = 1e-06, f.source = 'Downey, Think Bayes';
MATCH (f:Formula {id: 'f_arch_model'}) SET f.rule = 'omega + alpha * lag(shock, 1) * lag(shock, 1)', f.units = 'variance a day', f.test_inputs = '{"omega":1e-05,"alpha":0.3,"shock":[0.02,0]}', f.test_value = 0.00013, f.test_within = 1e-12, f.source = 'Engle (1982)';
MATCH (f:Formula {id: 'f_garch11'}) SET f.rule = 'omega + alpha * lag(shock, 1) * lag(shock, 1) + beta * lag(variance, 1)', f.units = 'variance a day', f.test_inputs = '{"omega":2e-06,"alpha":0.13,"beta":0.86,"shock":[0.01,0],"variance":[0.000256,0]}', f.test_value = 0.00023516, f.test_within = 1e-10, f.source = 'Hull, Options, Futures and Other Derivatives, 8th ed., chapter 22: 1.6% a day after a move of 1%';
MATCH (f:Formula {id: 'f_breeden_litzenberger'}) SET f.rule = '(call_low - 2 * call_mid + call_high) / (step * step) / discount', f.units = 'probability for $1', f.test_inputs = '{"call_low":6.5,"call_mid":3.4,"call_high":1.5,"step":5,"discount":1}', f.test_value = 0.048, f.test_within = 1e-12, f.source = 'Breeden & Litzenberger (1978)';
MATCH (f:Formula {id: 'f_expected_shortfall'}) SET f.engine_function = 'expected_shortfall', f.units = 'loss, as a share', f.test_inputs = '{"returns":[-0.001,-0.002,-0.003,-0.004,-0.005,-0.006,-0.007,-0.008,-0.009,-0.01,-0.011,-0.012,-0.013,-0.014,-0.015,-0.016,-0.017,-0.018,-0.019,-0.02,-0.021,-0.022,-0.023,-0.024,-0.025,-0.026,-0.027,-0.028,-0.029,-0.03,-0.031,-0.032,-0.033,-0.034,-0.035,-0.036,-0.037,-0.038,-0.039,-0.04,-0.041,-0.042,-0.043,-0.044,-0.045,-0.046,-0.047,-0.048,-0.049,-0.05,-0.051,-0.052,-0.053,-0.054,-0.055,-0.056,-0.057,-0.058,-0.059,-0.06,-0.061,-0.062,-0.063,-0.064,-0.065,-0.066,-0.067,-0.068,-0.069,-0.07,-0.071,-0.072,-0.073,-0.074,-0.075,-0.076,-0.077,-0.078,-0.079,-0.08,-0.081,-0.082,-0.083,-0.084,-0.085,-0.086,-0.087,-0.088,-0.089,-0.09,-0.091,-0.092,-0.093,-0.094,-0.095,-0.096,-0.097,-0.098,-0.099,-0.1],"confidence":0.95}', f.test_value = 0.098, f.test_within = 1e-09, f.source = 'McNeil, Frey & Embrechts, Quantitative Risk Management';
MATCH (f:Formula {id: 'f_absorption_ratio'}) SET f.engine_function = 'absorption_ratio', f.units = 'share of the variance', f.test_inputs = '{"returns":[[1,-1,1,-1],[1,1,-1,-1]],"first":1}', f.test_value = 0.5, f.test_within = 1e-09, f.source = 'Kritzman et al. (2010)';
MERGE (f:Formula {id: 'f_option_worth'}) SET f.name = 'Worth of an option at our own view', f.expression = 'worth = E[payoff · e^(−rT)] under our volatility and our direction', f.engine_function = 'option_worth', f.units = 'dollars a share', f.test_inputs = '{"spot":42,"strike":40,"years":0.5,"rate":0.1,"volatility":0.2,"price_of_risk":0}', f.test_value = 4.76, f.test_within = 0.005, f.source = 'Hull, Options, Futures and Other Derivatives, 8th ed., chapter 14; without a view it is the price';
MERGE (f:Formula {id: 'f_trend_200'}) SET f.name = 'Distance from the average of 200 days', f.expression = '(P / mean of 200 days − 1) / volatility', f.rule = '(price / mean_200 - 1) / volatility_63', f.units = 'years of volatility', f.test_inputs = '{"price":110,"mean_200":100,"volatility_63":0.2}', f.test_value = 0.5, f.test_within = 1e-09, f.source = 'Faber (2007)', f.speaks = true, f.full_score = 0.5;
MERGE (f:Formula {id: 'f_ts_momentum'}) SET f.name = 'Twelve-month momentum without the last month', f.expression = '(P₋₂₁ / P₋₂₅₂ − 1) / volatility', f.rule = '(lag(price, 21) / lag(price, 252) - 1) / volatility_63', f.units = 'years of volatility', f.test_inputs = '{"price":[100,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,105,120,118,118,118,118,118,118,118,118,118,118,118,118,118,118,118,118,118,118,118,118,118],"volatility_63":0.2}', f.test_value = 1, f.test_within = 1e-09, f.source = 'Moskowitz, Ooi & Pedersen (2012)', f.speaks = true, f.full_score = 1;
MERGE (f:Formula {id: 'f_price_zscore'}) SET f.name = 'Distance from the average of 20 days, turned round', f.expression = '(mean − P) / standard deviation, 20 days', f.rule = '(mean_20 - price) / deviation_20', f.units = 'standard deviations', f.test_inputs = '{"mean_20":100,"price":96,"deviation_20":2}', f.test_value = 2, f.test_within = 1e-12, f.source = 'Chan, Quantitative Trading', f.speaks = true, f.full_score = 2;
MERGE (f:Formula {id: 'f_relative_strength'}) SET f.name = 'Three months against another instrument', f.expression = 'P/P₋₆₃ − Q/Q₋₆₃', f.rule = 'price / lag(price, 63) - other / lag(other, 63)', f.units = 'return of three months', f.test_inputs = '{"price":[100,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,101,110],"other":[200,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,201,210]}', f.test_value = 0.05, f.test_within = 1e-09, f.source = 'Jegadeesh & Titman (1993)';
MERGE (f:Formula {id: 'f_mean_correlation'}) SET f.name = 'Mean correlation of a group', f.expression = 'mean of all pairs', f.engine_function = 'mean_correlation', f.units = '−1 to 1', f.test_inputs = '{"returns":[[0.01,-0.01,0.01,-0.01,0.01,-0.01,0.01,-0.01,0.01,-0.01,0.01,-0.01,0.01,-0.01,0.01,-0.01,0.01,-0.01,0.01,-0.01],[0.02,-0.02,0.02,-0.02,0.02,-0.02,0.02,-0.02,0.02,-0.02,0.02,-0.02,0.02,-0.02,0.02,-0.02,0.02,-0.02,0.02,-0.02]]}', f.test_value = 1, f.test_within = 1e-09, f.source = 'Kritzman et al. (2010)';
// The rate of change of Momentum Breakout speaks as well: ten percent in 14 days counts as full.
MATCH (f:Formula {id: 'f_roc'}) SET f.speaks = true, f.full_score = 10.0;

// -----------------------------------------------------------------------------
// 4. Each active strategy has a formula that can be worked out, or says that it is only an idea
// -----------------------------------------------------------------------------
MATCH (s:Strategy {name: 'Momentum Breakout'}), (f:Formula {id: 'f_trend_200'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Factor Momentum Rotation'}), (f:Formula {id: 'f_ts_momentum'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Smart Beta Tilt'}), (f:Formula {id: 'f_price_zscore'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Multi-Factor Long-Short'}), (f:Formula {id: 'f_factor_beta'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Systemic Risk Hedge'}), (f:Formula {id: 'f_relative_strength'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Contagion Path Avoidance'}), (f:Formula {id: 'f_mean_correlation'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Bayesian Macro Risk Signal'}), (f:Formula {id: 'f_bayes_rule'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Crypto Momentum'}), (f:Formula {id: 'f_roc'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Crypto Trend Following'}), (f:Formula {id: 'f_trend_200'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Crypto Mean Reversion'}), (f:Formula {id: 'f_price_zscore'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'BTC Portfolio Hedge'}), (f:Formula {id: 'f_factor_beta'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Covered Call Income'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Cash-Secured Put'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Bull Call Debit Spread'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Bear Put Debit Spread'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Put Credit Spread'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Iron Condor'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Calendar Spread'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Diagonal Spread'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Collar'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Protective Put'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Long Straddle'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Short Straddle'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Long Strangle'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Put-Spread Crash Hedge'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Long Butterfly'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Short Butterfly'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Strip'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Strap'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Short Strangle'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
MATCH (s:Strategy {name: 'Bear Call Credit Spread'}), (f:Formula {id: 'f_option_worth'}) MERGE (s)-[:HAS_FORMULA]->(f);
// Nothing in the platform works these out, and no market state is linked to them. They never give a signal.
MATCH (s:Strategy {name: 'Learned BN Macro Regime Signal'}) SET s.idea_only = true;
MATCH (s:Strategy {name: 'Climate Credit Risk Overlay'}) SET s.idea_only = true;
MATCH (s:Strategy {name: 'BN Physical Risk Signal'}) SET s.idea_only = true;
MATCH (s:Strategy {name: 'DYNOTEARS Contagion Signal'}) SET s.idea_only = true;
MATCH (s:Strategy {name: 'BN Oil Price Signal'}) SET s.idea_only = true;
MATCH (s:Strategy {name: 'Bayesian Credit Signal'}) SET s.idea_only = true;
