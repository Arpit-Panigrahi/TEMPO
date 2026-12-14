# P5 review, interpretation and limitations

This file is written by hand and is never generated. `experiments/p5_pressing/report.py` embeds the marked block below at the top of `results/p5_experiment.md` and links to this file. Rerunning `run.py` therefore cannot remove or alter anything here.

Nothing in this file changes the pre-registered P5 decision (`results/p5_plan.md`, commit `360e95a`).

<!-- review-top:start -->
> ## Status: NOT SUPPORTED (pre-registered primary); not yet independently reviewed
>
> **Primary result:** SPD − SP on `regain_5s` = −0.0005 log-loss [−0.0018, +0.0008], on 5,362 held-out moments from 9 matches. The interval includes 0, so the decision is **no evidence that the recent shrinkage of safe options adds value** beyond static option counts and pressure kinematics.
>
> **Pressure kinematics do add value beyond static options** (SP − S = −0.0034 [−0.0051, −0.0020]). That contrast is descriptive and was not the registered decision.
>
> **Mechanism (descriptive, association only).** Defenders closing faster on the carrier at t* − 1 s go with a larger drop in safe options over the next second: −0.27 safe options per m/s [−0.32, −0.22]. The estimate is similar with and without the baseline control, and on both providers. The slope on the number of defenders within 5 m changes sign with the control: −0.48 [−0.54, −0.41] adjusted, +0.16 [+0.11, +0.22] unadjusted. So the count slope should not be read on its own.
>
> An independent review has not yet been done. Until it is, treat these numbers as the author's own.
<!-- review-top:end -->

## Author's interpretation (written after the results were seen)

- **The answer to the research question is split.**
  - **Does pressing go with shrinking safe options?** Descriptively, yes, for closing speed. Moments where the defenders within 5 m were closing faster at t* − 1 s show a larger drop in safe options by t*. Inference uses the match-clustered bootstrap, and it holds on IDSSE (−0.24 [−0.29, −0.20]) and on Metrica (−0.33 [−0.42, −0.27]). This is an association at retrospectively located moments, not an effect of pressing.
  - **Does the shrinkage predict a regain beyond what is already visible at t\*?** No, within what this design can detect. Once the static option counts at t* and the pressure kinematics are in the model, the Δ features move pooled log-loss by −0.0005 (0.1% of SP's 0.5277).
    - The CI is [−0.0018, +0.0008].
    - 5 of 9 held-out matches improve and 4 get worse (per-match Δ from −0.0036 to +0.0025).
    - IDSSE only gives −0.0003 [−0.0018, +0.0012]; the robustness subset (carrier ≤ 2 m from the ball) gives −0.0005 [−0.0020, +0.0011]; `regain_3s` gives −0.0006 [−0.0029, +0.0020].
    - Keeping the 24 moments with a loss candidate at or before t* changes nothing (−0.0005 [−0.0018, +0.0008]).
- **The trajectory carries information, but it is the same information as the current state.** In the ablation, Δ adds a lot to pressure alone (PD − P = −0.0163 [−0.0226, −0.0113]). By construction, `d_safe_1s = n_robust(t*) − n_safe(t* − 1 s)`, so most of that signal is the t* safe count, which S already holds. The pre-registered contrast was built to separate the two, and it finds no extra signal in the path.
- **The path's sign is not the intuitive one.** In SPD, conditional on the t* counts, `d_safe_1s` has a positive coefficient (+0.11 per SD). The raw regain rate is also lowest when safe options grew by 2 or more (0.215, against 0.25–0.28 in the other bins). This is descriptive and was not tested. It is not evidence that shrinkage helps the defence.
- **Pressure kinematics matter more than option dynamics** for predicting a regain at these moments: SP − S is −0.0034, about 7× the SPD − SP point estimate. The kinematics are nearest-defender distance and closing speed, closing speed within 5 m and 10 m, hull area and its change. This is the clearest positive finding of P5, but it is a descriptive contrast and is not pre-registered as a decision.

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
  - The per-evaluation seconds are measured with `perf_counter` inside the workers, so they include the time the machine was suspended. The 186.5 CPU-hours (mean 62.2 s per evaluation) overstates the real compute. The profile on Game 1 was 21.7 s.
- **Report formatting fix after the results were seen.** The closing `|` of the header rows of the Brier, ROC-AUC and ECE per-match tables was missing. `report.py` was fixed and the report regenerated from the cache; no number changed.
- **Counts.**
  - Window exclusions: 6 (all `window_outside_period`).
  - Eligible: 7,810. Sampled: 5,400.
  - Outcome exclusions: 24 `loss_clock_at_or_before_tstar` and 14 `outcome_unknown`. No moment was censored at period end.
  - Analysed: 5,362 moments, with 1,413 regains within 5 s (26.4%) and 739 within 3 s (13.8%).
