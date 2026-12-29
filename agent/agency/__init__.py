"""Agency layer: signals → measured skill → one calibrated bet per instrument.

    combiner   pure: raw signals + skills + calibration → ensemble signals with rationale
    store      Postgres: record predictions, resolve outcomes, load skill/calibration inputs
    promotion  shadow → paper → live, gated by the Rust promotion decision (DSR, purged CV)
    feedback   write learned skill back onto the knowledge graph (ACTIVATED_BY edges)

Every number comes from the Rust engine (`agent/trading/quant.py` → `quant_engine.alpha`);
this package only gathers inputs and records results.
"""
