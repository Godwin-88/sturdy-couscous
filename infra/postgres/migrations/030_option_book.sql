-- The option book (plan step 11): what each day's result came from, a journal of every order, the record of the variance premium.

-- The book as it stood in the last minutes of a session, with the last cash entry that is in it.
CREATE TABLE IF NOT EXISTS book_days (
    session    DATE PRIMARY KEY,
    taken_at   TIMESTAMPTZ NOT NULL,
    nav        DOUBLE PRECISION,            -- NULL: a holding had no price
    cash       DOUBLE PRECISION NOT NULL,
    last_cash  BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS day_states (
    session     DATE NOT NULL REFERENCES book_days (session),
    symbol      TEXT NOT NULL,
    asset_class TEXT NOT NULL,
    quantity    DOUBLE PRECISION NOT NULL,  -- below 0: owed
    multiplier  DOUBLE PRECISION NOT NULL,
    mark        DOUBLE PRECISION,           -- what the ledger values it at; NULL: no fresh price
    mid         DOUBLE PRECISION,
    spot        DOUBLE PRECISION,           -- of the underlying
    sigma       DOUBLE PRECISION,
    pricing     JSONB,                      -- rate, dividends, american
    PRIMARY KEY (session, symbol)
);

-- Profit of one holding from one state to the next, by cause (plan TDR1). The parts add up to `pnl`.
CREATE TABLE IF NOT EXISTS day_results (
    session      DATE NOT NULL REFERENCES book_days (session),
    symbol       TEXT NOT NULL,             -- '' : interest and other cash of the book itself
    since        DATE,                      -- the state it is measured from; NULL: opened since
    underlying   TEXT NOT NULL,
    pnl          DOUBLE PRECISION NOT NULL,
    delta        DOUBLE PRECISION,          -- all parts NULL: the split is not available, `why` says so
    gamma        DOUBLE PRECISION,
    vega         DOUBLE PRECISION,
    theta        DOUBLE PRECISION,
    income       DOUBLE PRECISION,
    trades       DOUBLE PRECISION,
    costs        DOUBLE PRECISION,
    unexplained  DOUBLE PRECISION,
    large        BOOLEAN NOT NULL DEFAULT FALSE,
    exact        JSONB,                     -- time, price, volatility by pricing again in all six orders
    why          TEXT,
    PRIMARY KEY (session, symbol)
);

CREATE TABLE IF NOT EXISTS day_notes (
    id         BIGSERIAL PRIMARY KEY,
    session    DATE NOT NULL,
    note       TEXT NOT NULL CHECK (length(note) BETWEEN 1 AND 4000),
    written_by TEXT NOT NULL,
    written_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS day_notes_session ON day_notes (session, id);

-- One row for each order that was ever asked for, written with it (plan SR9).
CREATE TABLE IF NOT EXISTS trade_journal (
    client_order_id TEXT PRIMARY KEY,
    written_at      TIMESTAMPTZ NOT NULL,
    thesis          TEXT,
    horizon_days    INTEGER,                -- sessions that the forecast speaks of
    win_prob        DOUBLE PRECISION,
    expected_edge   DOUBLE PRECISION,       -- per $1 traded, after costs
    expected_cost   DOUBLE PRECISION,       -- there and back, per $1
    volatility      JSONB,                  -- options: {implied, forecast, band}
    ends_when       TEXT NOT NULL
);

-- What the order brought, or would have brought when it was refused or declined.
CREATE TABLE IF NOT EXISTS journal_results (
    client_order_id TEXT PRIMARY KEY REFERENCES trade_journal (client_order_id),
    taken           BOOLEAN NOT NULL,
    entry           DOUBLE PRECISION NOT NULL,
    exit            DOUBLE PRECISION NOT NULL,
    until           DATE NOT NULL,
    notional        DOUBLE PRECISION NOT NULL,
    result          DOUBLE PRECISION NOT NULL,  -- $, after the expected costs
    expected        DOUBLE PRECISION,           -- $
    resolved_at     TIMESTAMPTZ NOT NULL
);

-- Options held: what is left to earn against what it costs to close, once a session.
CREATE TABLE IF NOT EXISTS edge_checks (
    session     DATE NOT NULL,
    underlying  TEXT NOT NULL,
    expiry      DATE NOT NULL,
    edge        DOUBLE PRECISION,           -- $ still expected; NULL: `why`
    closing     DOUBLE PRECISION,           -- $ to close now
    legs        JSONB NOT NULL,
    propose     BOOLEAN NOT NULL,
    why         TEXT,
    PRIMARY KEY (session, underlying, expiry)
);

-- Selling volatility where it is dearer than forecast, buying where it is cheaper: what one month brought (plan GR7).
CREATE TABLE IF NOT EXISTS premium_results (
    underlying  TEXT NOT NULL,
    day         DATE NOT NULL,
    until       DATE NOT NULL,
    implied     DOUBLE PRECISION NOT NULL,
    forecast    DOUBLE PRECISION NOT NULL,
    realised    DOUBLE PRECISION NOT NULL,
    cost        DOUBLE PRECISION NOT NULL,  -- volatility points, as a fraction
    result      DOUBLE PRECISION NOT NULL,  -- volatility, after cost
    PRIMARY KEY (underlying, day)
);
