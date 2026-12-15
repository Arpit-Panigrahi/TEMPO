"""P6: does the defending team's structure, and its deterioration, predict danger?

Pre-registration: results/p6_plan.md. One command runs everything (resumable, detached-safe):

    python -B -X utf8 -m experiments.p6_breakdowns.run

Moments are a fixed 1 s grid of in-play tracking. Possession at t is decided from tracking rows
<= t only (``possession``). No event field is read before ``outcomes.join``. Nothing here
modifies v3/rton or src/tempo; P3/P3b/P5 code is imported read-only.
"""
