# P3b review, interpretation and limitations

This file is written by hand and is never generated. `experiments/p3b_moments/report.py` embeds the marked "Independent review" section below at the top of `results/p3b_experiment.md` and links to this file. Rerunning `run.py` therefore cannot remove or alter anything here.

Nothing in this file changes the pre-registered P3b decision (`results/p3b_plan.md`, commit `ee4a5fb`).

<!-- review-top:start -->
> ## ⚠ Independent review: SUPPORTED-WEAKER
>
> An independent scientific review of P3b (Codex, 2026-12-14) returned **SUPPORTED-WEAKER**. The pre-registered decision below ("adds value") stands as computed, and its numbers reproduce. The evidence is weaker than that headline suggests.
>
> **Reproduced (registered primary):** R − B1 = −0.0033385 [−0.0053574, −0.0008944].
>
> **Post-hoc stronger baseline B1+.** B1+ is B1 plus:
> - teammate pitch-control mean, median and min;
> - counts of teammates above 0.70, 0.80, 0.90, 0.95 and 0.99;
> - the number of forward teammates;
> - counts of teammates whose nearest opponent is more than 3 m and more than 5 m away;
> - opponents in the (10, 15] m ring around the carrier.
>
> Reproduced by `run.py` (`experiments/p3b_moments/posthoc.py`):
>
> | post-hoc contrast | Δ log-loss [95% CI] |
> | --- | --- |
> | B1+ − B1 | −0.0022761 [−0.0043006, −0.0002665] |
> | (B1+ + RTON) − B1+, all 9 matches | −0.0023944 [−0.0043841, −0.0000098] |
> | (B1+ + RTON) − B1+, IDSSE only | −0.0019675 [−0.0046512, +0.0012934], **crosses 0** |
> | (B1+ + RTON) − B1+, ball tracked and carrier ≤ 2 m from it at t* (n = 5,808, refitted) | −0.0022414 [−0.0043463, +0.0003689], **crosses 0** |
> | mean per-moment (B1+ + RTON) − B1+, incomplete passes / complete passes | −0.00754 / −0.00124 |
> | registered R − B1 after dropping the 28 positives with negative time-to-loss | −0.0032632 [−0.0051084, −0.0011768] |
>
> **HIGH findings**
>
> - **(a) t\* is chosen retrospectively.** Detection uses later ball motion, a ±3 s search window and a full-period clock offset. 1,723 detected releases are more than 1 s from their anchor, and 1,819 t* snapshots have the carrier more than 2 m from the ball. `posthoc.py` counts 1,810 of the 7,795 analysed moments, plus 177 with the ball untracked; the reviewer's count is presumably over all 7,816 moments. The moment is located with hindsight, so this is not a live decision point.
> - **(b) Detection selection is related to the outcome.** 26.6% of undetected passes are incomplete, against 18.3% of retained moments. The RTON gain over B1+ is concentrated on incomplete passes (−0.00754, against −0.00124 on completes), which is exactly the group the detector under-samples.
> - **(c) The turnover rule has no lower bound** (`experiments/p3b_moments/outcomes.py`, `turnover_label`: `loss <= deadline`). A loss event whose clock-mapped time falls before t* still counts. 28 of 1,096 positives have a negative time-to-loss; dropping them gives −0.0032632 [−0.0051084, −0.0011768], so the decision does not depend on them.
>
> **MEDIUM findings**
>
> - **Calibration inherits P2's outcome-derived eligibility.** The Game 1 moments come from P2 pass candidates, and P2 admits Metrica BALL LOST / BALL OUT events as passes only when their subtype names a pass. Calibration read no outcome, but the candidate set was shaped by outcome-related provider labels.
> - **Plan deviations:**
>   - the 0.5 s-per-moment guard on the compute fallback;
>   - calibration sampled detected moments without the `options_unavailable` / `pitch_control_unavailable` eligibility checks the evaluation applies;
>   - the missing lower bound in (c).
> - **Secondary spot checks:** the reviewer's two spot checks on the joint-vs-relaxed analysis reproduced.
>
> **Conclusion in plain language.** At retrospectively detected moments, the RTON option-set counts carry a small incremental signal about turnovers, beyond pitch control and simple openness counts: about −0.002 log-loss, under 1% of baseline. That signal is **not yet shown to generalise across providers**: against the stronger baseline it is not distinguishable from zero on the seven IDSSE matches alone. It is **not yet usable live**, because the decision moment is located with later ball motion, and moments that detection misses lean towards incomplete passes.
<!-- review-top:end -->

## Author's interpretation (written after the results were seen)

- **The decision is "adds value", but the effect is small.**
  - R − B1 is −0.0033 log-loss, 0.9% of B1's 0.3804.
  - Pooled ROC-AUC moves from 0.687 to 0.693, and Brier from 0.1147 to 0.1141.
  - For scale, the P3 headline was −0.0141. Changing only P3's target rule removed about 64% of that on the matched cohort, and the other leakage paths were not isolated. The P3 reviewer's nine-match release-time target proxy, conditional on the retrospective IDSSE snaps, was −0.0021 [−0.0034, −0.0003]. P3b lands near that proxy.
- **The direction is consistent with the idea.** More robust options at t* go with fewer turnovers. The turnover rate falls from 0.210 with 0 robust options to 0.045 with 5 or more. In R, `n_robust` (−0.155) and `n_robust_fwd` (−0.216) have negative coefficients.
- **The result is not uniform across matches.**
  - 7 of 9 held-out matches improve; DFL-MAT-J03WN1 (+0.0041) and J03WOH (+0.0023) get worse.
  - IDSSE alone gives −0.0029 [−0.0057, +0.0005], which includes 0.
  - The two Metrica matches agree at about −0.0045, so their bootstrap is degenerate.
- **The registered B1 was weak.** Its pitch control at a teammate's own position is almost always about 1. The post-hoc B1+ above confirms this: B1+ alone recovers about 70% of R's gain over B1, and the RTON increment beyond B1+ is −0.0024 with a CI that barely excludes 0.
- **The completion secondary agrees with the primary:** R − B1 = −0.0034 [−0.0056, −0.0006].

## Limitations

- **Retrospective moments** (review finding a). The unit is conditional on the carrier releasing a pass 0.2 s later, and that release is located with later ball motion, a ±3 s window and a period-wide offset. Features never read those frames, but the choice of t* does.
- **Detection selection** (review finding b). 553 passes (6.6%) had no detected release, and they are more often incomplete:

  | passes | % incomplete, undetected | % incomplete, analysed |
  | --- | ---: | ---: |
  | all | 26.4 | 18.3 |
  | IDSSE | 28.8 | 21.1 |
  | Metrica | 19.1 | 11.3 |

  The reviewer counts 26.6% over its own set of undetected passes. This check was made post-hoc. Both models are scored on the same moments, so it does not favour R by construction. But the population is not "all passes", and the RTON increment is concentrated on incompletes.
- **t\* is only 0.2 s before release.** The carrier has usually committed by then. A decision time earlier in the possession is a different, harder question.
- **`turnover_3s` depends on event-stream conventions.**
  - Possession events are provider-specific.
  - IDSSE event times have about ±1 s of clock noise.
  - There is no lower bound on the loss time (review finding c, and the sensitivity above).
  - The median t*-to-loss time is 1.86 s.
- **The secondary two-pass count is not comparable with P3.** P3b's 418 of 10,800 plans, in 117 of 300 frames, P3's 40 of 10,800 plans, in 21 frames, differ from P3b's in three ways at once:
  - the frozen settings: P3b uses contact 7/4 m and shifts of ±1 m and ±1 m/s, against P3's 3/2 m and ±1/4;
  - the horizon rule: each plan's own registered horizon, against P3's common extended horizon;
  - the sampled moments: t* snapshots, against release frames.

  The contributions of these three changes to the rise from 40 to 418 were not isolated.
- **Calibration.**
  - It used 60 Game 1 moments (600 options) per setting.
  - Contact 2 m (0.958) tied with the frozen 7/4 m (0.956) within the 0.01 tolerance.
  - The criterion is outcome-free, which guarantees nothing about predictiveness.
  - It inherits P2's candidate eligibility (review, MEDIUM).
- **Toy physics, as in P3.** Ball flights are straight, constant-speed and 2-D, and the only opponent reaction is the nine world shifts.
- **Nine matches from two providers,** with a match-level bootstrap.

## Deviations from the plan

- **No change to the unit, features, outcome, calibration rule, models, metrics or decision rule.**
- **Compute-fallback guard.** `run.py` requires more than 0.5 s per moment before the fallback can trigger, so that cached reruns never trigger it. This was not in the plan. The fallback was not triggered: the projection was 3.1 h, and all 7,816 moments were labelled.
- **Calibration eligibility.** Calibration sampled detected Game 1 moments without the `options_unavailable` / `pitch_control_unavailable` checks. In evaluation those checks excluded 0 moments.
- **Turnover lower bound.** The registered definition says L ≤ t(t*) + 3 s and states no lower bound. The code implements exactly that. The review flags it as an omission; the sensitivity analysis drops the 28 affected positives.
- **Counts and runtime.**
  - The plan estimated about 8,000 moments; there were 7,816.
  - Labelling took 214.5 min of wall time, including about 1 h when the machine was paused.
  - At about 26 s per moment it took 56 CPU-hours, against the estimated 33.
- **Added after the results were seen:**
  - the outcome mix of excluded passes;
  - this file;
  - the post-hoc analyses in `experiments/p3b_moments/posthoc.py`: B1+, the subsets and the lower-bound sensitivity. These were added after the independent review and are labelled POST-HOC wherever they appear.
