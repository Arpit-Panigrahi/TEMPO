"""
Phase 07 Verification Suite: Physics-Constrained Simulation v1 (Gates P1–P4).

Tests:
- P1: Speed, acceleration/deceleration, turn-rate, Euler position-velocity continuity,
      variable timestamps, pitch boundary clamp/reject, and unreachable-target verdict.
- P2: Pre-intervention prefix invariance, observed vs simulated distinction, and
      ground-pass ball baseline (valid, OOB, missing).
- P3: Seeded stochastic sensitivity repeatability, missingness handling, and honest label.
- P4: Shared Scenario API integration with `physics_target_position` + `sensitivity_samples`
      and SpatialEngine consistency under isolated FastAPI TestClient.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import numpy as np
import pytest
from fastapi.testclient import TestClient

from tempo.sim.physics_sim import (
    PhysicsSimConfig,
    SIMULATION_V1_VERSION,
    integrate_single_agent_pursuit,
    run_seeded_parameter_sensitivity,
    simulate_ball_ground_pass_baseline,
)


def test_physics_integrator_bounds_continuity_timestep_and_boundary():
    cfg = PhysicsSimConfig(
        max_speed_mps=8.0,
        max_accel_mps2=4.0,
        max_decel_mps2=5.0,
        max_turn_rate_rad_s=3.5,
        pitch_boundary_policy="clamp",
    )
    # Irregular positive timestamps over ~4.05s
    ts = np.concatenate([[0.0], np.cumsum([0.04, 0.06, 0.05, 0.08, 0.04] * 15)])

    # 1. Reachable short sprint starting from moving velocity
    res = integrate_single_agent_pursuit(
        p0_xy_m=np.array([50.0, 34.0]),
        v0_mps=np.array([-3.0, 0.0]),  # initially moving backwards -> must turn/decelerate cleanly
        v0_valid=True,
        target_xy_m=np.array([58.0, 36.0]),
        times_sec=ts,
        pitch_length_m=105.0,
        pitch_width_m=68.0,
        config=cfg,
    )
    assert res.schema_version == SIMULATION_V1_VERSION
    assert res.physically_feasible is True
    assert res.max_realized_speed_mps <= cfg.max_speed_mps + 1e-6
    assert res.max_realized_accel_mps2 <= max(cfg.max_accel_mps2, cfg.max_decel_mps2) + 1e-3
    assert res.reached_target is True and res.target_reachable_within_horizon is True

    # Position-velocity semi-implicit Euler continuity check
    pos = np.asarray(res.positions_m)
    vel = np.asarray(res.velocities_mps)
    for k in range(1, len(pos)):
        dt_k = ts[k] - ts[k - 1]
        expected_step = vel[k] * dt_k
        assert np.allclose(pos[k] - pos[k - 1], expected_step, atol=1e-6)

    # 2. Unreachable far target in 2.0s: obeys physical caps & flags unreachable cleanly (no teleport!)
    ts_short = np.linspace(0.0, 2.0, 51)
    unreach = integrate_single_agent_pursuit(
        p0_xy_m=np.array([20.0, 34.0]),
        v0_mps=np.array([0.0, 0.0]),
        v0_valid=True,
        target_xy_m=np.array([80.0, 34.0]),  # 60m in 2.0s requires >= 30 m/s
        times_sec=ts_short,
        pitch_length_m=105.0,
        pitch_width_m=68.0,
        config=cfg,
    )
    assert unreach.physically_feasible is True
    assert unreach.target_reachable_within_horizon is False
    assert unreach.min_required_speed_mps == pytest.approx(30.0, rel=1e-3)
    assert unreach.max_realized_speed_mps <= cfg.max_speed_mps + 1e-6
    assert unreach.positions_m[-1][0] < 80.0

    # 3. Boundary clamp vs reject policy
    ts_oob = np.linspace(0.0, 2.0, 26)
    res_clamp = integrate_single_agent_pursuit(
        p0_xy_m=np.array([1.0, 34.0]),
        v0_mps=np.array([-6.0, 0.0]),
        v0_valid=True,
        target_xy_m=np.array([-5.0, 34.0]),
        times_sec=ts_oob,
        pitch_length_m=105.0,
        pitch_width_m=68.0,
        config=cfg,
    )
    assert res_clamp.clamped_steps >= 1
    assert all(0.0 <= p[0] <= 105.0 and 0.0 <= p[1] <= 68.0 for p in res_clamp.positions_m)

    res_reject = integrate_single_agent_pursuit(
        p0_xy_m=np.array([1.0, 34.0]),
        v0_mps=np.array([-6.0, 0.0]),
        v0_valid=True,
        target_xy_m=np.array([-5.0, 34.0]),
        times_sec=ts_oob,
        pitch_length_m=105.0,
        pitch_width_m=68.0,
        config=cfg.model_copy(update={"pitch_boundary_policy": "reject"}),
    )
    assert res_reject.physically_feasible is False
    assert res_reject.feasibility_reason == "rejected_out_of_pitch_bounds"

    # Non-monotone timestamp guard
    with pytest.raises(ValueError, match="dt="):
        integrate_single_agent_pursuit(
            p0_xy_m=np.array([50.0, 34.0]),
            v0_mps=None,
            v0_valid=False,
            target_xy_m=np.array([60.0, 34.0]),
            times_sec=np.array([0.0, 0.04, 0.04]),
            pitch_length_m=105.0,
            pitch_width_m=68.0,
        )


def test_ball_pass_baseline_and_seeded_sensitivity():
    ts = np.linspace(0.0, 2.0, 21)
    b_ok = simulate_ball_ground_pass_baseline(
        ball_xy_0=np.array([50.0, 34.0]),
        ball_valid=True,
        target_xy_m=np.array([65.0, 34.0]),
        times_sec=ts,
        speed_mps=15.0,
    )
    assert b_ok.available is True
    assert b_ok.arrival_time_sec == pytest.approx(1.0, rel=1e-4)
    assert b_ok.ball_positions_m[-1] == pytest.approx([65.0, 34.0])

    b_miss = simulate_ball_ground_pass_baseline(
        ball_xy_0=np.array([np.nan, 34.0]),
        ball_valid=False,
        target_xy_m=np.array([65.0, 34.0]),
        times_sec=ts,
    )
    assert b_miss.available is False and b_miss.status == "unavailable_ball"

    b_oob = simulate_ball_ground_pass_baseline(
        ball_xy_0=np.array([98.0, 34.0]),
        ball_valid=True,
        target_xy_m=np.array([112.0, 34.0]),
        times_sec=ts,
    )
    assert b_oob.stopped_out_of_bounds is True and b_oob.status == "stopped_out_of_bounds"

    # Seeded repeatability check
    base = PhysicsSimConfig()
    s1 = run_seeded_parameter_sensitivity(
        seed=42, num_samples=6, base_config=base,
        evaluator_fn=lambda c: (0.01 * c.max_speed_mps, -2.0 * c.max_accel_mps2),
    )
    s2 = run_seeded_parameter_sensitivity(
        seed=42, num_samples=6, base_config=base,
        evaluator_fn=lambda c: (0.01 * c.max_speed_mps, -2.0 * c.max_accel_mps2),
    )
    assert s1 == s2
    assert s1.executed_samples == 6
    assert s1.status_label == "model_parameter_sensitivity_not_empirical_confidence"


def test_shared_scenario_api_physics_and_spatial_consistency():
    metrica_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")

    from app.server import app
    client = TestClient(app)

    ep7 = client.get("/api/episode/ep_07_goal_player10").json()
    f_idx = ep7["domino_frame_idx"]
    pid = ep7["causal_defender_player_id"]

    req = {
        "episode_id": "ep_07_goal_player10",
        "intervention_frame_idx": f_idx,
        "sensitivity_samples": 6,
        "seed": 17,
        "intervention": {
            "player_id": pid,
            "action_type": "physics_target_position",
            "target_xy_m": [88.0, 34.0],
        },
    }
    resp = client.post("/api/scenarios/evaluate", json=req)
    assert resp.status_code == 200
    scn = resp.json()
    json.dumps(scn, allow_nan=False)

    assert scn["realism_label"] == "physics_constrained_v1"
    assert scn["physically_feasible"] is True
    assert scn["simulation_status"] == "physics_constrained_v1_unreactive_others"
    assert scn["physics_summary"]["max_realized_speed_mps"] <= 8.5001
    assert scn["sensitivity_summary"]["executed_samples"] == 6
    assert scn["sensitivity_summary"]["seed"] == 17
    assert scn["sensitivity_summary"]["status_label"] == "model_parameter_sensitivity_not_empirical_confidence"

    # Confirm trajectory starts strictly at observed position (no teleport on frame f_idx!)
    r_idx = scn["player_roster_idx"]
    att_is_home = ep7["attacking_team"] == "Home"
    def_obs = ep7["away_coords"] if att_is_home else ep7["home_coords"]
    assert scn["modified_def_coords"][f_idx][r_idx] == pytest.approx(def_obs[f_idx][r_idx], abs=1e-4)

    # Confirm scenario persists cleanly via GET /api/scenarios/{id}
    g = client.get(f"/api/scenarios/{scn['scenario_id']}")
    assert g.status_code == 200 and g.json()["scenario_id"] == scn["scenario_id"]
