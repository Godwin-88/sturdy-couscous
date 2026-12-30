-- Tier 1: settlements, trading costs, data-quality exclusions.

-- A settlement (an option expiring worthless, an event contract resolving
-- against us) is a fill at 0. Ordinary fills must still be positive: the OMS
-- allows 0 only for orders it books as settlements.
ALTER TABLE fills DROP CONSTRAINT IF EXISTS fills_price_check;
ALTER TABLE fills ADD CONSTRAINT fills_price_check CHECK (price >= 0);

-- What a signal would have paid to trade: the round-trip cost as a fraction
-- of entry price (half-spread + square-root impact + fees, each way; borrow
-- for shorts) from quant_engine.risk.transaction_cost. Track records and
-- promotion are scored net of it. NULL on rows from before costs were kept.
ALTER TABLE signal_outcomes ADD COLUMN IF NOT EXISTS cost DOUBLE PRECISION CHECK (cost IS NULL OR cost >= 0);
-- An outcome whose price series has an unadjusted split or a bad print is
-- excluded from skill, calibration and promotion, with the reason kept.
ALTER TABLE signal_outcomes ADD COLUMN IF NOT EXISTS excluded TEXT;
