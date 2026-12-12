# TEMPO status

| Version | Scope | Code |
| --- | --- | --- |
| V1 | Tactical Studio and the original football analytics and counterfactual simulation engine | [src/tempo](src/tempo), [app](app) |
| V2 | Research pipeline for Metrica and IDSSE ingestion, validation, tactical features, and replay | [v2](v2) |
| V3 / RTON | Research engine for evaluating tactical plans, with an empirical replay pipeline and the 063 workstation | [v3/rton](v3/rton), [063 workstation](v3/rton/empirical/product_readiness_063) |

## Launch the 063 workstation

Install dependencies from `requirements.txt` and run from the repository root.

```bash
python -B -m uvicorn v3.rton.empirical.product_readiness_063.workstation:create_app --factory --host 127.0.0.1 --port 8000
```

## Empirical limits

- Empirical evaluation covers one match.
- Joint and relaxed results were equal on all 303 evaluated plans.
- Outcome labels are unavailable, so the study cannot measure whether the plans improved outcomes.
