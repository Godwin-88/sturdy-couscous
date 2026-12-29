"""GraphAlpha trading core: one pre-trade gate, idempotent orders, controls.

Every number and every risk decision comes from the Rust `quant_engine`
library (see `quant.py`); this package keeps the state around it in
Postgres: risk limits, the kill switch, orders and fills, autonomy levels
and approvals.
"""
