# TEMPO status

| Version | Scope | Code |
| --- | --- | --- |
| V1 | Tactical Studio and the original football analytics and counterfactual simulation engine | [src/tempo](src/tempo), [app](app) |
| V2 | Research pipeline for Metrica and IDSSE ingestion, validation, tactical features, and replay | [v2](v2) |
| V3 / RTON | Research engine for evaluating tactical plans, with an empirical replay pipeline, the 063 workstation and the 064 Match Center | [v3/rton](v3/rton), [063 workstation](v3/rton/empirical/product_readiness_063), [064 Match Center](v3/rton/empirical/product_readiness_064) |

## Launch the Match Center (064)

Install dependencies from `requirements.txt` and run from the repository root. Build the per-match moment files once from the P3/P3b caches (`python -B -X utf8 -m v3.rton.empirical.product_readiness_064.build_moments`), then:

```bash
python -B -m uvicorn v3.rton.empirical.product_readiness_064.workstation:create_app --factory --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/matches`. See [results/p4_product.md](results/p4_product.md) for what the screen shows and its limits.

The 063 workstation still launches with `v3.rton.empirical.product_readiness_063.workstation:create_app`.

## Empirical limits

- Empirical evaluation covers one match.
- Joint and relaxed results were equal on all 303 evaluated plans.
- Outcome labels are unavailable, so the study cannot measure whether the plans improved outcomes.

## Research status: does RTON robustness predict outcomes?

Both experiments were pre-registered and independently reviewed. Details are in [results/](results).

- **P3: pass-option label vs pass completion. NOT SUPPORTED.**
  - The reported gain of −0.0141 log-loss used outcome-dependent information on three paths:
    - the option target depended on the outcome (actual receiver for completes, end point for incompletes);
    - the baselines used realised end locations;
    - the IDSSE release snap looked ahead.
  - Changing the target rule alone removed about 64% of the gain on the matched cohort (−0.0143 → −0.0052). The contribution of the other paths was not isolated.
  - A release-time target proxy (nearest teammate), still conditional on the retrospective IDSSE snaps, gives −0.0021 [−0.0034, −0.0003] over nine matches. P3 is kept only as a retrospective association ([review](results/p3_experiment.md)).
- **P3b: target-free option set at t* = release − 0.2 s vs turnover within 3 s. SUPPORTED-WEAKER.**
  - **Pre-registered result:** R − B1 = −0.0033 [−0.0054, −0.0009] log-loss on 7,795 moments from 9 matches. It passes the registered rule ("adds value") because the entire 95% CI lies below 0. For size: the gain is under 1% of the baseline log-loss.
  - **Against a stronger post-hoc baseline (B1+):** RTON adds −0.0024 [−0.0044, −0.00001]. The gain is not distinguishable from zero on IDSSE alone (−0.0020 [−0.0047, +0.0013]) or when the carrier is within 2 m of the ball (−0.0022 [−0.0043, +0.0004]).
  - **Not usable live:** the decision moment is located retrospectively from later ball motion, and passes the detector misses lean towards incompletes ([review](results/p3b_review.md)).
- **Bottom line.** There is a small incremental signal at retrospectively detected moments. It is not yet shown to generalise across providers and is not a live decision aid. The next steps would be a provider-held-out replication, causal (online) moment detection, and a stronger expected-pass baseline.
