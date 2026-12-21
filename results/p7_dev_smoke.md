# P7 dev smoke (Game 1 only) and demand plan

Phase B record for `experiments/modules/p7_pressing/` ([plan](p7_plan.md)). Only `metrica_game_1` was touched with outcomes, under the core's dev access. On the evaluation matches only the outcome-free `--plan-only` demand plan ran: freeze, possession, eligibility, sampling and option keys. No option set, feature or outcome was computed there.

## End-to-end smoke through the batch runner (round-3 core `04f8cbd` merged, 2026-12-21)

`python -B -X utf8 -m experiments.core.batch --queue experiments/modules/p7_pressing/dev_smoke.yaml` (dev mode, 100 moments, 14 workers):

| stage | result |
| --- | --- |
| prepare | 3,483 grid moments; exclusions: loose 1,376, unknown 76, contested 50, lag row missing 1; **1,980 eligible** (1,936 in P6's population, 44 extra, all ball in the box); 100 sampled, 98 of them from P6's registered draw; pitch control unavailable 0 |
| options | 233 tasks, 224 unique sets; 28 already cached, **196 computed** |
| features | 100 rows, read through the runner's scoped option view (planner-issued keys only; no refusal) |
| outcomes | 100 labelled, 0 censored |
| wall time | **346 s** end to end; the option stage took 327 s for 196 sets (≈ 1.7 s of wall time per set on 14 workers, machine otherwise idle). Earlier rounds: 764 s and 646 s |

Smoke sample (100 moments): lag holder available at 1 s **68%**, at 2 s **65%**; lag holder is another teammate at 1 s 4%, at 2 s 22%. `loss_5s` **20/100 (20.0%)**, `loss_3s` **10/100 (10.0%)**.

These numbers are identical on the pre-review core (2026-12-15), on the first core fix round, on the re-review round and on round 3. Each change of the option-cache key (revision and pinned-input hashes) meant the sets were recomputed.

## Game 1 at the registered size (600 moments; dev access, no model)

| quantity | value |
| --- | --- |
| option tasks / unique sets | 1,345 / 1,081 (777 shared with P6's 400-moment sample) |
| lag holder available, 1 s / 2 s | 66.0% / 58.2% |
| lag holder is another teammate, 1 s / 2 s | 6.0% / 21.3% |
| `loss_5s` | 119 / 600 = **19.8%**, 0 censored |
| `loss_3s` | 60 / 600 = **10.0%**, 0 censored |

A missing lag holder usually means the ball was loose at t − k (in flight, or more than 1.5 m from every player during a dribble). In those cases the lag carries a 0 flag and zero changes, as registered.

## Demand plan (outcome-free; `queue.yaml --plan-only`, P6 then P7; last run on the re-review core, 2026-12-20)

| module | requested | unique | shared with earlier | new | new, cached | new, to compute |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| p6_breakdowns | 7,388 | 6,189 | 0 | 6,189 | 1,738 | 4,451 |
| p7_pressing | 11,083 | 8,538 | 6,189 | 2,349 | 9 | **2,340** |

- P7's sample contains P6's, so all of P6's 6,189 sets are reused. P7 adds **2,340 sets to compute**, about **2.4 h** at the smoke's 3.8 s per set, or about 1.7 h at the platform's 2.6 s estimate.
- P8 (rest defence) requests no option sets, so it does not change this figure.
- The whole P6 + P7 queue computes 6,791 sets.

**Round 3 (2026-12-21): the registered `--plan-only` is blocked.** The round-3 core refuses registered planning without a provider-derived IDSSE BallStatus. `python -m experiments.core.ingest` cannot provide one: its `extract_status` returns `cached` for the existing legacy-bound file, and if that file is removed it re-binds P6's legacy copy (`p6_legacy_length_checked`) instead of reading the provider. The table above is therefore from 2026-12-20. Under round 3, P7's eligibility, sample and option tasks on Game 1 are unchanged (`tests/test_dev_profile.py`). P8 has no `registration.json` yet, so it cannot enter a registered plan either.
