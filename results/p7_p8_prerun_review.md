# Independent pre-run review of P7 and P8

| Module | Verdict | Cleared for the registered run? |
| --- | --- | --- |
| P7 pressing redesign | **PASS-WITH-FIXES** | **No.** Resolve the module findings below and recheck on an approved core. |
| P8 rest defence | **PASS-WITH-FIXES** | **No.** Resolve the module findings below and recheck on an approved core. |

Reviewed merge `0eab74e`, which includes P7 `afb2e6b`, the P8 implementation, and P8 registration `88cc3b4`. The separate round-4 core review (`9031817` on `origin/review/core-research-platform`, `results/core_platform_review.md`) returned **FAIL**. Core approval is an independent prerequisite for both modules, including the P8 dependencies on post-outcome isolation and shot-enabled `join_at` provenance identified in that review. Both manifests passed source-only registration preflight with the overnight parameters and cohort. The test reruns used synthetic fixtures and permitted Game 1 data. I did not run either module, a demand plan, or an analysis on evaluation matches.

## P7 pressing redesign

### Findings

| Severity | Location | Finding and fix |
| --- | --- | --- |
| MEDIUM | `results/p7_frozen_config.json:30`, `results/p7_plan.md:170`, `experiments/modules/p7_pressing/module.py:37` | The freeze describes the active RTON config identity as `8ad13183…`. A code-and-config-only check on the merge returned `0c5c17b93deeaa136b44692f632ae0ed3350cd2f119643a70c20f36ba26bbd99`. The P3b numerical settings still match and the module derives a revision-dependent key. Record the current identity and its source revision in a dated pre-run amendment, distinguish it from the historical key, and verify the identity for the approved checkout before planning cache reuse. |
| MEDIUM | `experiments/modules/p7_pressing/evaluate.py:65`, `experiments/modules/p7_pressing/evaluate.py:83`, `experiments/modules/p7_pressing/report.py:56` | A match with no labels drops out of the primary LOMO and bootstrap while the report still announces a registered decision. Synthetic probes gave a NaN bootstrap interval for an empty both-lags subset and a one-class `ValueError` during the descriptive refit when only negatives had both lags. Missing availability can also fail Markdown formatting. Check all nine matches and both classes in each primary training fold before issuing a decision. Report unavailable primary or descriptive estimates with the reason and render missing counts and metrics explicitly. A failed descriptive fit should preserve the primary result. |
| LOW | `experiments/modules/p7_pressing/report.py:45`, `results/p7_plan.md:137` | The Markdown omits registered per-match model scores, fitted coefficients, and several exclusion and censoring counts present in the evaluation payload. Render them with descriptive labels or link a stable detailed artifact. |
| LOW | `results/p7_plan.md:59`, `results/p7_plan.md:141`, `experiments/modules/p7_pressing/features.py:114` | The containment claim needs the eligibility and allocation qualifications in the sampler. The static-options comparison also adds availability flags along with lag deltas. State both qualifications when reporting reuse and interpreting the descriptive comparison. |

### Design and implementation checks

- The plan and frozen config entered Git at `9466c1b` before analysis code at `fb9e2a2`. The plan records the pre-run cache-identity, guarded-join and causal-direction changes at `3a6abd5`. Registration commits `86f61dc` and `af94439` bind the declared plan, module wrappers, inherited P6/P3b configs, empty parameter overrides and the intended nine matches. The smoke record discloses Game 1 outcome access and an earlier outcome-free planning run on evaluation tracking. The plan discloses prior research on overlapping matches. The reviewed history contains no evidence that P7 evaluation outcomes informed an amendment. Git cannot establish off-branch access.
- Eligibility and seeded selection use tracking. Within each P6 stratum, the inherited random draw plus a simple random top-up from its complement gives equal marginal inclusion probabilities within that stratum under the design. Allocation rounding can give different probabilities across strata. The registered target is the analysed sample with pitch control available. This avoids P3b's retrospective pass detection and provider-label selection.
- B and P use the current and registered historical tracking rows through the core. R requests the committed holder at each lag, with unavailable lags when there is no same-team holder, and uses the holder at t for current counts. This addresses P5's eventual-passer anchor. The guarded 5 s and 3 s joins apply strict `(t, t + H]` windows and horizon-specific period-end censoring independently of whether a loss occurred.
- `(B + P + R) − (B + P)` measures incremental held-out prediction from the whole R block over baseline and pressure. Zero-filled unavailable deltas paired with lag availability flags distinguish missingness from measured zero change. Availability can itself carry predictive information. The comparison does not isolate the contribution of shrinkage or estimate a causal effect of pressing.
- Evaluation delegates to core LOMO with a training-fold scaler and L2 logistic regression. The paired log-loss differences use 2,000 whole-match bootstrap resamples at seed `20261213`, weighted by moment counts. Game 1 is confined to the diagnostic path. The primary switches to “the ball-holder's option features add value under this design” only when the upper confidence endpoint is below zero. The other decision is “an increment was not established.” The 3 s outcome, provider subsets, and ablations remain descriptive.

## P8 rest defence

### Findings

| Severity | Location | Finding and fix |
| --- | --- | --- |
| HIGH | `experiments/modules/p8_rest_defence/evaluate.py:93`, `experiments/modules/p8_rest_defence/evaluate.py:107`, `experiments/modules/p8_rest_defence/report.py:21` | The evaluator fits every outcome before checking power and always fits full-data conditional coefficients. An empty conditional set or a training fold with one class can stop the run before the mandatory underpowered decision. A synthetic three-match probe with turnovers and zero danger positives raised a one-class `ValueError`. Compute power from labelled rows first. Mark unsupported fits unavailable. Emit “an increment was not established” if the primary contrast is unavailable or the rule fails, and emit `underpowered` when the rule fails. Keep estimable descriptive outputs, label the conditional estimate descriptive on the underpowered path, and render unavailable values in the report. Add end-to-end tests for no turnover, no danger, and positives concentrated in one match. |
| MEDIUM | `experiments/modules/p8_rest_defence/rd.py:65`, `experiments/modules/p8_rest_defence/rd.py:99`, `results/p8_plan.md:131` | The RD ball-relative lag can carry forward the last valid ball within the period, or yield a zero delta if no valid ball history exists. This is causal and unrecorded in the frozen design. Record the exact missing-ball rule and when it was adopted in a dated amendment before evaluation. Extend the existing carry-forward test coverage to include the case with no valid ball history. |
| LOW | `experiments/modules/p8_rest_defence/report.py:35`, `experiments/modules/p8_rest_defence/evaluate.py:133`, `results/p8_plan.md:196` | The report displays pooled scores and by-third moment counts, but omits promised per-match scores and by-third episode counts. Render the scores already in the payload and count distinct danger episodes by third. Explain that an episode spanning thirds can appear in more than one subtotal. |
| LOW | `results/p8_plan.md:213`, `results/p8_plan.md:224`, `results/p8_frozen_config.json:67`, `experiments/modules/p8_rest_defence/config.json:5` | The plan and freeze still describe the legacy cache key and computation inside the outcome stage. The implementation uses the runner's separate post-outcome options and exploration hooks with a revision-aware key. Record that migration as a dated implementation amendment. Clarify that the JSON supplies some settings while the implementation and core provide matching constants, or validate those constants against the frozen JSON. |

### Design and implementation checks

- Git records `7b2302c` before the first features at `f67497c` and outcome/evaluation code at `c2b6fea`. The plan and original frozen JSON have unchanged committed contents since registration. P8 documents Game 1 track-only calibration and development label counts. The reviewed history contains no evidence of new P8 evaluation outcome exposure. The later `88cc3b4` manifest landed during review and matches the module's freeze paths, the inherited P3b option settings, empty queue overrides, and all nine evaluation matches. The overnight queue lists P6, P7 and P8 in that order and excludes Game 1.
- The eligible-moment census and feature availability checks are outcome-blind. RD excludes the carrier established at each corresponding row when that row has a carrier from the team in possession at t. The deltas and fallback ball lookbacks stay at or before t. The predictive option demand is empty. `post_` columns are created only in exploration after the guarded join and are rejected by the predictive column validator. The predictive evaluator and exploratory hook receive separate inputs through the intended module API.
- Turnover uses `(t, t + 5 s]`, and danger uses `(D, D + 10 s]`. Both use the core's integer-microsecond clock. The common 15 s eligibility span is determined by period coverage independently of turnover or danger. With the same clock for each window, that span covers the full danger window for every eligible D. The joint event uses zero on uncensored moments without a turnover, and is reported alongside turnover itself and the conditional result.
- The primary comparison estimates predictive increment **among eventual turnovers**. Turnover can select on both RD and factors such as opponent pressure, altering associations in that subset. The unconditional joint event makes the pre-turnover population question visible. Conditional and unconditional differences cannot diagnose the source of selection or establish causality. The conditional result should be presented within its registered population.
- The minimum-events rule unambiguously requires both at least 100 distinct positive `(match, D)` episodes overall and at least six of nine matches with five or more positive **moments** each. The implementation counts those units correctly and overrides the decision when a computable primary is underpowered. Retain this registered rule. It requires episode diversity and match coverage that a pooled rarer-class count cannot represent. The threshold is an operational gate, and the effective inferential sample still has at most nine match clusters.
- The main and secondary models use the same training-fold scaling, LOMO and paired whole-match bootstrap as P7. Game 1 produces diagnostic counts only. The exact supported wording is “the rest-defence features add value under this design” when the gate passes and the upper confidence endpoint is below zero. The fallback wording matches the core. The joint and turnover analyses, provider-specific contrasts, fitted coefficients and post-turnover exploration are descriptive.

## Test reruns

Ran `python -B -X utf8 -m pytest experiments/modules/p7_pressing/tests experiments/modules/p8_rest_defence/tests experiments/core/tests` in one serial session without fail-fast. The session collected 196 cases before the P8 registration commit arrived. After it finished, I ran the new P8 registration test and retried the single core failure in a second serial session.

| Suite | Result |
| --- | --- |
| P7 | 36 passed. |
| P8 | 42 passed in the full session. The new registration test passed separately, for 43 exercised P8 cases on the merged review branch. |
| Core | 117 passed and one failed in the full session. The failed case passed on targeted retry. |

The initial core failure was `test_post_outcome_option_stage_is_planned_computed_and_reported` (`experiments/core/tests/test_p8_additions.py:40`). Windows denied an `os.replace` of a temporary predictive option-cache file during a synthetic batch (`experiments/core/options/cache.py:59`). The retry passed without changes. The cause of the first failure was not established. The full session also emitted one NumPy warning from the core's synthetic unknown-direction case.

## Re-check (2026-12-21)

| Module | Verdict | Cleared for the registered overnight run, conditional on core approval? |
| --- | --- | --- |
| P7 pressing redesign | **PASS-WITH-FIXES** | **No.** Isolate the primary fit and preserve estimable registered provider comparisons before clearance. |
| P8 rest defence | **PASS-WITH-FIXES** | **No.** Retain the registered descriptive contrasts wherever estimable when the conditional power gate fails. |

Reviewed `5861662` (P7) and `a76c3b6` (P8) at merge `c502db5`, including P8 registration `88cc3b4`. Both sets of amendments and their commits are dated 2026-12-21 and record pre-evaluation timing. Git establishes the sequence of the commits and records the authors' attestation. The reviewed history shows no new evaluation exposure. Both manifests and the overnight queue are unchanged from the first review, and both modules passed registration preflight using source files only. Core approval remains a separate requirement. The latest published core review at the start of this re-check was round 4, **FAIL** (`9031817`).

### P7

- **Cache identity fixed for this checkout.** Amendment 4 records the active key and implementation, preserves the historical keys and leaves the numerical RTON settings unchanged. The new checkout-identity test checks the derived hash, and a source-only probe matched the backend and implementation to the amended metadata. Reverify the identity on the core-approved checkout.
- **Sparse-data handling partly fixed.** Missing labelled matches and one-class training folds prevent a primary decision. The both-lags refit checks its own fold support, and unavailable estimates and missing availability values render safely. The primary result is written before the descriptive reporting calls. Some descriptive fits still execute before that write, as detailed below.
- **Reporting partly fixed.** The Markdown now includes coefficients, eligibility exclusions, pitch-control failures, censoring and per-match log-loss. Amendment 6 correctly qualifies P6 sample containment and explains that BPR − BPRs adds both lag changes and availability flags.
- **Amendments 4–6** leave the registered population, features, outcomes, primary contrast and decision rule for estimable data unchanged. Amendment 5 adds an estimability safeguard. The provider restriction below is an unregistered narrowing in the implementation.

| Severity | Location | Remaining finding and fix |
| --- | --- | --- |
| MEDIUM | `experiments/modules/p7_pressing/evaluate.py:119`, `experiments/modules/p7_pressing/module.py:114` | The primary calls `fit_all` for all four models before it can be persisted. Injecting a failure into the descriptive-only BPRs fit on synthetic data aborted the primary. Fit BP and BPR first, persist their contrast, then fit B and BPRs under separate fail-soft guards. Add a test that fails a descriptive-only fit and verifies that the primary artifact and decision survive. |
| MEDIUM | `experiments/modules/p7_pressing/evaluate.py:134`, `results/p7_plan.md:142` | The provider comparisons use predictions from full-cohort LOMO, but the new guard checks class support as though the model had been refit within each provider. A synthetic table with valid nine-match LOMO predictions and one all-negative Metrica match incorrectly marked the Metrica contrast unavailable. Check for the registered provider's held-out rows and finite paired predictions, then bootstrap the provider's held-out match differences. |
| LOW | `experiments/modules/p7_pressing/report.py:60`, `experiments/modules/p7_pressing/report.py:94` | Per-match Brier, AUC, ECE and positive counts remain absent from the Markdown, which refers to an unnamed payload. Render those values or link a stable detailed artifact that includes them. |

### P8

- **Sparse-fit crash fixed.** The evaluator computes power from labelled rows before fitting. A2 checks fold support for each outcome, uses the original training matches for supported folds and keeps model comparisons paired. A missing conditional fold blocks a positive decision. Unsupported estimates and skipped folds are made visible. The episode and match thresholds and exact fallback sentence are unchanged.
- **RD fallback and reporting fixed.** A3 documents the original same-period, strictly backward fallback and zero delta without prior ball history. The new boundary test verifies it cannot cross periods. The report now includes per-match metrics and distinct turnover and danger episode counts by third, with the overlap caveat.
- **Exploratory migration documented.** A4 records the post-outcome namespace and revision-aware key, and identifies which settings come from the frozen JSON versus matching constants. The regression checks those constants. The frozen JSON has unchanged bytes. The separate `post_` exploratory hook remains descriptive.
- **Judgment on A1.** Applying the gate before fitting is sound. Reporting the fallback immediately is also sound. A1 preserves the scientific definitions and the primary decision, but explicitly withdraws previously registered outputs even when their own training folds are supported. On synthetic nine-match data with nine distinct danger episodes, the evaluator returned `underpowered` and omitted every contrast. The same module's outcome-by-outcome calculation produced intervals across all nine held-out matches for all three outcomes. The joint event and turnover comparisons were registered to contextualize selection on eventual turnover. Counts and exploration remain available, but counts cannot show incremental predictive value across the two populations. A2 already provides a principled way to mark genuinely unsupported fits unavailable.

| Severity | Location | Remaining finding and fix |
| --- | --- | --- |
| MEDIUM | `results/p8_plan.md:273`, `experiments/modules/p8_rest_defence/evaluate.py:192`, `experiments/modules/p8_rest_defence/report.py:69` | A1's early return suppresses all predictive-model outputs when the conditional gate fails, including independently estimable joint-event and turnover fits. Preserve the exact underpowered primary decision and publish the registered descriptive estimates where supported by A2, including the conditional contrast when estimable. Render unsupported estimates as unavailable. Add a regression with too few distinct danger episodes to pass the gate and both classes in every joint-event and turnover training fold. |
| LOW | `experiments/modules/p8_rest_defence/config.json:5`, `results/p8_plan.md:296` | A4 corrects the settings provenance in the plan, while the module config itself still claims all values are loaded from the frozen JSON. Update its note to refer to A4 and the constant-agreement check. |

### Test reruns

Ran `python -B -X utf8 -m pytest experiments/modules/p7_pressing/tests experiments/modules/p8_rest_defence/tests` in one serial session without fail-fast. **P7 39 passed, P8 52 passed** (91 total in 328.33 s). Additional probes used source files or synthetic data. No evaluation matches were run during the re-check.

## Final re-check (2026-12-22)

**GO for the registered overnight run covering the core, P6, P7 and P8 together**, under the round-5 single-run conditions and with the reviewed revisions and verified inputs on this laptop.

| Component | Verdict | Cleared for this registered run? |
| --- | --- | --- |
| Shared core | PASS-WITH-FIXES, per round 5 (`ae40e4d`) | Yes, under the round-5 conditions. |
| P6 breakdowns | PASS for batch readiness | Yes, based on the prior regression and combined registered preflight. |
| P7 pressing redesign | PASS | Yes, with the cleared core and approved queue. |
| P8 rest defence | PASS | Yes, with the cleared core and approved queue. |

The review branch merges P7 `0f48d27` and P8 `7f29719` at `f352c3a`. The two final amendments were committed on 2026-12-21, record pre-evaluation timing, and follow the previous review. The reviewed history contains no evidence of intervening evaluation exposure. The module checks used source files, synthetic fixtures and Game 1 data. The combined planner used the registered cohort's tracking to enumerate demanded keys without running outcomes or evaluation.

- **P7.** The primary fits BP and BPR and is written atomically before B or BPRs can be fitted. The descriptive-only models fail independently, and provider contrasts use the full-cohort held-out predictions, checking that the paired predictions exist for the provider's registered matches. The report renders per-match moments, positives, log-loss, Brier, AUC and ECE. Amendment 7 restores the original provider comparison and documents execution and reporting details. It preserves the registered primary and descriptive definitions. See `experiments/modules/p7_pressing/evaluate.py:109`, `experiments/modules/p7_pressing/module.py:111`, `experiments/modules/p7_pressing/report.py:60` and `results/p7_plan.md:183`.
- **P8.** A5 retains the exact underpowered verdict and decision. The conditional secondary, unconditional joint-event and turnover comparisons now run independently wherever their respective folds support estimation. Unsupported estimates have an explicit reason, and failures in a descriptive comparison do not block other comparisons. The config note now accurately describes settings provenance. A5 is an acceptable, explicit pre-evaluation reporting amendment. It restores the estimable selection diagnostics and leaves the populations, outcomes, model definitions, thresholds and decision unchanged. On the underpowered path it still withholds the conditional primary pair, its provider splits and the RD coefficients even if those could be fitted. The conditional secondary and unconditional comparisons preserve the registered context for interpreting selection. See `experiments/modules/p8_rest_defence/evaluate.py:212`, `experiments/modules/p8_rest_defence/config.json:8` and `results/p8_plan.md:301`.
- **Core and P6.** The round-5 report at `ae40e4d` clears the core for the single-run setup on this laptop. It records 127 passing core tests and zero differences in the two-match P6 regression. P6's module tree is unchanged from the cleared core branch. Keep tracking, BallStatus, event and pass inputs stable and use the exact approved code, queue and cohort.

### Verification and combined demand

The December 21 test session ran `python -B -X utf8 -m pytest experiments/modules/p7_pressing/tests experiments/modules/p8_rest_defence/tests` serially without fail-fast. **P7 41 passed and P8 54 passed** (95 total in 342.05 s). The temporary merged checkout also matched P7's frozen RTON identity.

On December 22 the registered `--plan-only` run exited successfully at temporary merge `630ff8d` (core `05c0aa9`, then P7 `0f48d27`, then P8 `7f29719`). It used the actual `experiments/core/queues/overnight.yaml`, nine evaluation matches, and 14 workers. All three registrations passed and all nine matches finished preparation for each module. The rerun used fresh temporary state and status paths with the existing tracking and option caches.

| Module | New distinct predictive sets | Already cached | Sets to compute | Estimated post-outcome sets |
| --- | ---: | ---: | ---: | ---: |
| P6 | 6,189 | 1,738 | 4,451 | 0 |
| P7 | 2,349 | 9 | 2,340 | 0 |
| P8 | 0 | 0 | 0 | 1,458 |
| **Total** | **8,538** | **1,747** | **6,791** | **1,458** |

P7 shared all 6,189 P6 keys. The P8 post-outcome count is an estimate for the exploratory stage. The planner computed zero option sets and reached neither the feature stage nor the outcome or evaluation stages. The temporary checkout and its planning state were removed. The overnight run was not launched.

### Launch and resume

On this laptop, use one registered runner and leave the tracking, BallStatus, event and pass inputs untouched. Start from a clean checkout. Use `origin/feat/core-research-platform` at `05c0aa9` as the base, merge `origin/feat/p7-pressing-redesign` at `0f48d27`, then merge `origin/feat/p8-rest-defence` at `7f29719`. The pinned commits reproduce the reviewed merge order. Run the detached command only after the registered plan reports success.

```powershell
git fetch origin
git switch -c run/tempo-overnight-2026-12-22 05c0aa9
git merge --no-ff 0f48d27
git merge --no-ff 7f29719
python -B -X utf8 -m experiments.core.batch --queue experiments/core/queues/overnight.yaml --status results/batch_status.md --plan-only
python -B -X utf8 -m experiments.core.batch --queue experiments/core/queues/overnight.yaml --status results/batch_status.md --detach
```

Read `results/batch_status.md` for the current module, stage, match and ETA. Use `--show-status` to check the heartbeat and runner PID, particularly after an interruption.

```powershell
Get-Content -Encoding utf8 results/batch_status.md
python -B -X utf8 -m experiments.core.batch --queue experiments/core/queues/overnight.yaml --status results/batch_status.md --show-status
```

If the runner has exited before finishing, repeat the same `--detach` command from the same checkout with the same cache and inputs. The runner resumes from completed stages in the existing state. A live runner should be allowed to continue.
