# P3 pre-registration: does the RTON pass label predict completion?

**Status: frozen before any outcome-vs-label computation.** This file is committed before the experiment computes any metric that involves pass outcomes. The git commit order is the proof. Changes after this commit are listed under "Deviations" in `results/p3_experiment.md`, with reasons.

## Question

At the release frame of a pass, the RTON engine (`v3/rton`, used read-only as a library) labels the chosen pass option:

- **robust:** feasible in all modelled opponent responses;
- **fragile:** feasible in some, but not all;
- **closed:** feasible in none.

Does that label predict completion beyond standard baselines? "No evidence of added value" is an acceptable answer.

## What was looked at before this commit (outcome-free)

All of the following was inspected before this plan was frozen. None of it involves an outcome:

- the data and pass tables;
- the snap rule's behaviour (below);
- RTON runtime per pass;
- the RTON label of 20 Game 1 passes under the default RTON settings, used for profiling only. Their outcomes were not looked at.

## Data and unit

- **Matches:** 10 matches from P2 (`results/p2_data.md`). All 30 raw files are hash-verified on load.
  - `metrica_game_1` is the **development match**. It is used only to calibrate RTON settings and never for evaluation.
  - **Evaluation matches (9):** `metrica_game_2`, `metrica_game_3`, and the seven IDSSE matches.
- **Unit:** one P2 pass with outcome `complete` or `incomplete`. `unknown` is excluded.
- **Exclusions, applied in order and each counted per match:**
  1. outcome `unknown`;
  2. no mapped release frame (P2 sync failed);
  3. IDSSE only: unsnappable (see below);
  4. passer not tracked at the release frame;
  5. target unavailable:
     - complete pass: the receiver is not tracked at the release frame, or is not a teammate;
     - incomplete pass: no end location;
  6. target closer than 1.0 m to the passer;
  7. RTON returns an UNKNOWN cell that prevents a label;
  8. pitch-control feature unavailable.

## Release-frame snapping

Code: `experiments/p3_pass_robustness/snap.py`.

The rule is a function of tracking and the P2-mapped frame only.

**Window:** frames in the same period within ±3.0 s of the P2-mapped release frame. Let j be the number of frames spanning 0.2 s (5 at 25 Hz).

**Departure frame:** frame k is a departure frame when all of these hold:

1. the ball and the passer are tracked at k and at k+j;
2. the ball is near the passer: `|ball(k) − passer(k)| ≤ 2.0 m`;
3. the ball's speed is above the threshold: `|ball(k+j) − ball(k)| / (t[k+j] − t[k]) ≥ 5.0 m/s`;
4. the ball moves away from the passer: `|ball(k+j) − passer(k+j)| ≥ |ball(k) − passer(k)| + 0.6 m`.

**Release candidate:** a departure frame whose previous frame is not a departure frame. This is the onset: the ball speed rises through the threshold while the ball is near the passer.

**Snapped release:** the candidate nearest in time to the mapped frame; the earlier frame wins a tie. If there is no candidate within ±3 s, the pass is **unsnappable** and excluded. ±3 s is the tolerance.

**Known bias:** on synthetic kicks, onset fires about 0.08–0.12 s (2–3 frames) before the ball leaves the foot. The label is therefore computed slightly before release, never after it.

**Metrica: no snap.** P2 already measured the provider's start frame against tracking: the ball is a median 0.1–0.4 m from the event location there. Applying this detector to Metrica gives:

- a median shift of −0.08 s (p10 −0.12 s, p90 0.00 s) in all three games;
- a median passer-to-ball distance at the provider frame of 0.09 m (Game 1).

The −0.08 s is the detector's own onset bias. Metrica therefore uses the provider release frame unchanged.

**IDSSE end location:** P2 takes the end location from the tracked ball at the next event's mapped frame, so it inherits the same clock offset. P3 shifts that frame by the per-match, per-period median snap shift (the median of `snapped − mapped` over that period's snapped passes) and reads the tracked ball there, within the same period. If the ball is not tracked at the shifted frame, or the shifted frame is not after the snapped release, P3 falls back to the P2 end location and counts the fallback.

**Snap quality before this commit (outcome-free).** Distances are from the event's start location to the tracked ball.

| match | passes (non-unknown) | snapped | no candidate | no mapped frame | median shift (s) | p10 / p90 shift (s) | median passer–ball at snap (m) | event-loc–ball, mapped → snapped (m) |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- |
| DFL-MAT-J03WMX | 982 | 909 | 72 | 1 | −0.32 | −2.00 / 0.53 | 0.59 | 5.6 → 2.1 |
| DFL-MAT-J03WN1 | 724 | 654 | 70 | 0 | −1.20 | −2.40 / −0.37 | 0.69 | 11.9 → 1.6 |
| DFL-MAT-J03WOH | 757 | 714 | 42 | 1 | +1.20 | −1.19 / 2.44 | 0.65 | 7.7 → 2.0 |
| DFL-MAT-J03WOY | 866 | 829 | 34 | 3 | +1.44 | −0.48 / 2.40 | 0.65 | 7.8 → 1.7 |
| DFL-MAT-J03WPY | 889 | 819 | 68 | 2 | +0.52 | −1.44 / 1.68 | 0.66 | 6.1 → 2.4 |
| DFL-MAT-J03WQQ | 922 | 869 | 51 | 2 | +0.96 | −0.56 / 2.16 | 0.66 | 5.4 → 1.9 |
| DFL-MAT-J03WR9 | 899 | 835 | 62 | 2 | +0.72 | −1.16 / 1.92 | 0.65 | 5.6 → 1.7 |

**J03WN1 is kept.** Its 11.9 m mapped offset is a consistent clock offset of about −1.2 s in both periods (period medians −1.14 s and −1.36 s), against +0.3 to +1.5 s in the other IDSSE matches. After snapping, its event-location-to-ball median is 1.6 m, the best of the seven IDSSE matches. Snapping fixes it, so it is not excluded.

**Variants tried and rejected:** two variants were tried before this commit:
- nearest candidate to mapped time plus the period's median shift;
- an extra requirement that the ball is at least 2 m from the passer 0.4 s after onset.

Each moved the IDSSE medians by 0.1 m or less, so the simpler rule above is kept.

## Option definition and leakage

**Target:**
- **complete:** the actual receiver (`receiver_id`). The ball must meet the receiver's modelled path.
- **incomplete:** the end location, used as a stationary point. RTON receptions must coincide with a rostered teammate, so the adapter adds a virtual stationary teammate at that point. RTON's roster API has no point target, which is why the thin adapter is needed.

**Information used by the label:** at the release row only:
- the tracked positions of all players;
- the per-player velocities at that row, which are backward differences from earlier frames only (`backward_difference_consecutive_max_gap_0.25s`), set to zero where invalid;
- the passer and target identity defined above.

The label reads no later frame and not the outcome itself. A unit test mutates every row after the release and requires an identical label and identical features.

**Known asymmetry:** this definition was prescribed, and it makes the label's target depend on the outcome: a moving receiver for completes, the end point for incompletes. That can inflate an apparent RTON effect. The end location of an incomplete pass is often where an opponent intercepted it. P3 therefore also reports a pre-registered **sensitivity analysis**, descriptive only, that labels every pass against its end location. The baselines use the end location for every pass in both analyses.

## RTON configuration

The adapter is `experiments/p3_pass_robustness/labels.py`. It calls `v3.rton.integration.certified_v1_1.evaluate_network` unmodified.

**Worlds:** RTON's nine-world opponent schedule from `trajectories_039.NINE_WORLD_SCHEDULE`. Its magnitudes are calibrated, as described below.
- Every player follows a constant-velocity path from the release state.
- Teammates, including the passer, the receiver and the virtual target, share one path in all worlds.
- **Opponents:** nominal; position shifted by ±s_pos in x and in y; velocity shifted by ±s_vel in x and in y.
- Values are quantised to 1/100 m and 1/100 m/s, as in the RTON world builder.

**Plans:** one single-pass plan per receive time u.
- Release at t = 0, the snapped frame.
- u runs on a 0.1 s lattice from `max(0.1, ⌈d0/30⌉)` to `min(4.0, ⌊d0/4⌋)`, rounded to the lattice. d0 is the release distance from the passer to the target, so the ball speed range is 4–30 m/s and the longest flight is 4 s.
- The ball path is affine from the passer's position at 0 to the target at u, then follows the target until the horizon.
- **Horizon (per pass):** `H = u_max + min_dwell`, the pass's flight-time bound plus RTON's minimum dwell. A fixed 0.4 s or 1 s horizon cannot fit most real passes, which is what produced the old pilot's empty universes.

**Fixed settings, not calibrated:**

| setting | value |
| --- | --- |
| min_dwell | 1/5 s, the RTON default |
| receive-time lattice | 0.1 s |
| ball speed | 4–30 m/s |
| maximum flight time | 4 s |
| minimum target distance | 1 m |

**Label:**
- **robust:** some plan has `R = VALID`.
- **fragile:** otherwise, some plan has `E = VALID`.
- **closed:** otherwise, every plan has `E = INVALID`.
- **unknown:** anything else. These passes are excluded and counted.

The adapter stops evaluating cells once the label is decided. RTON evaluates cells independently, so the label is identical to a full `evaluate_network` call; a unit test checks this.

**Calibration on `metrica_game_1` only, before the other nine matches are labelled:**
- **Grid (27 settings):**
  - contact_radius ∈ {1/2, 1, 3/2} m;
  - capture_speed_limit ∈ {12, 18, 24} m/s;
  - (s_pos, s_vel) ∈ {(1/4 m, 1/4 m/s), (1 m, 1 m/s), (2 m, 2 m/s)}.
- **Sample:** 200 eligible Game 1 passes drawn with seed 20261213.
- **Criterion (outcome-free):** maximise the normalised entropy of the robust / fragile / closed distribution, `H/ln 3`, subject to an unknown rate ≤ 5%. This avoids degenerate settings where every option is closed (an empty universe) or every option is robust.
- **Tie-break:** settings within 0.01 entropy of the best are tied. Among them, prefer the one closest to the RTON defaults (contact 1/2, capture 12, shifts 1/4), comparing contact radius first, then capture limit, then shift.
- **Freezing:** the chosen values are written to `results/p3_frozen_config.json` and committed before any evaluation match is labelled.
- Game 1 outcomes are not used for calibration.

## Features and models

All models are `sklearn.linear_model.LogisticRegression` (L2, C = 1.0, lbfgs, max_iter 2000). Continuous features are standardised on the training folds only; the label dummies are not scaled.

**Start and end points:**
- **start:** the tracked ball at the release frame, or the passer's position if the ball is not tracked;
- **end:** the end location defined above.

Both are rotated so the passer's team attacks left to right, using the P2 direction.

**Models:**

| model | features |
| --- | --- |
| **B0** | distance from start to end (m); absolute pass angle relative to the attacking direction (rad, 0 = straight forward); forward progress, the change in x in attacking coordinates (m) |
| **B1** | B0 + `logit(clip(PPCF_att(end), 0.001, 0.999))` |
| **R** | B1 + label dummies `robust` and `fragile`, with `closed` as the reference |
| **A** (ablation) | B0 + label dummies |

**Pitch control:** `PPCF_att(end)` is the existing fastest-arrival logistic pitch-control model in `src/tempo/analytics/pitch_control.py`. It uses `compute_team_arrival_surface` with the default `SpatialConfig` and the match's pitch size, evaluated at the end point. It uses the release-frame positions and backward-difference velocities of all tracked players. The module is used read-only.

## Evaluation

**Cross-validation:** leave one match out over the 9 evaluation matches. Each model is fitted on 8 and predicts the held-out match. Game 1 never enters a fit or a test.

**Metrics:**
- **Primary:** log-loss.
- **Others:** Brier score, ROC-AUC, and ECE (10 equal-width probability bins, count-weighted).
- Each metric is reported pooled over held-out predictions and per held-out match.

**Primary contrast:** the paired difference R − B1 in mean per-pass log-loss.
- For each held-out match m, Δ_m is computed over the same passes.
- **Statistic:** the pass-weighted mean `Σ n_m Δ_m / Σ n_m`.
- **95% CI:** match-level percentile bootstrap. Resample the 9 matches with replacement 2,000 times with numpy `default_rng(20261213)`, and recompute the statistic from each resample's per-pass log-loss differences.

**Decision rule:**
- RTON **adds value** only if the whole CI is below 0.
- Otherwise the report says **"no evidence of added value"**.
- No other contrast can change the decision.

**Secondary contrasts (descriptive):**
- A − B0, with the same bootstrap;
- label distribution and empirical completion rate per label;
- the sensitivity analysis above;
- R − B1 on IDSSE matches only and on Metrica matches only.

## Secondary analysis: joint vs relaxed two-pass feasibility

This analysis is descriptive. It asks whether two-pass sequences ever differ between joint feasibility and RTON's relaxed independent-edge baseline.

**Sample:**
- 300 release frames, drawn with seed 20261213 from labelled passes of the 9 evaluation matches, as evenly per match as available (34 per match, truncated to 300).
- Outcomes are not used.

**Plans per frame:**
- **A:** the passer.
- **B:** the 3 nearest tracked teammates to A at release.
- **C:** for each B, the 3 nearest teammates to B, excluding A and B.
- **Timing:**
  - first receive at `u1 ∈ {τ(|AB|), τ(|AB|) + 0.4}`;
  - second release at `u1 + min_dwell`;
  - second receive at the second release plus `τ(d)` or `τ(d) + 0.4`, where d is the distance from B's position at `u1` to C's position at the second release;
  - here `τ(d) = clamp(⌈d / capture_limit / 0.1⌉ · 0.1, 0.2, 3.0)`;
  - horizon: the last receive time plus min_dwell.
- This gives up to 36 plans per frame.

**Worlds and config:** the frozen nine-world set and frozen settings.

**Comparator:** `v3.rton.baselines.production_adapter.compare_production`, unmodified. It returns the joint E and the relaxed independent-edge E for each plan.

**Reported:**
- the number of plans and frames where joint E ≠ relaxed E;
- the totals;
- examples.

The previous pilot found 0 of 303.

## Compute plan

**Profile:** with early stop, one pass takes a mean of 0.9 s single-core on Game 1. The range is 0.07–5.5 s; closed options are the slowest because every cell must be checked.

**Estimate:** about 7,700 eligible passes take about 2 CPU-hours. On 16 worker processes on this laptop (22 logical CPUs) that is about 10–15 min wall time, below the 3 h threshold. **All eligible passes are labelled; no sampling.**

**Fallback:** if the measured full run would exceed 3 h, P3 instead uses a stratified random sample per match. The sample has a fixed seed of 20261213, at least 250 passes per match where available, and is stratified by outcome proportionally. The report would say so.

**Cache:** per-match label tables are cached under `TEMPO_DATA_DIR/cache/p3/`, never in git.

## Tests (written before results are read)

Tests live in `experiments/p3_pass_robustness/tests/`:

- **Snapping:** synthetic ball trajectories, covering kick onset, a dribble rejected, out of window, and a period boundary.
- **Leakage:** the label and features are invariant to mutating every post-release frame.
- **Early stop:** early-stop labels equal exhaustive `evaluate_network` labels.
- **CV split integrity:** no match is in both train and test, and the development match is in neither.
- **Bootstrap:** deterministic under the seed, a degenerate CI for constant deltas, and correct pass weighting.

## Reproduce

```bash
python -B -X utf8 -m experiments.p3_pass_robustness.run      # writes results/p3_experiment.md
```
