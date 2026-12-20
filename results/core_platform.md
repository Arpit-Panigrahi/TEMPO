# Research core (Phase A): migration, P6 regression, smoke, demand, tests

Platform documentation: [docs/RESEARCH_PLATFORM.md](../docs/RESEARCH_PLATFORM.md). Everything here is outcome-free: no outcome was computed or joined on any match, and no event field was read.

## P6 option caches → shared core cache

`python -B -X utf8 -m experiments.core.options.migrate --verify 12`

- **Source.** `TEMPO_DATA_DIR/cache/p6/p6_options_{eval,smoke3,profile}_73dece0878_<match>.jsonl`: 2,193 lines, one per (moment, lag).
- **Target.** `TEMPO_DATA_DIR/cache/core/options/73dece0878/<match>.jsonl`, keyed by (match, frame, holder, config hash). The core hash of the frozen P3b RTON settings equals P6's settings id, `73dece0878`.
- **Result.** 1,901 unique keys, with none recomputed:
  - `metrica_game_2` 748 and `metrica_game_3` 680: P6's complete eval sets;
  - `DFL-MAT-J03WMX` 301: partial;
  - `metrica_game_1` 139: runtime profile;
  - 4–7 per other IDSSE match: smoke runs.
  - The 292 duplicate lines are (row, holder) pairs that P6's per-task runner had computed more than once. They were identical, so no `CacheConflict` was raised.
- **Verification.** 12 keys drawn with `default_rng(20261216)` were recomputed with the core backend. **12/12 were bitwise identical** (canonical JSON of the option set). The manifest is `cache/core/options/73dece0878/MIGRATION_p6.json`.

## P6 regression: core pipeline vs P6's original pipeline

`python -B -X utf8 -m experiments.modules.p6_breakdowns.regression` (all 9 evaluation matches, outcome-free).

| match | grid | eligible | sampled | B/D bitwise vs P6 cache | B/D vs direct P6 recompute | R bitwise (P6 sets cached) | option tasks | differences |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| metrica_game_2 | 3,328 | 1,861 | 400 | 400 | 10 | 400 | 873 | 0 |
| metrica_game_3 | 3,896 | 1,862 | 400 | 400 | 10 | 400 | 780 | 0 |
| DFL-MAT-J03WMX | 3,420 | 1,657 | 400 | 400 | 10 | 169 | 810 | 0 |
| DFL-MAT-J03WN1 | 2,733 | 1,215 | 400 | 400 | 10 | 0 | 833 | 0 |
| DFL-MAT-J03WOH | 2,875 | 1,290 | 400 | 400 | 10 | 0 | 802 | 0 |
| DFL-MAT-J03WOY | 3,048 | 1,337 | 400 | 400 | 10 | 0 | 792 | 0 |
| DFL-MAT-J03WPY | 3,257 | 1,553 | 400 | 400 | 10 | 0 | 821 | 0 |
| DFL-MAT-J03WQQ | 3,374 | 1,631 | 400 | 400 | 10 | 0 | 810 | 0 |
| DFL-MAT-J03WR9 | 3,404 | 1,731 | 400 | 400 | 10 | 0 | 867 | 0 |
| **total** | | | **3,600** | **3,600** | **90** | **969** | **7,388** | **0** |

- **Also identical on every match:**
  - the ball status, the in-play flags and the committed possession states (whole arrays);
  - the grid and exclusion counts, every eligible moment and the registered 400-moment sample;
  - the option tasks.
- **R coverage.** R is compared wherever P6 had cached every option set a moment needs. The other moments' sets do not exist yet (the paused run), so R there will be computed only in the overnight run. On the synthetic match, R is also compared bitwise with every set computed by both pipelines (`experiments/modules/p6_breakdowns/tests/test_regression.py`).
- **Bitwise** means identical IEEE-754 bits for every float (`guards.leakage.first_difference`). The P6 cache is JSON, and Python's float repr round-trips exactly.

## Outcome-free dev-mode smoke of P6 on Game 1

`python -B -X utf8 -m experiments.core.batch --queue experiments/modules/p6_breakdowns/dev_smoke.yaml --stop-after features` (`mode: dev`, sample 8).

- **Freeze.** Not required in dev mode.
- **Prepare.** 3.5 s.
- **Demand.** 17 option sets: 2 reused from P6's migrated Game 1 profile sets, 15 computed (14 workers, 74 s, about 4.9 s of wall time per set at this small size).
- **Features.** 8 rows. Every B, D and R feature is finite, and no outcome field is present.
- The run stopped after features, and no outcome was joined.

## Demand-planner estimate: P6 + pressing redesign + rest defence

`python -B -X utf8 -m experiments.core.estimate`. The assumptions for the two future modules are in [docs/RESEARCH_PLATFORM.md](../docs/RESEARCH_PLATFORM.md#demand-planner-savings-p6--pressing-redesign--rest-defence). Wall time uses 36.3 s of worker time per set on 14 workers. That mean excludes 15 of P6's 1,762 evaluation-match records, the ones over 600 s: P6's run was suspended by a 7-hour standby, and `perf_counter` kept counting. Unfiltered, the mean over all 1,901 migrated records is 235 s (median 33 s), which would overstate every estimate several-fold.

| scenario | sets | wall time |
| --- | ---: | ---: |
| naive: every task, no cache, no dedup | 22,001 | ≈ 15.9 h |
| planned, independent seeds | 9,890 to compute (11,649 unique, 1,759 cached) | ≈ 7.1 h |
| planned, coordinated seeds | 8,948 to compute (10,704 unique, 1,756 cached) | ≈ 6.4 h |

P6 alone needs 4,451 new sets (≈ 3.2 h): 7,388 tasks, 6,189 unique, 1,738 already cached.

## Injected leaks (by hand, not committed)

Each leak was injected into the core code with `sed`, the named tests were run, and the file was restored from a copy.

| # | injected leak | file | caught by |
| --- | --- | --- | --- |
| 1 | B's snapshot reads row t + 5 | `features/baseline.py` | `test_every_block_is_causal`, P6 `test_outcome_free_stage_has_no_future_or_event_leak` (2 failed) |
| 2 | possession commits the raw state of row i + 1 | `possession.py` | possession causality and P6-identity tests, `test_every_block_is_causal` (2 failed) |
| 3 | outcome window includes rows at t (no strict lower bound) | `outcomes/windows.py` | strict-bound and P6-identity tests (5 failed) |
| 4 | the 10 s rolling window reads 1 s ahead | `features/structure.py` | **not caught at first**: `n_def_displaced` is too coarse (P6 saw the same). `test_rolling_displacement_distances_are_causal` was added; it catches the leak (1 failed) and passes on clean code |
| 5 | block R imports the outcome package | `features/rton.py` | `test_isolation` static and runtime checks (2 failed) |
| 6 | lag option sets anchored on the holder at t (the P5 HIGH finding) | `features/rton.py` | `test_r_bitwise_identical_to_p6_and_anchored_per_lag` (1 failed) |
| 7 | the attacking team's own holders count as a regain / break possession | `outcomes/labels.py` | outcome tests (4 failed) |
| 8 | dev-mode access lets evaluation matches through | `guards/devmode.py` | `test_dev_mode_allows_outcomes_only_on_the_development_match` and P6's outcome guard test (2 failed) |

The leakage harness itself is tested against three leaky feature functions: a read of row t + 5, possession with a one-row look-ahead, and a feature counting shots. Its event mutation cycles three styles, because a single field swap kept a shot count unchanged by coincidence.

## Tests

See the final section of [docs/RESEARCH_PLATFORM.md](../docs/RESEARCH_PLATFORM.md#reference) for the commands.

## Test counts (final run, 2026-12-15)

| Suite | Result |
|---|---|
| `tests` | 107 passed |
| `v2/tests` | 157 passed, 2 failed (known: `test_idsse_oracle_detects_corruptions_and_cli_exits`, `test_r1::test_cli_integrity_failure_nonzero`), 6 skipped |
| P3 | 29 passed |
| P3b | 32 passed |
| P5 | 40 passed |
| P6 (`experiments/p6_breakdowns/tests`) | 59 passed (the brief listed 47; 59 is the count on the base branch before any change here) |
| 064 backend | 37 passed |
| 064 node | 25 + 7 + 7 = 39 passed |
| `experiments/core/tests` | 54 passed |
| `experiments/modules/p6_breakdowns/tests` | 9 passed (incl. real-data bitwise regression) |
| `experiments/modules/_template/tests` | 6 passed |

`tests/test_skillcorner_replay.py::test_pinned_viewer_integrity` failed in the fresh worktree only because git checked the vendored viewer files out with CRLF; re-checking them out with LF (no content change, nothing committed) restores 107.

## Codex core review fixes (2026-12-20)

All 13 findings in `results/core_platform_review.md` (`origin/review/core-research-platform`, `c46ad4f`) are fixed, each with a regression test.

- **Option cache re-key:** P6's legacy entries were verified before they were re-keyed under the new identity (full SHA-256 of backend + settings + RTON source revision, plus a tracking checksum). A seeded sample of 25 keys, at least one per source file, was recomputed and came out bitwise identical; 1,901 keys were imported.
- **P6 regression, all 9 matches:** 3,600 B/D moments and 969 R moments, 0 differences.
- **Test counts:** core 78, P6 module 12, template 6. The other suites are unchanged: `tests` 107, `v2/tests` 157 passed with 2 known failures and 6 skipped, P3 29, P3b 32, P5 40, P6 59, 064 backend 37, node 39.
- **Timing flake:** in the full run, `tests/test_workstation_integration.py::test_cpu_endpoint_latency_budget` missed its latency budget once while the machine was loaded. Rerun on its own, it passed.
