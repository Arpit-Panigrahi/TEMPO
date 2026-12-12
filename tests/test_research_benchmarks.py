"""
Gates R3 & R4 Verification Suite: Full-Match Prospective Benchmark & Trajectory Simulation Baselines.

Tests:
- R3: Full-match prospective stream benchmark, 1-to-1 event matching, right-censoring,
      false alert rate per 90 min, and explicit label provenance separation.
- R4: Standardized trajectory benchmark (0.5s, 1.0s, 2.0s horizons), ADE/FDE calculation,
      constraint compliance, deterministic replay, and formal causal estimand gap analysis.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import numpy as np
import pytest

from tempo.data.episode_catalog import EpisodeCatalog
from tempo.eval.benchmark_stream import (
    BENCHMARK_STREAM_VERSION,
    BenchmarkLabelType,
    evaluate_prospective_stream_matches,
)
from tempo.sim.trajectory_benchmark import (
    TRAJECTORY_BENCHMARK_VERSION,
    compute_ade_fde,
    run_trajectory_benchmark,
)


def test_full_match_stream_benchmark_and_label_separation():
    # Synthetic intervals: 100 intervals, 5 positive intervals (with shots), 95 negatives
    intervals = []
    for i in range(100):
        has_shot = i in (10, 25, 40, 65, 80)
        intervals.append({
            "interval_id": f"int_{i:03d}",
            "start_time_sec": float(i * 10.0),
            "end_time_sec": float(i * 10.0 + 10.0),
            "has_shot": has_shot,
            "has_goal": i == 80,
            "sample_selection": "unbiased_prospective_interval",
        })

    # Predicted alert timestamps: 3 true alerts near shots, 2 false alerts in negative intervals
    predicted_alerts = [
        102.0,  # near int_010 (100-110s) -> TP
        253.0,  # near int_025 (250-260s) -> TP
        500.0,  # in negative interval -> FP
        651.0,  # near int_065 (650-660s) -> TP
        850.0,  # in negative interval -> FP
    ]

    res = evaluate_prospective_stream_matches(
        intervals=intervals,
        predicted_alert_times_sec=predicted_alerts,
        total_match_duration_sec=1000.0,
        match_id="test_stream_match",
        tolerance_sec=4.0,
    )

    assert res.schema_version == BENCHMARK_STREAM_VERSION
    assert res.empirical_match_count == 1
    assert res.is_multi_match_validated is False

    # Check metrics
    m = res.metrics
    assert m.total_intervals == 100
    assert m.positive_intervals_count == 5
    assert m.negative_intervals_count == 95
    assert m.true_positives == 3
    assert m.false_positives == 2
    assert m.false_negatives == 2
    assert m.precision == pytest.approx(3 / 5, abs=1e-3)
    assert m.recall == pytest.approx(3 / 5, abs=1e-3)

    # Check rate per 90 min (5400s / 1000s * 2 FP = 10.8)
    assert m.false_alert_rate_per_90_min == pytest.approx(10.8, abs=0.1)

    # Label separation check
    assert res.label_separation_status[BenchmarkLabelType.OBSERVED_EVENT.value] == "AVAILABLE_EVENT_FEED"
    assert "UNAVAILABLE" in res.label_separation_status[BenchmarkLabelType.INDEPENDENT_EXPERT_ANNOTATION.value]
    assert "RESTRICTED" in res.label_separation_status[BenchmarkLabelType.SYNTHETIC_GROUND_TRUTH.value]

    # Diagnostic limits note check
    assert "single local match" in res.diagnostic_limits_note
    assert ">= 10 matches" in res.diagnostic_limits_note

    # Strict JSON serialization test
    json.dumps(res.model_dump(mode="json"), allow_nan=False)


def test_trajectory_benchmark_baselines_and_causal_gap():
    # Synthetic ground truth trajectory: 50 frames (~2.0s at 25 FPS) of curved sprint
    T = 50
    t = np.arange(T, dtype=float) * 0.04
    p0 = np.array([40.0, 30.0])
    v0 = np.array([4.0, 1.0])
    # Ground truth with some curvature
    gt_xy = np.zeros((T, 2), dtype=float)
    for i in range(T):
        gt_xy[i] = p0 + v0 * t[i] + [0.5 * t[i] ** 2, 0.2 * np.sin(2.0 * t[i])]

    target = np.array([55.0, 35.0])

    rep = run_trajectory_benchmark(
        p0_xy_m=p0,
        v0_mps=v0,
        ground_truth_trajectory_m=gt_xy,
        target_xy_m=target,
        fps=25.0,
        agent_id="test_agent_1",
    )

    assert rep.schema_version == TRAJECTORY_BENCHMARK_VERSION
    assert "horizon_0_5s" in rep.results_by_horizon
    assert "horizon_1_0s" in rep.results_by_horizon
    assert "horizon_2_0s" in rep.results_by_horizon

    # Check that each horizon contains 3 models
    for h_name in ("horizon_0_5s", "horizon_1_0s", "horizon_2_0s"):
        models = rep.results_by_horizon[h_name]
        assert len(models) == 3
        model_names = [m.model_name for m in models]
        assert "no_motion_baseline" in model_names
        assert "constant_velocity_baseline" in model_names
        assert "physics_v1_pursuit" in model_names

        # All models must verify deterministic replay
        for m in models:
            assert m.deterministic_replay is True
            assert m.ade_m >= 0.0
            assert m.fde_m >= 0.0
            assert 0.0 <= m.boundary_coverage_rate <= 1.0

    # Short horizon (0.5s) should have lower ADE than long horizon (2.0s)
    ade_05 = rep.results_by_horizon["horizon_0_5s"][1].ade_m  # CV at 0.5s
    ade_20 = rep.results_by_horizon["horizon_2_0s"][1].ade_m  # CV at 2.0s
    assert ade_05 < ade_20

    # Check formal causal estimand gap report
    causal = rep.causal_gap_analysis
    assert causal.identifiability_status == "unidentified_modeled_sensitivity_only"
    assert "SUTVA" in causal.sutva_interference_violation
    assert "consistency" in causal.consistency_violation.lower()
    assert "positivity" in causal.positivity_violation.lower()
    assert len(causal.unobserved_confounding_risks) >= 3

    # Strict JSON serialization test
    json.dumps(rep.model_dump(mode="json"), allow_nan=False)


def test_real_metrica_prospective_and_trajectory_benchmark():
    data_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (data_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")

    cat = EpisodeCatalog(data_dir=data_dir)

    # 1. Full-match prospective intervals from real Metrica Game 1
    intervals = cat.sample_full_match_intervals(interval_duration_sec=15.0, step_sec=10.0)
    assert len(intervals) > 100
    pos_int = [i for i in intervals if i["has_shot"]]
    assert len(pos_int) >= 5, "Real match must have recorded shot intervals"

    # Evaluate benchmark stream on real intervals
    real_shot_times = [float(item["start_time_sec"]) + 2.0 for item in pos_int]
    stream_res = evaluate_prospective_stream_matches(
        intervals=intervals,
        predicted_alert_times_sec=real_shot_times[:3],
        total_match_duration_sec=5400.0,
        match_id="metrica_game_1",
    )
    assert stream_res.schema_version == BENCHMARK_STREAM_VERSION
    assert stream_res.metrics.true_positives >= 1
    assert stream_res.metrics.false_alert_rate_per_90_min >= 0.0

    # 2. Real Episode 07 Defender 21 trajectory benchmark
    ep = cat.get_episode_data("ep_07_goal_player10")
    ws = cat.get_episode_world_state("ep_07_goal_player10")
    dom_idx = ep["domino_frame_idx"]

    # Defender 21 is player index in away roster
    cb_idx = None
    for idx, reg in enumerate(ws.metadata.away_roster):
        if reg.shirt_number == "21":
            cb_idx = idx
            break
    assert cb_idx is not None

    p0 = ws.away_xy_m[dom_idx, cb_idx]
    v0 = ws.away_vel_mps[dom_idx, cb_idx] if ws.away_vel_mps is not None else np.array([0.0, 0.0])
    gt_traj = ws.away_xy_m[dom_idx : dom_idx + 50, cb_idx]

    traj_rep = run_trajectory_benchmark(
        p0_xy_m=p0,
        v0_mps=v0,
        ground_truth_trajectory_m=gt_traj,
        target_xy_m=np.array([87.0, 34.0]),
        agent_id="away_player_21",
    )
    assert traj_rep.schema_version == TRAJECTORY_BENCHMARK_VERSION
    assert len(traj_rep.results_by_horizon) == 3
    json.dumps(traj_rep.model_dump(mode="json"), allow_nan=False)
