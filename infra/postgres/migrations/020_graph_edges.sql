-- Links between names, with dates (plan GDR3). A link was true from one day to another and known from a moment on.
-- A changed link closes its row (`replaced_at`) and adds a new one, so any past day reads the same for ever.
CREATE TABLE IF NOT EXISTS graph_edges (
    id          BIGSERIAL PRIMARY KEY,
    from_symbol TEXT NOT NULL,
    to_symbol   TEXT NOT NULL,
    type        TEXT NOT NULL CHECK (type IN ('SAME_SECTOR', 'HELD_WITH', 'SUPPLIES', 'NAMED_WITH', 'MOVES_WITH')),
    weight      DOUBLE PRECISION NOT NULL,
    source      TEXT NOT NULL,
    valid_from  DATE NOT NULL,
    valid_to    DATE CHECK (valid_to >= valid_from),
    known_at    TIMESTAMPTZ NOT NULL,
    replaced_at TIMESTAMPTZ CHECK (replaced_at >= known_at),
    CHECK (from_symbol <> to_symbol AND (type = 'SUPPLIES' OR from_symbol < to_symbol))
);
CREATE UNIQUE INDEX IF NOT EXISTS graph_edges_now ON graph_edges (type, from_symbol, to_symbol) WHERE replaced_at IS NULL AND valid_to IS NULL;
CREATE INDEX IF NOT EXISTS graph_edges_known ON graph_edges (type, known_at);

CREATE OR REPLACE FUNCTION graph_edges_only_close() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.replaced_at IS NOT NULL OR NEW.replaced_at IS NULL
       OR (NEW.id, NEW.from_symbol, NEW.to_symbol, NEW.type, NEW.weight, NEW.source, NEW.valid_from, NEW.known_at)
          IS DISTINCT FROM (OLD.id, OLD.from_symbol, OLD.to_symbol, OLD.type, OLD.weight, OLD.source, OLD.valid_from, OLD.known_at)
       OR NEW.valid_to IS DISTINCT FROM OLD.valid_to THEN
        RAISE EXCEPTION 'a link is never changed, only closed';
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS graph_edges_only_close ON graph_edges;
CREATE TRIGGER graph_edges_only_close BEFORE UPDATE ON graph_edges FOR EACH ROW EXECUTE FUNCTION graph_edges_only_close();

CREATE TABLE IF NOT EXISTS graph_edge_runs (
    type   TEXT PRIMARY KEY,
    ran_at TIMESTAMPTZ NOT NULL,
    says   TEXT NOT NULL
);
