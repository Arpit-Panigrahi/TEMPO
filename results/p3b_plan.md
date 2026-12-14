# P3b pre-registration: does the RTON option set at a possession moment predict a turnover?

**Status: frozen before any outcome-related computation.** This file is committed before the experiment joins any outcome to any feature, and before any evaluation match is detected or labelled. The git commit order is the proof:

1. this plan;
2. the code and tests;
3. the frozen calibration (`results/p3b_frozen_config.json`);
4. the results.

Any change after this commit is listed under "Deviations" in `results/p3b_experiment.md`, with its reason.

## Why P3b exists

An independent review found P3 **not supported as a release-time prediction claim** (summary at the top of `results/p3_experiment.md`). Four of its findings drive this design:

1. **The P3 label's target depended on the outcome.** Completes targeted the actual receiver; incompletes targeted the realised end point.
2. **The baselines used the realised end location.**
3. **The IDSSE snap looked ahead.** It also filtered on outcome, and the clock offset was estimated from outcome-filtered snaps.
4. **Calibration used outcome-dependent targets and eligibility.**

P3b removes the pass target altogether.

**The unit is a possession moment, not a pass option.** Every feature at that moment is a function of tracking rows at or before the decision time. A feature does not know who received the ball, where it went, what happened next, or whether the pass succeeded.

"No evidence of added value" is an acceptable answer.

## What was looked at before this commit (outcome-free)

- **The P3 caches and code.** Per-match tracking arrays and P2 pass tables, as built by P3.
- **Event-type inventories:**
  - IDSSE `DFL-MAT-J03WMX`: child tags and their attributes, the `TacklingGame` `PossessionChange` × `WinnerResult` counts, and the `BallClaiming` types;
  - Metrica Games 1–3: `Type` counts.

  These were counts of event types only. No event was linked to a pass or a feature.
- **Game 1 (development match) moment detection, outcome-blind:**
  - 959 P2 passes became 928 moments;
  - exclusions: 28 with no release detected, 1 duplicate release, 2 with t* outside the period;
  - period offsets −0.04 s and −0.08 s; median shift −0.08 s.
- **RTON runtime on 6 Game 1 moments** with all teammates as options (60 options):
  - contact radius 3/2: mean 1.37 s per option, 13.7 s per moment;
  - contact radius 2: mean 2.0 s per option, 20 s per moment.

  The label counts printed by the profiler (robust / fragile / closed 38/12/10 and 29/14/17) involve no outcome.
- **Nothing on the nine evaluation matches has been computed in P3b.** P3's results on them are known; that is why P3b exists.

## Data

- **Matches:** the same 10 matches as P3 and P2. All raw files are hash-verified on load by the V2 loaders.
  - **Development match:** `metrica_game_1`. Used only for calibration; it is never in a fit or a test.
  - **Evaluation matches (9):** `metrica_game_2`, `metrica_game_3` and the seven IDSSE matches `DFL-MAT-J03WMX`, `J03WN1`, `J03WOH`, `J03WOY`, `J03WPY`, `J03WQQ`, `J03WR9`.
- **Input per pass: a locator only.** Code: `experiments/p3b_moments/moments.py`. The locator is `match_id`, `event_id`, `period`, `team`, `passer_id`, `release_index` and `attack_direction`.
  - `release_index` is the tracking row that P2 maps the event clock (or the Metrica start frame) to.
  - `attack_direction` comes from P2: declared, or inferred from period-start positions.
  - **Never read by the moment and feature pipeline:** outcome, receiver, intended receiver, end location, end frame, next event, `kind`.
  - **Every P2 pass enters detection**, including passes with outcome `unknown`. Nothing is filtered on outcome.

## Moments: causal release detection and t*

**Detector.** This is P3's departure-onset rule (`experiments/p3_pass_robustness/snap.py`), unchanged:

- frame k is a departure frame when, with j = 0.2 s of frames:
  - the ball is within 2.0 m of the passer at k;
  - the ball moves at 5 m/s or more over [k, k+j];
  - the ball–passer distance grows by at least 0.6 m over [k, k+j];
- a release candidate is a departure frame whose previous frame is not a departure frame;
- candidates are searched within ±3 s of an anchor, in the same period.

**Stages, the same for both providers:**

1. **Stage A.** For every pass with a mapped row and a tracked passer, take the candidate nearest the mapped row.
2. **Period clock offset.** Per match and period, the median of (stage-A detected − mapped) seconds over **all** stage-A detections, whatever the outcome. If a period has no detection, its offset is 0.
3. **Stage B.** The candidate nearest the row at `mapped time + period offset` is the **detected release r**.
4. **Decision time:** `t* = r − 0.2 s`, the row `r − j`, with j = round(0.2 s / frame interval), which is 5 at 25 Hz.

**Detection uses later frames only to locate the moment.** The detector reads rows r − 1 to r + j to locate r, plus a ±3 s search window. Because j ≥ 2, t* = r − j lies before every row the detector reads. Those rows only locate the moment; they are never features.

**Features read only the t\* row, plus a backward velocity from the t\* row and the row 0.2 s earlier.** In code, every feature is computed from a one-row `snapshot` of the t* row (`features.snapshot`), so no later row is reachable.

**Moment exclusions,** applied in this order and counted per match:

1. `no_mapped_frame`: P2 sync failed;
2. `passer_not_tracked`: the passer is not in the tracking roster;
3. `no_release_detected`: no stage-B candidate within ±3 s of the anchor;
4. `duplicate_release`: an earlier pass of the same match already detected the same release row. The first pass in stream order is kept;
5. `tstar_outside_period`;
6. `carrier_not_tracked_at_tstar`;
7. `direction_unknown`;
8. `options_unavailable`: no tracked teammate at t*;
9. `pitch_control_unavailable`.

## Features at t* (target-free)

All features use positions at t* and backward-difference velocities `(xy[t*] − xy[t* − 0.2 s]) / Δt`. A velocity is valid only if:

- both rows are tracked;
- both rows are in the same period;
- Δt ≤ 0.3 s.

Otherwise the velocity is zero, and it is marked invalid for pitch control.

The carrier is the passer. Code: `experiments/p3b_moments/features.py`. Coordinates are rotated so the carrier's team attacks left to right.

**B0: carrier.**

| feature | definition |
| --- | --- |
| `carrier_goal_dist_m` | distance from the carrier to the centre of the opponent goal |
| `carrier_x_att_m` | the carrier's x position in attacking coordinates (x-progress) |
| `carrier_speed_mps` | the carrier's backward-difference speed |
| `opp_within_5m` | number of tracked opponents within 5 m of the carrier |
| `opp_within_10m` | number of tracked opponents within 10 m of the carrier |

**B1: B0 plus pitch-control summaries over all teammates.**

For every tracked teammate of the carrier (carrier excluded), the pass-success proxy is the attacking team's control probability at that teammate's t* position. It uses the existing fastest-arrival logistic model in `src/tempo/analytics/pitch_control.py` with default `SpatialConfig`, the match pitch size, and t* positions and velocities.

| feature | definition |
| --- | --- |
| `pc_max` | maximum over teammates |
| `pc_n_above_half` | number of teammates with control > 0.5 |
| `pc_fwd_max` | maximum over teammates strictly ahead of the carrier in x; 0 if none |

**R: B1 plus the RTON option set.**

For **every** tracked teammate of the carrier (carrier excluded), the option (carrier → that teammate as a moving receiver) is labelled with P3's adapter (`experiments/p3_pass_robustness/labels.py`, unmodified RTON) on the t* snapshot.

- **Plans:** one single-pass plan per receive time u on a 0.1 s lattice, at ball speeds of 4–30 m/s, with flights of at most 4 s.
- **Worlds:** the nine-world opponent schedule.
- **Label:**
  - **robust:** some plan has R = VALID;
  - **fragile:** otherwise, some plan has E = VALID;
  - **closed:** otherwise, every plan has E = INVALID;
  - otherwise **unknown**.
- **Not counted:** options with label unknown, and options whose teammate is closer than 1 m to the carrier. Their numbers are reported.

| feature | definition |
| --- | --- |
| `n_robust` | number of robust options |
| `n_fragile` | number of fragile options |
| `n_closed` | number of closed options |
| `n_robust_fwd` | number of robust options whose teammate is strictly ahead of the carrier |

**A (ablation): B0 plus the four RTON counts.**

**Fixed RTON settings (not calibrated, as in P3):**

| setting | value |
| --- | --- |
| min dwell | 1/5 s |
| receive lattice | 1/10 s |
| ball speed | 4–30 m/s |
| maximum flight | 4 s |
| minimum target distance | 1 m |
| quantisation | 1/100 |

## Outcomes (joined only after all features exist)

Code: `experiments/p3b_moments/outcomes.py`. The only function that reads outcome, end or next-event fields is `outcomes.join`. It runs after every feature, including the option sets, has been computed and cached.

### Possession events

A possession event is a provider event that shows a team playing the ball.

**Metrica:**
- `Type` ∈ {PASS, BALL LOST, BALL OUT, RECOVERY, SHOT, SET PIECE, CARRY}, credited to the event's `Team`;
- **excluded:** SET PIECE with subtype KICK OFF, and CHALLENGE, FAULT RECEIVED and CARD.

**IDSSE (DFL):**
- child tag ∈ {Play, ShotAtGoal, OtherBallAction, BallClaiming, ThrowIn, FreeKick, GoalKick, CornerKick, Penalty}, credited to that element's `Team`;
- `TacklingGame` with `PossessionChange="true"`, credited to `WinnerTeam`;
- **excluded:** KickOff, Delete records and all other tags.

The event order is the P2 order:
- IDSSE: sorted by (period, event time), with Delete and invalid-time events dropped;
- Metrica: file order.

### Clocks

Each event is mapped to a tracking row by the P2 frame clock: Metrica by start frame, IDSSE by event time, with a tolerance of 0.5 s. Its time in the tracking clock is that row's time plus the outcome-blind period offset from the moment stage.

### `turnover_3s` (primary)

The carrier's team loses possession within 3 s after t*. The loss time L is the earliest of these candidates. Every candidate must come after the pass in stream order and lie in the same period.

- **(a)** The pass itself is `incomplete`: the time of its P2 end frame. For Metrica this is the provider end frame; for IDSSE it is the next synced event.
- **(b)** The first later possession event credited to the opposing team.
- **(c)** Any later pass by the carrier's team that is `incomplete`: the time of its end frame.

**Label:**
- `turnover_3s = 1` if L ≤ t(t*) + 3 s;
- if no loss is found by then, the moment is **excluded and counted** in these cases:
  - `period_end`: t(t*) + 3 s is after the last tracking row of the period;
  - `outcome_unknown`: the pass's own outcome is `unknown`, so the stream cannot show whether possession was kept;
- otherwise `turnover_3s = 0`.

### `completion` (secondary)

The pass's own P2 outcome: complete = 1, incomplete = 0. `unknown` is excluded. The features are the same target-free t* features.

## Calibration without outcomes

Code: `experiments/p3b_moments/calibrate.py`.

- **Moments:** Game 1, from the outcome-blind detector over **all** Game 1 passes. There is no outcome and no outcome-based eligibility; only the moment exclusions above apply.
- **Sample:** 60 moments, drawn with numpy `default_rng(20261213)`. All their teammate options are labelled; at about 10 teammates per moment that is about 600 options per setting.
- **Grid (45 settings):**
  - contact_radius ∈ {1/2, 1, 3/2, **7/4, 2**} m;
  - capture_speed_limit ∈ {12, 18, 24} m/s;
  - (s_pos, s_vel) ∈ {(1/4, 1/4), (1, 1), (2, 2)}.
- **Criterion:** maximise the normalised entropy `H/ln 3` of the robust / fragile / closed distribution pooled over all options, subject to an unknown rate ≤ 5%.
  - Ties are settings within 0.01 of the best.
  - Among tied settings, choose the one closest to the RTON defaults (contact 1/2, capture 12, shift 1/4), comparing contact radius first, then capture limit, then shift.
- **Freezing:** the result is written to `results/p3b_frozen_config.json` with `outcomes_used: false` and committed **before** any evaluation match is detected or labelled. `run.py` refuses to label evaluation matches unless that file is committed and unchanged in git.

## Evaluation

**Cross-validation:** leave one match out over the 9 evaluation matches. Game 1 never enters a fit or a test.

**Model:** logistic regression (L2, C = 1.0, lbfgs, max_iter 2000). All features are standardised on the training folds only.

**Metrics:**
- **Primary:** log-loss.
- **Others:** Brier score, ROC-AUC, and ECE (10 equal-width bins, count-weighted).
- Every metric is reported **per held-out match and pooled**, for B0, B1, R and A.

**Primary contrast:** R − B1 in per-moment log-loss of `turnover_3s`.
- **Statistic:** the pass-weighted mean of the per-match mean differences.
- **95% CI:** match-level percentile bootstrap over the 9 matches, with 2,000 resamples and numpy `default_rng(20261213)`. This is the P3 implementation, which the review verified.

**Decision rule:**
- RTON **adds value** only if the whole CI is below 0.
- Otherwise the report says **"no evidence of added value"**.
- No other contrast can change the decision.

**Also reported (descriptive):**
- A − B0;
- R − B1 on the 7 IDSSE matches only and on the 2 Metrica matches only;
- the same full set of models and contrasts for the secondary outcome `completion`;
- distributions of the option counts, the turnover rate by `n_robust`, the RTON unknown rate, and R's coefficients fitted on all 9 matches.

## Secondary analysis: joint vs relaxed two-pass feasibility (descriptive)

- **Sample:** 300 P3b moments, drawn with seed 20261213, 34 per evaluation match, truncated to 300. Outcomes are not used.
- **Plans:** the P3 plan family, built at t* from the snapshot with the frozen P3b settings:
  - first receiver B: the 3 nearest teammates;
  - second receiver C: for each B, its 3 nearest teammates;
  - the τ timing rule, with u1 and u2 at τ and at τ + 0.4 s.
- **Registered horizon only.** Each plan is checked **on its own**, with its registered horizon (its last receive time + min_dwell), through `compare_production`. There is no common horizon and no extended hold, which removes P3's deviation.
- **Reported:** plans and frames where joint E ≠ relaxed E, the totals, and examples.

## Leakage tests (written before results are read)

Tests live in `experiments/p3b_moments/tests/`:

1. **Future invariance:** mutate **all** tracking rows after t* (positions, validity and velocity arrays). Every feature at t* must be bitwise identical, the RTON option labels included.
2. **Event invariance:** mutate **all** event fields: flip outcomes, move end locations and end frames, change receivers and intended receivers, and change the next event. The detected moments (r, t*, offsets) and every feature must be bitwise identical.
3. **No outcomes in the input:** run the whole pipeline on pass rows reduced to locator fields, with no outcome, receiver or end key present, up to `outcomes.join`. It must give the same moments and features.
4. **Calibration without outcomes:** calibration runs on locator-only rows with no outcome column.
5. **Snapshot isolation:** the snapshot holds one row, and the backward velocity reads no later row.
6. **`turnover_3s` on synthetic streams:** an opponent event inside or outside 3 s, an incomplete pass, a later own incomplete pass, the period end, an unknown outcome, and a different period.

Detection is allowed to read later frames, so mutating rows after t* may move the detected release. Test 1 therefore fixes t* and checks the features; test 2 checks that nothing derived from the outcome, end or next event can move t*. Together they cover the P3 snap leak, which reached the moment through outcome filtering and outcome-dependent offsets.

## Compute plan

**Estimate:**
- about 8,000 evaluation moments × about 15 s ≈ 33 CPU-hours, about 2–2.5 h wall on 16 worker processes;
- calibration: 45 settings × 60 moments × about 15 s ≈ 11 CPU-hours, about 45 min wall.

**All evaluation moments are labelled; no sampling.**

**Fallback:** only if the measured labelling rate on the first evaluation match implies more than 5 h of wall time, a seeded (20261213), outcome-blind random sample of at least 400 moments per match is labelled instead. The report would say so.

**Cache:** under `TEMPO_DATA_DIR/cache/p3/`, never in git.

## Reproduce

```bash
python -B -X utf8 -m experiments.p3b_moments.calibrate   # Game 1 only; writes results/p3b_frozen_config.json
python -B -X utf8 -m experiments.p3b_moments.run         # requires the frozen config to be committed
```
