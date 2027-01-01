-- The movements that the agent's names share, fitted after each session and tied to those of the session before (plan PCR1).
CREATE TABLE IF NOT EXISTS factor_fits (
    session    DATE PRIMARY KEY,
    names      JSONB NOT NULL,
    loadings   JSONB NOT NULL,          -- [factor][name], turned so that a factor keeps its sign
    variances  JSONB NOT NULL,
    factors    JSONB NOT NULL,          -- per factor: number, since, likeness with yesterday's, whether it is a new one
    pairs      JSONB NOT NULL,          -- neighbours that only their common plane tells apart
    more_than_chance INTEGER NOT NULL
);
