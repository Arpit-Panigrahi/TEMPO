# R07-D Independent Protocol Review: RTON-toy.1.1 Empirical Preparation

**Scope & Status:** Independent preparatory protocol review and falsification plan (`v3/rton/empirical_prep/review/**` ONLY). Does **not** depend on concurrently drafted R07-B/C deliverables, does **not** execute any empirical match runs, and makes **no** empirical, calibrated-uncertainty, causal, or novelty claims.

---

## 1. Grounded Baseline State & What Cannot Be Established

### 1.1 Observed Accepted Synthetic & Engineering Reports (R06 / Batch 03.5)
- **Mathematical Acceptance (`v3/rton/acceptance/final_035_math/`):**
  - `candidate_report.json:1-4` and `report_summary.json:1-14` record `contract: "RTON-toy.1.1"`, `final_acceptance: false`, `passed: true`, `source_stable: true`, `historical_raw_engine: "36/37, exit 1; not rewritten"`.
  - `run_exit.txt:1` exited `0`; `post_verification.json:1-10` verified 152 pre-hashes + 6 oracle hashes with zero drift and zero `__pycache__` under `v3/rton`.
  - `report_summary.json:8-313`: `280/280` preservation pre/post; `47/47` policy (`15` expected differences); `86` raw comparisons (`15` primitive, `32` execution, `39` network) with `raw_exit: 1` strictly explained by `malformed_plan_5` (`raw_policy_classification.passed: true`); `8/8` provenance networks; `9/9` callbacks; `18/18` quality adapter gates; `25/25` baseline partition/cap gates.
  - `independent_crosscheck.json:1-189`: analytic edge cases, tangency/parallel, partition fixture, baseline tangency/drift, adversarial vs independent, seeded 32 vs independent, latent vs partition, and `malformed_plan_5_exact` all `match: true`.
- **Engineering Regression (`v3/rton/acceptance/final_035_engineering/`):**
  - `DELIVERY.md:1-19`: Batch 03.5 engineering status is **`NO-GO`**.
  - `v3-combined.json:1-32`: `572 passed, 1 skipped in 13.06s` (subprocess `16.57s`, exit `0`, legacy parity gate skipped via `RTON_RUN_CANDIDATE_PARITY=0`).
  - `v2-regression.json:1-17`: `89 passed, 2 failed, 1 warning in 18.33s` (subprocess `20.85s`, exit `1`). Both failures (`test_idsse_oracle_detects_corruptions_and_cli_exits` and `test_cli_integrity_failure_nonzero`) fail at `v2/data/validate.py:218` (`_validate_output_path` rejecting `--basetemp` outside `ALLOWED_REPORT_DIRS`, `v2/data/validate.py:198-201`).
  - `preservation-gate.json:1-14`: exit `0`, 6 oracle + 274 protected hashes, zero drift.
  - `DELIVERY.md:10` & `large-skips.json:1-34`: full historical V2 preservation (5,451-entry manifest) was **not** located/reconstructed; 8 files `>20 MiB` were skipped without fresh hashes.
- **Frozen V3 Production & Adapter Entrypoints:**
  - `v3/rton/integration/certified_v1_1.py:10-15` -> `v3/rton/engine/contract_v1_1.py:69-114` -> `v3/rton/engine/sequence.py:77-164` & `v3/rton/engine/network_v1_1.py:7-55`.
  - `v3/rton/physics/certified_v1_1.py:13-22` -> `v3/rton/physics/primitives.py:85-126`.
  - `v3/rton/baselines/production_adapter.py:39-79` -> `v3/rton/baselines/comparator.py:85-126`.
  - `v3/rton/quality_gate/adapter.py:41-148, 581-865` -> `v3/rton/kinematics/quality.py:28-181, 901-1140`.

### 1.2 Observed V2 Data Contracts, Cache Metadata & Empirical Reports
- **Catalog & Capabilities (`v2/data/catalog.py:51-93`, `v2/contracts/tracking.py:55-140`, `v2/contracts/events.py:7-53`):**
  - `metrica_game_1`: `pitch_dimensions_assumed_or_documented='assumed_105x68_m'`, `official_checksum_verified=False`, `ball_z_m=False`, `ball_in_play=False`, `attack_direction='unknown'`, `roster_membership='unknown'`.
  - `DFL-MAT-J03WMX`: `pitch_dimensions_assumed_or_documented='provider_documented_105x68_m'`, `official_checksum_verified=False`, `ball_z_m=True`, `ball_in_play=True`, `attack_direction='unknown'`, `roster_membership='unknown'`.
  - `Match.frame()` (`v2/contracts/tracking.py:128-135`): `possession_team` is hardcoded `None`; `on_pitch` is `-1` (unknown) across all slots.
- **Full-Match Validation Audits (`v2/experiments/reports/v2_001b_r1/`):**
  - `idsse_full_match.json:89-120`: `145,967` frames (`25 Hz`), `40` roster players vs `22` observed on every frame (`observed_player_count_histogram: {"22": 145967}`), `on_pitch_unknown: 5,838,680 / 5,838,680`, `ball_in_play_counts: {"active": 85369, "inactive": 60598, "unknown": 0}`, `direction: "unknown"`, `out_of_bounds_observed: 89246`, `ignored_non_roster_framesets: 6` (L40).
  - `metrica_full_match.json:84-111`: `145,006` frames (`25 Hz`), `28` roster players, `observed_player_count_histogram: {"22": 145000, "23": 6}` (6 frames have 23 players observed), `on_pitch_unknown: 4,060,168 / 4,060,168`, `ball_valid: 88,251`, `ball_unknown: 56,755` (`missing_ball_frames`: 30,408 P1, 26,347 P2, L56, L78), `pitch_status: "assumed"`, `direction: "unknown"`, `out_of_bounds_observed: 32860`.
  - Cache metadata (`v2/runtime/cache/DFL-MAT-J03WMX_523ebca75648eeb7916e67b7/meta.json` and `metrica_game_1_2d3843d4af48fae40ecfc858/meta.json`) confirms `roster_status: "unknown"`, `direction_sources: []`, and `events` contain provider/CSV event rows without authoritative possession or direction metadata.
- **Prior Exploratory Research on These Exact Two Reused Matches:**
  - `V2-002A` (`v2/experiments/reports/v2_002a/descriptive_summary.json:48-60, 400-410`, `docs/v2/V2_002A.md:32-40`): `metrica_game_1` yielded `617 / 1,161` tracking-eligible anchors (`544` excluded: `low_prefix_coverage: 537`, `ball_invalid_at_anchor: 455`), **all `617` classified `eligible_tracking_only_context_unknown`**; `DFL-MAT-J03WMX` yielded `1,167 / 1,169` tracking-eligible (`690` `ball_in_play='active'`, `477` inactive).
  - `V2-002C` (`v2/experiments/reports/v2_002c/summary_002c.json:318-322`): on `DFL-MAT-J03WMX`, `477` inactive + `177` airborne ball anchors were excluded, leaving `513` evaluated ground-ball anchors.
  - `V2-002G` (`v2/experiments/reports/v2_002g/summary_002g.json:29-37, 139-147`) & `docs/v2/ANNOTATION_V0_1.md:3`: `EVALUATION_BLOCKED_NO_LABELS` (`0` human labels recorded).
  - `V2-002H` (`v2/experiments/reports/v2_002h/summary_002h.json`, `docs/v2/V2_002H.md:16-28`): Fixed `F1_constant_velocity` outperformed `F2_accel_limited_physics` and `F3_reactive_proximity` on ADE/FDE across all horizons (`0.4s`, `1.0s`, `2.0s`) and both matches. At `2.0s`, `F1_CV` median FDE was `1.7989 m` on Metrica (`617` windows) and `2.0924 m` on IDSSE active (`690` windows, max FDE `6.1308 m`).

### 1.3 What Cannot Be Established From Available Local Files
1. **R06-C Report:** No `R06-C` report file exists anywhere under `v3/`, `docs/`, or `v2/experiments/reports/`. Only `final_035_math/` and `final_035_engineering/` are present. Any claims, sign-offs, or caveats attributed to `R06-C` cannot be verified locally.
2. **Full Historical V2 Preservation:** Per `final_035_engineering/DELIVERY.md:10`, the 5,451-entry historical manifest was not located and 8 files `>20 MiB` were not re-hashed; full preservation cannot be established.
3. **Official Provider Checksums, Pitch Dimensions (Metrica), Authoritative Roster Membership, Attacking Direction, and Possession:** Unverified or absent (`catalog.py:63-88`, `tracking.py:132`).
4. **R07-B/C Moving Deliverables:** Excluded from dependency per instructions; cannot be reviewed until stabilized.
5. **Calibrated Trajectory Error Radii & Human Construct Validity:** `quality.py:1121-1125` (`calibrated_error_radius: None`), `ANNOTATION_V0_1.md:3` (`0` human labels).

---

## 2. Methodological & Engineering Challenges to the Proposed 20-Anchor Pilot

### 2.1 CRITICAL: Exact Capture/Hold-Induced Degeneracy Across Worlds under Fixed `ball_path`
In frozen `RTON-toy.1.1`:
- `sequence.py:78-84` requires every world to be exact rational, `complete=True`, `quality_ok=True`, and constant-velocity (single velocity per player across `[0, H]`).
- `sequence.py:91-96` enforces positive dwell `>= min_dwell > 0` on midhold (2-pass) and final hold (`h - previous >= d`), and `sequence.py:109-113` invokes `check_control` on every hold interval (`[0, release_0]`, `[receive_0, release_1]`, `[receive_last, H]`).
- `primitives.py:92-94` returns `INVALID` ("Ball does not equal holder throughout control") if `_position(ball, t) != _position(holder, t)` at any knot time in `[start, end]`, and `primitives.py:120-121` returns `INVALID` ("Reception centres differ") if `_position(ball, end) != _position(receiver, end)`.
- `sequence.py:145-152` evaluates the **exact same `plan['ball_path']`** across all `worlds`.

**Mathematical Consequence:** Two distinct affine (CV) player paths $x_w(t) = x_{w,0} + v_w t$ and $x_{w'}(t) = x_{w',0} + v_{w'} t$ with $(x_{w,0}, v_w) \neq (x_{w',0}, v_{w'})$ can coincide at **at most one time instant $t^*$**, and can **never** coincide on any closed interval of positive length `min_dwell > 0`. Therefore:
1. If the 9 worlds perturb the initial position or CV velocity of the initial holder (when `release_0 > 0`), mid-receiver, or final receiver, **at most 1 of the 9 worlds can satisfy `ball == holder` over the positive-duration holds**!
2. The other `>= 8` worlds are **algebraically guaranteed to fail with `INVALID`** ("Ball does not equal holder throughout control" or "Reception centres differ"), regardless of opponent positions!
3. Consequently, **`R` (all-worlds validity) is algebraically forced to `INVALID`**, and **`E` (exists-a-world validity) degenerates to single-world nominal evaluation** (or all-`INVALID` if `ball_path` does not match any of the 9 worlds!).
4. Unless the supervisor explicitly resolves whether `ball_path` coupling vs world-perturbation scope is constrained (e.g., perturbing only non-pass-actor opponents, or admitting only fixed-actor subfamilies—note that any per-world `ball_path` change violates `sequence.py` fixed-plan schema), running 64 plans × 9 CV-perturbed worlds will measure **synthetic equality-constraint rejection rather than tactical pass-lane feasibility**.

### 2.2 CV Assumptions vs Real Motion Across Horizons (0.4 s, 1.0 s, 2.0 s)
- `sequence.py:83` rejects piecewise/curved paths as `UNKNOWN`.
- V2-002H empirical evidence (`summary_002h.json`, `V2_002H.md:20-27`) demonstrates that CV extrapolation (`F1_constant_velocity`) accrues median FDE of `0.0977 m` (0.4 s), `0.5128 m` (1.0 s), `1.7989 m` (2.0 s) on Metrica, and `0.1413 m` (0.4 s), `0.6344 m` (1.0 s), `2.0924 m` (2.0 s) on IDSSE active (max FDE `6.1308 m` at 2.0 s).
- Over `2.0 s`, real players routinely brake, turn, or sprint; RTON's exact point-centre reception + fixed-CV-across-horizon assumption breaks physically long before `2.0 s`.

### 2.3 Candidate Selection Fairness vs Stationary / CV Baselines
Two distinct baseline comparisons must not be conflated:
1. **RTON Relaxation Baseline (`baselines/production_adapter.py:39-72`, `comparator.py:85-126`):** `compare_production` evaluates Block 0 (`initial hold + flight 0 + full midhold`) and Block 1 (`flight 1 + final hold`) on the same plans and worlds. However:
   - `block_check` calls `production.evaluate_execution` **twice per 2-pass plan-world pair** (`production_adapter.py:55-61`), whereas `evaluate_network` calls `evaluate_execution` once (`sequence.py:151`).
   - Under `max_pair_checks` vs `max_block_checks`, 1-pass and 2-pass plans consume different block counts (`1` vs `2` blocks/pair), and `compare_production` omits `first_action_bounds` (`comparator.py:91`).
   - At `H = 0.4 s`, 2-pass plans are structurally squeezed or infeasible if `2 * min_dwell` leaves insufficient flight time (`sequence.py:92-96`), altering the 1-pass vs 2-pass mix relative to `H = 1.0 s, 2.0 s`.
2. **Trajectory-Forecasting Baselines (`F0_stationary`, `F1_constant_velocity` in `v2/research/forecasting_baselines.py:188-197`):**
   - If the 9 worlds are centered on `F1_CV` (while `V2-002H` already showed `F1_CV` beats `F0`, `F2`, `F3` on both reused matches), any candidate-plan generator anchored to `F1_CV` endpoints enjoys circular alignment with the nominal world, while `F0_stationary` is an artificial strawman on moving players.

### 2.4 Context / Possession Unknown & Full-Roster Mismatch
- `v3/rton/engine/sequence.py:80` and `v3/rton/quality_gate/adapter.py:624` enforce `set(world['player_paths']) == set(roster)` and `obs_valid_ids == set(clean_roster.keys())` with all prefix frames valid (`quality.py:918-921`).
- In `v2/experiments/reports/v2_001b_r1/`: IDSSE has `40` roster slots with `22` observed per frame (`18` unobserved every frame); Metrica has `28` roster slots with `22` observed on `145,000` frames and `23` observed on `6` frames (`metrica_full_match.json:85,103-104`). `on_pitch` is `100%` unknown in both matches.
- Passing the match-level roster (`28` or `40` slots) to `admit_toy_world` yields **0% admission** (`GATE_REASON_IDENTITY_MISMATCH` / `REASON_MISSING_PLAYER_OBSERVATION`). Subsetting per anchor to the `22` observed players at $t_0$ requires an explicit, pre-registered active-roster rule (and explicit rejection of 23-player frames).
- **Empty Strict Context Cohort:** On `metrica_game_1`, `ball_in_play` does not exist (`catalog.py:67`), yielding **`0 / 617`** strict active-play anchors (`v2_002a/descriptive_summary.json:51-52`). Even on `DFL-MAT-J03WMX` (`690` `ball_in_play='active'`), `attack_direction` and `possession_team` remain unknown (`tracking.py:128-132`). Thus, Metrica's strict context-confirmed cohort is **empty (`0`)** and must be reported honestly as `0`, never backfilled with `context_unknown`.

### 2.5 Finite Scenarios, Non-Calibrated Uncertainty & Cap-Induced Bias
- `quality.py:1121-1125` explicitly states `"calibrated_error_radius": None` and `"no conformal calibration performed"`. Nine finite worlds are **assumption scenarios**, not confidence sets.
- Under `max_pair_checks` or `max_block_checks` caps, unreached pairs become `UNKNOWN` (`sequence.py:148-150`, `comparator.py:115-116`) in deterministic plan-major/world-minor order (`comparator.py:107-109`), biasing plan rankings if `UNKNOWN` is dropped or ignored.

### 2.6 Sampling Bias, Short Horizon, Non-Adaptive Plan & Unobservable Counterfactuals
- **Quality-Gate Survivorship Bias:** `V2-002A` already excluded `46.9%` (`544/1161`) of Metrica nominal anchors (`descriptive_summary.json:50-60`). Requiring `QualityConfig` (`min_samples=5` in `0.28 s`, no `>15 m/s` step, zero missing player samples in prefix, `quality.py:157-162, 918-921`) further concentrates admitted anchors on slow, unoccluded, stationary/build-up intervals.
- **Short Horizons & Non-Adaptive Plans:** Real opponents react to ball release; fixed `[0, H]` paths ignore dynamic defensive closing and teammate movement.
- **Unchosen Counterfactuals Are Unobservable:** Tracking data only observes the realized event sequence; whether an unchosen candidate pass *would* have succeeded cannot be ground-truthed from observational coordinates.
- **Reused-Match Overfitting & Hierarchical Clustering:** Both `metrica_game_1` and `DFL-MAT-J03WMX` were heavily explored across `V2-001`..`V2-003P` and `V2-002A`..`V2-002H`. The `34,560` slots (`20 × 64 × 9 × 3`) are nested inside **only 20 anchors across 2 matches**—treating `34,560` as an independent sample size $N$ is statistically invalid.

---

## 3. Operational Ceilings, Hard Stop, Reserve Handling & Provenance Freeze

### 3.1 Review of Proposed Operational Ceilings
- **Dimensions:** `2` matches × `10` anchors = `20` anchors; `64` plans × `9` worlds × `3` horizons (`0.4 s`, `1.0 s`, `2.0 s`) = `1,728` pairs/anchor (`34,560` pairs total/method).
- **Compute Risk (`Fraction` Cost Multiplier):** Each 2-pass `evaluate_execution` runs `3` `check_control` + `2` `check_flight` across `11` opponents (`55` exact piecewise-quadratic `Fraction` minimizations in `primitives.py:49-61`), totaling `~95,040` minimizations/anchor (`~1.90M` across 20 anchors) for `evaluate_network`, plus **`2x` calls** (`110` minimizations/pair) inside `compare_production` (`production_adapter.py:55-61`). On `1` Python worker, `60 s/anchor` is tight if paths have many knots or large rational denominators; `30 min` total (`20 × 60s = 20 min` nominal) leaves only `10 min` overhead for I/O, world generation, and serialization.
- **Memory Ceiling (`2 GiB` RSS):** `V2-002A` used `668.6 MiB` (`descriptive_summary.json:25`) and `V2-002H` used `529.4 MiB` (`summary_002h.json:8`). Loading one match at a time, releasing arrays before the second match, and streaming per-anchor results to disk (without retaining full `evidence['checks']` dicts for all `34,560` pairs in RAM) is mandatory to stay safely below `2 GiB`.

### 3.2 Hard-Stop & No-Auto-Retry Policy
- **No Auto-Retries:** Any anchor or run failure must halt or record the failure state deterministically—zero silent retries that mask non-determinism or bias timing.
- **Hard-Stop Triggers (Immediate Process Abort, Non-Zero Exit):**
  1. Peak process RSS exceeds `2 GiB` (`2,147,483,648 B`).
  2. Total wall-clock elapsed exceeds `30 min` (`1,800 s`).
  3. Any pre/post raw-source or frozen-V3-module SHA-256 hash mismatch.
  4. Any causal future-leakage canary failure or `certified_trajectory=True` promotion from float diagnostics.
  5. Single-anchor wall-clock exceeds `60 s` (aborts anchor cleanly; records `TIMED_OUT` in anchor ledger).

### 3.3 Deterministic Reserve Handling (Seed 3504)
- **Ranking Formula:** Freeze deterministic ranking over all eligible nominal frames using `SHA256(f"{seed}|{match_id}|{period}|{frame_id}")` (with `seed = 3504`, explicit UTF-8 ASCII formatting, and unambiguous `frame_id` definition—source frame ID vs canonical index must be locked before run).
- **Pre-Run vs Mid-Run Separation:**
  - **Pre-Execution Eligibility Screening:** Quality-gate admission (`admit_toy_world`) uses only the causal prefix (`<= anchor_time_s`). If a candidate anchor fails quality-gate admission, it is logged as `REJECTED_QUALITY` in the selection ledger and the next Seed-3504-ranked anchor is screened until `10` admitted anchors (or cohort exhaustion) are locked into the **frozen pre-run anchor manifest** before any plan/world evaluation begins.
  - **Mid-Execution Timeouts (`>60 s/anchor`):** Do **NOT** silently backfill timed-out anchors from a reserve list to manufacture a clean `10/10` table. Record timed-out anchors as `TIMED_OUT` in the primary `10`-anchor denominator; if an optional pre-allocated reserve queue (e.g., slots `11..13`) is authorized by the supervisor, reserve draws must be reported in a separate `supplemental_with_reserves` table alongside the unadjusted primary denominator (`N_completed / 10`).

### 3.4 Frozen Manifest & Provenance Requirements
Every pilot execution artifact bundle must record:
- `git HEAD` SHA-1 and dirty status delta; `python -B` and `-p no:cacheprovider` flags.
- Pre-run and post-run SHA-256 of raw data files (`DFL_*`, `Sample_Game_1_*`), all frozen `v3/rton/**` modules, pilot configuration JSON, and frozen 20-anchor manifest.
- Per-anchor wall-clock `s`, peak RSS `bytes`, `pairs_checked`, `blocks_attempted`, and explicit termination status (`OK | REJECTED_QUALITY | EMPTY_STRICT_COHORT | TIMED_OUT | ABORTED_BUDGET`).

---

## 4. Staged Experiment Design (Post-Pilot Roadmap)

| Stage | Corpus & Splits | Primary Objective | Gate to Advance |
| :--- | :--- | :--- | :--- |
| **Stage 0: Prep & Descriptive Pilot (Current / Next if Authorized)** | `metrica_game_1` (dev), `DFL-MAT-J03WMX` (locked descriptive transfer; both previously used) | Engineering verification, denominator/cap audit, falsification checks `F1–F8`, exploratory motion forecast vs `F0`/`F1_CV`. | All falsification checks pass; zero future leakage; `R07-B/C` gate checklist green; supervisor resolves Section 5 contradictions. |
| **Stage 1: Unseen Multi-Match Corpus & Calibration Split** | **`10+` new unseen matches** (e.g., remaining 6 IDSSE optical matches + external matches with verified checksums, pitch metadata, `ball_in_play`, and direction), **grouped disjointly by `match_id` / `match_group`** into **Train / Dev / Calibration / Locked Test**. | Out-of-sample motion forecast evaluation; conformal/empirical calibration of trajectory error radii strictly on **Calibration** split (never Dev or Test). | Verified source checksums; zero match/team-session overlap across splits; calibration coverage measured on Calibration before Test unlock. |
| **Stage 2: Blinded Human Annotation & Construct Validity** | Unlabeled exposure tasks sampled outcome-blindly (`AnnotationTask` in `v2/contracts/labels.py`) from Stage 1 splits. | Measure construct validity and tactical pass-option / defensive-breakdown agreement. | Two blinded qualified analysts + blinded third adjudicator (`ANNOTATION_V0_1.md:36-43`); preserve `ambiguous` and `tracking_invalid`; achieve `cohens_kappa >= 0.60` and `median_onset_diff_s <= 1.0 s`. **Never use chosen-pass completion or later shot/goal as ground truth.** |
| **Stage 3: Locked Test & Prospective Confirmation** | Frozen Stage 1 **Locked Test** matches (single-shot evaluation). | Confirmatory descriptive uncertainty & out-of-sample forecast/construct reporting. | Pre-registered protocol locked prior to Test access; no post-hoc threshold tuning. |

**Annotation Task Design Principle (Anti-Outcome-Bias):** Reviewers inspect a fixed causal past window (`5.0 s`) + bounded short structural continuation (`<= 2.0 s`, with shots/goals/possession outcomes hidden) and judge defensive structural vulnerability / viable immediate passing lanes as tactical options—explicitly **not** whether the ball carrier happened to choose or complete a specific pass in raw event logs (avoiding chosen-action conditioning and unchosen-counterfactual fallacy).

---

## 5. Contradictions Requiring Supervisor Decision (No New Feature Scope)

1. **Fixed `ball_path` vs Multi-World Perturbations (`sequence.py:91-96`, `primitives.py:92,120`):** Under frozen `RTON-toy.1.1`, holding `ball == holder` over positive `min_dwell` forces `>= 8/9` worlds to `INVALID` whenever pass actors' positions/velocities vary across the 9 worlds. **Decision needed:** Should the 9 worlds keep pass actors fixed (varying only opponents) for fixed-plan evaluation, or accept single-world `ball`-lock degeneracy and report it directly as an empirical limitation?
2. **Full Roster vs 22 Observed Players (`sequence.py:80`, `adapter.py:624`, `v2_001b_r1/*.json`):** IDSSE has 40 roster slots (22 observed) and Metrica has 28 (22 observed, 6 frames with 23), with `on_pitch` 100% unknown. **Decision needed:** Approve a deterministic per-anchor active-22 roster projection rule (and reject 23-player frames), or leave full-roster strictness untouched (yielding 0% admission)?
3. **Strict Context-Confirmed Cohort Definition:** Metrica lacks `ball_in_play` (`0/617` active), and both matches lack `attack_direction` and `possession_team`. **Decision needed:** Confirm that Metrica's strict context cohort is explicitly `0` (empty) and specify whether IDSSE `ball_in_play == active` suffices for "strict context confirmed" or if both matches have empty strict cohorts due to unknown direction/possession.
4. **Denominator & Budget Parity (`evaluate_network` vs `compare_production` at `H = 0.4 s, 1.0 s, 2.0 s`):** `compare_production` uses 2 `evaluate_execution` calls per 2-pass pair (`production_adapter.py:55-61`), and `min_dwell` constrains 2-pass feasibility at `H = 0.4 s`. **Decision needed:** Lock exact `min_dwell`, `contact_radius`, `capture_speed_limit`, and whether `max_pair_checks` applies identically per method while `max_block_checks` is set `>= 2 * max_pair_checks` (or matched separately).
5. **Batch 03.5 Engineering `NO-GO` & Missing R06-C:** `final_035_engineering/DELIVERY.md:1` is `NO-GO` (2 V2 allowlist test failures + unlocated 5,451-entry manifest) and no `R06-C` report exists locally. **Decision needed:** Confirm whether limited pilot authorization can proceed on frozen `certified_v1_1` despite `final_035_engineering` `NO-GO` and missing `R06-C`.
6. **Seed 3504 Key Encoding & Timeout Reserve Rule:** Lock exact frame key (`source_frame_id` vs canonical index) in `SHA256(seed|match|period|frame)` and confirm zero silent replacement of `>60 s` timed-out anchors.

---

## 6. Minimal Pilot Implementation Work Split (3–4 Threads Post-Approval)

*Precondition: Supervisor reconciles Section 5 decisions and issues explicit authorization. No real match execution or data acquisition in this batch.*

- **Thread P1 — Anchor Sampler, Active-Roster Projection & Quality-Gate Bridge (`v3/rton/empirical_prep/anchors/`):**
  - Implements deterministic Seed 3504 `SHA256(seed|match|period|frame)` ranking, causal prefix slicing, active-roster projection (if approved), `admit_toy_world` calls, empty-strict-cohort reporting, and frozen 20-anchor manifest JSON.
- **Thread P2 — Scenario World & Candidate Plan Generator (`v3/rton/empirical_prep/scenarios/`):**
  - Implements deterministic 9-world CV perturbations (honoring supervisor resolution on Section 5.1) and 64 outcome-blind candidate plans per `(anchor, horizon)` without shot/event/future conditioning, plus `F0`/`F1_CV` observed-motion forecast baseline comparison.
- **Thread P3 — Bounded Pilot Runner, Falsification Harness & Telemetry (`v3/rton/empirical_prep/runner/`):**
  - Executes `integration.certified_v1_1.evaluate_network` and `baselines.production_adapter.compare_production` under strict matched budgets, enforces `1` worker / `2 GiB` RSS / `60 s` anchor / `30 min` total hard-stop guards, runs falsification checks `F1–F8`, and writes provenance + `METRIC_SCHEMA.json`-compliant summaries.
- **Thread P4 — Independent Verification & Claim-Gate Audit (`v3/rton/empirical_prep/review/`):**
  - Runs `R07_BC_GATE_CHECKLIST.md` + post-pilot falsification audit, verifies zero hash drift, zero future leakage, and enforces `CLAIM_LEDGER.md` boundaries before any results are surfaced.
