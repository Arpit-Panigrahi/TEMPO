# P7 pre-registration: the pressing redesign

**Status: frozen before any P7 code exists and before any P7 outcome, feature or option set is computed on an evaluation match.** This file and `results/p7_frozen_config.json` are committed first. The git commit order is the proof:

1. this plan and the frozen P7 config;
2. the module code and tests (`experiments/modules/p7_pressing/`), and an end-to-end dev smoke on Game 1 only;
3. after the Phase C review: the registered run (Phase D, the overnight batch), `results/p7_experiment.md`, and the hand-written `results/p7_review.md`.

The batch runner refuses a registered run unless this file, `results/p7_frozen_config.json`, `results/p6_frozen_config.json`, `results/p3b_frozen_config.json`, the module's `plan.md` and `config.json`, and the module's code directory are committed and unchanged (`experiments.core.guards.freeze`). Any change after this commit is listed under "Deviations" in `results/p7_review.md`, with its reason.

"An increment was not established" is an acceptable answer, and it will be reported plainly.

## Research question

Does pressure on the ball holder, **together with the 1 s and 2 s change in that holder's safe (robust) RTON options**, predict that the team in possession loses the ball within the next 5 s better than pressure kinematics alone?

## Why P5 was inconclusive, and how P7 answers it

| P5 finding (`results/p5_review.md`) | P7 design |
| --- | --- |
| HIGH (1): the option sets at t − 1 s and t − 2 s were anchored on the eventual passer; another teammate was nearer the ball in 29% of moments at 1 s and 55% at 2 s | Each lag's option set is anchored on **the holder committed at that lag** under the causal possession rule (core block R). A lag without an attacking-team holder has no option set and an availability flag of 0. A test checks that the anchor is the holder at t − k and not the holder at t. |
| HIGH (2): only moments 0.2 s before a pass | **Whole-possession sampling:** any 1 s grid moment with a committed attacking-team holder, whatever happens next (dribbles, holds, shots, losses). The ball in the opponent's box is allowed. |
| MEDIUM: moments located retrospectively from later ball motion; eligibility from provider pass labels | Fixed 1 s grid; eligibility reads tracking rows at or before t only; no event field is read for selection. |
| MEDIUM: event-based turnover proxy | The outcome is tracking-only (a defending-team holder in the window), the core's regain rule, with a strict lower bound and period-end censoring. |
| The SPD − SP CI crossed 0 (−0.0005 [−0.0018, +0.0008] on 5,362 moments) | Same sample size per match (600), a single registered primary contrast, the core's paired match-level bootstrap and exact wording. P7 does not claim more power than P5; an increment that P5's interval could not separate from 0 may again not be established. |
| Scope overstated in P5's reports | The decision wording is fixed below; every other contrast is labelled descriptive. |

## Matches

- **Development:** `metrica_game_1` (sampling index 99). Used only for the outcome-free profile below and, after this commit, for the dev smoke (where the core's dev mode allows outcomes). Never in a fit or a test.
- **Evaluation (9),** in the registered order (the index is the sampling seed component): `metrica_game_2`, `metrica_game_3`, `DFL-MAT-J03WMX`, `DFL-MAT-J03WN1`, `DFL-MAT-J03WOH`, `DFL-MAT-J03WOY`, `DFL-MAT-J03WPY`, `DFL-MAT-J03WQQ`, `DFL-MAT-J03WR9` (`experiments.core.config.EVAL_MATCHES`).

## What was known or looked at before this commit

- **Known results on these 9 matches.** P5's results (`regain_5s` and `regain_3s`, event-based, on pre-pass moments; SPD − SP, SP − S, PD − P, the mechanism slopes) and its review. P3b's results (`turnover_3s`). These motivate the question; P7's outcome, moments and anchoring differ, but the populations overlap. **P6 never joined an outcome** (`results/p6_review.md`, run paused before the join), so no tracking-based regain label exists on any evaluation match.
- **Read:** `docs/RESEARCH_PLATFORM.md`, `experiments/core/`, the module template, P6 on the core, the P5 and P6 plans.
- **Outcome-free Game 1 profile** (scratch scripts, not committed; recorded in `results/p7_frozen_config.json` → `dev_profile`): the eligibility counts under P6's spec and under P7's spec, the sample allocation, the lag-holder availability and holder-change counts, and the option-set demand. No outcome, event or option label was read.
- **Nothing on any evaluation match.** No P7 moment, feature, option set or outcome has been computed there.

## Moments (outcome-blind, tracking rows ≤ t only)

Everything below is the core (`experiments.core.tracking`, `possession`, `moments`), with the registered values inherited unchanged from P6 so that P7 shares P6's moments and option sets.

- **In play:** P6's rule (ball tracked, inside the pitch ±1 m, IDSSE `BallStatus` = 1).
- **Possession at t:** P6's causal rule (control radius 1.5 m, tie margin 0.5 m, dwell 0.32 s; `results/p6_frozen_config.json`). Not recalibrated. The holder at t is the committed player; the **attacking team** is the holder's team, the **defending team** the other one.
- **Attack direction:** P6's centroid rule at each period start.
- **Grid:** every 1.0 s from the first row of each period; the last row with time ≤ g, within 0.1 s, in play.
- **Eligibility,** in this order, each moment counted at the first failing check, per match:
  1. `contested`, 2. `loose`, 3. `unknown` (the committed state);
  4. `direction_unknown`;
  5. `lag_row_missing`: no row of the same period within 0.1 s of t − 1 s or t − 2 s;
  6. `no_teammates`: the holder has no tracked teammate at t;
  7. `pressure_unavailable`: fewer than 4 tracked defending-team players at t or at t − 1 s (P5's hull needs the goalkeeper plus at least 3 outfield players).
  - The ball in the opponent's box is **not** an exclusion.
- **Lag rows:** the row of the same period nearest t − k (k = 1 s, 2 s), within 0.1 s.

### Sample (pre-registered; nested in P6's sample)

To maximise the shared option cache, P7's sample **contains P6's registered sample** and is still a stratified simple random sample of P7's population with (up to rounding) equal inclusion probabilities.

- **Population U** of a match: P7's eligible moments.
- **P6 population A ⊆ U:** the moments that are also eligible under P6's moment spec (ball not in the box, and P6's `structure_unavailable` check with X = 13.0 m). The rest, **E = U \ A**, are the extra moments (ball in the box, or fewer than 6 tracked defending outfield players at t, t − 1 s or t − 2 s, while P7's checks pass). If a P6-eligible moment were not P7-eligible it would be dropped (A is defined as the intersection).
- **Strata:** ball third at t (defensive, middle, attacking; attacking coordinates) × population (`p6`, `extra`), in the order (defensive, p6), (defensive, extra), (middle, p6), (middle, extra), (attacking, p6), (attacking, extra); stratum index s = 0..5.
- **N = 600 moments per evaluation match,** allocated proportionally to the six stratum sizes by largest remainder (ties in the order above; `experiments.core.moments.allocation`). All of a stratum is taken if its allocation reaches its size.
- **Within a `p6` stratum** with allocation k:
  - B = P6's registered sample in that stratum (`experiments.core.moments.sample` on A with P6's seed 20261215, N 400 and third strata; exactly P6's draw);
  - if k ≥ |B|: B plus a simple random sample of k − |B| from the stratum's other moments, `numpy.random.default_rng((20261219, i, s)).choice(n, k − |B|, replace=False)`;
  - if k < |B| (possible only with small samples, e.g. the dev smoke): a simple random sample of k from B with the same generator.
  - Either way the result is a simple random sample of size k from the stratum (B is one, and a simple random top-up from the remainder keeps it one).
- **Within an `extra` stratum:** a simple random sample of k with `default_rng((20261219, i, s))`.
- i is the match's registered index (99 for Game 1). The sample is drawn after eligibility and before any outcome exists, and is put back in stream order.
- **Expected overlap:** on Game 1 the 600-moment sample contains all 400 of P6's moments (`dev_profile`).

## Features (tracking rows ≤ t only; no event field)

Coordinates are the attacking team's. Velocities are the 0.2 s backward differences (0 where invalid).

### B: baseline (12, core block B)

`ball_x_att_m`, `ball_y_dev_m`, `ball_goal_dist_m`, `ball_goal_angle_rad`, `ball_speed_mps`, `holder_speed_mps`, `pc_box_share`, `pc_z14_share`, `n_def_goalside`, `def_line_height_m`, `nearest_def_m`, `nearest_def_closing_mps` (definitions in `experiments/core/features/baseline.py` and `results/p6_plan.md`). A moment whose pitch control is unavailable has no B; it is dropped after sampling and counted (`pitch_control_unavailable`).

### P: pressure kinematics on the holder at t (6, core block P with prefix `p_`)

P5's arithmetic, anchored on the holder committed at t.

| feature | definition |
| --- | --- |
| `p_opp_within_5m`, `p_opp_within_10m` | tracked defenders within 5 m / 10 m of the holder |
| `p_closing_5m_mean_mps`, `p_closing_10m_mean_mps` | their mean closing speed (positive = closing; 0 if none) |
| `p_def_hull_m2` | hull area of the defending outfield players at t (goalkeeper = the defender with the largest attacking x) |
| `p_def_hull_d1s_m2` | hull(t) − hull(t − 1 s) |

The core block also returns `p_nearest_def_m`, `p_nearest_def_closing_mps` and `p_carrier_speed_mps`. They are the same quantities as B's `nearest_def_m`, `nearest_def_closing_mps` and `holder_speed_mps`, so they are not entered twice (P5's "appear once" rule). The pressure kinematics in the models are therefore B's two nearest-defender features, the holder's speed, and the six above.

### R: holder-anchored RTON options (14, core block R)

- **Option sets:** P3b's `option_set` under the frozen P3b configuration (`OptionConfig.frozen_p3b()`, originally keyed `73dece0878`, now `8ad13183…`, see Amendments; contact 7/4 m, capture 12 m/s, shifts ±1 m and ±1 m/s), no recalibration, from the shared core cache.
- **Anchoring:** at t, t − 1 s and t − 2 s, the origin is **the holder committed at that row**, if that holder plays for the attacking team (`experiments.core.features.rton.demand` → `moments.lag_holder(trk, states, row, team)`). The holder at t − k may be a different teammate from the holder at t; it is never replaced by the holder at t.
- Counts at t: `n_safe` (robust), `n_risky` (fragile), `n_closed`, `n_safe_fwd` (robust and ahead of the holder). Unknown labels and teammates closer than 1 m are not counted (P3b rule).
- Changes: `<count>_d1s`, `<count>_d2s` = count(t) − count(t − k), for the four counts.
- **Availability flags** `r_avail_1s`, `r_avail_2s`: 1 if the lag has an attacking-team holder (and so an option set), else 0; the lag's changes are then 0. The flags are part of R.

### Descriptive only (not in any model)

`holder_ball_m` (holder–ball distance at t), and `holder_changed_1s`, `holder_changed_2s`: 1 if the lag has an attacking-team holder who is a different player from the holder at t.

## Outcomes (joined only after every feature exists; through `experiments.core.outcomes.labels.join`)

τ = t(row t). Windows are `(τ, τ + h]` over rows of the same period (strict lower bound).

- **Defending-team holder row:** a row whose committed possession state is a player of the defending team (the same causal rule as at t).
- **`loss_5s` (primary):** 1 iff a defending-team holder row exists in `(τ, τ + 5 s]`; else 0. This is the core `regain_5s`, named from the attacking team's side.
- **`loss_3s` (secondary):** the same with 3 s (the core `regain_3s`).
- **Censoring:** if τ + h is after the period's last tracking row, the moment is excluded from that outcome **whatever happened**, and counted (`period_end`). Each outcome counts its own exclusions.
- **Consequences of the tracking rule, stated up front:** a ball that goes dead and is restarted by the defending team counts as a loss only if the defending team's taker becomes the committed holder within the window; a ball that goes dead with no defending-team holder before τ + h is a 0. A brief defending-team touch shorter than the 0.32 s dwell is not a holder row.

## Models

Leave one match out over the 9 evaluation matches; logistic regression (L2, C = 1, lbfgs, max_iter 2000), every feature standardised on the training folds only (`experiments.core.evaluation.lomo_predict`). Game 1 never enters a fit or a test (the core refuses it).

| model | features | role |
| --- | --- | --- |
| **B** | B (12) | reference |
| **BP** | B + P (18) | pressure kinematics |
| **BPR** | B + P + R (32) | pressure + the holder's options and their change |
| BPRs | B + P + the 4 counts at t (22) | descriptive: static options only |

## Decision

- **Primary contrast: BPR − BP** in per-moment log-loss of `loss_5s`. The statistic is the moment-weighted mean of the per-match mean differences.
- **95% CI:** paired match-level percentile bootstrap over the 9 held-out matches, 2,000 resamples, `numpy.random.default_rng(20261213)` (`experiments.core.evaluation.contrast`).
- **Decision rule (the core's exact wording):**
  - whole CI below 0 → "**the ball-holder's option features add value under this design**";
  - otherwise → "**an increment was not established**".
  - No other contrast can change the decision.

## Secondary and descriptive results (same bootstrap; never a decision)

- **BP − B on `loss_5s`** (do pressure kinematics add to the baseline?), descriptive.
- **`loss_3s`:** BPR − BP and BP − B.
- BPR − BPRs on `loss_5s`: do the 1 s / 2 s changes add to the counts at t?
- BPR − BP on the 7 IDSSE matches only and the 2 Metrica matches only (two matches cannot give an informative interval).
- BPR − BP refitted on the moments with both lags available (`r_avail_1s = r_avail_2s = 1`).
- Log-loss, Brier, ROC-AUC and ECE (10 equal-width bins), per held-out match and pooled, for every model and both outcomes; BPR coefficients fitted on all 9 matches.
- Counts per match: grid moments, exclusions by reason, eligible (`p6`, `extra`), sampled, pitch control unavailable, analysed, positives, censored; lag availability and holder-change rates at 1 s and 2 s; the `loss_5s` rate by `n_safe_d1s` bin (≤ −2, −1, 0, +1, ≥ +2) among moments with `r_avail_1s = 1`.

## Leakage and correctness tests (written before results are read)

In `experiments/modules/p7_pressing/tests/`, on synthetic matches with fast RTON settings:

1. **Future mutation** (core `guards.leakage.check_future_mutation`): every tracking array and the ball status after t replaced; possession, eligibility, the sample, the option demand, and B, P, R must be bitwise identical.
2. **Event mutation** (core `check_event_mutation`): the feature pipeline takes no events and is unchanged.
3. **Injected leaks caught by the harness:** a P-like feature reading row t + 5 and an R anchored on the holder at t + 1 s must both fail the future-mutation check (asserted in the tests, not committed as code paths).
4. **Lag-holder correctness:** when the ball moves from teammate A (holder at t − 1 s) to teammate C (holder at t), the 1 s option set is requested for A at the t − 1 s row, not for C; a defending or loose lag gives no request and a 0 flag; the holder-changed flag is set.
5. **Censoring and bounds:** `loss_5s` / `loss_3s` are None (period_end) when τ + h passes the period end whatever happened; a defending holder exactly at τ does not count, at τ + h it counts, after τ + h it does not; attacking-team holders are not a loss.
6. **Sampling:** the sample contains P6's registered sample whenever allocations allow; it is deterministic and outcome-blind; allocations sum to N.
7. **Freeze check:** a registered access is refused while any frozen file or the module code is uncommitted or modified.
8. **Dev-mode guard:** outcomes on an evaluation match with a dev access raise `OutcomeAccessError`; evaluation refuses Game 1.
9. **Isolation:** `features.py` never imports outcome code (static and runtime).
10. **Wording:** the supported sentence ends in "add value under this design"; BP ⊂ BPR.

## Compute

- Option sets per moment on Game 1: 1,345 tasks for 600 moments (2.24 per moment), 1,081 unique sets, of which 777 are P6's (`dev_profile`).
- The evaluation-match demand beyond P6 (and rest defence, if queued) is computed outcome-free with `python -m experiments.core.batch --queue <queue> --plan-only` after the code is committed, and reported in the Phase B hand-over. It is not a registered quantity: the run computes whatever the demand is, with no fallback.
- Runtime is reported as elapsed worker wall time.

## Amendments before the Phase C review (no P7 result existed on any match)

1. **2026-12-20, option-cache key (core fix after the Codex core review).** The core's `OptionKey` now carries the full SHA-256 of backend, settings and RTON source revision plus the tracking checksum, so the frozen P3b settings (`OptionConfig.frozen_p3b()`, **unchanged**: contact 7/4 m, capture 12 m/s, shifts ±1 m and ±1 m/s) are now keyed `8ad13183…` instead of the 10-character `73dece0878`. Nothing registered changes: same settings, same anchoring, same sample. Sets computed under the old key are not reused, so the Game 1 dev smoke recomputed its sets.
2. **2026-12-20, outcome access.** `loss_5s` / `loss_3s` use only the public guarded `join` (the core's private window and accounting helpers are no longer importable); the labels are unchanged.
3. **2026-12-20, causal attack direction (core fix).** Re-checked on Game 1: the dev profile in `results/p7_frozen_config.json` (grid, exclusions, eligibility, allocation, lag holders, option demand) is reproduced exactly (`tests/test_dev_profile.py`).

4. **2026-12-21, option-cache identity (Codex pre-run review, MEDIUM).** The round-3 core keys the frozen P3b settings as `0c5c17b93deeaa136b44692f632ae0ed3350cd2f119643a70c20f36ba26bbd99`. The implementation is `experiments.core.options.compute:rton_option_set`, revision digest `41d00110…`, from core `04f8cbd` (option-input change `3614163`). This replaces `8ad13183…` (round 1) and `73dece0878` (pre-review) in `results/p7_frozen_config.json`; those are kept there as historical keys. **No RTON setting changes, only the key format and source revision.** A test fails if this checkout's key differs from the frozen one, so the identity is re-verified on the approved checkout before cache reuse is planned.
5. **2026-12-21, evaluation robustness (Codex pre-run review, MEDIUM).** No definition changes.
   - The primary BPR − BP on `loss_5s` is computed and persisted first.
   - A decision is issued only if all nine registered matches have labelled moments and every leave-one-match-out training fold contains both outcome classes. Otherwise the primary is reported as "not estimable (reason)" and no decision sentence is issued.
   - Every secondary and descriptive estimate fails soft and is reported as "not estimable (reason)". This covers refits, provider subsets, the both-lags subset, coefficients, scores and non-finite intervals. None of them can abort or alter the primary.
6. **2026-12-21, clarifications (Codex pre-run review, LOW).** No definition changes.
   - P7's sample contains P6's registered moments only where those moments are P7-eligible and the stratum allocation reaches P6's draw. This holds on Game 1; reuse is reported as measured.
   - BPR − BPRs adds the eight lag deltas **and** the two lag-availability flags to the counts at t. It does not isolate shrinkage, and availability itself can carry information.
   - The report also renders per-match scores, the BPR coefficients, eligibility exclusions and per-outcome censoring counts.
7. **2026-12-21, primary isolation and provider contrasts (Codex re-check, MEDIUM and LOW).** No registered definition changes; no P7 result exists on any evaluation match.
   - Before `primary.json` is written (atomically: a temporary file, then a rename), only BP and BPR are fitted. B and BPRs, which only descriptive contrasts use, are fitted afterwards, each under its own guard. A failure in either makes only the contrasts and scores that use it "not estimable (reason)".
   - The IDSSE-only and Metrica-only BPR − BP contrasts are paired contrasts of the **full-cohort** leave-one-match-out predictions on that provider's held-out matches. Nothing is refitted within a provider. Each contrast is not estimable only if a registered provider match has no held-out rows or the paired predictions are not finite. Class balance within the provider subset is not required. This removes the narrowing that amendment 5 introduced in the implementation, restoring the registered contrast.
   - The report renders per-match moments, positives, log-loss, Brier, AUC and ECE for every model.

## Reproduce

```bash
python -B -X utf8 -m pytest experiments/modules/p7_pressing/tests -q -p no:cacheprovider
python -B -X utf8 -m experiments.core.batch --queue experiments/modules/p7_pressing/dev_smoke.yaml --status <scratch>/status.md   # Game 1 only
python -B -X utf8 -m experiments.core.batch --queue experiments/modules/p7_pressing/queue.yaml --plan-only                         # demand only
```
