-- Which of the graph's active formulas spoke in a session: five silent ones in a row open a case (plan GDR1).
CREATE TABLE IF NOT EXISTS formula_days (
    formula  TEXT NOT NULL,
    session  DATE NOT NULL,
    spoke    BOOLEAN NOT NULL,
    why      TEXT,
    PRIMARY KEY (formula, session),
    CHECK (spoke = (why IS NULL))
);
