"""Synthetic and sealed-summary checks for Phase 5 preparation."""

import math

import numpy as np
import pytest

from tempo.causal.domino_eval import MatchSplitLeakageError
from tests.test_workstation_060 import workstation
from v3.rton.empirical.product_readiness_061 import evaluate_readiness as readiness


def test_agreement_uses_interval_disagreement_and_pairable_values():
    # Two units, each with two ratings. D_o = 1 and D_e = 10/3.
    summary = readiness.temporal_agreement([[0.0, 1.0, None], [2.0, 3.0, None]])
    assert summary["alpha_interval"] == pytest.approx(0.7)
    assert summary["rated_values"] == 4
    assert summary["missing_values"] == 2
    assert summary["within_half_second_fraction"] == 0.0
    assert summary["minimum_alpha_met"] is False
    missing = readiness.temporal_agreement([[0, None, None], [None, None, None]])
    assert missing["alpha_interval"] is None and missing["pairable_units"] == 0
    assert readiness.temporal_agreement([[0, 0, None], [0, 0, 0]])["alpha_interval"] is None


def test_agreement_handles_unequal_rater_counts_and_zero_disagreement():
    summary = readiness.temporal_agreement([[0, 0, None], [4, 4, 4]])
    assert summary["alpha_interval"] == 1.0
    assert summary["within_half_second_fraction"] == 1.0
    assert summary["pairable_units"] == 2
    assert summary["minimum_alpha_met"] is True
    unequal = readiness.temporal_agreement([[0, 0, None], [0, 1, 2], [None, None, 99]])
    assert unequal["alpha_interval"] == pytest.approx(0.25)
    assert unequal["pairable_units"] == 2
    assert unequal["within_half_second_fraction"] == 0.25


@pytest.mark.parametrize("values", [[], [[1, 2]], [[1, 2, 3], [1, 2]], [[0, -1, 2]], [[0, float("nan"), 2]], [[0, True, 2]]])
def test_agreement_rejects_invalid_input(values):
    with pytest.raises(ValueError):
        readiness.temporal_agreement(values)


def test_split_preflight_rejects_invalid_rows_and_group_leakage():
    X = np.array([[0], [1]], dtype=float)
    y = np.array([0, 1], dtype=float)
    train = (X, y, ["t", "t"])
    disjoint = (X, y, ["h", "h"])
    with pytest.raises(MatchSplitLeakageError):
        readiness.check_binary_split(train, train)
    bad_partitions = [
        (X, np.array([math.nan, 1]), ["t", "t"]),
        (X, np.array([-1, 1]), ["t", "t"]),
        (X, y, ["t"]),
        (X, y, ["t", " "]),
        (X.flatten(), y, ["t", "t"]),
        (X, y[:, None], ["t", "t"]),
        (np.array([[math.inf], [1]]), y, ["t", "t"]),
        (np.array([[1, 2], [3, 4]]), y, ["t", "t"]),
        (X, np.array([1, 1]), ["t", "t"]),
    ]
    for invalid in bad_partitions:
        with pytest.raises(ValueError):
            readiness.check_binary_split(invalid, disjoint)
    assert readiness.check_binary_split(train, disjoint) == {"train_matches": 1, "test_matches": 1}


def test_reproducible_receipt_retains_bounds_and_export_truthfulness():
    report = readiness.build_report()
    assert report == readiness.build_report()
    pilot = report["r21"]
    assert (pilot["planned"], pilot["complete_all_horizons"], pilot["complete_with_some_nonempty"], pilot["all_nonempty"]) == (10, 9, 9, 0)
    assert pilot["evaluated_plans"] == 303
    assert pilot["certified_pairs"] == pilot["baseline_pairs"] == 2727
    assert pilot["posthoc_windows"] == 30 and pilot["strict_witnesses"] == 0
    assert pilot["prior_failed_tactical_horizons"] == {"1/1": "UNKNOWN", "2/1": "UNKNOWN"}
    toy = report["synthetic"]
    assert toy["registered"] is False and toy["held_out_metrics"]["available"]
    assert toy["closed_quantities"] == {"shot_probability": None, "conditional_xg": None, "missing_ball_xt": None}
    assert toy["trajectory_deterministic"] is True
    for metrics in toy["trajectory"].values():
        assert len({result["horizon_frames"] for result in metrics}) == 1
        assert next(result for result in metrics if result["model_name"] == "constant_velocity_baseline")["ade_m"] == 0
    assert report["empirical_validation_status"] == "BLOCKED_SINGLE_EMPIRICAL_MATCH"


def test_api_keeps_unavailable_quantities_out_of_estimates(workstation):
    _, _, _, client = workstation
    readiness_response = client.get("/api/evaluation/readiness")
    assert readiness_response.status_code == 200
    state = readiness_response.json()
    assert state["empirical_validation_status"] == "BLOCKED_SINGLE_EMPIRICAL_MATCH"
    for name in ("shot_probability_model", "conditional_xg_model", "prospective_domino_empirical_pr", "cluster_bootstrap_causal_ci"):
        assert state["readiness_matrix"][name]["ui_enabled"] is False

    episode_id = client.get("/api/episodes").json()["episodes"][0]["id"]
    episode = client.get(f"/api/episode/{episode_id}").json()
    scenario_response = client.post("/api/scenarios/evaluate", json={
        "episode_id": episode_id,
        "match_id": episode["match_id"],
        "period": episode["period"],
        "intervention_frame_idx": episode["domino_frame_idx"],
        "intervention_source_frame_id": episode["domino_source_frame_id"],
        "horizon_frames": 20,
        "intervention": {"player_id": episode["causal_defender_player_id"], "action_type": "noop"},
    })
    assert scenario_response.status_code == 200
    scenario = scenario_response.json()
    response = client.get(f"/api/evaluation/scenario/{scenario['scenario_id']}")
    assert response.status_code == 200
    report = response.json()
    assert report["scenario_id"] == scenario["scenario_id"]
    assert report["estimand"]["horizon_frames"] == 20
    assert report["estimand"]["identifiability_status"] == "modeled_sensitivity_only_not_causal_identification"
    assert report["delta_ppcf_modeled"] == scenario["shot_zone_delta_ppcf"]
    assert report["bootstrap_ci_available"] is False
    for name in ("shot_probability", "conditional_xg"):
        assert not report["quantities"][name]["available"]
        assert report["quantities"][name]["value"] is None
