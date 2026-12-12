# Stage B synthetic evaluation

**Engineering scope is synthetic. Empirical validation remains `BLOCKED_SINGLE_EMPIRICAL_MATCH`.** The evaluator reuses the frozen match-split, overlap, feature provenance, probability calibration, and logistic fit harness. Synthetic fit registers no model. The candidate uses fixture scores. The L2 logistic baseline is fitted on two synthetic training matches and emits holdout scores from the reported six-decimal coefficients. Both methods use the same four held-out rows and a fixture alert threshold of 0.5. Alert timestamps are fixture inputs in seconds.

## Frozen scoring policy

- Freeze the train, validation and test match assignment before extraction or model selection. All scoring windows must belong to test. IDs are canonical and unique where required. Closed windows cannot overlap within a match and period. Declare the time unit as `seconds` and use the same period clock for bounds, events and alerts.
- Each window has an optional label with a state. An observed label needs the `synthetic_independent` source and a boolean `has_shot`. Positives need an explicit target timestamp within the window. Negative windows carry no target timestamp. Count missing label, null label, missing state, missing outcome, null outcome, missing positive timestamp, ambiguous, censored, unknown and nonindependent labels separately. Malformed values, impossible timestamps and duplicates fail the run.
- A prediction contains `window_id`, a finite probability in [0, 1], and `alert_sec`. Explicit null `alert_sec` means a completed prediction with no alert. A missing alert field, missing score, missing row or explicit abstention excludes the window from both methods. Label exclusions take precedence. Both methods share the remaining exact window IDs, positive and negative counts, match count, and observed seconds. The receipt gives reason codes per excluded window.
- Group equal raw scores at one threshold and sum precision times the recall increment for AP. Reuse the harness's Brier score, clipped log loss and ten equal-width ECE bins. The harness keeps AP and ECE unavailable for single-class samples and all probability metrics unavailable when no rows remain.
- Each model can place one alert in its assigned window. Match a positive only when its independently supplied event timestamp minus the supplied alert timestamp lies in the inclusive [0.4, 10.0] seconds range. Report each lead and the mean over matched pairs. Unmatched alerts count as FP, unmatched targets as FN, and negative windows with no alert as TN. A positive with an unmatched alert contributes to FP and FN. False alerts per 90 minutes divide by the paired eligible seconds and multiply by 5,400. A zero denominator makes its rate unavailable.

## Reproduce from repository root

```powershell
$env:PYTHONPATH = 'src'
python -B -m pytest -q -p no:cacheprovider v3/rton/empirical/product_readiness_063/benchmark/test_evaluator.py
python -B -m v3.rton.empirical.product_readiness_063.benchmark.verify
python -B -m v3.rton.empirical.product_readiness_063.benchmark.evaluator
```

The first command runs the analytical tests. The verifier traces executable lines in `evaluator.py` and checks the 80% scoped minimum. The last command prints the deterministic synthetic receipt. The study still requires licensed independent matches, blinded label agreement, a frozen extraction and calibration protocol, and independent empirical support before registration or cluster inference. [Predictive evaluation contract](../../../../../docs/PREDICTIVE_EVAL_CONTRACT.md) · [061 readiness](../../product_readiness_061/PHASE5_BENCHMARK_READINESS.md)
