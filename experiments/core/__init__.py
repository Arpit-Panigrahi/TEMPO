"""TEMPO research core: one shared library for every research module (docs/RESEARCH_PLATFORM.md).

Layers (each importable on its own; feature code never reaches outcome code):

* ``config``          matches (development / evaluation), cache locations, worker count.
* ``tracking``        tracking cache, ball-in-play from the tracking feed, one-row snapshots.
* ``possession``      causal holder rule with hysteresis and the contested / loose / dead states.
* ``moments``         fixed-step grid, eligibility, lag rows and lag holders, seeded stratified sample.
* ``options``         shared RTON option-set cache keyed by (match, frame, holder, config hash), the
                      demand planner and the migration of the P6 caches.
* ``features``        blocks B, D, P, R and B1+ (pure functions of rows <= t).
* ``outcomes``        strict (t, t + H] outcome labels; guarded by dev mode / registered runs.
* ``evaluation``      LOMO logistic, paired match bootstrap, metrics, decision wording.
* ``guards``          leakage harness, freeze check, dev-mode outcome guard, import isolation.
* ``batch``           ``python -m experiments.core.batch --queue <queue.yaml>``.

Nothing here modifies ``v3/rton`` or ``src/tempo``; P3/P3b/P5 primitives are imported read-only.
This package's ``__init__`` imports nothing, so importing a feature block never loads outcomes.
"""
