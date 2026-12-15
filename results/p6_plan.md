# P6 pre-registration: does defensive-structure breakdown predict danger?

**Status: frozen before any outcome is computed or joined.** This file and `results/p6_frozen_config.json` are committed before the P6 outcome code exists and before any P6 feature, option set or label is computed on an evaluation match. The git commit order is the proof:

1. this plan and the frozen P6 config;
2. the code and tests;
3. the results (`results/p6_experiment.md`) and the hand-written interpretation (`results/p6_review.md`).

`experiments/p6_breakdowns/run.py` refuses to run unless this file, `results/p6_frozen_config.json` and `results/p3b_frozen_config.json` are all committed and unchanged in git. Any change after this commit is listed under "Deviations" in `results/p6_review.md`, with its reason.

"An increment was not established" is an acceptable answer, and it will be reported plainly.

## Research question

TEMPO's original "domino" idea, made testable: **does the state of the defending team's structure, and its deterioration over the last 1–2 s, predict that the attacking team reaches danger in the next 10 s, beyond ball location and standard pitch control?**

## What the P3b and P5 reviews required, and how P6 answers them

| lesson | P6 design |
| --- | --- |
| P3b (a), P5 MEDIUM: moments located retrospectively from later ball motion | Moments are a **fixed 1 s time grid**. Whether a grid row is used depends only on tracking rows at or before it. |
| P3b (b), P2: eligibility shaped by outcome-related provider labels | **No event field is read for selection.** Possession comes from tracking only. |
| P5 HIGH (1): lagged option sets anchored on the eventual passer | Each lag's option set is anchored on **the ball holder at that lag**, under the same causal rule. |
| P5 HIGH (2): only moments just before a pass | **Whole-possession sampling:** any moment with an attacking-team holder, whatever happens next. |
| P3b (c): no lower bound on the outcome time | Every outcome uses the half-open window `(t, t + h]` (strict lower bound). |
| P5: elapsed worker time labelled CPU | Runtime is reported as elapsed worker wall time. |
| P5: scope overstated | Decision wording is fixed below; secondary results are descriptive. |

## Matches

- **Development match:** `metrica_game_1`. Used only for the outcome-free, event-free calibration of the possession dwell and the displacement threshold X, and for the runtime profile. It never enters a fit or a test.
- **Evaluation matches (9),** in this order (the index is the sampling stratum seed): `metrica_game_2`, `metrica_game_3`, `DFL-MAT-J03WMX`, `J03WN1`, `J03WOH`, `J03WOY`, `J03WPY`, `J03WQQ`, `J03WR9`.
- Tracking is the P3 cache (`experiments/p3_pass_robustness/extract.py`), 25 Hz, with backward-difference velocities.

## What was looked at before this commit (outcome-free)

- The P3b and P5 plans, reviews, reports and code; `src/tempo/tactical/possession.py`; `v2/features/structure.py`.
- **Code drafted before this commit**, outcome-free and event-free: `inplay.py`, `possession.py`, `structure.py`, `moments.py`, `features.py`, `optionrun.py`, `calibrate.py` in `experiments/p6_breakdowns/`. It is committed after this plan. No outcome code existed before this commit.
- **Game 1 calibration** (`python -m experiments.p6_breakdowns.calibrate`), recorded in `results/p6_frozen_config.json`: the dwell grid, the flicker rates, the possession-state shares and the displacement quantiles.
- **Runtime profile on Game 1 only.** 2 × 32 random eligible Game 1 moments (seeds 1 and 2), all their option sets (141 evaluations, 2.2 per moment), 16 worker processes. The first profile overlapped another job; the second (uncontended) took 3.27 s of wall time per evaluation (worker mean 45.9 s elapsed). Labels were not tabulated.
- **Evaluation matches:** the IDSSE BallStatus flag was extracted for the 7 IDSSE matches (it is a tracking-feed attribute). On `DFL-MAT-J03WMX` only, the grid and eligibility **counts** were printed once to check the IDSSE path runs (3,420 grid moments, 1,657 eligible; exclusions: loose 1,643, unknown 51, contested 43, ball in box 26), and the derived attack directions were checked against P2. No feature, option set, outcome or event was read on any evaluation match.

## Moments

### In play (tracking only)

A row is **in play** if the ball is tracked, lies inside the pitch (±1 m) and, for IDSSE, the positions file's `BallStatus` flag is 1. Metrica's feed has no status flag; there the ball is blank while dead, so "tracked" stands in for it.

### Possession at t (causal, tracking only)

Code: `experiments/p6_breakdowns/possession.py`. The V1 `CausalPossessionStateMachine` was not wrapped: it lets exact events override tracking, uses a time-to-intercept tie rule and V1 frame types, and does not implement the registered 1.5 m rule. P6 re-implements only that rule, causally.

- **Raw state of row i** (reads row i only):
  - `dead` if the row is not in play;
  - otherwise, with p the tracked player nearest the ball at distance d_p:
    - `loose` if d_p > 1.5 m;
    - `contested` if the nearest opponent q of p is also within 1.5 m and d_q − d_p ≤ 0.5 m;
    - otherwise p is the raw holder.
- **Committed state (hysteresis):** a raw value different from the committed one is adopted only after it has been the raw value on every row for at least the **dwell** (0.32 s, below). `dead` is adopted at once. The state resets to `unknown` at each period start. The committed state at row i reads rows ≤ i only.
- **Holder at t:** the committed state at t when it is a player; the **attacking team** is the holder's team, the **defending team** the other one.

**Calibration (Game 1, outcome-free and event-free; frozen).**
- Control radius 1.5 m and tie margin 0.5 m are fixed.
- Dwell: the smallest value in {0.12, 0.20, 0.32, 0.48, 0.64} s for which at most 5% of team-possession changes revert to the previous team within 1.0 s.
- Result: **dwell = 0.32 s** (4.9% reverted; 225 team changes). Shares of in-play rows on Game 1 at that dwell: held 57.1%, contested 1.5%, loose 39.2%.

### Attack direction

Per period and team, from the team centroids on the first period row (within the first 250 rows) with at least 7 tracked players per team: the team with the lower mean x attacks left to right. This is P2's centroid rule, applied to tracking at the period start only.

### Grid and eligibility (outcome-blind)

- **Grid:** every 1.0 s from the first row of each period; grid time g uses the last row with time ≤ g, if within 0.1 s. Only in-play rows enter.
- **Eligibility**, checked in this order, each moment counted at the first failing check, per match:
  1. `contested`: the committed state is contested;
  2. `loose`: the committed state is loose;
  3. `unknown`: possession not yet settled (period start, or within the dwell after a restart);
  4. `ball_in_box`: the ball is in the opponent's penalty area (attacking coordinates x ≥ L − 16.5 m and |y − W/2| ≤ 20.16 m);
  5. `direction_unknown`;
  6. `lag_row_missing`: no row of the same period within 0.1 s of t − 1 s or t − 2 s;
  7. `no_teammates`: the holder has no tracked teammate at t;
  8. `structure_unavailable`: fewer than 6 tracked defending outfield players at t, t − 1 s or t − 2 s.
- The **contested-moment rate** (contested / grid moments) and the loose rate are reported per match.

### Sample (pre-registered, outcome-blind)

- **Strata:** the ball's pitch third at t in attacking coordinates (defensive x < L/3, middle, attacking x ≥ 2L/3).
- **N = 400 eligible moments per evaluation match**, allocated proportionally to the strata sizes (largest remainder), and a simple random sample within each stratum: `numpy.random.default_rng((20261215, i, s)).choice(n_stratum, k, replace=False)`, where i is the match index above and s the stratum index (defensive 0, middle 1, attacking 2). All of a match's eligible moments are used if there are 400 or fewer.
- The sample is drawn after eligibility and before any outcome exists.
- **Compute projection.** Option sets are needed at t and at each lag with an attacking-team holder: 2.2 per moment on Game 1. 9 × 400 = 3,600 moments → about 7,900 evaluations × 3.27 s ≈ **7.2 h** of wall time on 16 workers (≤ 8 h). If the run is slower, it continues; there is no fallback.
- **Resumable:** option sets are appended per chunk to `TEMPO_DATA_DIR/cache/p6/p6_options_eval_<settings>_<match>.jsonl`; a rerun skips any (moment, lag) cached with the same row and holder. The run is launched detached.

## Features (tracking rows at or before t only; no event field)

Coordinates are the attacking team's. Velocities are P3b's 0.2 s backward differences (0 where invalid). The goalkeeper of the defending team is, at each row, its tracked player with the largest attacking x (P5's rule); the others are the **outfield defenders**.

### B: baseline (12 features)

| feature | definition |
| --- | --- |
| `ball_x_att_m` | ball x |
| `ball_y_dev_m` | \|ball y − W/2\| (the effect of y is symmetric, so its distance from the centre line is used) |
| `ball_goal_dist_m`, `ball_goal_angle_rad` | distance to the goal centre, and the absolute angle between the ball-to-goal line and the pitch's long axis |
| `ball_speed_mps`, `holder_speed_mps` | speeds |
| `pc_box_share`, `pc_z14_share` | attacking-team pitch control averaged over a 2 m grid covering the opponent's penalty area, and zone 14 (x ∈ [2L/3, 5L/6], y ∈ [W/3, 2W/3]). The model is the repository's fastest-arrival logistic pitch control (`src/tempo/analytics/pitch_control.py`, Spearman-inspired), as used by P3b. |
| `n_def_goalside` | outfield defenders with attacking x greater than the ball's |
| `def_line_height_m` | L − the largest attacking x of the outfield defenders |
| `nearest_def_m`, `nearest_def_closing_mps` | distance from the holder to the nearest defender and that defender's closing speed (P5's `pressure_at`) |

### D: defensive structure, TEMPO's domino idea (18 features)

Static, for the defending team at row t:

| feature | definition |
| --- | --- |
| `backline_max_gap_m` | the back line is the 4 outfield defenders with the largest attacking x; the largest lateral gap between y-adjacent back-line players |
| `backline_depth_m` | max − min attacking x within the back line |
| `def_hull_m2` | convex-hull area of the outfield defenders |
| `def_length_m` | vertical compactness: max − min attacking x of the outfield defenders |
| `def_width_m` | horizontal compactness: max − min y of the outfield defenders |
| `n_def_displaced` | outfield defenders more than **X = 13.0 m** from their own mean position over [t − 10 s, t] (same period; a player tracked on fewer than half the rows of that window is not counted) |

**X** was fixed outcome-free on Game 1: the 80th percentile (12.93 m) of that distance over every outfield defender at every eligible Game 1 grid moment, rounded to the nearest 0.5 m.

Deterioration: for each of the six, `<f>_d1s = f(t) − f(t − 1 s)` and `<f>_d2s = f(t) − f(t − 2 s)`, each computed for the defending team at that row with the same rules (its own goalkeeper, back line and rolling window).

### R: RTON options, ball-holder anchored (14 features)

- The option set at a row is P3b's `optionrun.option_set` on the one-row snapshot of that row, under the frozen P3b configuration (`results/p3b_frozen_config.json`: contact 7/4 m, capture 12 m/s, shifts ±1 m and ±1 m/s), with **no recalibration**. Every tracked teammate of the holder is an option. Unknown labels and teammates closer than 1 m are not counted (P3b rule).
- **Anchoring:** at t, t − 1 s and t − 2 s, the origin is **the holder committed at that row** under the causal rule.
- Static at t: `n_safe` (robust), `n_risky` (fragile), `n_closed`, `n_safe_fwd` (robust and ahead of the holder).
- Deltas: `<count>_d1s`, `<count>_d2s` = count(t) − count(lag), for the four counts.
- **A lag without an attacking-team holder** (loose, contested, dead, unknown, or a defender holding) has no option set: its deltas are 0 and the availability flag `r_avail_1s` / `r_avail_2s` is 0 (1 otherwise). The flags are part of R.

## Outcomes (joined only after every feature exists)

Code: `experiments/p6_breakdowns/outcomes.py`, the only P6 module that reads rows after t or any event field. τ = t(row t); every window is `(τ, τ + h]`, using rows of the same period.

- **Defending-team holder row:** a row whose committed possession state is a player of the defending team (same causal rule).
- **`box_entry_10s` (primary):** E is the first row in `(τ, τ + 10 s]` that is in play with the ball inside the opponent's penalty area; H is the first defending-team holder row in that window. `box_entry_10s = 1` iff E exists and either H does not exist or E comes before H. Tracking only.
- **`regain_5s` (secondary, the pressing redesign):** 1 iff a defending-team holder row exists in `(τ, τ + 5 s]`. Tracking only.
- **`shot_10s` (secondary):** 1 iff an attacking-team shot event (IDSSE `ShotAtGoal`, Metrica type `SHOT`) has clock time in `(τ, τ + 10 s]` and the same period. The event clock is the P2 frame clock plus the P3b outcome-blind period offset, as in P3b and P5. **Caveat:** IDSSE event times carry about ±1 s of clock noise; Metrica events are frame-stamped. Events without a synced row are dropped and counted.
- **Period-end censoring:** if τ + h is after the period's last tracking row, the moment is excluded from that outcome **whatever happened** and counted (`period_end`). Each outcome counts its own exclusions.

## Models

- Leave one match out over the 9 evaluation matches; logistic regression (L2, C = 1, lbfgs, max_iter 2000), every feature standardised on the training folds only (P3b `evaluate.make_model` and `lomo_predict`). Game 1 never enters a fit or a test.

| model | features |
| --- | --- |
| **B** | B (12) |
| **BD** | B + D (30) |
| **BDR** | B + D + R (44) |
| BDs (descriptive) | B + the 6 static D features |
| BRs (pressing) | B + the 4 static R counts |
| BR (pressing) | B + R (static, Δ and availability flags) |

## Decision

- **Primary contrast: BD − B** in per-moment log-loss of `box_entry_10s`. The statistic is the moment-weighted mean of the per-match mean differences (P3 `cv.bootstrap_ci`).
- **95% CI:** match-level percentile bootstrap over the 9 held-out matches, 2,000 resamples, `numpy.random.default_rng(20261213)`.
- **Decision rule (exact wording):**
  - whole CI below 0 → "**the defensive-structure features add value under this design**";
  - otherwise → "**an increment was not established**".
  - No other contrast can change the decision.
- **Secondary contrasts (descriptive, same bootstrap, same wording but never a decision):**
  - BDR − BD on `box_entry_10s`;
  - on `regain_5s`: BR − B, and BR − BRs (does the Δ of the holder's options add to the static options?).
- **Also reported (descriptive):**
  - log-loss (primary), Brier, ROC-AUC and ECE (10 equal-width bins), per held-out match and pooled, for every model and outcome;
  - BD − BDs on `box_entry_10s` (do the deterioration features add to the static structure?);
  - BD − B on `shot_10s` and `regain_5s`;
  - BD − B on the 7 IDSSE matches only and on the 2 Metrica matches only (two matches cannot give an informative interval);
  - **robustness subset:** ball tracked and the holder within 1 m of it at t; B and BD refitted on the subset, BD − B reported;
  - BD coefficients fitted on all 9 matches;
  - counts: grid moments, exclusions, contested and loose rates, sampled and analysed moments, positives, and the R lag availability.

## Descriptive mechanism (pre-registered; association only)

**Question.** In the 3 s before box entries, do the back-line gap and the compactness deteriorate more than in matched non-entries from the same third?

- **Units:** analysed moments with a `box_entry_10s` label.
  - **Entries** (`box_entry_10s = 1`): reference time τ_r = time of the entry row E.
  - **Non-entries** (`box_entry_10s = 0`): τ_r = τ + δ̃, where δ̃ is the median of (t(E) − τ) over the entries of the same match and third (or, if there are none, over all entries of that third).
- **Response:** Δf = f(row nearest τ_r) − f(row nearest τ_r − 3 s), same period, each row within 0.1 s, for f in `backline_max_gap_m`, `def_length_m` and `def_width_m` (registered) and `def_hull_m2` (descriptive). Units whose rows are missing or whose structure is unavailable are dropped and counted.
- **Model:** OLS, Δf ~ 1 + entry + third indicators (middle, attacking; defensive is the reference). The coefficient on `entry` is the third-adjusted mean difference.
- **95% CI:** match-clustered bootstrap: the 9 matches are resampled with replacement, all their units taken, the OLS refitted; 2,000 resamples, `default_rng(20261213)`, percentile interval.
- **Reading:** a CI entirely above 0 is reported as "**before box entries the <feature> increased more than in matched non-entries (association)**". Increases mean a wider gap or a less compact block. It is not a causal effect. The comparison reads future rows by design and is confounded by where the ball is at τ_r.

## Leakage and correctness tests (written before results are read)

In `experiments/p6_breakdowns/tests/`:

1. **Causal possession:** mutating every row after i leaves the committed states at rows ≤ i unchanged; hysteresis, dwell, `dead` reset, contested and loose cases on synthetic rows.
2. **Outcome-blind sampling:** the moment selection, eligibility and sample are identical after mutating all rows after each moment's t (eligibility) and after mutating every event field; no outcome column is reachable from the moment objects or the sampled table before the join.
3. **Feature leakage:** after mutating every tracking row after t (positions, validity, velocities, ball status) and every event field, all B, D and R features are bitwise identical.
4. **Outcomes:** strict bounds (an entry exactly at τ does not count; at τ + ε it counts; at exactly τ + h it counts; after τ + h it does not); possession-maintained logic (a defending holder before the entry gives 0, after it gives 1); `regain_5s`; `shot_10s` team, period and window; period-end censoring.
5. **LOMO integrity:** every evaluation match held out once, train and test never share a match, Game 1 in neither.
6. **Bootstrap:** deterministic with the fixed seed, moment-weighted estimate, the decision follows the sign of `hi` with the exact wording.
7. **Freeze check:** the run refuses if the plan or either frozen config is untracked or differs from HEAD.
8. **Injected leaks:** at least 3 deliberate leaks (a feature that reads a row after t; possession that looks ahead; an outcome window without a strict lower bound) are injected by hand, and the tests above are confirmed to catch each. The injections are recorded in `results/p6_tests.md` and are not committed in the code.

## Reproduce

```bash
python -B -X utf8 -m experiments.p6_breakdowns.calibrate     # Game 1 only; reproduces results/p6_frozen_config.json
python -B -X utf8 -m experiments.p6_breakdowns.run           # resumable; requires the plan and configs committed
python -B -X utf8 -m pytest experiments/p6_breakdowns/tests -q -p no:cacheprovider
```
