# P8 pre-registration: does rest-defence structure predict the danger conceded after a turnover?

**Status: frozen before any P8 analysis code exists and before any P8 feature, option set or label is computed on an evaluation match.** This file and `results/p8_frozen_config.json` are committed first. The git commit order is the proof:

1. this plan and the frozen P8 config (with the module's pointer `plan.md` and `config.json`);
2. the module code (`experiments/modules/p8_rest_defence/`) and its tests;
3. after Phase C approval and the Phase D overnight run: `results/p8_experiment.md` (generated), then `results/p8_review.md` (by hand).

The batch runner refuses a registered run unless this file, `results/p8_frozen_config.json`, the module's `plan.md` and `config.json` and the module's code directory are committed and unchanged (`experiments.core.guards.freeze`). Any later change is listed under "Deviations" in `results/p8_review.md`, with its reason.

"An increment was not established", and "underpowered", are acceptable answers. They will be reported plainly.

## Research question

While a team is in possession, **does the structure of its rest defence at time t predict the danger it concedes if it loses the ball within the next 5 s, beyond ball location and standard pitch control?** The structure covers:
- the players behind the ball;
- the height, width and compactness of the rest-defence line;
- the numerical balance against the opponents' most advanced players;
- the space behind the last line;
- how all of this changed over the last 1–2 s.

A secondary, **exploratory and purely descriptive** question asks whether the opponent's RTON options just after the turnover go with that danger.

## What earlier reviews required, and how this design answers them

| lesson | P8 design |
| --- | --- |
| P3b (a), P5 MEDIUM: moments located retrospectively from later ball motion | Fixed 1 s grid with causal tracking possession (`experiments.core.moments`). Whether a grid row is used depends only on rows ≤ t. |
| P3b (b), P2: eligibility shaped by outcome-related provider labels | No event field is read for selection or features. Possession comes from tracking only. |
| P5 HIGH (1): lagged quantities anchored on the eventual passer | RD at each lag is computed for the in-possession team at that lag row. The player excluded as the ball carrier is the **holder committed at that row**. |
| P5 HIGH (2): only moments just before a pass | Whole-possession census: every eligible moment with an in-possession holder, whatever happens next. |
| P3b (c): outcome window without a strict lower bound | The turnover window is `(τ, τ + 5 s]` and the danger window `(τ_D, τ_D + 10 s]`, both strict (core `windows`). A unit test pins both bounds. |
| Conditioning on an outcome can hide selection | The decision is on the conditional outcome. The **unconditional joint event** (turnover, then danger) and the turnover itself are reported alongside it, with the same models. |
| Post-t information inside a "feature" | The exploratory post-turnover option count lives on the outcome side. Its name is prefixed `post_`. The model builder refuses it, and a test checks that it cannot reach a predictive feature set (see "Exploratory"). |
| P5: elapsed worker time labelled CPU | Runtime is reported as elapsed wall time. |
| P5: scope overstated | Fixed decision wording below. Every secondary and exploratory result is labelled descriptive. |

## Matches

- **Development match:** `metrica_game_1`, used only for:
  - the outcome-free RD calibration;
  - the dev-mode event-count estimate below;
  - the outcome-free smoke run.

  It never enters a fit or a test.
- **Evaluation matches (9),** in the registered order of `experiments.core.config.EVAL_MATCHES`: `metrica_game_2`, `metrica_game_3`, `DFL-MAT-J03WMX`, `J03WN1`, `J03WOH`, `J03WOY`, `J03WPY`, `J03WQQ`, `J03WR9`.
- Tracking is the P3 cache (25 Hz, backward-difference velocities), via `experiments.core.tracking`.

## What was looked at before this commit

- **Read:** the core library (`experiments/core/`), the module template, the P6 module, `docs/RESEARCH_PLATFORM.md`, `results/p6_plan.md`, and `results/p3b_review.md` and `results/p5_review.md`.
- **Code before this commit:** none in the repository. One scratch script, not committed, ran on Game 1 only. It used core functions and the moment rule written below. Its logic is committed after this plan as `experiments/modules/p8_rest_defence/calibrate.py`, which must reproduce the numbers below exactly.
- **Game 1, outcome-free:**
  - grid 3,483 moments, eligible 1,980;
  - exclusions: loose 1,376, unknown 76, contested 50, lag row missing 1; no moment failed `structure_unavailable` or `rest_defence_unavailable`;
  - distribution of `rd_n_behind`: p10 / p25 / p50 / p75 / p90 = 0 / 1 / 4 / 6 / 7, mean 3.74; median by third: defensive 0, middle 4, attacking 6;
  - feature runtime: B 0.8 ms and D 1.3 ms per moment.
- **Game 1, dev-mode outcomes** (allowed by `guards.devmode` on Game 1 only). These were used **only** for the event-count estimate. No RD feature was tabulated against any outcome.
  - uncensored moments: 1,980;
  - turnover within 5 s: 392 (19.8%);
  - danger within 10 s of the turnover: 23 moments (5.9% of turnovers; 1.16% of all moments);
  - distinct turnovers: 162; distinct danger episodes: 15 (box entry 15, shot 4);
  - by third, (moments, turnovers, positives): defensive (552, 68, 12), middle (967, 131, 8), attacking (461, 193, 3);
  - P6-style 400-moment sample (seed 20261215, third strata): 77 turnovers and 4 positives.
- **Evaluation matches:** nothing. No tracking row, possession state, feature, option set, outcome or event of an evaluation match was read for P8.

## Moments

### In play, possession, direction

These are the core rules, unchanged, with P6's frozen possession parameters:
- control radius 1.5 m;
- tie margin 0.5 m;
- dwell 0.32 s (`results/p6_frozen_config.json`, calibrated on Game 1 by P6).

The **in-possession team A** is the team of the holder committed at t. The opponent is **team B** (the core's "defending" team). Coordinates are A's attacking coordinates: A attacks towards x = L, and A's own goal is at x = 0. A row is in play under the core `tracking.in_play` rule.

### Grid and eligibility (outcome-blind)

- **Grid:** every 1.0 s from the first row of each period; a grid row is used if it is within 0.1 s of the grid time and in play (core `moments`).
- **Lags:** 1 s and 2 s (the nearest row of the same period within 0.1 s).
- **Eligibility,** in this order. Each moment is counted at the first failing check, per match:
  1. `contested`;
  2. `loose`;
  3. `unknown`;
  4. `ball_in_box` is **switched off**. A team attacking inside the opponent's box is exactly when rest defence matters.
  5. `direction_unknown`;
  6. `lag_row_missing`;
  7. `no_teammates`;
  8. `structure_unavailable`: fewer than 6 tracked B outfield players at t, t − 1 s or t − 2 s (core D's check, needed for the secondary contrast);
  9. `rest_defence_unavailable`: fewer than 6 tracked A outfield players at t, t − 1 s or t − 2 s.

### Sample: a census, with P6's seed and strata carried

- **Every eligible moment is analysed (census).** The predictive models (B, RD, D) need **no option set**, so a sample is not needed to save RTON compute. The Game 1 estimate shows that a 400-moment sample would give about 4 positives per match, about 36 in total, which cannot support any decision.
- For conformity, the moment spec carries P6's sampling seed (20261215) and its ball-third strata (defensive, middle, attacking at L/3 and 2L/3). With a census, `core.moments.sample` returns every eligible moment and draws nothing.
- **Period-end censoring (outcome-blind):** a moment is excluded from every outcome, and counted (`period_end`), if τ + 15 s is after its period's last tracking row. 15 s is the longest span any label can read: 5 s to the turnover plus 10 s of danger. The rule depends on τ only, so it cannot select on whether a turnover happened.

## Features (tracking rows ≤ t only; no event field)

### Definitions shared by RD

At a row r of moment m:

- **A outfield players:** A players tracked (finite) at r, minus A's goalkeeper. The goalkeeper is taken as the tracked A player with the **smallest** attacking x (the mirror of P5's rule for the defending team).
- **Rest players:** the A outfield players minus the ball carrier, which is the holder committed at row r if that holder is an A player (core possession, rows ≤ r). If no A player holds the ball at r, nobody is removed.
- **B outfield players:** B players tracked at r, minus B's goalkeeper (the tracked B player with the largest attacking x, the core rule).
- **Most advanced opponents:** the B outfield players with the smallest attacking x (closest to A's goal): opp1 first, then opp2.
- **Rear block:** the **K = 4** rest players with the smallest attacking x.
  - K was calibrated outcome-free on Game 1, as the median `rd_n_behind` over the eligible Game 1 moments (4.0), clipped to [3, 5].
  - It is the only RD threshold. No other RD constant was tuned.

### RD: rest defence (14 features)

Static, at t:

| feature | definition |
| --- | --- |
| `rd_n_behind` | rest players with attacking x strictly less than the ball's (behind the ball) |
| `rd_line_height_m` | mean attacking x of the rear block (rest-defence line height) |
| `rd_width_m` | max − min y of the rear block |
| `rd_hull_m2` | convex-hull area of the rear block (P5 `hull_area`) |
| `rd_space_behind_m` | smallest attacking x of the rest players: the depth of the space between A's last outfield line and its goal line |
| `rd_opp1_gap_m` | x(opp1) − smallest x of the rest players; negative when the most advanced opponent is behind A's last line |
| `rd_2v1_margin` | (rest players with x < x(opp1)) − 2; ≥ 0 means at least a 2v1 against the most advanced opponent |
| `rd_3v2_margin` | (rest players with x < x(opp2)) − 3; ≥ 0 means at least a 3v2 against the two most advanced opponents |

Deterioration, at 1 s and 2 s: `<f>_d1s = f(t) − f(t − 1 s)` and `<f>_d2s = f(t) − f(t − 2 s)` for f in `rd_n_behind`, `rd_space_behind_m` and `rd_hull_m2` (6 features). Each lag is computed at its lag row with the same rules: that row's ball position, goalkeepers and committed carrier.

RD is kept to 14 features on purpose: the event count is small (see below).

### B (12) and D (18), core blocks, unchanged

- **B:** `experiments.core.features.baseline`, for team A: ball geometry, speeds, A's pitch control of the opponent's box and zone 14, B's line height and goal-side count, and pressure on the holder.
- **D:** `experiments.core.features.structure.defensive` with P6's displacement X = 13.0 m, for team B's defensive structure at t and its 1 s and 2 s deltas.
- A moment whose pitch control is unavailable is dropped and counted (`pitch_control_unavailable`). RD and D are always available on eligible moments.

## Outcomes (joined only after every feature exists; guarded)

Code: the module's `outcomes.py`, built only on `experiments.core.outcomes` (strict windows, `join`, `require(access, match)`). τ = t(row t).

1. **Turnover (`turnover_5s`):** the core `regain_5s` from A's point of view. D is the **first row in `(τ, τ + 5 s]` whose committed holder is a B player** (core possession), and `turnover_5s = 1` iff D exists. τ_D = t(D). This includes losses through the ball going dead and a B restart, because the possession rule commits the B restart taker. Those are kept, and the share of turnovers with a dead-ball row in `(τ, τ_D)` is reported.
2. **Danger after the turnover (`danger_after_turnover`, PRIMARY outcome),** defined only when `turnover_5s = 1`. It is 1 iff, within `(τ_D, τ_D + 10 s]`, either:
   - **B enters A's penalty area with possession maintained.** This is the core `box_entry` rule from B's side. E is the first in-play row with the ball in A's box, H the first row with an A holder; the condition holds iff E exists and (no H, or E < H).
   - **B shoots.** This is the core `shot` rule from B's side: a B shot event with event-clock time in the window, same period. IDSSE event times carry about ±1 s of clock noise; Metrica events are frame-stamped.

   It is computed by calling the core label functions on a reference moment at row D with B as the attacking team.
3. **Unconditional joint event (`turnover_then_danger`, reported with every model):** 1 iff `turnover_5s = 1` **and** `danger_after_turnover = 1`; 0 otherwise. It is defined on every uncensored moment.

**Conditioning and censoring, explicitly:**

- **Censoring:** a moment is excluded from all three outcomes iff τ + 15 s is after its period's last tracking row. Since τ_D ≤ τ + 5 s, the danger window can then never be censored.
- **Conditioning:** the primary analysis set is the uncensored, analysed moments with `turnover_5s = 1`. Moments without a turnover are not in it; they are negatives of `turnover_then_danger`.
- **Shared episodes:** consecutive moments of one possession usually share the same turnover row D, and so the same danger label. An **episode** is a distinct (match, D) pair. The match-level bootstrap accounts for this dependence. Event counts are reported both as moments and as episodes.

## Models

LOMO over the 9 evaluation matches, using the core `evaluation` library:
- logistic regression with L2, C = 1, lbfgs, max_iter 2000;
- features standardised on the training folds only;
- Game 1 in neither fold.

| model | features |
| --- | --- |
| **B** | B (12) |
| **B+RD** | B + RD (26) |
| B+D | B + D (30) |
| B+RD+D | B + RD + D (44) |

No model may contain a `post_` column. The model table builder raises if one is requested.

## Decision

- **Primary contrast: (B+RD) − B** in per-moment log-loss of `danger_after_turnover`, on the conditional analysis set. The statistic is the moment-weighted mean of the per-match mean differences (core `contrast`).
- **95% CI:** match-level percentile bootstrap over the 9 held-out matches, 2,000 resamples, `numpy.random.default_rng(20261213)` (core).
- **Minimum-events rule (pre-registered here, before any evaluation data):** the primary analysis is **adequately powered** only if both of these hold:
  - at least **100 distinct danger episodes** in the conditional analysis set over the 9 evaluation matches;
  - at least **6 of the 9** evaluation matches with **≥ 5 positive moments**.

  Otherwise the verdict is **"underpowered"**, the decision is the core's "**an increment was not established**" whatever the CI, and the contrast is reported as descriptive.
- **Decision rule (core wording, exact):**
  - adequately powered and the whole CI below 0 → "**the rest-defence features add value under this design**";
  - otherwise → "**an increment was not established**" (with "underpowered" stated when the rule above failed).
  - No other contrast can change the decision.

### Expected event count and the power concern (from Game 1 alone)

- **Game 1 extrapolation.** Game 1 gives 23 positive moments and 15 danger episodes, from 392 turnover moments. If the 9 evaluation matches are like Game 1, that is about 207 positive moments and **135 episodes**, in about 3,500 conditional moments.
- **The threshold.** 100 episodes is about 75% of that expectation, and about 7 episodes per RD parameter.
  - It is below the conventional 10 events per parameter.
  - Moment-level positives (about 207) give about 15 per RD parameter.
  - The L2 penalty and the paired contrast make the threshold workable, not comfortable.
- **Why the verdict may well be "underpowered".** If the evaluation matches have 25% fewer turnover-then-danger episodes than Game 1, the rule fails. Even if it passes, a small RD effect may not be detectable: the CI is driven by 9 match-level means.
- **Where the danger sits.** On Game 1 most danger comes from turnovers in A's defensive third (12 of 23 positives). Ball location (B) already describes that, so RD's increment has to come from elsewhere.

### Secondary and descriptive results (same bootstrap; never a decision)

- **(B+RD+D) − (B+D)** on `danger_after_turnover` (secondary contrast, descriptive).
- **(B+RD) − B and (B+RD+D) − (B+D)** on `turnover_then_danger`, the unconditional joint event. A gain that shows up only conditionally, and not unconditionally, is reported as a possible selection effect.
- **(B+RD) − B on `turnover_5s`.** Does RD predict losing the ball at all? This decomposes the joint event.
- The primary contrast on the 7 IDSSE matches only and on the 2 Metrica matches only. Two matches cannot give an informative interval.
- Log-loss, Brier, ROC-AUC and ECE (10 bins), per match and pooled, for every model and outcome.
- RD coefficients of B+RD fitted on all 9 matches (descriptive).
- **Counts:**
  - grid moments and exclusions per check;
  - censored and analysed moments;
  - turnovers and the share via a dead ball;
  - positives as moments and as episodes, per match and per third;
  - the minimum-events rule's inputs.

## Exploratory (clearly labelled; information after t; never predictive)

- **`post_opp_n_safe`:** the number of robust (safe) options of **the B holder committed at row D** (the first B-holder row after the turnover), from the RTON option set at row D anchored on that holder. It uses B's attacking direction and the frozen P3b settings (`results/p3b_frozen_config.json`, cache key `73dece0878`), with P3b's counting rule (core `rton.counts`). `post_opp_n_safe_fwd` is the same count restricted to options ahead of the holder.
- **It uses rows after t, so it is an outcome-side quantity.**
  - It is computed in the module's outcome stage, after the guarded join, and only for turnover moments.
  - It is never part of a feature row.
  - It never enters a model: the model builder raises on any `post_` column.
  - It is not referenced by `features.py`. The tests check all of this statically and at run time.
- **Reported only as descriptive correlates,** over distinct turnover episodes:
  - the danger rate by `post_opp_n_safe` in {0, 1, 2, 3, ≥4};
  - the Spearman rank correlation between `post_opp_n_safe` and `danger_after_turnover`, with a match-level bootstrap interval (2,000, seed 20261213).

  Every line is labelled "EXPLORATORY (uses information after t; not a prediction at t)".
- **Compute:** one option set per distinct (D, B holder). Game 1 has 162 distinct turnovers. The extrapolation is about 1,460 sets over the 9 matches, or about **1.0 h** of wall time at P6's 2.6 s per set on 14 workers. These sets depend on outcomes, so the outcome-blind demand planner cannot schedule them; the module computes them in its outcome stage through `OptionCache.ensure` (shared cache, machine-wide RTON lock). Their overlap with P6's or P7's sets, which are anchored on the in-possession holder at grid rows, is negligible.

## Leakage and correctness tests (written before results are read)

In `experiments/modules/p8_rest_defence/tests/`:

1. **Future mutation** (core harness): after mutating every tracking array and the ball status after t, the moments, eligibility, B, D and RD are bitwise identical.
2. **Event mutation:** the outcome-free stage takes no events.
3. **Injected leaks:** an RD variant that reads row t + 5, and one that removes the carrier using a look-ahead possession, must both be caught by the harness.
4. **Isolation:** `features.py` and `rd.py` import no outcome code (AST and clean-interpreter checks). No model or feature list contains a `post_` name. The model-table builder raises on one. A feature row never carries an outcome or `post_` key.
5. **RD geometry on synthetic frames with known answers:**
   - counts behind the ball;
   - the carrier and goalkeeper exclusion;
   - the rear block;
   - width, height and hull;
   - the gap to opp1;
   - the 2v1 and 3v2 margins;
   - the 1 s and 2 s deltas;
   - mirrored attacking direction gives identical values.
6. **Outcomes:**
   - strict bounds: a turnover exactly at τ does not count, at τ + 5 s it does, after it it does not; the same for danger relative to τ_D;
   - possession-maintained danger: an A holder before the entry gives 0;
   - B shot only, same period;
   - danger undefined without a turnover;
   - joint event = turnover × danger;
   - the censoring rule (τ + 15 s) excludes a moment from all three outcomes.
7. **Dev-mode guard:** outcomes, events and the exploratory stage are refused on every evaluation match with a dev access.
8. **Freeze:** the module's freeze paths cover this plan, the frozen config and the module files. A registered access is refused when they are uncommitted or modified.
9. **Decision:** the exact wording, and the minimum-events rule forcing "an increment was not established" with an "underpowered" verdict.

## Compute

- **Predictive models:** no option set. The demand planner reports 0 new sets for P8's outcome-blind demand.
- **Features:** about 2 ms per moment. A census of about 18,000 moments takes under a minute.
- **Exploratory:** about 1,460 option sets, about 1.0 h (above).
- **Total:** P8 adds about 1 h to an overnight queue that already holds P6 (and P7).

## Reproduce

```bash
python -B -X utf8 -m experiments.modules.p8_rest_defence.calibrate        # Game 1 only; reproduces the numbers above
python -B -X utf8 -m pytest experiments/modules/p8_rest_defence/tests -q -p no:cacheprovider
python -B -X utf8 -m experiments.core.batch --queue experiments/modules/p8_rest_defence/dev_smoke.yaml --stop-after features --status <scratch>/status.md
```

## Amendments (pre-evaluation, 2026-12-21)

Written after the Codex pre-run review (`results/p7_p8_prerun_review.md`, `0017c81`) and **before any evaluation-match outcome, label or option set was computed or read**. None changes a registered definition: moments, features, K, outcomes, censoring, models, contrasts, the minimum-events rule, the decision wording and the exploratory columns are as above. Each records how a case the plan left open is handled.

### A1. The minimum-events rule is applied before any model is fitted

- The rule's inputs (distinct danger episodes; positive moments per match) are counted from the labelled conditional set first, from labels alone.
- **If the rule fails:** the verdict is "underpowered", the decision is "an increment was not established", and the counts are reported (rule inputs, positives and danger episodes per match, outcome counts, by-third counts). **No model is fitted**, so no contrast, score or coefficient is produced, including the descriptive ones. This replaces "the contrast is reported as descriptive" on that path only; the decision is unchanged.
- **If the rule passes:** everything in "Decision" and "Secondary and descriptive results" is computed as registered, with A2.

### A2. A LOMO fold that cannot be fitted is "not estimable"

The plan does not say what happens when a training fold has a single class.

- **Definition:** for each outcome, the fold that holds out match m is **not estimable** if its training rows (the labelled rows of the other evaluation matches with rows for that outcome) contain no positive, no negative, or no row. This is checked from the labels before any fit; a not-estimable fold is never fitted.
- **Handling:** the held-out match gets no out-of-fold prediction for that outcome under any model (the check depends only on the labels, so it is the same for all four models and the contrasts stay paired). It is listed with its reason and is excluded from every contrast and score of that outcome.
- **Primary decision:** "the rest-defence features add value under this design" requires every evaluation match with conditional moments to be estimable. If any is not, the decision is "an increment was not established" and the primary contrast is reported **descriptively** over the estimable matches. A contrast with no estimable match is reported as not estimable.
- **Descriptive results:** computed over the estimable matches. RD coefficients on all 9 matches are not estimable if the conditional set has a single class.
- **Report:** every unavailable value is printed as "not estimable".
- When the rule in A1 passes, at least 6 matches have ≥ 5 positives, so every primary training fold has positives; A2 is a safeguard, not an expected path.

### A3. Missing-ball rule in RD (implemented before features were first computed; recorded now)

- The ball's attacking x at a row r (used only by `rd_n_behind` and its deltas) is the ball at r if it is tracked (valid and finite); otherwise the last tracked ball at an earlier row **of the same period**; otherwise it is undefined. It never reads a row after r.
- An undefined ball makes `rd_n_behind` undefined at that row. A delta `f(t) − f(t − k s)` with either side undefined is set to **0** (no observed change).
- At t itself, eligibility requires a committed holder, which the core possession rule adopts only after rows with a tracked ball in the same period, so the fallback finds a ball. On the 1,980 eligible Game 1 moments no RD (or other predictive) feature is undefined. If an undefined predictive feature at t did occur on an evaluation match, the model fit raises an error; it is not imputed.

### A4. Post-outcome option sets and constants (implementation migration)

- The "Exploratory → Compute" paragraph describes computing the `post_opp_n_safe` option sets inside the module's outcome stage through the shared cache. Since core round 3 they are computed by the batch runner's **post-outcome stage** into a separate namespace (`options_post/`). The cache key is revision-aware (it includes the core's RTON code revision) and no longer equals the legacy `73dece0878` string; the RTON settings are still exactly `results/p3b_frozen_config.json`. The sets reach only the module's exploration hook (`explore`), never the evaluator or a feature row. The column definitions, row D, the bins and the Spearman analysis are unchanged.
- `results/p8_frozen_config.json` supplies the moment spec, K, structure X, the minimum-events rule, the exploratory bins and the dev estimate at run time. Other registered values are constants in the module or the core: the outcome horizons (5, 10 and 15 s), the outcome and `post_` column names, the RD feature lists, the lags, the models and contrasts, the decision wording, and the bootstrap (2,000; seed 20261213). A test checks every one of these constants against the frozen JSON.

### A5. Revision of A1: registered descriptive results stay wherever they are estimable (2026-12-21)

Written after the Codex re-check (`a7a729b`), still before any evaluation-match outcome, label or option set was computed or read. **It replaces A1's "no model is fitted" and keeps everything else in A1.**

- **Primary, rule fails:** unchanged from A1. The verdict is "underpowered", the decision is "an increment was not established", and the primary models of the conditional outcome (B and B+RD) are **not fitted**. So the primary contrast, its IDSSE-only and Metrica-only versions and the RD coefficients are reported as not estimable, with the reason.
- **Registered descriptive results, whatever the rule says:** each one is fitted and reported **if it is estimable on its own**. That means its outcome has labelled moments and at least one LOMO fold whose training labels have both classes (A2; no extra event threshold is introduced). This covers:
  - the secondary contrast (B+RD+D) − (B+D) on `danger_after_turnover`, which fits only B+D and B+RD+D;
  - (B+RD) − B and (B+RD+D) − (B+D) on `turnover_then_danger`;
  - the same two contrasts on `turnover_5s`;
  - the scores of every model that was fitted.

  Each is computed over its own estimable matches, as in A2.
- **Each in its own guard:** the primary result is computed first. Every descriptive output is then computed separately. If one cannot be fitted, it is reported as "not estimable (reason)", the reason is recorded, and the other outputs and the primary decision are unaffected.
- No definition changes: the populations, models, contrasts, rule, wording and bootstrap are as registered.
