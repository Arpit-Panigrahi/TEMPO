"""Reproduce Phase 5 readiness from sealed summaries and deterministic synthetic data."""

import argparse
from hashlib import sha256
from itertools import combinations
import json
from math import isfinite
from pathlib import Path
from statistics import pvariance
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "src"))

import numpy as np

from tempo.causal.domino_eval import validate_match_splits
from tempo.data.world_state import FeatureMode
from tempo.eval.benchmark_stream import evaluate_prospective_stream_matches
from tempo.eval.predictive_causal import (
    EVAL_HARNESS_VERSION,
    compute_binary_probability_metrics,
    evaluate_quantities_snapshot,
    fit_logistic_threat_baseline,
    get_system_evaluation_readiness,
)
from tempo.sim.trajectory_benchmark import run_trajectory_benchmark


ACCEPTANCE = Path(__file__).resolve().parent.parent / "phase2_058/acceptance"
SEALED_SHA256 = {
    "Phase2_GATE_058.json": "8c139042a25162c28eaf03767da807b513ca99f73e18e1ff8b751a5bf45a37e8",
    "READY_058.json": "9c1b296df8f69135df55ff94b93239bada7d3350dd46cd7a7c04f8dcc74bce74",
}


def temporal_agreement(units):
    """Interval alpha for one pre-aligned boundary. None denotes unknown timing."""
    if not units or len(units[0]) < 3 or any(len(unit) != len(units[0]) for unit in units):
        raise ValueError("Supply a rectangular matrix with at least three assigned analysts")
    observed, within_tolerance, comparisons = 0.0, 0, 0
    pooled = []
    pairable_units = rated_values = 0
    for unit in units:
        ratings = [value for value in unit if value is not None]
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not isfinite(value) or value < 0
            for value in ratings
        ):
            raise ValueError("Observed boundaries must be finite nonnegative seconds")
        rated_values += len(ratings)
        if len(ratings) < 2:
            continue
        differences = [abs(left - right) for left, right in combinations(ratings, 2)]
        observed += 2 * sum(diff**2 for diff in differences) / (len(ratings) - 1)
        within_tolerance += sum(diff <= 0.5 for diff in differences)
        comparisons += len(differences)
        pooled.extend(ratings)
        pairable_units += 1

    expected = 2 * len(pooled) / (len(pooled) - 1) * pvariance(pooled) if pooled else 0.0
    alpha = 1 - observed / (len(pooled) * expected) if expected else None
    return {
        "alpha_interval": alpha,
        "minimum_alpha_met": alpha is not None and alpha >= 0.75,
        "pairable_units": pairable_units,
        "rated_values": rated_values,
        "missing_values": len(units) * len(units[0]) - rated_values,
        "within_half_second_fraction": within_tolerance / comparisons if comparisons else None,
        "within_half_second_pair_count": within_tolerance,
        "pair_count": comparisons,
    }


def check_binary_split(train, test):
    """Validate row-level support before the frozen baseline's binary coercion."""
    for features, labels, ids in (train, test):
        if features.ndim != 2 or labels.ndim != 1 or features.shape[1] == 0:
            raise ValueError("Expected a feature matrix and a one-dimensional label vector")
        if len(features) != len(labels) or len(labels) != len(ids):
            raise ValueError("Each feature row requires a label and match identifier")
        if not all(isinstance(match_id, str) and match_id and match_id == match_id.strip() for match_id in ids):
            raise ValueError("Match identifiers must be nonempty and canonical")
        if not np.isfinite(features).all() or set(labels) != {0, 1}:
            raise ValueError("Each partition requires finite features and observed binary labels from both classes")
    if train[0].shape[1] != test[0].shape[1]:
        raise ValueError("Train and test must have identical feature width")
    validate_match_splits({"train": train[2], "test": test[2]})
    return {"train_matches": len(set(train[2])), "test_matches": len(set(test[2]))}


def sealed_pilot_summary():
    seals = {}
    for name, expected in SEALED_SHA256.items():
        content = (ACCEPTANCE / name).read_bytes()
        if sha256(content).hexdigest() != expected:
            raise ValueError(f"Unrecognized Phase 058 seal: {name}")
        seals[name] = json.loads(content)
    gate, ready = (seals[name] for name in SEALED_SHA256)
    if ready["files_sha256"]["Phase2_GATE_058.json"] != SEALED_SHA256["Phase2_GATE_058.json"]:
        raise ValueError("READY does not bind the Phase 058 gate")
    denominators = gate["denominators"]
    return {
        "status": gate["status"],
        "scope": gate["acceptance_scope"],
        "match_scope": gate["match_scope"],
        "planned": denominators["planned_primaries"],
        "complete_all_horizons": denominators["complete_primaries"],
        "complete_with_some_nonempty": denominators["complete_nonempty_three_horizon_primaries"],
        "all_nonempty": denominators["complete_all_three_horizons_nonempty_simultaneously"],
        "nonempty_per_horizon": denominators["nonempty_anchors_by_horizon"],
        "evaluated_plans": sum(gate["tactical_status_totals"]["joint_E"].values()),
        "certified_pairs": gate["aggregate_comparisons"]["certified_pairs_checked"],
        "baseline_pairs": gate["aggregate_comparisons"]["baseline_pairs_attempted"],
        "strict_witnesses": gate["strict_witnesses"],
        "posthoc_windows": denominators["posthoc_observed_windows"],
        "forecast_metrics": gate["forecast_metrics"],
        "forecast_missingness": gate["forecast_missingness"],
        "prior_failed_tactical_horizons": {"1/1": "UNKNOWN", "2/1": "UNKNOWN"},
        "pending_horizon_policy": gate["pending_horizon_policy"],
        "retries": denominators["retries"],
        "reserve_promotions": denominators["reserve_promotions"],
        "selection_status": gate["selection_status"],
        "sealed_sha256": SEALED_SHA256,
    }


def synthetic_fixture():
    train_x = np.tile([[-2.0], [-1.0], [1.0], [2.0]], (2, 1))
    train_y = (train_x[:, 0] > 0).astype(float)
    test_x = np.array([[-1.5], [-0.5], [0.5], [1.5]])
    test_y = (test_x[:, 0] > 0).astype(float)
    train_ids = ["synthetic-a"] * 4 + ["synthetic-b"] * 4
    test_ids = ["synthetic-holdout"] * 4
    support = check_binary_split((train_x, train_y, train_ids), (test_x, test_y, test_ids))
    fit = fit_logistic_threat_baseline(
        X_train=train_x, y_train=train_y, train_match_ids=train_ids,
        X_test=test_x, y_test=test_y, test_match_ids=test_ids,
        feature_mode=FeatureMode.PAST_ONLY_CAUSAL, is_synthetic_pipeline_check=True,
    )
    if fit.registered or not fit.optimizer_converged or fit.test_metrics is None:
        raise RuntimeError("Unexpected synthetic fit disposition")

    p0, velocity = np.array([20.0, 34.0]), np.array([2.0, 0.0])
    tracking = p0 + np.arange(51)[:, None] * (velocity / 25.0)
    trajectory_args = (p0, velocity, tracking, np.array([30.0, 34.0]))
    trajectory = run_trajectory_benchmark(*trajectory_args).model_dump(mode="json")
    trajectory_repeat = run_trajectory_benchmark(*trajectory_args).model_dump(mode="json")
    quantities = evaluate_quantities_snapshot(shot_zone_ppcf=0.45, ball_xy_norm_m=None, ball_xy_valid=False)

    return {
        "registered": fit.registered,
        "status": fit.empirical_validation_status,
        "support": support,
        "training_fit_metrics": fit.train_fit_metrics.model_dump(mode="json"),
        "held_out_metrics": fit.test_metrics.model_dump(mode="json"),
        "trajectory_deterministic": trajectory == trajectory_repeat,
        "trajectory": trajectory["results_by_horizon"],
        "closed_quantities": {
            "shot_probability": quantities.shot_probability.value,
            "conditional_xg": quantities.conditional_xg.value,
            "missing_ball_xt": quantities.xt_proxy_uncalibrated.value,
        },
    }


def legacy_diagnostics():
    interval = {"has_shot": True, "start_time_sec": 10.0, "end_time_sec": 11.0}
    lead = [
        evaluate_prospective_stream_matches([interval], [alert], 90.0, match_id="synthetic").metrics.average_lead_time_sec
        for alert in (7.0, 9.0)
    ]
    ap = [compute_binary_probability_metrics(labels, [0.5, 0.5]).average_precision for labels in ([1, 0], [0, 1])]
    return {"legacy_reported_lead_sec_at_alerts_7_and_9": lead, "legacy_ap_under_tie_permutations": ap}


def build_report():
    readiness = get_system_evaluation_readiness(empirical_matches_count=1)
    return {
        "scope": "sealed_single_match_descriptive_and_synthetic_engineering_only",
        "evaluation_harness_version": EVAL_HARNESS_VERSION,
        "empirical_validation_status": readiness.empirical_validation_status,
        "r21": sealed_pilot_summary(),
        "synthetic": synthetic_fixture(),
        "frozen_harness_diagnostics": legacy_diagnostics(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report()
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")
