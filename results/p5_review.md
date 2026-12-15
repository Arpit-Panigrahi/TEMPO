# P5 review, interpretation and limitations

This file is written by hand and is never generated. `experiments/p5_pressing/report.py` embeds the marked block below at the top of `results/p5_experiment.md` and links to this file. Rerunning `run.py` therefore cannot remove or alter anything here.

The independent review is recorded below as written; the author's interpretation follows it and has been corrected for the review's scope findings. Nothing in this file changes the pre-registered P5 decision (`results/p5_plan.md`, commit `360e95a`).

<!-- review-top:start -->
> ## ⚠ Independent review: INCONCLUSIVE
>
> An independent scientific review of P5 (Codex, 2026-12-15) returned **INCONCLUSIVE**. The pre-registered decision below ("no evidence that shrinkage adds value") stands as computed, and its numbers reproduce. However, the design cannot tell "no effect" apart from "an effect the design obscures". The owner chose to record the review and move on, with no rerun.
>
> **Reproduced by the reviewer:**
>
> | contrast | Δ log-loss [95% CI] |
> | --- | --- |
> | SPD − SP, `regain_5s` (registered primary) | −0.000510 [−0.001790, +0.000785] |
> | SP − S, `regain_5s` (descriptive) | −0.003361 [−0.005126, −0.001956] |
> | SPD − SP, stricter outcome that requires a defending-team possession event (reviewer's check) | −0.000388 [−0.001665, +0.000861] |
> | SP − S, the same stricter outcome (reviewer's check) | −0.002886 [−0.004638, −0.001435] |
>
> The closing-speed mechanism slope is −0.2661 [−0.3203, −0.2192] adjusted and −0.2558 unadjusted.
>
> **HIGH findings**
>
> - **(1) The lagged option sets are anchored on the eventual passer, not on the ball holder.**
>   - Another teammate was nearer the ball in 1,545 of 5,292 snapshots at t* − 1 s and in 2,881 of 5,273 at t* − 2 s.
>   - The reviewer recomputed a sample from the ball-nearest teammate. The count changed in 13 of 18 cases at 1 s and in 14 of 18 at 2 s, with a mean absolute change of 1.78 and 1.89 safe options.
>   - That is large enough to plausibly obscure a signal, and the direction of the bias is unknown.
>   - In the post-hoc subset where the passer was nearest the ball at both lags, SPD − SP = +0.00244 [+0.00088, +0.00430] on 2,266 moments, so there is no sign of a hidden gain there.
> - **(2) Only moments just before a pass are included.** Presses that win the ball from a dribbler before any pass attempt are excluded. The direction of this bias is not identified.
>
> **MEDIUM findings**
>
> - **Selection is retrospective.** Feature timing is correct at fixed moments, but the moments are chosen after the fact (t* is located from later ball motion), and eligibility is inherited from P2/P3b.
> - **The outcome is an event-based turnover proxy.** The strict lower bound on time is implemented correctly. `regain_5s` also counts incomplete passes, and 52 positives have no defending-team possession event. The stricter check above shows they do not drive the result.
> - **The reports overstated the scope.** These overstatements have now been corrected:
>   - `STATUS.md` said the shrinkage "adds nothing measurable"; it now says an increment was not established for the registered proxy;
>   - "pressure kinematics matter more" compared point estimates with no superiority test;
>   - the mechanism slopes are associations, and the Metrica slope comes from only 2 matches;
>   - the generated report called the 3 s contrast "primary" in one place; it is secondary;
>   - elapsed worker time was labelled as CPU time.
>
> **LOW findings**
>
> - The pre-registration chronology checks out: the plan was committed before the code, and the code before any outcome join.
>
> **Conclusion in plain language.**
> - The registered test **did not establish** that the recent shrinkage of safe options predicts a regain within 5 s, beyond static options and pressure kinematics.
> - The design **cannot rule out a real effect**: the lagged option sets are anchored on the passer rather than the ball holder, and only moments just before a pass are studied.
> - Pressure kinematics showed a **reproducible descriptive gain** (also under the stricter outcome), but only on retrospectively selected moments, with no prospective validation.
<!-- review-top:end -->

## Author's interpretation (written after the results were seen)

- **The answer to the research question is split.**
  - **Does pressing go with shrinking safe options?** Descriptively, yes, for closing speed. Moments where the defenders within 5 m were closing faster at t* − 1 s show a larger drop in safe options by t*. Inference uses the match-clustered bootstrap, and it holds on IDSSE (−0.24 [−0.29, −0.20]) and on Metrica (−0.33 [−0.42, −0.27]). The Metrica interval comes from only 2 matches, so it is not informative on its own. This is an association at retrospectively located moments, not an effect of pressing.
  - **Does the shrinkage predict a regain beyond what is already visible at t\*?** An increment was not established for the registered proxy (`regain_5s`). Once the static option counts at t* and the pressure kinematics are in the model, the Δ features move pooled log-loss by −0.0005 (0.1% of SP's 0.5277).
    - The CI is [−0.0018, +0.0008].
    - 5 of 9 held-out matches improve and 4 get worse (per-match Δ from −0.0036 to +0.0025).
    - IDSSE only gives −0.0003 [−0.0018, +0.0012]; the robustness subset (carrier ≤ 2 m from the ball) gives −0.0005 [−0.0020, +0.0011]; `regain_3s` gives −0.0006 [−0.0029, +0.0020].
    - Keeping the 24 moments with a loss candidate at or before t* changes nothing (−0.0005 [−0.0018, +0.0008]).
- **The trajectory carries information, but it is the same information as the current state.** In the ablation, Δ adds a lot to pressure alone (PD − P = −0.0163 [−0.0226, −0.0113]). By construction, `d_safe_1s = n_robust(t*) − n_safe(t* − 1 s)`, so most of that signal is the t* safe count, which S already holds. The pre-registered contrast was built to separate the two, and it finds no extra signal in the path.
- **The path's sign is not the intuitive one.** In SPD, conditional on the t* counts, `d_safe_1s` has a positive coefficient (+0.11 per SD). The raw regain rate is also lowest when safe options grew by 2 or more (0.215, against 0.25–0.28 in the other bins). This is descriptive and was not tested. It is not evidence that shrinkage helps the defence.
- **Pressure kinematics showed a descriptive gain beyond static options** at these moments: SP − S = −0.0034 [−0.0051, −0.0020]. The kinematics are nearest-defender distance and closing speed, closing speed within 5 m and 10 m, hull area and its change. The SP − S point estimate is larger than the SPD − SP one, but no superiority test was run, so this does not show that kinematics "matter more" than option dynamics. The contrast is descriptive, not pre-registered as a decision, and comes from retrospectively selected moments with no prospective validation.

## Limitations

- **Retrospective moments (inherited from P3b).** t* is located using later ball motion, a ±3 s window and a period-wide clock offset. Every P5 moment is 0.2 s before a detected pass, so pressing that wins the ball from a dribbler before any pass attempt is outside the population. Undetected passes lean towards incompletes.
- **Outcome-derived eligibility (inherited from P2):** Metrica BALL LOST / BALL OUT events enter only when their subtype names a pass.
- **Post-hoc baseline.** S builds on B1+, which was defined after P3b's results on these same 9 matches were known, and P3b's `turnover_3s` (closely related to `regain_5s`) had been seen.
- **The origin rule anchors the option set at earlier times on the t\* carrier.** At t* − 1 s another teammate was nearer the ball in 29.2% of moments, and at t* − 2 s in 54.6%. In those moments the earlier "safe options" count is the options the t* carrier would have had, not the options of whoever had the ball. A ball-holder origin might behave differently; it was not tested.
- **Mechanism caveats.**
  - The adjusted slopes condition on `n_safe_m1`, which absorbs regression to the mean. The sign of the count slope depends on that choice.
  - Confounders include pitch zone, phase of play, the carrier's own movement and the selection to moments just before a pass.
  - Association only.
- **Sample.** 600 moments per match (5,400 of 7,810 eligible), as pre-registered, because the projected full run exceeded 5 h. Intervals are wider than a full run would give: P3b on all moments had a primary CI width of about 0.0045, and P5's is 0.0026 on a different outcome.
- **Event-stream outcome.**
  - `regain_5s` depends on provider possession conventions and the IDSSE clock (about ±1 s).
  - An incomplete pass that goes out of play counts as a regain.
  - The median t*-to-regain time is 2.92 s (p10 1.08, p90 4.48).
- **Toy physics (RTON, as in P3/P3b):** straight, constant-speed 2-D ball flights, and opponents react only through the nine world shifts.
- **Nine matches from two providers,** with a match-level bootstrap. The Metrica-only intervals (2 matches) are not informative.

## Deviations from the plan

- **No change** to the moments, sample, features, outcome, models, metrics, decision rule or mechanism specification.
- **Smoke run before the registered run (outcome-free).** `run.py --no-outcomes --sample 3` labelled 27 moments (3 per match) at t* − 1 s and t* − 2 s, to check the pipeline on real data. It stopped before the outcome join, and no outcome was read. Its cache records are reused only where a moment coincides with the registered sample.
- **Runtime.**
  - The plan projected about 4.4 h of wall time. The run took 11.8 h (12:38 to 00:23) because the laptop slept. No second fallback was used, as the plan says.
  - The per-evaluation seconds are measured with `perf_counter` inside the workers, so they are elapsed worker wall time, not CPU time, and they include the time the machine was suspended. The 186.5 worker-hours (mean 62.2 s per evaluation) overstates the real compute. The profile on Game 1 was 21.7 s.
- **Report formatting fix after the results were seen.** The closing `|` of the header rows of the Brier, ROC-AUC and ECE per-match tables was missing. `report.py` was fixed and the report regenerated from the cache; no number changed.
- **Report wording fixed after the independent review.** In `report.py`, the 3 s contrast is now labelled secondary (it had been labelled "primary" in one place), and worker time is labelled as elapsed worker wall time rather than CPU time. The report was regenerated from the cache, and no number changed.
- **Counts.**
  - Window exclusions: 6 (all `window_outside_period`).
  - Eligible: 7,810. Sampled: 5,400.
  - Outcome exclusions: 24 `loss_clock_at_or_before_tstar` and 14 `outcome_unknown`. No moment was censored at period end.
  - Analysed: 5,362 moments, with 1,413 regains within 5 s (26.4%) and 739 within 3 s (13.8%).
