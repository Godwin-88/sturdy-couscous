-- One idea from the sentence to the lesson: what was said, its tests, its orders, its end. Rows are only added.
-- It takes the place of `hypotheses`, whose "deploy" reached nothing; the old tables stay as they are and nothing writes them.
CREATE TABLE IF NOT EXISTS ideas (
    id      UUID PRIMARY KEY,
    made_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS idea_steps (
    id      BIGSERIAL PRIMARY KEY,
    idea_id UUID NOT NULL REFERENCES ideas (id),
    kind    TEXT NOT NULL CHECK (kind IN ('written', 'test', 'order', 'note', 'closed')),
    ref     TEXT,                                   -- run_id of a test, client_order_id of an order
    body    JSONB NOT NULL DEFAULT '{}',
    at      TIMESTAMPTZ NOT NULL,
    CHECK ((kind IN ('test', 'order')) = (ref IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_idea_steps ON idea_steps (idea_id, id);
-- An order belongs to one idea: otherwise its result would be counted twice. An idea ends once.
CREATE UNIQUE INDEX IF NOT EXISTS idx_idea_order ON idea_steps (ref) WHERE kind = 'order';
CREATE UNIQUE INDEX IF NOT EXISTS idx_idea_test ON idea_steps (idea_id, ref) WHERE kind = 'test';
CREATE UNIQUE INDEX IF NOT EXISTS idx_idea_end ON idea_steps (idea_id) WHERE kind = 'closed';
