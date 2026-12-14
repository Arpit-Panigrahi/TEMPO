# P5 pre-registration: does pressing work by shrinking the carrier's safe options?

**Status: frozen before any outcome is joined.** This file is committed before the P5 code reads any outcome, end or next-event field, and before any option set at t* − 1 s or t* − 2 s is computed on an evaluation match. The git commit order is the proof:

1. this plan;
2. the code and tests;
3. the results (`results/p5_experiment.md`) and the hand-written interpretation (`results/p5_review.md`).

`experiments/p5_pressing/run.py` refuses to run unless this file and `results/p3b_frozen_config.json` are both committed and unchanged in git. Any change after this commit is listed under "Deviations" in `results/p5_review.md`, with its reason.

"No evidence of added value" is an acceptable answer, and it will be reported plainly.

## Research question

Does pressing work by shrinking the ball-carrying team's safe options? Does the recent **shrinkage** of safe options predict that the defending team wins the ball back? The test is whether it does so beyond static option counts and standard pressure kinematics.

"Safe", "risky" and "closed" are the P3b RTON labels robust, fragile and closed, under the frozen P3b configuration (the P4 screen uses the same names).

## Inherited from P3b (not changed, not recalibrated)

- **Moments.** These are the P3b possession moments: P2 pass locators, the outcome-blind two-stage release detector, and `t* = detected release − 0.2 s`. The code is `experiments/p3b_moments/moments.py` and `dataset.py`, imported read-only. Moment exclusions are those of P3b, counted per match. P3b analysed 7,816 moments on the 9 evaluation matches.
- **RTON configuration.** This is `results/p3b_frozen_config.json` (commit `fa2c814`): contact 7/4 m, capture 12 m/s, shifts ±1 m and ±1 m/s, min dwell 1/5 s, receive lattice 1/10 s, ball speed 4–30 m/s, flights of at most 4 s. There is **no recalibration.**
- **Matches.** The development match is `metrica_game_1`. It is never in a fit or a test, and P5 computes nothing new on it except the runtime profile below. The 9 evaluation matches are `metrica_game_2`, `metrica_game_3` and the seven IDSSE matches `DFL-MAT-J03WMX`, `J03WN1`, `J03WOH`, `J03WOY`, `J03WPY`, `J03WQQ`, `J03WR9`.

**Inherited limitations, stated up front:**

1. **t\* is retrospective.** The detector locates the release with later ball motion, a ±3 s search window and a period-wide clock offset (P3b review, finding a). P5 features never read those rows, but the choice of t* does. The moments are not live decision points.
2. **Eligibility is shaped by outcomes.** P2 admits Metrica BALL LOST / BALL OUT events as passes only when their subtype names a pass. Passes the detector misses lean towards incompletes (P3b review, finding b). The population is "detected pass moments", not all possessions.
3. **The baseline was chosen after results were seen.** B1+ was defined by the P3b reviewer after the P3b results on these same 9 matches were known, and P3b's `turnover_3s` results are known. `regain_5s` is a different outcome (longer window, strict lower bound), but it is strongly related to `turnover_3s`. Nothing about `regain_5s` or the new features has been computed.
4. **Every moment ends in a pass 0.2 s later.** At every P5 moment the carrier is about to release a pass. Pressing that wins the ball before a pass is attempted (a tackle on the dribbler) is not in the population. This limits what "pressing" means here.

## What was looked at before this commit (outcome-free)

- The P3b plan, review and experiment report; the P3b code; and the P3 tracking and P2 pass caches.
- **Runtime profile on Game 1 only.** 32 random Game 1 moments (seed 1) were taken with their option sets at t* − 1 s and t* − 2 s. That gave 64 evaluations on 16 worker processes, with no outcome read.
  - Wall time: 93.6 s, 1.46 s per evaluation.
  - CPU time: mean 21.7 s per evaluation, median 12.9 s.
  - The labels were printed only as a list to check the code ran; no counts were tabulated.
- **Nothing new on any evaluation match.** No earlier-time option set, no pressure feature and no `regain` label has been computed there.

## Data and eligibility

### P5 window eligibility

These checks are outcome-blind. They apply after the P3b moment exclusions, in this order, and each moment is counted at the first check it fails, per match.

1. `window_outside_period`: there is no tracking row within 0.1 s of t* − 2.0 s (or t* − 1.0 s) in the same period as t*. The earlier rows are the rows of the same period whose times are nearest to t(t*) − 1.0 s and t(t*) − 2.0 s.
2. `carrier_not_tracked_in_window`: the t* carrier is not tracked at t* − 1 s or t* − 2 s.
3. `no_teammates_in_window`: the carrier has no tracked teammate at t* − 1 s or t* − 2 s.
4. `hull_unavailable`: fewer than 3 defending outfield players are tracked at t* or at t* − 1 s (goalkeeper rule below).

### Compute plan and sample

- **Projection, from the Game 1 profile.** Labelling every moment at two extra times needs about 2 × 7,816 = 15,632 evaluations. At 1.46 s wall each, that is about **6.3 h**, which exceeds the 5 h limit.
- **Pre-registered stratified sample.** The strata are the matches. In each evaluation match, P5 takes a simple random sample of **600 eligible moments**, or all of them if there are fewer than 600.
  - The draw is `numpy.random.default_rng((20261213, i)).choice(n_eligible, 600, replace=False)`, where `i` is the match's index in the evaluation-match order above, sorted back into stream order.
  - The sample is drawn after eligibility and before any outcome is read, so it is outcome-blind.
  - This gives about 5,400 moments and about 10,800 evaluations, about 4.4 h of wall time.
- **All models, contrasts and descriptive analyses use exactly the sampled moments** (after the outcome exclusions below). The static P3b counts at t* are read from the P3b option cache for the same moments, so they use the identical configuration and code.
- **The run is resumable.** Option sets are appended to a per-match JSON-lines cache under `TEMPO_DATA_DIR/cache/p5/` after every completed chunk. A rerun skips any (moment, time) already cached with the same row index. The run is launched detached, so the laptop may sleep.
- **If the run is much slower than projected,** it continues; there is no second fallback. The report states the runtime.

## Features (only rows at or before t*)

Every feature is computed from one-row snapshots (`experiments/p3b_moments/features.snapshot`) of rows at or before t*. Velocities are backward differences over 0.2 s, valid only when both rows are tracked, in the same period, and at most 0.3 s apart; otherwise the velocity is 0, as in P3b. **No feature reads an event field.** Coordinates are attacking coordinates for the carrier's team.

### S: P3b's B1+ plus the static option counts at t* (all from the t* snapshot)

- **B1+**, as defined in `experiments/p3b_moments/posthoc.py`:
  - B0: `carrier_goal_dist_m`, `carrier_x_att_m`, `carrier_speed_mps`, `opp_within_5m`, `opp_within_10m`;
  - pitch control: `pc_max`, `pc_n_above_half`, `pc_fwd_max`;
  - `pc_mean`, `pc_median`, `pc_min`;
  - `pc_n_above_70`, `_80`, `_90`, `_95`, `_99`;
  - `n_forward_teammates`, `n_mates_open_3m`, `n_mates_open_5m`, `opp_ring_10_15m`.
- **Static option counts at t\*:** `n_robust` (safe), `n_fragile` (risky), `n_closed`, `n_robust_fwd`.

### P: pressure kinematics at t*

The carrier is c. The defenders are the tracked players of the other team, goalkeeper included unless stated otherwise. The closing speed of defender j is `(v_j − v_c) · u_j`, where `u_j` is the unit vector from j to c. It is the rate at which the j–c distance shrinks; a positive value means closing.

| feature | definition |
| --- | --- |
| `nearest_def_m` | distance from c to the nearest defender |
| `nearest_def_closing_mps` | closing speed of that nearest defender |
| `opp_within_5m`, `opp_within_10m` | defenders within 5 m and 10 m of c (the same as B0) |
| `closing_5m_mean_mps`, `closing_10m_mean_mps` | mean closing speed of the defenders within 5 m and within 10 m; 0 if there are none |
| `def_hull_m2` | convex-hull area of the defending outfield players at t* |
| `def_hull_d1s_m2` | `def_hull_m2(t*) − def_hull_m2(t* − 1 s)`; negative means the block is compacting |
| `carrier_speed_mps` | carrier speed (the same as B0) |

**Goalkeeper rule for the hull.** At each row, the goalkeeper is taken to be the tracked defender with the largest attacking-coordinate x, that is, the one closest to its own goal line. That player is dropped from the hull. The hull is computed with Andrew's monotone chain and the shoelace area.

### D: option trajectory (the shrinkage features)

**Option sets at earlier times.** At t* − 1 s and t* − 2 s, the RTON option set is computed exactly as at t*:
- the snapshot is of that earlier row, with its own backward velocity;
- every tracked teammate is an option;
- the configuration is the same frozen one;
- the code is the same, `experiments/p3b_moments/optionrun.option_set`.

**Origin rule when the carrier changes.** The origin of every option set is **the t\* carrier, at all three times.** P5 does not track who had the ball at t* − 1 s or t* − 2 s.
- The option set at t* − k is therefore the team's safe options from the position of the player who will carry the ball at t*, using all teammates tracked at that row.
- This is a team-level measure of how many teammates could safely receive from that player. Where the t* carrier did not yet have the ball, it is anchored on that player rather than on the ball.
- It keeps the three counts comparable: the t* counts in P3b use the same origin.
- Reported descriptively: the share of moments where another teammate was nearer the ball than the t* carrier at t* − 1 s and at t* − 2 s.

Options labelled unknown, or whose teammate is closer than 1 m, are not counted (the P3b rule).

**Counts computed:** safe, risky and closed at t* − 1 s (`n_safe_m1`, `n_risky_m1`, `n_closed_m1`) and at t* − 2 s (`n_safe_m2`, `n_risky_m2`, `n_closed_m2`).

**D in the models (pre-specified, three features):**

| feature | definition |
| --- | --- |
| `d_safe_1s` | `n_robust(t*) − n_safe_m1`; negative means safe options shrank over the last second |
| `d_safe_2s` | `n_robust(t*) − n_safe_m2` |
| `min_safe_2s` | `min(n_safe_m2, n_safe_m1, n_robust(t*))` |

The six earlier-time counts enter only the descriptive model `SPD_all` below.

## Outcomes (joined only after every feature exists)

Code: `experiments/p5_pressing/outcomes.py`. Its join is the only P5 code that reads outcome, end or next-event fields.

- **Possession events** are those of P3b (`experiments/p3b_moments/outcomes.py`), read from the P3b event cache.
- **Event clocks** are the P2 frame clock plus the outcome-blind period offset from the P3b moment stage, as in P3b.
- The **defending team** is the team other than the carrier's.

### Regain candidates

Each candidate must come after the pass in stream order and lie in the same period:

- **(a)** the pass itself is `incomplete`: the time of its P2 end frame. This includes a pass that goes out of play; the defending team gets the restart;
- **(b)** any later possession event credited to the defending team;
- **(c)** any later pass by the carrier's team that is `incomplete`: the time of its end frame.

### `regain_5s` (primary)

Let τ = t(t*). **Only candidates with time strictly greater than τ count (strict lower bound).** R is the earliest such candidate.

1. `loss_clock_at_or_before_tstar`: if any candidate has time ≤ τ, the moment is **excluded and counted**. In that case the event stream and the tracking disagree about who has the ball at t*. This applies whatever the later candidates are.
2. `regain_5s = 1` if τ < R ≤ τ + 5 s.
3. Otherwise, the moment is excluded and counted:
   - as `period_end` if τ + 5 s is after the last tracking row of the period (censored);
   - as `outcome_unknown` if the pass's own outcome is `unknown`.
4. Otherwise `regain_5s = 0`.

### `regain_3s` (secondary)

The same rule with 3 s. Its exclusions are computed separately.

**Pre-registered sensitivity (descriptive).** The moments excluded by rule 1 are kept, with the strict-bound label. Only SPD − SP is reported.

## Models

- **Cross-validation:** leave one match out over the 9 evaluation matches. Game 1 never enters a fit or a test.
- **Model:** logistic regression (L2, C = 1.0, lbfgs, max_iter 2000). All features are standardised on the training folds only. This is the P3b `evaluate.make_model`.
- **Features shared between sets** (`opp_within_5m`, `opp_within_10m`, `carrier_speed_mps`) appear once.

| model | features |
| --- | --- |
| **S** | B1+ and the 4 static option counts at t* |
| **SP** | S + P |
| **SPD** | SP + D (`d_safe_1s`, `d_safe_2s`, `min_safe_2s`) |
| **P** (ablation reference) | P only |
| **PD** (ablation) | P + D only |
| `SPD_all` (descriptive) | SPD + the six earlier-time counts |

## Decision

- **Primary contrast: SPD − SP** in per-moment log-loss of `regain_5s`. The statistic is the moment-weighted mean of the per-match mean differences (P3's `cv.bootstrap_ci`).
- **95% CI:** match-level percentile bootstrap over the 9 held-out matches, 2,000 resamples, numpy `default_rng(20261213)`.
- **Decision rule:**
  - "**Shrinkage adds value**" only if the whole CI is below 0.
  - Otherwise the report says "**no evidence that shrinkage adds value**".
  - No other contrast can change the decision.
- **Also reported (descriptive), all with the same bootstrap:**
  - log-loss (primary), Brier, ROC-AUC and ECE (10 equal-width bins), per held-out match and pooled, for every model;
  - SP − S, whether pressure kinematics add to static options;
  - PD − P (ablation) and `SPD_all` − SP;
  - SPD − SP on the 7 IDSSE matches only and on the 2 Metrica matches only. Two matches cannot give an informative interval;
  - **robustness subset:** the ball is tracked and the carrier is within 2 m of it at t*. SPD and SP are refitted on the subset, and SPD − SP is reported;
  - `regain_3s`: the same models and contrasts;
  - the `regain_5s` sensitivity above;
  - SPD coefficients fitted on all 9 matches;
  - the distributions of `d_safe_1s` and `d_safe_2s`, and the regain rate by `d_safe_1s` bin (≤ −2, −1, 0, +1, ≥ +2).

## Mechanism analysis (descriptive, pre-registered; association, not causation)

**Question.** Is higher pressure followed by a larger drop in safe options over the next second?

- **Unit:** every sampled moment with a labelled trajectory. **No outcome is used.**
- **Pressure at t\* − 1 s** is computed at that row, with its own backward velocities:
  - `opp_within_5m_m1`: defenders within 5 m of the carrier;
  - `closing_5m_mean_m1`: their mean closing speed, 0 if there are none.
- **Response:** `d_safe_1s = n_robust(t*) − n_safe_m1`. A negative value is a drop.
- **Primary mechanism model:** OLS, `d_safe_1s ~ 1 + opp_within_5m_m1 + closing_5m_mean_m1 + n_safe_m1`. The control `n_safe_m1` absorbs regression to the mean: with more safe options there is more room to lose them.
  - The headline slopes are the coefficients on `opp_within_5m_m1` (per defender) and `closing_5m_mean_m1` (per m/s).
  - The model without `n_safe_m1` is also reported.
- **95% CI:** match-clustered bootstrap. The 9 evaluation matches are resampled with replacement, all their moments are taken, and the OLS is refitted, 2,000 times with `default_rng(20261213)`; the CI is the percentile interval. It is also reported per provider.
- **Reading:** a slope whose CI lies entirely below 0 is reported as "**pressure is associated with a subsequent drop in safe options**". It is not reported as a causal effect. Confounders include phase of play, pitch zone and the carrier's own movement.

## Leakage and correctness tests (written before results are read)

In `experiments/p5_pressing/tests/`:

1. **Future invariance.** Mutate **all** tracking rows after t* (positions, validity and velocity arrays). Every P5 feature must be bitwise identical: P, the option sets at t* − 1 s and t* − 2 s, the D features, and the mechanism pressure at t* − 1 s.
2. **Event invariance.** Mutate **all** event fields: outcomes, receivers, end locations, end frames and next events. Every P5 feature and the sample draw must be bitwise identical. The P5 feature code also runs on locator-only rows.
3. **Strict lower bound** of `regain` on synthetic streams:
   - a candidate exactly at τ is excluded;
   - a candidate at τ + ε counts;
   - a candidate at exactly τ + 5 s counts, and one at τ + 5 s + ε does not;
   - a candidate before τ is excluded and counted.
4. **Possession-change logic:**
   - an opponent possession event;
   - the pass itself incomplete;
   - a later own incomplete pass;
   - own-team events only, giving 0;
   - a different period, ignored;
   - period-end censoring;
   - an unknown outcome;
   - an event before the pass in stream order, ignored.
5. **LOMO split integrity.** Every evaluation match is held out exactly once, train and test never share a match, and Game 1 rows are in neither.
6. **Bootstrap.** It is deterministic with the fixed seed, the estimate is the moment-weighted mean, all-equal deltas give a degenerate CI, and the decision follows the sign of `hi`.
7. **Freeze check.** The run refuses if this plan or the P3b frozen config is untracked or differs from HEAD.

## Reproduce

```bash
python -B -X utf8 -m experiments.p5_pressing.run            # resumable; requires this plan committed
python -B -X utf8 -m pytest experiments/p5_pressing/tests -q -p no:cacheprovider
```
