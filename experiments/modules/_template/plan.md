# <Module name> pre-registration (TEMPLATE)

**Status: draft.** Commit this file and `config.json` before any outcome exists on an evaluation match. The batch runner refuses a registered run unless both, and the module's code directory, are committed and unchanged.

"An increment was not established" is an acceptable answer, and it will be reported plainly.

## Research question

One sentence, testable, with the outcome and the horizon.

## What earlier reviews required, and how this design answers them

| lesson | design |
| --- | --- |
| moments located from later ball motion (P3b, P5) | fixed grid, causal possession (`experiments.core.moments`) |
| lagged sets anchored on the eventual passer (P5) | holder at each lag (`experiments.core.features.rton`) |
| no strict lower bound on the outcome time (P3b) | `experiments.core.outcomes` windows `(t, t + H]` |

## Matches

Development: `metrica_game_1` only (outcome-free calibration; dev-mode outcomes allowed only here). Evaluation: the nine matches in `experiments.core.config.EVAL_MATCHES`.

## Moments and sample

Grid step, lags, eligibility checks in order, strata keys and levels, N per match, seed. All outcome-blind.

## Features

Which core blocks (B, D, P, R, B1+) and any module-specific feature, each a function of rows ≤ t.

## Outcomes

Which core outcomes and horizons; censoring rule.

## Models and decision

Models; the single primary contrast; LOMO over the nine matches; match-level bootstrap (2,000, seed 20261213). Decision wording, exactly: whole CI below 0 → "**<subject> add(s) value under this design**"; otherwise → "**an increment was not established**". Secondary contrasts are descriptive.

## Leakage tests (written before results are read)

Future-row and event mutation (`experiments.core.guards.leakage`), import isolation, outcome bounds, LOMO integrity, freeze check, and at least three injected leaks recorded in the review.

## Compute

Option-set demand from `python -m experiments.core.batch --queue <queue.yaml> --plan-only` (new sets after sharing with the other queued modules).
