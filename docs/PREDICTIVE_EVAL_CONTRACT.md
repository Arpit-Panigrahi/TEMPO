# TEMPO Predictive Threat & Causal Evaluation Contract (Phase 09)

> **Harness Version:** `9.0.0` (`EVAL_HARNESS_VERSION`) | **Engineering Harness Status:** `PASS` (`E1–E5`) | **Empirical Validation Status:** `BLOCKED_SINGLE_EMPIRICAL_MATCH`

---

## 1. Strict Quantity Separation ([`src/tempo/eval/predictive_causal.py`](../src/tempo/eval/predictive_causal.py))

| Quantity | Status | Semantics |
| :--- | :--- | :--- |
| `spatial_control` | Measured (uncalibrated defaults) | Fastest-arrival logistic PPCF / dangerous space `m^2` |
| `xt_proxy_uncalibrated` | Available when ball valid | Geometric ball-to-goal decay proxy (`uncalibrated_geometric_proxy_not_xg`) |
| `shot_probability` | **BLOCKED** | Requires `>= 10` licensed matches (`blocked_insufficient_licensed_multi_match_data`) |
| `conditional_xg` | **BLOCKED** | Blocked (`blocked_no_calibrated_xg_model`); never equated to PPCF |

---

## 2. Formal Causal Estimands & Leakage Guards

- **`CausalEstimandSpec`:** Records `state_definition`, `action_definition`, `horizon_frames`, `comparison_policy`, `outcome_quantity`, explicit uncalibrated/unreactive assumptions, confounding risks, and `identifiability_status="modeled_sensitivity_only_not_causal_identification"`.
- **Anti-Leakage Enforcements:** `assert_causal_training_provenance` (`NonCausalTrainingLeakageError`) requires `FeatureMode.PAST_ONLY_CAUSAL`; `validate_match_splits` (`MatchSplitLeakageError`) blocks overlapping matches; `fit_logistic_threat_baseline` refuses empirical registration unless `total_matches >= 10` (`BLOCKED_SINGLE_EMPIRICAL_MATCH`).
- **Cluster Bootstrap Guard:** `bootstrap_ci_available = False` when `< 5` independent empirical match clusters exist (zero unjustified p-values).

---

## 3. API & Phase 10 Integration Contract

- `GET /api/evaluation/readiness` and `GET /api/evaluation/scenario/{scenario_id}` expose exact readiness matrix and scenario estimand metadata for Phase 10 Analytics/Match Center UI panels, enabling disabled/unavailable badges for calibrated shot probability, xG, and cluster CIs rather than claiming scientific PASS.
