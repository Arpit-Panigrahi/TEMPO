# TEMPO Phase 5 benchmark readiness

**Engineering preparation PASS for the scoped synthetic checks and sealed evidence export.** Independent match calibration, independent prospective labels, and empirical validation remain `BLOCKED_SINGLE_EMPIRICAL_MATCH`. The legacy metric limitations below also require resolution before an empirical results release. Phase 4 engineering passed first. Visual signoff for the workstation remains pending. [Phase 4 gate](../product_readiness_060/PHASE4_ENGINEERING.md)

Independent review verified the interval-alpha weighting and the match-group preflight, checked the denominators against both seals, reran the preparation tests, and reproduced the benchmark receipt byte for byte.

## Reproducible evidence

From the repository root, generate a new receipt with the following command. It verifies the two Phase 058 seals and their binding, projects their recorded results, and exercises the existing evaluator only on deterministic synthetic inputs.

```powershell
python -B -X utf8 v3/rton/empirical/product_readiness_061/evaluate_readiness.py --output "$env:TEMP/tempo_benchmark_061_receipt.json"
```

The 19-test scoped run passed and measured 147/157 executable lines (93.63%) in the additive evaluator. It covered match-group leakage, retrospective-feature rejection, abstention and unknown states, analytical metrics, exact replay of the synthetic report, baseline pairing on the same horizon frames, input preflight and interval-alpha arithmetic. One additional API test verified that the readiness badges stay disabled, the modeled estimand preserves the scenario and horizon, and probability and xG values remain null. The receipt includes held-out and in-sample metrics separately. Synthetic fit registered no model. [Receipt](benchmark_receipt.json) · [Tests](benchmark_tests.txt) · [API test](benchmark_api_test.txt) · [Coverage](benchmark_coverage.json)

### Sealed R21/058 descriptive result

| Item | Sealed result |
|---|---|
| Scope | Exploratory PASS on one reused IDSSE match, with the disclosed continuation deviation |
| Primary completion | 9/10 completed all horizons and had at least one nonempty horizon. 0/9 had nonempty universes at all three horizons |
| Nonempty universes | 0/9 at 0.4 s, 2/9 at 1 s, 9/9 at 2 s |
| Tactical comparisons | 303 plans; 2,727 certified pairs and 2,727 baseline pairs; zero strict joint/relaxed witnesses |
| Posthoc forecasts | 30 matched windows; zero missing forecast windows, time slots, or player-time slots |
| Original failed primary | 0.4 s completed empty; 1 s and 2 s permanently `UNKNOWN`; zero retries, reserve promotions or reselection |

| Horizon | Stationary median ADE / FDE, m | Constant-velocity median ADE / FDE, m | Matched windows |
|---|---:|---:|---:|
| 0.4 s | 0.538 / 0.982 | 0.061 / 0.132 | 10 |
| 1.0 s | 1.285 / 2.486 | 0.253 / 0.663 | 10 |
| 2.0 s | 2.487 / 4.621 | 0.789 / 2.114 | 10 |

ADE is mean Euclidean displacement error across observed forecast steps and FDE is displacement at the final observed step. The receipt retains the gate’s medians, dispersion and paired differences at full precision. Forecast reporting includes the first primary’s sealed forecast record. Its tactical outcomes at 1 s and 2 s remain unknown. The paired results describe these windows only. They support no claim of calibrated threat, independently labeled Domino precision or recall, tactical superiority, causal effect, or generalization. [Sealed gate](../phase2_058/acceptance/Phase2_GATE_058.json) · [Phase 058 delivery and attribution](../phase2_058/acceptance/DELIVERY_PHASE2_058.md)

### Frozen evaluator limitations

- Legacy average precision depends on order within a tied score group. With the same two scores of 0.5, the fixture records AP 1.0 or 0.5 under label order reversal. The synthetic held-out receipt uses distinct scores. Empirical evaluation needs a reviewed tie-group scoring convention. [Probability metrics](../../../../src/tempo/eval/predictive_causal.py#L185)
- The legacy full-match stream reports `0.75 × tolerance` for lead time. Synthetic alerts at 7 s and 9 s against the same interval both returned 3.38 s. Omit this proxy from empirical lead time. The independent-label Domino evaluator has a separate event-timestamp lead-time path. [Stream evaluator](../../../../src/tempo/eval/benchmark_stream.py#L103) · [Domino evaluation](../../../../src/tempo/causal/domino_eval.py#L82)
- The same stream evaluator counts absent or null `has_shot` as negative and reports a censoring rate while leaving those intervals in its confusion counts. Withhold those confusion metrics until the input preserves unknown outcomes and a preregistered censoring policy excludes or handles the affected intervals. [Legacy classification](../../../../src/tempo/eval/benchmark_stream.py#L119)
- The legacy logistic fit coerces numeric targets with a comparison to 0.5. The additive preflight rejects missing targets, nonbinary values, nonfinite predictors, malformed group IDs and single-class partitions before the fit. The existing readiness API stays blocked. The validated path still needs frozen feature extraction, independent labels, a held-out calibration protocol, and a validated xG model where that output is sought. [Additive preflight](evaluate_readiness.py) · [Calibration contract](../../../../docs/PREDICTIVE_EVAL_CONTRACT.md)

## Dataset admission and annotation

1. Admit at least **10 distinct licensed tracking and event matches** under explicit owner authorization. Record provider release, match and competition identity, rights for each stream and any annotation video, provenance, expected digests, field schema, and frame/event synchronization. Verify rights and metadata before opening a stream. Keep the reused R21 match descriptive and outside the independent test claim.
2. Record admitted and excluded windows with period, timestamps and reason codes. Keep observed events, independent expert annotations, heuristic proxies and synthetic fixtures in separate labeled inputs. Preserve missing or censored outcomes as unknown. Establish a match-level split before extraction, feature fitting or threshold selection. Validate match disjointness and window non-overlap. Keep held-out matches isolated through scoring. A cluster interval has a separate minimum of five independent empirical match clusters.
3. Assign identical windows to at least **three independent qualified tactical analysts**, with credentials and blinded assignments recorded by the study owner. Analysts view the authorized source without TEMPO pitch-control overlays or candidate flags. Use the blank template for each assignment. Report onset, inflection and culmination frames in the same period, in chronological order, and identify the responsible unit with at least two players when observed. Use explicit `OBSERVED`, `NO_BREAKDOWN`, or `UNKNOWN` states. For unknown or unobservable boundaries, leave frame fields empty and record the reason.
4. Freeze unit alignment, timestamp mapping and the agreement scoring protocol before comparing labels. For each boundary, `temporal_agreement` accepts a pre-aligned unit-by-analyst matrix of seconds with `None` for missing ratings. It computes interval Krippendorff’s α over pairable observations and reports the fraction of observed pairs within 0.5 s separately. Constant pooled ratings or insufficient pairable observations leave α unavailable. The contract requires **α ≥0.75** across temporal boundaries and specifies a ±0.5 s tolerance. Resolve the exact use of the tolerance in the study protocol before empirical admission. This helper does not certify credentials, labels, or admission.
5. Freeze baselines and features to past-only provenance and require the same eligible match/window sets per comparison. Record observed label counts, exclusions, Brier score, log loss, ECE, and tie-aware average precision on held-out predictions. Use measured event timestamps for lead and disclose independently labeled target coverage. Unavailable or underpowered quantities remain absent. Report model registration and calibrated probability only after their separate checks are satisfied.

[Blank annotation template](annotation_template.csv) · [Expert cohort requirements](../../../../docs/RESEARCH_GAP_AND_METHODS.md#L105) · [Prospective detection contract](../../../../docs/DOMINO_PROSPECTIVE_CONTRACT.md)

The current report used the sealed summaries and synthetic fixtures. It neither repeated nor tuned the R21 run. No empirical labels were processed, and no protected evaluation code was changed.

## Delivery self-evaluation

Overall 4.0/5. Accuracy **4** because both seals and the deterministic receipt were checked independently while empirical outcomes remain outside scope. Completeness **4** because the visual and licensed cohort gates are still open. Clarity **4** because the report must distinguish forecast completeness, tactical completeness, and nonempty denominators. Actionability **4** because the admission checklist and blank template are usable while the exact tolerance policy still needs study-level specification. Conciseness **4** because the metrics table and legacy caveats retain material evidence. The highest-impact improvement is to freeze the independent cohort’s admission and censoring policy before any empirical run.
