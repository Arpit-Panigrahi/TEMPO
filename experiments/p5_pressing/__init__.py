"""P5: does pressing work by shrinking the ball carrier's safe options?

Pre-registration: results/p5_plan.md. One command runs everything (resumable):

    python -B -X utf8 -m experiments.p5_pressing.run

Moments, t* and the frozen RTON configuration are P3b's (experiments/p3b_moments, imported
read-only). Every P5 feature reads only tracking rows at or before t* and no event field.
Outcomes are joined only in ``outcomes.join``. Nothing here modifies v3/rton or src/tempo.
"""
