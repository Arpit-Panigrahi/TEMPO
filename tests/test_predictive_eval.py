"""
Phase 09 Verification Suite: Predictive Threat & Causal Evaluation Harness (Gates E1–E4).

Tests:
- E1: Explicit quantity separation (`spatial_control`, `xt_proxy_uncalibrated`, blocked
      `shot_probability` & `conditional_xg`) and formal `CausalEstimandSpec` framing.
- E2: Match-split leakage guard (`MatchSplitLeakageError`) + `PAST_ONLY_CAUSAL` enforcement
      (`NonCausalTrainingLeakageError`) + single-match empirical blocking.
- E3: Analytic binary evaluation metrics (Brier, log-loss, ECE, Precision-Recall AP) and
      clean missing/single-class abstention.
- E4: `/api/evaluation/readiness` and `/api/evaluation/scenario/{id}` strict JSON routes.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import numpy as np
import pytest
from fastapi.testclient import TestClient

from tempo.causal.domino_eval import MatchSplitLeakageError
from tempo.data.world_state import FeatureMode
from tempo.eval.predictive_causal import (
    EVAL_HARNESS_VERSION,
    NonCausalTrainingLeakageError,
    compute_binary_probability_metrics,
    evaluate_quantities_snapshot,
    fit_logistic_threat_baseline,
    get_system_evaluation_readiness,
)


def test_quantity_separation_and_causal_readiness():
    q_ok = evaluate_quantities_snapshot(
        shot_zone_ppcf=0.45,
        ball_xy_norm_m=(92.0, 34.0),
        ball_xy_valid=True,
        empirical_matches_count=1,
    )
    assert q_ok.schema_version == EVAL_HARNESS_VERSION
    assert q_ok.spatial_control.available is True and q_ok.spatial_control.value == 0.45
    assert q_ok.xt_proxy_uncalibrated.available is True
    assert q_ok.xt_proxy_uncalibrated.calibration_status == "uncalibrated_geometric_proxy_not_xg"
    # Never conflates PPCF with shot probability or xG
    assert q_ok.shot_probability.available is False and q_ok.shot_probability.value is None
    assert q_ok.conditional_xg.available is False and q_ok.conditional_xg.value is None

    # Missing ball cleanly disables geometric xT proxy
    q_miss = evaluate_quantities_snapshot(
        shot_zone_ppcf=0.45,
        ball_xy_norm_m=(np.nan, 34.0),
        ball_xy_valid=False,
    )
    assert q_miss.xt_proxy_uncalibrated.available is False and q_miss.xt_proxy_uncalibrated.value is None

    ready = get_system_evaluation_readiness(empirical_matches_count=1)
    assert ready.engineering_harness_status == "PASS"
    assert ready.empirical_validation_status == "BLOCKED_SINGLE_EMPIRICAL_MATCH"
    assert ready.readiness_matrix["conditional_xg_model"]["ui_enabled"] is False


def test_match_split_guard_and_causal_provenance_enforcement():
    rng = np.random.default_rng(123)
    X_tr = rng.normal(size=(40, 3))
    y_tr = (X_tr[:, 0] > 0.0).astype(float)
    X_te = rng.normal(size=(20, 3))
    y_te = (X_te[:, 0] > 0.0).astype(float)
    m_tr = ["m1"] * 20 + ["m2"] * 20
    m_te = ["m3"] * 20

    # Non-causal retrospective feature mode must be rejected cleanly
    with pytest.raises(NonCausalTrainingLeakageError):
        fit_logistic_threat_baseline(
            X_train=X_tr, y_train=y_tr, train_match_ids=m_tr,
            X_test=X_te, y_test=y_te, test_match_ids=m_te,
            feature_mode=FeatureMode.RETROSPECTIVE_CENTERED,
            is_synthetic_pipeline_check=True,
        )

    # Overlapping match across train/test splits must be rejected cleanly
    with pytest.raises(MatchSplitLeakageError):
        fit_logistic_threat_baseline(
            X_train=X_tr, y_train=y_tr, train_match_ids=m_tr,
            X_test=X_te, y_test=y_te, test_match_ids=["m2"] * 20,
            feature_mode=FeatureMode.PAST_ONLY_CAUSAL,
            is_synthetic_pipeline_check=True,
        )

    # Empirical single/small match set blocks registration cleanly
    emp_blocked = fit_logistic_threat_baseline(
        X_train=X_tr, y_train=y_tr, train_match_ids=["real_m1"] * 40,
        X_test=X_te, y_test=y_te, test_match_ids=["real_m2"] * 20,
        feature_mode=FeatureMode.PAST_ONLY_CAUSAL,
        is_synthetic_pipeline_check=False,
    )
    assert emp_blocked.registered is False
    assert emp_blocked.empirical_validation_status == "BLOCKED_SINGLE_EMPIRICAL_MATCH"

    # Synthetic unit pipeline check recovers positive weight cleanly
    syn_ok = fit_logistic_threat_baseline(
        X_train=X_tr, y_train=y_tr, train_match_ids=m_tr,
        X_test=X_te, y_test=y_te, test_match_ids=m_te,
        feature_mode=FeatureMode.PAST_ONLY_CAUSAL,
        is_synthetic_pipeline_check=True,
    )
    assert syn_ok.empirical_validation_status == "measured_synthetic_pipeline_only"
    assert syn_ok.registered is False  # synthetic harness check is never registered as empirical!
    assert syn_ok.weights[0] > 0.5
    assert syn_ok.test_metrics.average_precision is not None and syn_ok.test_metrics.average_precision > 0.85


def test_analytic_binary_metrics_and_missing_label_abstention():
    # Exact analytical check: y=[0, 1], p=[0.1, 0.9]
    m = compute_binary_probability_metrics([0.0, 1.0], [0.1, 0.9], n_bins=10)
    assert m.available is True
    assert m.brier_score == pytest.approx(0.01, abs=1e-6)
    assert m.log_loss == pytest.approx(-np.log(0.9), abs=1e-6)
    assert m.ece_calibration == pytest.approx(0.1, abs=1e-6)
    assert m.average_precision == pytest.approx(1.0, abs=1e-6)

    # Missing / all-NaN abstain cleanly
    m_nan = compute_binary_probability_metrics([np.nan, np.nan], [0.2, 0.8])
    assert m_nan.available is False and m_nan.status == "unavailable_missing_labels"

    # Single-class abstains cleanly for PR-AUC
    m_single = compute_binary_probability_metrics([1.0, 1.0], [0.8, 0.9])
    assert m_single.available is False and m_single.status == "unavailable_single_class"
    assert m_single.average_precision is None


def test_readiness_and_scenario_estimand_api_routes():
    metrica_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")

    from app.server import app
    client = TestClient(app)

    r_ready = client.get("/api/evaluation/readiness")
    assert r_ready.status_code == 200
    ready = r_ready.json()
    json.dumps(ready, allow_nan=False)
    assert ready["engineering_harness_status"] == "PASS"
    assert ready["empirical_validation_status"] == "BLOCKED_SINGLE_EMPIRICAL_MATCH"
    assert ready["readiness_matrix"]["conditional_xg_model"]["ui_enabled"] is False

    ep7 = client.get("/api/episode/ep_07_goal_player10").json()
    scn = client.post(
        "/api/scenarios/evaluate",
        json={
            "episode_id": "ep_07_goal_player10",
            "intervention_frame_idx": ep7["domino_frame_idx"],
            "intervention": {
                "player_id": ep7["causal_defender_player_id"],
                "action_type": "reactive_target_position",
                "target_xy_m": [87.0, 34.0],
            },
        },
    ).json()

    r_est = client.get(f"/api/evaluation/scenario/{scn['scenario_id']}")
    assert r_est.status_code == 200
    est = r_est.json()
    json.dumps(est, allow_nan=False)
    assert est["scenario_id"] == scn["scenario_id"]
    assert est["estimand"]["identifiability_status"] == "modeled_sensitivity_only_not_causal_identification"
    assert est["bootstrap_ci_available"] is False
    assert est["quantities"]["conditional_xg"]["available"] is False

    assert client.get("/api/evaluation/scenario/bad_id").status_code == 400
    assert client.get("/api/evaluation/scenario/scn_" + "1" * 24).status_code == 404


def test_gate_r1_accuracy_and_catalog_separation():
    """Gate R1: verifies optimizer convergence, finite parameters, class support, dynamic readiness, and catalog sampling."""
    from tempo.data.episode_catalog import EpisodeCatalog
    from tempo.eval.predictive_causal import verify_engineering_harness

    # 1. Dynamic engineering readiness verification
    is_valid, eng_status = verify_engineering_harness()
    assert is_valid is True
    assert eng_status == "PASS"

    # 2. Single-class training split must be rejected
    rng = np.random.default_rng(42)
    X_tr = rng.normal(size=(20, 2))
    y_tr_single = np.ones(20)  # only class 1
    X_te = rng.normal(size=(10, 2))
    y_te = np.array([0.0, 1.0] * 5)
    res_single = fit_logistic_threat_baseline(
        X_train=X_tr, y_train=y_tr_single, train_match_ids=["m1"] * 20,
        X_test=X_te, y_test=y_te, test_match_ids=["m2"] * 10,
        feature_mode=FeatureMode.PAST_ONLY_CAUSAL,
        is_synthetic_pipeline_check=True,
    )
    assert res_single.registered is False
    assert res_single.empirical_validation_status == "BLOCKED_SINGLE_CLASS_TRAIN"

    # 3. Successful synthetic fit has both train_fit_metrics and test_metrics separated
    y_tr_valid = np.array([0.0, 1.0] * 10)
    res_valid = fit_logistic_threat_baseline(
        X_train=X_tr, y_train=y_tr_valid, train_match_ids=["m1"] * 20,
        X_test=X_te, y_test=y_te, test_match_ids=["m2"] * 10,
        feature_mode=FeatureMode.PAST_ONLY_CAUSAL,
        is_synthetic_pipeline_check=True,
    )
    assert res_valid.registered is False  # synthetic pipeline check never registers as empirical!
    assert res_valid.optimizer_converged is True
    assert res_valid.finite_parameters is True
    assert res_valid.train_fit_metrics is not None
    assert res_valid.test_metrics is not None

    # 4. Episode catalog retrospective tag and prospective full match sampling
    cat = EpisodeCatalog()
    manifest = cat.get_manifest()
    assert len(manifest) >= 1
    assert manifest[0]["sample_selection"] == "retrospective_shot_conditioned"
    assert "selection_bias_note" in manifest[0]

    # Full match interval sampling produces unbiased prospective intervals with negative tagging
    intervals = cat.sample_full_match_intervals(interval_duration_sec=15.0, step_sec=10.0)
    assert len(intervals) > 0
    # Check interval attributes
    sample_int = intervals[0]
    assert sample_int["sample_selection"] == "unbiased_prospective_interval"
    assert "is_negative_interval" in sample_int
    assert "possession_team" in sample_int
    assert "has_shot" in sample_int
    assert "has_goal" in sample_int
    # Verify non-trivial negative intervals exist (prospective sampling is not shot-only!)
    neg_count = sum(1 for item in intervals if item["is_negative_interval"])
    assert neg_count > 0, "Prospective sampling must include negative intervals without shots"

    # 5. Video status honesty in server
    from app.server import app
    client = TestClient(app)
    v_res = client.get("/api/video/status/ep_07_goal_player10")
    assert v_res.status_code == 200
    v_data = v_res.json()
    assert "asset_present_on_disk" in v_data
    assert "synchronized_playback_ready" in v_data
    assert v_data["synchronized_playback_ready"] is False  # Honest status: uncalibrated local media

