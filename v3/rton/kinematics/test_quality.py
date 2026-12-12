"""Synthetic unit tests for v3.rton.kinematics.quality (RTON-toy.1)."""

from __future__ import annotations

import copy
import json
import math
import random
from typing import Any, Dict, List

import pytest

from v3.rton.kinematics.quality import (
    QUALITY_API_VERSION,
    REASON_GROSS_STEP_ABSTENTION,
    REASON_IDENTITY_RESET_WARMUP,
    REASON_INSUFFICIENT_WINDOW_SAMPLES,
    REASON_MISSING_PLAYER_OBSERVATION,
    REASON_MISSING_POSITION,
    REASON_MISSING_ROSTER,
    REASON_NON_CHRONOLOGICAL_TIMESTAMP,
    REASON_OK,
    REASON_PERIOD_BOUNDARY,
    REASON_POST_SPIKE_ABSTENTION,
    REASON_TIME_GAP,
    REASON_UNKNOWN_PLAYER,
    PositionSample,
    PrefixKinematicsQualityTracker,
    QualityConfig,
    assess_toy_world_flags,
    evaluate_player_prefix,
    evaluate_posthoc_horizon_quality,
    evaluate_world_prefix,
)


def _cv_samples(
    n: int,
    *,
    dt: float = 0.04,
    t0: float = 0.0,
    x0: float = 10.0,
    y0: float = 20.0,
    vx: float = 4.0,
    vy: float = -1.5,
    period: int = 1,
) -> List[PositionSample]:
    return [
        PositionSample(
            timestamp_sec=t0 + i * dt,
            x=x0 + vx * (i * dt),
            y=y0 + vy * (i * dt),
            period=period,
        )
        for i in range(n)
    ]


def test_config_validation_and_defaults() -> None:
    cfg = QualityConfig()
    assert cfg.window_sec == 0.28
    assert cfg.nominal_samples == 8
    assert cfg.min_samples == 5
    assert cfg.max_gap_sec == 0.25
    assert cfg.gross_step_speed_mps == 15.0

    with pytest.raises(ValueError):
        QualityConfig(window_sec=0.0)
    with pytest.raises(ValueError):
        QualityConfig(min_samples=1)
    with pytest.raises(ValueError):
        QualityConfig(nominal_samples=4, min_samples=5)
    with pytest.raises(ValueError):
        QualityConfig(max_gap_sec=-0.1)
    with pytest.raises(ValueError):
        QualityConfig(gross_step_speed_mps=0.0)
    with pytest.raises(ValueError):
        QualityConfig(min_samples=True)  # type: ignore[arg-type]


def test_immutable_raw_input_preservation_and_json_safety() -> None:
    raw_dicts: List[Dict[str, Any]] = [
        {"timestamp_sec": i * 0.04, "x": 1.0 + 3.0 * i * 0.04, "y": 2.0, "period": 1}
        for i in range(6)
    ]
    snapshot = copy.deepcopy(raw_dicts)

    results = evaluate_player_prefix("p1", raw_dicts)
    assert raw_dicts == snapshot
    assert len(results) == 6
    assert results[-1].api_version == QUALITY_API_VERSION
    assert results[-1].eligible is True
    assert results[-1].primary_reason == REASON_OK
    assert results[-1].certified_trajectory is False
    assert results[-1].diagnostic_only is True

    # Frozen dataclasses cannot be mutated
    with pytest.raises((AttributeError, TypeError)):
        results[-1].eligible = False  # type: ignore[misc]

    # Strict JSON serialization with no NaN/Inf
    payload = [r.to_dict() for r in results]
    dumped = json.dumps(payload, allow_nan=False)
    parsed = json.loads(dumped)
    assert parsed[0]["raw"]["x"] == 1.0
    assert parsed[0]["backward_diff"]["valid"] is False
    assert parsed[0]["backward_diff"]["vx_mps"] is None
    assert parsed[-1]["theil_sen"]["valid"] is True
    assert parsed[-1]["theil_sen"]["rotation_equivariant"] is False


def test_prefix_scramble_and_append_invariance() -> None:
    base = _cv_samples(10, vx=5.0, vy=2.0)
    k = 6
    prefix_only = evaluate_player_prefix("p1", base[:k])

    # Append clean future frames
    appended = evaluate_player_prefix("p1", base)
    assert [r.to_dict() for r in appended[:k]] == [r.to_dict() for r in prefix_only]

    # Scramble future suffix (corrupt positions, spikes, missing values, non-chronological timestamps)
    corrupted_suffix = [
        PositionSample(timestamp_sec=0.24, x=999.0, y=-999.0, period=1),
        PositionSample(timestamp_sec=0.20, x=None, y=float("nan"), period=1),
        PositionSample(timestamp_sec=0.32, x=float("inf"), y=0.0, period=2),
        PositionSample(timestamp_sec=0.36, x=-500.0, y=500.0, period=1),
    ]
    scrambled_run = evaluate_player_prefix("p1", base[:k] + corrupted_suffix)
    assert [r.to_dict() for r in scrambled_run[:k]] == [r.to_dict() for r in prefix_only]


def test_irregular_dt_window_and_exact_cv_recovery() -> None:
    # Irregular timestamps within 0.28s window, all gaps <= 0.25s
    times = [0.00, 0.02, 0.07, 0.11, 0.17, 0.22, 0.28, 0.33]
    vx_true, vy_true = 3.5, -2.25
    samples = [
        PositionSample(timestamp_sec=t, x=2.0 + vx_true * t, y=-1.0 + vy_true * t, period=1)
        for t in times
    ]
    results = evaluate_player_prefix("p1", samples)

    for idx in range(4):
        assert results[idx].theil_sen.valid is False
        assert results[idx].eligible is False
        assert REASON_INSUFFICIENT_WINDOW_SAMPLES in results[idx].reason_codes

    for idx in range(4, len(samples)):
        res = results[idx]
        assert res.eligible is True
        assert res.theil_sen.valid is True
        assert res.theil_sen.vx_mps == pytest.approx(vx_true, abs=1e-12)
        assert res.theil_sen.vy_mps == pytest.approx(vy_true, abs=1e-12)
        assert res.theil_sen.x_m == pytest.approx(samples[idx].x, abs=1e-12)
        assert res.theil_sen.y_m == pytest.approx(samples[idx].y, abs=1e-12)
        assert res.backward_diff.valid is True
        assert res.backward_diff.vx_mps == pytest.approx(vx_true, abs=1e-12)


def test_period_boundary_gap_and_non_chronological() -> None:
    samples = _cv_samples(6, dt=0.04, t0=0.0, vx=3.0, vy=0.0, period=1)
    # Time gap > 0.25s within same period
    samples.append(PositionSample(timestamp_sec=0.50, x=15.0, y=20.0, period=1))
    # Continue after gap
    for i in range(1, 5):
        t = 0.50 + i * 0.04
        samples.append(PositionSample(timestamp_sec=t, x=15.0 + 3.0 * (t - 0.50), y=20.0, period=1))
    # Period switch to period 2
    samples.append(PositionSample(timestamp_sec=0.00, x=50.0, y=30.0, period=2))
    # Non-chronological timestamp inside period 2
    samples.append(PositionSample(timestamp_sec=0.00, x=50.1, y=30.0, period=2))

    results = evaluate_player_prefix("p1", samples)
    assert results[5].eligible is True

    # Gap frame resets window
    gap_res = results[6]
    assert gap_res.eligible is False
    assert gap_res.primary_reason == REASON_TIME_GAP
    assert gap_res.backward_diff.valid is False
    assert gap_res.theil_sen.valid is False

    # Warm-up after gap until 5 samples accumulated (indices 6,7,8,9 -> <5; 10 -> 5 samples)
    for idx in (7, 8, 9):
        assert results[idx].eligible is False
    assert results[10].eligible is True

    # Period boundary resets window
    p2_res = results[11]
    assert p2_res.eligible is False
    assert p2_res.primary_reason == REASON_PERIOD_BOUNDARY
    assert p2_res.backward_diff.valid is False

    # Duplicate / non-chronological timestamp flagged and ineligible
    dup_res = results[12]
    assert dup_res.eligible is False
    assert dup_res.primary_reason == REASON_NON_CHRONOLOGICAL_TIMESTAMP


def test_gross_step_37_27_and_557_025_speeds_abstain_without_clipping() -> None:
    # Base 6 clean frames at 25 Hz moving at 4 m/s
    samples = _cv_samples(6, dt=0.04, x0=0.0, y0=0.0, vx=4.0, vy=0.0)
    # Frame 6: step speed exactly 37.27 m/s -> dx = 37.27 * 0.04 = 1.4908 m
    t6 = 0.24
    x6 = samples[-1].x + 37.27 * 0.04
    samples.append(PositionSample(timestamp_sec=t6, x=x6, y=0.0, period=1))

    res_37 = evaluate_player_prefix("p1", samples)
    r6 = res_37[6]
    assert r6.backward_diff.valid is True
    assert r6.backward_diff.speed_mps == pytest.approx(37.27, rel=1e-9)
    assert r6.backward_diff.gross_step_flagged is True
    assert r6.eligible is False
    assert r6.primary_reason == REASON_GROSS_STEP_ABSTENTION

    # Test 557.025 m/s gross step at frame 6
    samples_557 = _cv_samples(6, dt=0.04, x0=0.0, y0=0.0, vx=4.0, vy=0.0)
    x6_557 = samples_557[-1].x + 557.025 * 0.04
    samples_557.append(PositionSample(timestamp_sec=0.24, x=x6_557, y=0.0, period=1))

    res_557 = evaluate_player_prefix("p1", samples_557)
    r6_557 = res_557[6]
    assert r6_557.backward_diff.valid is True
    assert r6_557.backward_diff.speed_mps == pytest.approx(557.025, rel=1e-9)
    assert r6_557.backward_diff.gross_step_flagged is True
    assert r6_557.eligible is False
    assert r6_557.primary_reason == REASON_GROSS_STEP_ABSTENTION


def test_isolated_spike_velocity_recovery_vs_abstention() -> None:
    # 11 frames at 25 Hz, constant velocity (5.0, -2.0) m/s, with isolated spike at index 7
    vx_true, vy_true = 5.0, -2.0
    samples = _cv_samples(11, dt=0.04, x0=10.0, y0=5.0, vx=vx_true, vy=vy_true)
    # Inject 557.025 m/s spike at index 7 only
    spike_t = samples[7].timestamp_sec
    samples[7] = PositionSample(
        timestamp_sec=spike_t,
        x=samples[6].x + 557.025 * 0.04,
        y=samples[6].y,
        period=1,
    )

    results = evaluate_player_prefix("p1", samples)

    # Prior outputs 0..6 are untouched and 4..6 are eligible
    assert results[6].eligible is True

    # At spike frame 7: strict abstention (eligible=False), yet Theil-Sen diagnostic recovers slope!
    r7 = results[7]
    assert r7.eligible is False
    assert r7.primary_reason == REASON_GROSS_STEP_ABSTENTION
    assert r7.theil_sen.valid is True
    assert r7.theil_sen.vx_mps == pytest.approx(vx_true, abs=1e-9)
    assert r7.theil_sen.vy_mps == pytest.approx(vy_true, abs=1e-9)

    # At frame 8 (returns to true trajectory): backward diff from spike is >15 m/s -> abstains,
    # while spike 7 is causally excluded from clean buffer and Theil-Sen keeps clean velocity
    r8 = results[8]
    assert r8.eligible is False
    assert r8.primary_reason == REASON_POST_SPIKE_ABSTENTION
    assert r8.spike_excluded_prior is True
    assert r8.theil_sen.valid is True
    assert r8.theil_sen.vx_mps == pytest.approx(vx_true, abs=1e-9)
    assert r8.theil_sen.vy_mps == pytest.approx(vy_true, abs=1e-9)

    # Frame 9 & 10: clean consecutive steps resume, eligibility recovers immediately with clean velocity
    for idx in (9, 10):
        assert results[idx].eligible is True
        assert results[idx].primary_reason == REASON_OK
        assert results[idx].theil_sen.vx_mps == pytest.approx(vx_true, abs=1e-9)
        assert results[idx].theil_sen.vy_mps == pytest.approx(vy_true, abs=1e-9)

    # Verify frame 7 output was never retroactively altered by comparing against prefix[:8]
    prefix_8 = evaluate_player_prefix("p1", samples[:8])
    assert results[7].to_dict() == prefix_8[7].to_dict()


def test_sustained_jump_and_causal_identity_reset_recovery() -> None:
    # Pre-jump trajectory: frames 0..5 at vx=3.0 m/s
    samples = _cv_samples(6, dt=0.04, x0=0.0, y0=0.0, vx=3.0, vy=1.0)
    # Sustained +25m jump at index 6, then continues cleanly at vx=-2.0, vy=4.0 m/s
    for j in range(6):
        t = (6 + j) * 0.04
        samples.append(
            PositionSample(
                timestamp_sec=t,
                x=25.0 - 2.0 * (j * 0.04),
                y=10.0 + 4.0 * (j * 0.04),
                period=1,
            )
        )

    results = evaluate_player_prefix("p1", samples)

    # Jump frame 6 abstains
    assert results[6].eligible is False
    assert results[6].primary_reason == REASON_GROSS_STEP_ABSTENTION

    # Frame 7 sees plausible step from 6 -> 7: confirms sustained jump and triggers causal reset
    assert results[7].identity_reset is True
    assert results[7].eligible is False
    assert results[7].primary_reason == REASON_IDENTITY_RESET_WARMUP
    assert results[7].theil_sen.valid is False

    # Frames 8, 9 still warming up post-reset (<5 samples in post-jump segment)
    assert results[8].eligible is False
    assert results[9].eligible is False

    # Frame 10 has 5 clean post-reset samples [6,7,8,9,10] -> recovers with new velocity (-2.0, 4.0)
    r10 = results[10]
    assert r10.eligible is True
    assert r10.primary_reason == REASON_OK
    assert r10.theil_sen.valid is True
    assert r10.theil_sen.sample_count == 5
    assert r10.theil_sen.vx_mps == pytest.approx(-2.0, abs=1e-12)
    assert r10.theil_sen.vy_mps == pytest.approx(4.0, abs=1e-12)


def test_missing_position_no_zero_fill_and_invalid_types() -> None:
    samples = _cv_samples(5, dt=0.04)
    # Missing None, NaN, bool, xy_valid=False
    samples.append(PositionSample(timestamp_sec=0.20, x=None, y=20.0, period=1))
    samples.append(PositionSample(timestamp_sec=0.24, x=11.0, y=float("nan"), period=1))
    samples.append(PositionSample(timestamp_sec=0.28, x=True, y=20.0, period=1))
    samples.append(PositionSample(timestamp_sec=0.32, x=0.0, y=0.0, period=1, xy_valid=False))

    results = evaluate_player_prefix("p1", samples)
    for idx in (5, 6, 7, 8):
        r = results[idx]
        assert r.raw.valid is False
        assert r.raw.x is None
        assert r.raw.y is None
        assert r.eligible is False
        assert r.primary_reason == REASON_MISSING_POSITION
        assert r.theil_sen.valid is False
        assert r.theil_sen.x_m is None


def test_no_opponent_drop_and_toy_world_adapter_flags() -> None:
    roster = {"h1": "home", "h2": "home", "a1": "away", "a2": "away"}
    clean_p = _cv_samples(6, dt=0.04, vx=2.0, vy=0.0)
    corrupt_opp = _cv_samples(6, dt=0.04, vx=2.0, vy=0.0)
    corrupt_opp[-1] = PositionSample(timestamp_sec=0.20, x=None, y=20.0, period=1)

    # 1. All valid -> complete=True, quality_ok=True
    flags_ok = assess_toy_world_flags(
        {"h1": clean_p, "h2": clean_p, "a1": clean_p, "a2": clean_p},
        roster=roster,
        world_id="w_ok",
    )
    assert flags_ok["complete"] is True
    assert flags_ok["quality_ok"] is True
    assert flags_ok["certified_trajectory"] is False
    assert set(flags_ok["player_flags"].keys()) == set(roster.keys())

    # 2. Corrupt opponent must NOT be dropped -> complete=False, quality_ok=False
    flags_bad_opp = assess_toy_world_flags(
        {"h1": clean_p, "h2": clean_p, "a1": clean_p, "a2": corrupt_opp},
        roster=roster,
        world_id="w_bad_opp",
    )
    assert flags_bad_opp["complete"] is False
    assert flags_bad_opp["quality_ok"] is False
    assert "a2" in flags_bad_opp["player_flags"]
    assert flags_bad_opp["player_flags"]["a2"]["complete"] is False

    # 3. Missing opponent from world -> incomplete / no clear
    flags_missing_opp = assess_toy_world_flags(
        {"h1": clean_p, "h2": clean_p, "a1": clean_p},
        roster=roster,
        world_id="w_missing_opp",
    )
    assert flags_missing_opp["complete"] is False
    assert flags_missing_opp["quality_ok"] is False
    assert REASON_MISSING_PLAYER_OBSERVATION in flags_missing_opp["reasons"]

    # 4. Unknown defender not in roster -> incomplete / no clear
    flags_unknown_opp = assess_toy_world_flags(
        {"h1": clean_p, "h2": clean_p, "a1": clean_p, "a2": clean_p, "ghost": clean_p},
        roster=roster,
        world_id="w_unknown",
    )
    assert flags_unknown_opp["complete"] is False
    assert flags_unknown_opp["quality_ok"] is False
    assert REASON_UNKNOWN_PLAYER in flags_unknown_opp["reasons"]

    # 5. Missing/invalid roster -> incomplete / no clear
    flags_no_roster = assess_toy_world_flags(
        {"h1": clean_p, "a1": clean_p},
        roster={},
        world_id="w_no_roster",
    )
    assert flags_no_roster["complete"] is False
    assert flags_no_roster["quality_ok"] is False
    assert REASON_MISSING_ROSTER in flags_no_roster["reasons"]

    # World prefix evaluator also checks roster & never drops players
    world_eval = evaluate_world_prefix(
        {"h1": clean_p, "h2": clean_p, "a1": clean_p, "a2": corrupt_opp},
        roster=roster,
    )
    assert world_eval["world_complete"] is False
    assert world_eval["world_quality_ok"] is False
    assert len(world_eval["players"]) == 4


def test_axis_reflection_and_swap_equivariance_not_arbitrary_rotation() -> None:
    rng = random.Random(12345)
    samples = []
    for i in range(8):
        t = i * 0.04
        x = 5.0 + 4.2 * t + rng.gauss(0.0, 0.03)
        y = -3.0 - 1.8 * t + rng.gauss(0.0, 0.03)
        samples.append(PositionSample(timestamp_sec=t, x=x, y=y, period=1))

    base = evaluate_player_prefix("p", samples)[-1]
    assert base.eligible is True

    # Reflection across x and y axes
    reflected_x = [PositionSample(s.timestamp_sec, -s.x, s.y, s.period) for s in samples]
    rx = evaluate_player_prefix("p", reflected_x)[-1]
    assert rx.theil_sen.vx_mps == pytest.approx(-base.theil_sen.vx_mps, abs=1e-12)
    assert rx.theil_sen.vy_mps == pytest.approx(base.theil_sen.vy_mps, abs=1e-12)
    assert rx.theil_sen.x_m == pytest.approx(-base.theil_sen.x_m, abs=1e-12)
    assert rx.theil_sen.y_m == pytest.approx(base.theil_sen.y_m, abs=1e-12)

    reflected_y = [PositionSample(s.timestamp_sec, s.x, -s.y, s.period) for s in samples]
    ry = evaluate_player_prefix("p", reflected_y)[-1]
    assert ry.theil_sen.vx_mps == pytest.approx(base.theil_sen.vx_mps, abs=1e-12)
    assert ry.theil_sen.vy_mps == pytest.approx(-base.theil_sen.vy_mps, abs=1e-12)

    # Axis swap (x, y) -> (y, x)
    swapped = [PositionSample(s.timestamp_sec, s.y, s.x, s.period) for s in samples]
    sw = evaluate_player_prefix("p", swapped)[-1]
    assert sw.theil_sen.vx_mps == pytest.approx(base.theil_sen.vy_mps, abs=1e-12)
    assert sw.theil_sen.vy_mps == pytest.approx(base.theil_sen.vx_mps, abs=1e-12)
    assert sw.theil_sen.x_m == pytest.approx(base.theil_sen.y_m, abs=1e-12)
    assert sw.theil_sen.y_m == pytest.approx(base.theil_sen.x_m, abs=1e-12)

    # Explicitly marked non-rotation-equivariant in general
    assert base.theil_sen.rotation_equivariant is False


def test_seeded_noise_vs_lag_and_posthoc_ground_truth_isolation() -> None:
    rng = random.Random(2026)
    dt = 0.04

    # 1) Noisy constant velocity: Theil-Sen has lower velocity RMSE than 1-step backward diff
    vx_true, vy_true = 6.0, -2.5
    gt_cv: List[Dict[str, Any]] = []
    obs_cv: List[PositionSample] = []
    for i in range(40):
        t = i * dt
        x_gt = 10.0 + vx_true * t
        y_gt = 5.0 + vy_true * t
        gt_cv.append({"timestamp_sec": t, "x": x_gt, "y": y_gt, "vx": vx_true, "vy": vy_true, "period": 1})
        obs_cv.append(
            PositionSample(
                timestamp_sec=t,
                x=x_gt + rng.gauss(0.0, 0.04),
                y=y_gt + rng.gauss(0.0, 0.04),
                period=1,
            )
        )

    preds_cv = evaluate_player_prefix("p_cv", obs_cv)
    posthoc_cv = evaluate_posthoc_horizon_quality(preds_cv, gt_cv)
    assert posthoc_cv["posthoc_only"] is True
    assert posthoc_cv["used_by_predictor"] is False
    assert posthoc_cv["ground_truth_isolated"] is True
    assert posthoc_cv["synthetic_diagnostic_only"] is True
    assert posthoc_cv["calibrated_error_radius"] is None
    assert posthoc_cv["theil_sen_metrics"]["rmse_vel_vector_mps"] < posthoc_cv["backward_diff_metrics"]["rmse_vel_vector_mps"]
    # Explicit vector RMSE == hypot(rmse_x, rmse_y)
    ts_m = posthoc_cv["theil_sen_metrics"]
    assert ts_m["rmse_pos_vector_m"] == pytest.approx(math.hypot(ts_m["rmse_x_m"], ts_m["rmse_y_m"]), rel=1e-12)
    assert ts_m["rmse_vel_vector_mps"] == pytest.approx(math.hypot(ts_m["rmse_vx_mps"], ts_m["rmse_vy_mps"]), rel=1e-12)

    # 2) Clean accelerating / curved trajectory: causal trailing window has lag vs 1-step diff
    ax_true = 4.0
    gt_acc: List[Dict[str, Any]] = []
    obs_acc: List[PositionSample] = []
    for i in range(30):
        t = i * dt
        x_gt = 0.5 * ax_true * t * t
        y_gt = 0.0
        vx_gt = ax_true * t
        gt_acc.append({"timestamp_sec": t, "x": x_gt, "y": y_gt, "vx": vx_gt, "vy": 0.0, "period": 1})
        obs_acc.append(PositionSample(timestamp_sec=t, x=x_gt, y=y_gt, period=1))

    preds_acc = evaluate_player_prefix("p_acc", obs_acc)
    posthoc_acc = evaluate_posthoc_horizon_quality(preds_acc, gt_acc)
    # Causal 0.28s trailing window lags behind instantaneous accelerating velocity more than 1-step backward diff
    assert posthoc_acc["theil_sen_metrics"]["rmse_vx_mps"] > posthoc_acc["backward_diff_metrics"]["rmse_vx_mps"]

    # 3) Ground truth isolation: corrupting future GT does NOT change predictor outputs at all
    gt_corrupted = copy.deepcopy(gt_cv)
    gt_corrupted[-1]["x"] = None
    gt_corrupted[-2]["x"] = 9999.0
    posthoc_corrupted_gt = evaluate_posthoc_horizon_quality(preds_cv, gt_corrupted)
    assert posthoc_corrupted_gt["gt_quality"]["gt_complete"] is False
    assert posthoc_corrupted_gt["gt_quality"]["gt_missing_count"] == 1
    assert preds_cv == evaluate_player_prefix("p_cv", obs_cv)


def test_streaming_tracker_matches_batch_prefix_exactly() -> None:
    samples = _cv_samples(12, dt=0.04, vx=3.0, vy=1.5)
    batch = evaluate_player_prefix("stream_p", samples)
    tracker = PrefixKinematicsQualityTracker("stream_p")
    streamed = tuple(tracker.step(s) for s in samples)
    assert [r.to_dict() for r in streamed] == [r.to_dict() for r in batch]


def test_nominal_028s_window_8_samples_at_float_boundary() -> None:
    # At t=0.84, 0.84 - 0.56 = 0.2800000000000001 in float64; all 8 samples in [0.56..0.84] must stay included
    samples = _cv_samples(25, dt=0.04, t0=0.0, vx=4.0, vy=1.0)
    results = evaluate_player_prefix("p_win", samples)
    for idx in range(7, len(samples)):
        assert results[idx].theil_sen.valid is True
        assert results[idx].theil_sen.sample_count == 8


def test_arbitrary_rotation_is_not_equivariant_on_noisy_data() -> None:
    rng = random.Random(99)
    samples = [
        PositionSample(
            timestamp_sec=i * 0.04,
            x=2.0 + 3.0 * (i * 0.04) + rng.gauss(0.0, 0.15),
            y=1.0 + 0.5 * (i * 0.04) + rng.gauss(0.0, 0.15),
            period=1,
        )
        for i in range(8)
    ]
    base = evaluate_player_prefix("p_rot", samples)[-1]
    theta = math.pi / 4.0
    c, s = math.cos(theta), math.sin(theta)
    rotated = [
        PositionSample(
            timestamp_sec=pt.timestamp_sec,
            x=c * pt.x - s * pt.y,
            y=s * pt.x + c * pt.y,
            period=pt.period,
        )
        for pt in samples
    ]
    rot_res = evaluate_player_prefix("p_rot", rotated)[-1]
    assert rot_res.theil_sen.rotation_equivariant is False
    rot_vx_expected_if_equivariant = c * base.theil_sen.vx_mps - s * base.theil_sen.vy_mps
    rot_vy_expected_if_equivariant = s * base.theil_sen.vx_mps + c * base.theil_sen.vy_mps
    assert not (
        math.isclose(rot_res.theil_sen.vx_mps, rot_vx_expected_if_equivariant, abs_tol=1e-6)
        and math.isclose(rot_res.theil_sen.vy_mps, rot_vy_expected_if_equivariant, abs_tol=1e-6)
    )


def test_toy_world_rejects_hidden_gap_and_posthoc_is_json_safe() -> None:
    roster = {"h1": "home", "a1": "away"}
    clean_p = _cv_samples(12, dt=0.04, vx=2.0, vy=0.0)
    gapped_p = _cv_samples(6, dt=0.04, t0=0.0, vx=2.0, vy=0.0) + _cv_samples(
        6, dt=0.04, t0=0.55, vx=2.0, vy=0.0
    )
    flags = assess_toy_world_flags({"h1": clean_p, "a1": gapped_p}, roster=roster)
    assert flags["complete"] is False
    assert flags["quality_ok"] is False

    preds = evaluate_player_prefix("p", clean_p)
    gt = [
        {"timestamp_sec": s.timestamp_sec, "x": s.x, "y": s.y, "vx": 2.0, "vy": 0.0, "period": 1}
        for s in clean_p
    ]
    posthoc = evaluate_posthoc_horizon_quality(preds, gt)
    json.dumps(posthoc, allow_nan=False)
    json.dumps(flags, allow_nan=False)


def test_xy_valid_rejects_non_bool_strings_and_ints() -> None:
    samples: List[Any] = list(_cv_samples(5, dt=0.04))
    samples.append({"timestamp_sec": 0.20, "x": 11.0, "y": 20.0, "period": 1, "xy_valid": "false"})
    samples.append({"timestamp_sec": 0.24, "x": 11.2, "y": 20.0, "period": 1, "xy_valid": 0})
    samples.append({"timestamp_sec": 0.28, "x": 11.4, "y": 20.0, "period": 1, "xy_valid": 1})
    samples.append(PositionSample(timestamp_sec=0.32, x=11.6, y=20.0, period=1, xy_valid="true"))  # type: ignore[arg-type]

    results = evaluate_player_prefix("p_xy", samples)
    for idx in (5, 6, 7, 8):
        r = results[idx]
        assert r.raw.valid is False
        assert r.raw.x is None
        assert r.raw.y is None
        assert r.eligible is False
        assert r.primary_reason == REASON_MISSING_POSITION


def test_period_regression_preserves_monotonic_period_watermark() -> None:
    p1 = _cv_samples(5, dt=0.04, t0=0.0, period=1)
    p2 = _cv_samples(6, dt=0.04, t0=0.0, period=2)
    # Corrupt regressed period=1 frame, followed by another period=1 frame, then resumption in period=2
    stream = (
        p1
        + p2
        + [
            PositionSample(timestamp_sec=0.28, x=15.0, y=20.0, period=1),
            PositionSample(timestamp_sec=0.32, x=15.2, y=20.0, period=1),
            PositionSample(timestamp_sec=0.24, x=11.0, y=19.6, period=2),
        ]
    )
    results = evaluate_player_prefix("p_reg", stream)
    assert results[10].eligible is True
    assert results[11].eligible is False
    assert results[11].primary_reason == "PERIOD_REGRESSION"
    # Subsequent period=1 frame must still be flagged as PERIOD_REGRESSION, not accepted
    assert results[12].eligible is False
    assert results[12].primary_reason == "PERIOD_REGRESSION"
    # Resuming period=2 at t=0.24 must NOT falsely trigger PERIOD_BOUNDARY
    assert results[13].eligible is False
    assert results[13].primary_reason != REASON_PERIOD_BOUNDARY


def test_synchronized_gap_and_regression_fail_world_completeness() -> None:
    roster = {"h1": "home", "a1": "away"}
    gapped = _cv_samples(6, dt=0.04, t0=0.0, vx=2.0, vy=0.0) + _cv_samples(
        6, dt=0.04, t0=0.55, vx=2.0, vy=0.0
    )
    world_eval = evaluate_world_prefix({"h1": gapped, "a1": gapped}, roster=roster)
    assert world_eval["world_complete"] is False
    assert world_eval["world_quality_ok"] is False
    assert REASON_TIME_GAP in world_eval["reasons"]

    flags = assess_toy_world_flags({"h1": gapped, "a1": gapped}, roster=roster)
    assert flags["complete"] is False
    assert flags["quality_ok"] is False
    assert REASON_TIME_GAP in flags["reasons"]

    # Synchronized timestamp regression across all players also fails completeness
    regressed = _cv_samples(6, dt=0.04, t0=0.0, vx=2.0, vy=0.0) + [
        PositionSample(timestamp_sec=0.10, x=10.4, y=20.0, period=1)
    ] + _cv_samples(6, dt=0.04, t0=0.24, vx=2.0, vy=0.0)
    flags_reg = assess_toy_world_flags({"h1": regressed, "a1": regressed}, roster=roster)
    assert flags_reg["complete"] is False
    assert flags_reg["quality_ok"] is False
    assert REASON_NON_CHRONOLOGICAL_TIMESTAMP in flags_reg["reasons"]


def test_assess_toy_world_flags_out_of_range_and_prefix_only_index() -> None:
    roster = {"h1": "home", "a1": "away"}
    clean = _cv_samples(6, dt=0.04, vx=2.0, vy=0.0)

    # Out-of-range evaluation_frame_index fails closed on both complete and quality_ok
    flags_oob = assess_toy_world_flags({"h1": clean, "a1": clean}, roster=roster, evaluation_frame_index=99)
    assert flags_oob["complete"] is False
    assert flags_oob["quality_ok"] is False
    assert REASON_MISSING_PLAYER_OBSERVATION in flags_oob["reasons"]

    # Prefix-only isolation: corrupting frames AFTER evaluation_frame_index=5 must not affect frame 5
    corrupted_future = list(clean) + [
        PositionSample(timestamp_sec=0.24, x=None, y=None, period=1),
        PositionSample(timestamp_sec=0.20, x=999.0, y=999.0, period=1),
    ]
    flags_prefix = assess_toy_world_flags(
        {"h1": corrupted_future, "a1": corrupted_future},
        roster=roster,
        evaluation_frame_index=5,
    )
    assert flags_prefix["complete"] is True
    assert flags_prefix["quality_ok"] is True


def test_world_prefix_handles_non_str_or_empty_unknown_player_keys() -> None:
    roster = {"h1": "home", "a1": "away"}
    clean = _cv_samples(6, dt=0.04)
    flags_empty_key = assess_toy_world_flags({"h1": clean, "a1": clean, "": clean}, roster=roster)
    assert flags_empty_key["complete"] is False
    assert flags_empty_key["quality_ok"] is False
    assert REASON_UNKNOWN_PLAYER in flags_empty_key["reasons"]

    flags_int_key = assess_toy_world_flags({"h1": clean, "a1": clean, 123: clean}, roster=roster)  # type: ignore[dict-item]
    assert flags_int_key["complete"] is False
    assert flags_int_key["quality_ok"] is False
    assert REASON_UNKNOWN_PLAYER in flags_int_key["reasons"]


def test_consecutive_gross_steps_require_warmup_even_with_min_samples_2() -> None:
    cfg = QualityConfig(min_samples=2, nominal_samples=2)
    samples = _cv_samples(4, dt=0.04, x0=0.0, y0=0.0, vx=3.0, vy=0.0)
    # Frame 4 jumps +25m, Frame 5 jumps another +25m, Frame 6 continues cleanly at 3 m/s
    samples.append(PositionSample(timestamp_sec=0.16, x=25.0, y=0.0, period=1))
    samples.append(PositionSample(timestamp_sec=0.20, x=50.0, y=0.0, period=1))
    samples.append(PositionSample(timestamp_sec=0.24, x=50.12, y=0.0, period=1))
    samples.append(PositionSample(timestamp_sec=0.28, x=50.24, y=0.0, period=1))

    results = evaluate_player_prefix("p_multi_jump", samples, config=cfg)
    assert results[4].eligible is False
    assert results[4].primary_reason == REASON_GROSS_STEP_ABSTENTION
    assert results[5].eligible is False
    assert results[5].primary_reason == REASON_GROSS_STEP_ABSTENTION
    assert results[6].eligible is False
    assert results[6].primary_reason == REASON_IDENTITY_RESET_WARMUP
    assert results[7].eligible is True


def test_dual_timestamp_mapping_conflict_fails_closed() -> None:
    samples: List[Any] = list(_cv_samples(6, dt=0.04))
    samples.append({"timestamp_sec": 0.24, "t": 0.28, "x": 11.0, "y": 20.0, "period": 1})
    samples.append({"timestamp_sec": 0.28, "t": None, "x": 11.2, "y": 20.0, "period": 1})
    results = evaluate_player_prefix("p_dual", samples)
    assert results[6].eligible is False
    assert results[6].primary_reason == "INVALID_TIMESTAMP"
    assert results[7].eligible is False
    assert results[7].primary_reason == "INVALID_TIMESTAMP"


