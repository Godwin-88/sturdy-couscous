-- Chart workspaces: a named page of at most six charts. Idempotent.
-- A layout only; no price, order or key is stored here.
CREATE TABLE IF NOT EXISTS chart_workspaces (
    id          TEXT PRIMARY KEY CHECK (id ~ '^[a-z0-9][a-z0-9-]{0,39}$'),
    name        TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 60),
    panels      JSONB NOT NULL DEFAULT '[]'::jsonb
                CHECK (jsonb_typeof(panels) = 'array' AND jsonb_array_length(panels) <= 6),
    context     JSONB NOT NULL DEFAULT '{"symbol": "SPY", "range": "1Y", "source": "auto"}'::jsonb,   -- what linked charts follow
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
INSERT INTO chart_workspaces (id, name, panels)
SELECT 'markets', 'Markets', '[
  {"id": "p1", "type": "candles", "symbols": ["SPY"], "range": "1Y"},
  {"id": "p5", "type": "compare", "symbols": ["SPY", "BTC-USD", "GLD", "treasury:10Y"], "range": "1Y", "linked": false},
  {"id": "p2", "type": "curve", "symbols": [], "range": "1Y"},
  {"id": "p3", "type": "breadth", "symbols": [], "range": "1Y"},
  {"id": "p4", "type": "volume-profile", "symbols": ["SPY"], "range": "1Y"}
]'::jsonb
WHERE NOT EXISTS (SELECT 1 FROM chart_workspaces);
