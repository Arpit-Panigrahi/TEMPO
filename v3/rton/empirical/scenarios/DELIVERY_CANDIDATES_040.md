# Candidate 040 Delivery (`v3/rton/empirical/scenarios/candidates_040.py`)

Additive, outcome-blind synthetic candidate generator for `RTON-toy.1.1` / `measurement-scenario.0.1` (TEMPO R10 / Batch 04-III Stage 1). Prior `candidates_039.py` and `test_candidates_039.py` remain untouched.

## API & Behavior

- `build_candidates(bundle, *, max_candidates=64, exclusion_sink=None, rank_fn=None) -> dict`
  - Accepts ONLY validated synthetic `rton.empirical.world_bundle.v1` bundles (`source_kind="synthetic_fixture"`, `proposal_origin="prefix_measurement_derived"`, `inferred_from_measurements=True`, `measurement_exact=False`), with `anchor_key` validation, exact `nominal_states`, shared focal paths across all 9 ordered worlds, exact `+/- 1/4` opponent sensitivity shifts, strict canonical reduced `"n/d"` rationals, and zero Python floats.
  - Rejects real match IDs (`DFL-MAT-J03WMX`, `metrica_game_1`), `events` keys/flags, `future_information_used=True`, relabeling as `explicit_rational_declaration` / `independent_synthetic_fixture` / `inferred_from_measurements=False`, malformed states/paths, missing/extra defenders, focal drift, and nonready/blocked inputs (`BLOCKED_EVALUATION`).
  - Reconciles output `schema_version`, `provenance`, `ledger`, and `plans` directly with `provenance_039.validate_candidate_bundle_provenance` without claiming evaluation (`evaluation_performed=False`) or forging admission approval (`admission_review="pending"`).
  - Canonical plan ID (`compute_plan_id` / `provenance_039.compute_canonical_plan_id`) hashes the identity envelope (`schema_version`, `regime`, `horizon_s`, `config_digest_sha256`, `initial_holder`, normalized `ball_path`, `passes`) with redundant collinear knots normalized via `normalize_ball_path`.
  - First-action grouping calls frozen `v3.rton.engine.network_v1_1.action(plan, config)` verbatim and separates one-pass plans (`one_pass_plan_ids`) from two-pass endpoint deduplication (`two_pass_plan_ids`, `terminal_coordinates`, `distinct_terminal_coordinate_count`).
  - Deterministic SHA-256 ranking (`3504|<anchor_key>|<canonical_plan>`) with strict lexicographical canonical tie-break in the bounded `max_candidates` heap (`_WorstTopEntry`).
  - **Compact Exclusion Log Contract:** `ledger` tracks `considered`, `eligible`, `excluded_count`, `exclusions` counts, `cap_omissions`, `duplicates`, up to `EXCLUSION_WITNESS_CAP=3` exact rational inequality witnesses per exclusion reason (`exclusion_witnesses`), and a reproducible SHA-256 stream digest (`exclusion_stream_digest_sha256`) over compact canonical JSON lines (`{chain,reason,times,witness}`). Full per-tuple streaming is available via optional `exclusion_sink` without unbounded in-memory materialization.
- Helpers exported: `WORLD_IDS`, `validate`, `position`, `check_dwell`, `flight`, `normalize_ball_path`, `canonical_plan_payload`, `compute_plan_id`, `canonical_first_action_key`, `make_plan`, `schedules`, `q`, `fmt`, `canonical`, `digest`.

## Verification & Evidence (`candidate_evidence_040/`)

1. **Genuine Behavior RED (`red_pytest.txt`, `red_exit.txt`, exit `1`):** Running `test_candidates_040.py` against prior `candidates_039` vocabulary failed 12 tests (24 fail-closed rejections passed); `trajectories_039` `sample_world_bundle.json` and `build_worlds(example_prefix_handoff.json)` were blocked with `reason_codes: ["'origin'"]` because `candidates_039` required `origin="independent_synthetic_fixture"`.
2. **Final GREEN (`green_pytest.txt`, `green_exit.txt`, exit `0`):** `python -B -m pytest v3/rton/empirical/scenarios/test_candidates_040.py -v -p no:cacheprovider --basetemp=...` -> **36 passed in 13.31s**.
3. **Prior Candidate Tests Retained (`prior_039_pytest.txt`, `prior_039_exit.txt`, exit `0`):** `test_candidates_039.py` -> **14 passed in 0.17s**.
4. **Actual Sample Outputs:**
   - `sample_from_trajectories_039.json` (`trajectory_evidence_039/sample_world_bundle.json`, 11v11, `H=1/1`): `PROPOSALS_READY`, `0` plans (all teammates `>=55 m` from `home_01`), `114200` considered, `0` eligible, `{'FINAL_DWELL': 58040, 'GENERATOR_SPEED': 28760, 'MID_DWELL': 27400}`, stream digest `eeefc2f3b2ea6ebb2b902b08b6711faa51186e5a131f0156857d54611f79e539`.
   - `sample_small_stationary.json` (3v1 stationary, `H=1/1`): `PROPOSALS_READY`, `64` plans, `4600` considered, `477` eligible, `{'CAPTURE_SPEED': 112, 'FINAL_DWELL': 2328, 'GENERATOR_SPEED': 587, 'MID_DWELL': 1096}`, `413` cap omissions, `13` first-action groups, stream digest `5ae84f6dc1bd7329a5cf960da99ac9693d869e361955ef62bb8146e6aad4fea5`.
5. **Integrity:** `before.json` and `after.json` dependency SHA-256 snapshots match identically (`Compare-Object` empty, exit `0`). `owned-after.json` records hashes of all owned files. `git HEAD` unchanged (`45337adf42b6a40a453b9628059c8e3caf78fc55`).

## Remaining Blockers

- Real tracking data remains unconditionally `BLOCKED_EVALUATION`; no real-data execution or pilot authorized here.
- `provenance_039.validate_world_bundle_provenance` checks `diagnostics.complete`/`diagnostics.quality_ok` and `source_prefix_digest_sha256` whereas `trajectories_039.build_worlds` emits `world_complete`/`world_quality_ok` and `source_prefix_digest`; full 5-layer pipeline composition and independent final verification await R10-C and R10-D.
