"""P3b: does the RTON option set at a possession moment predict a turnover?

Pre-registration: results/p3b_plan.md. One command runs everything:

    python -B -X utf8 -m experiments.p3b_moments.run

Unit: a possession moment t* = detected release - 0.2 s. Every feature reads only
tracking rows at or before t*, and no feature knows the pass target, the receiver,
the end location or the outcome. Outcomes are joined only in ``outcomes.join``.
Nothing here modifies v3/rton or src/tempo; both are imported read-only.
"""
