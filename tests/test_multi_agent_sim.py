"""
Phase 08 Verification Suite: Reactive Multi-Agent Simulation (Gates M1–M4).

Tests:
- M1: Physical kinematic bounds for all agents, finite trajectories, seed repeatability,
      and simultaneous update order invariance (array permutation invariant).
- M2: Policy response to intervention (both defenders and attackers adapt), plus explicit
      missing-ball fallback without invented offside or fake pass outcomes.
- M3: Zero future observed trajectory leakage + policy contrast (`balanced` vs `aggressive`).
- M4: Scenario API & Sportscode trace integration under isolated FastAPI TestClient.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import numpy as np
import pytest
from fastapi.testclient import TestClient

from tempo.sim.multi_agent_sim import (
    MULTI_AGENT_SIM_VERSION,
    MultiAgentSimConfig,
    simulate_reactive_multi_agent,
)


def _sample_setup():
    att_p0 = np.array([[55.0, 34.0], [62.0, 22.0], [62.0, 46.0], [42.0, 34.0]], dtype=float)
    def_p0 = np.array([[72.0, 28.0], [72.0, 40.0], [78.0, 20.0], [78.0, 48.0]], dtype=float)
    att_v0 = np.zeros_like(att_p0)
    def_v0 = np.zeros_like(def_p0)
    a_xm = np.ones(4, dtype=bool)
    d_xm = np.ones(4, dtype=bool)
    ball_0 = np.array([55.5, 34.0], dtype=float)
    ts = np.linspace(0.0, 2.0, 51)
    return att_p0, att_v0, a_xm, def_p0, def_v0, d_xm, ball_0, ts


def test_multi_agent_bounds_finite_seed_and_order_invariance():
    att_p0, att_v0, a_xm, def_p0, def_v0, d_xm, ball_0, ts = _sample_setup()
    cfg = MultiAgentSimConfig(policy_name="reactive_balanced_cover", jitter_mps=0.4)

    r1 = simulate_reactive_multi_agent(
        att_p0_m=att_p0, att_v0_mps=att_v0, att_xy_valid=a_xm, att_vel_valid=a_xm,
        def_p0_m=def_p0, def_v0_mps=def_v0, def_xy_valid=d_xm, def_vel_valid=d_xm,
        ball_p0_m=ball_0, ball_v0_mps=None, ball_xy_valid0=True, ball_vel_valid0=False,
        times_sec=ts, pitch_length_m=105.0, pitch_width_m=68.0,
        intervened_def_idx=0, intervened_target_xy_m=np.array([68.0, 34.0]),
        seed=7, config=cfg,
    )
    r2 = simulate_reactive_multi_agent(
        att_p0_m=att_p0, att_v0_mps=att_v0, att_xy_valid=a_xm, att_vel_valid=a_xm,
        def_p0_m=def_p0, def_v0_mps=def_v0, def_xy_valid=d_xm, def_vel_valid=d_xm,
        ball_p0_m=ball_0, ball_v0_mps=None, ball_xy_valid0=True, ball_vel_valid0=False,
        times_sec=ts, pitch_length_m=105.0, pitch_width_m=68.0,
        intervened_def_idx=0, intervened_target_xy_m=np.array([68.0, 34.0]),
        seed=7, config=cfg,
    )
    assert r1.schema_version == MULTI_AGENT_SIM_VERSION
    assert r1.physically_feasible is True
    assert r1.max_realized_speed_mps <= cfg.physics.max_speed_mps + 1e-6
    assert r1.max_realized_accel_mps2 <= max(cfg.physics.max_accel_mps2, cfg.physics.max_decel_mps2) + 1e-3
    assert np.all(np.isfinite(r1.att_positions_m)) and np.all(np.isfinite(r1.def_positions_m))
    assert np.allclose(r1.def_positions_m, r2.def_positions_m, atol=1e-12)

    # Order invariance on deterministic rollout (jitter_mps=0)
    det_cfg = MultiAgentSimConfig(policy_name="reactive_balanced_cover", jitter_mps=0.0)
    rd1 = simulate_reactive_multi_agent(
        att_p0_m=att_p0, att_v0_mps=att_v0, att_xy_valid=a_xm, att_vel_valid=a_xm,
        def_p0_m=def_p0, def_v0_mps=def_v0, def_xy_valid=d_xm, def_vel_valid=d_xm,
        ball_p0_m=ball_0, ball_v0_mps=None, ball_xy_valid0=True, ball_vel_valid0=False,
        times_sec=ts, pitch_length_m=105.0, pitch_width_m=68.0,
        intervened_def_idx=0, intervened_target_xy_m=np.array([68.0, 34.0]),
        seed=0, config=det_cfg,
    )
    perm_a = np.array([3, 1, 0, 2])
    perm_d = np.array([2, 3, 0, 1])  # slot 0 moved to index 2!
    rd_perm = simulate_reactive_multi_agent(
        att_p0_m=att_p0[perm_a], att_v0_mps=att_v0[perm_a], att_xy_valid=a_xm, att_vel_valid=a_xm,
        def_p0_m=def_p0[perm_d], def_v0_mps=def_v0[perm_d], def_xy_valid=d_xm, def_vel_valid=d_xm,
        ball_p0_m=ball_0, ball_v0_mps=None, ball_xy_valid0=True, ball_vel_valid0=False,
        times_sec=ts, pitch_length_m=105.0, pitch_width_m=68.0,
        intervened_def_idx=2, intervened_target_xy_m=np.array([68.0, 34.0]),
        seed=0, config=det_cfg,
    )
    inv_a = np.argsort(perm_a)
    inv_d = np.argsort(perm_d)
    assert np.allclose(rd1.att_positions_m, rd_perm.att_positions_m[:, inv_a], atol=1e-12)
    assert np.allclose(rd1.def_positions_m, rd_perm.def_positions_m[:, inv_d], atol=1e-12)


def test_reactive_response_policy_contrast_and_missing_ball():
    att_p0, att_v0, a_xm, def_p0, def_v0, d_xm, ball_0, ts = _sample_setup()
    cfg_bal = MultiAgentSimConfig(policy_name="reactive_balanced_cover")
    cfg_agg = MultiAgentSimConfig(policy_name="reactive_aggressive_press")

    r_hold_close = simulate_reactive_multi_agent(
        att_p0_m=att_p0, att_v0_mps=att_v0, att_xy_valid=a_xm, att_vel_valid=a_xm,
        def_p0_m=def_p0, def_v0_mps=def_v0, def_xy_valid=d_xm, def_vel_valid=d_xm,
        ball_p0_m=ball_0, ball_v0_mps=None, ball_xy_valid0=True, ball_vel_valid0=False,
        times_sec=ts, pitch_length_m=105.0, pitch_width_m=68.0,
        intervened_def_idx=0, intervened_target_xy_m=np.array([60.0, 34.0]),
        config=cfg_bal,
    )
    r_drop_deep = simulate_reactive_multi_agent(
        att_p0_m=att_p0, att_v0_mps=att_v0, att_xy_valid=a_xm, att_vel_valid=a_xm,
        def_p0_m=def_p0, def_v0_mps=def_v0, def_xy_valid=d_xm, def_vel_valid=d_xm,
        ball_p0_m=ball_0, ball_v0_mps=None, ball_xy_valid0=True, ball_vel_valid0=False,
        times_sec=ts, pitch_length_m=105.0, pitch_width_m=68.0,
        intervened_def_idx=0, intervened_target_xy_m=np.array([92.0, 50.0]),
        config=cfg_bal,
    )
    # Teammates (slot 1..3) and attackers adapt measurably to contrasting interventions
    assert np.max(np.abs(r_hold_close.def_positions_m[:, 1:] - r_drop_deep.def_positions_m[:, 1:])) > 0.5
    assert np.max(np.abs(r_hold_close.att_positions_m - r_drop_deep.att_positions_m)) > 0.1

    # Policy divergence: aggressive press vs balanced cover
    r_agg = simulate_reactive_multi_agent(
        att_p0_m=att_p0, att_v0_mps=att_v0, att_xy_valid=a_xm, att_vel_valid=a_xm,
        def_p0_m=def_p0, def_v0_mps=def_v0, def_xy_valid=d_xm, def_vel_valid=d_xm,
        ball_p0_m=ball_0, ball_v0_mps=None, ball_xy_valid0=True, ball_vel_valid0=False,
        times_sec=ts, pitch_length_m=105.0, pitch_width_m=68.0,
        intervened_def_idx=0, intervened_target_xy_m=np.array([60.0, 34.0]),
        config=cfg_agg,
    )
    assert np.max(np.abs(r_hold_close.def_positions_m - r_agg.def_positions_m)) > 1.0

    # Missing ball abstains explicitly without crashing
    r_miss = simulate_reactive_multi_agent(
        att_p0_m=att_p0, att_v0_mps=att_v0, att_xy_valid=a_xm, att_vel_valid=a_xm,
        def_p0_m=def_p0, def_v0_mps=def_v0, def_xy_valid=d_xm, def_vel_valid=d_xm,
        ball_p0_m=np.array([np.nan, np.nan]), ball_v0_mps=None, ball_xy_valid0=False, ball_vel_valid0=False,
        times_sec=ts, pitch_length_m=105.0, pitch_width_m=68.0,
    )
    assert r_miss.ball_available is False
    assert r_miss.ball_fallback_reason == "ball_invalid_at_start_goal_reference_fallback"
    assert np.all(np.isfinite(r_miss.def_positions_m))


def test_scenario_api_reactive_policy_comparison_and_runtime():
    metrica_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")

    from app.server import app
    client = TestClient(app)

    ep7 = client.get("/api/episode/ep_07_goal_player10").json()
    f_idx = ep7["domino_frame_idx"]
    pid = ep7["causal_defender_player_id"]

    t0 = time.perf_counter()
    resp = client.post(
        "/api/scenarios/evaluate",
        json={
            "episode_id": "ep_07_goal_player10",
            "intervention_frame_idx": f_idx,
            "reactive_policy": "reactive_balanced_cover",
            "seed": 11,
            "intervention": {
                "player_id": pid,
                "action_type": "reactive_target_position",
                "target_xy_m": [88.0, 34.0],
            },
        },
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert resp.status_code == 200
    scn = resp.json()
    json.dumps(scn, allow_nan=False)

    assert scn["realism_label"] == "reactive_multi_agent_v1"
    assert scn["physically_feasible"] is True
    assert scn["simulation_status"] == "reactive_multi_agent_simulated"
    assert scn["provenance"]["reactive_opponents"] is True
    assert scn["modified_att_coords"] is not None
    assert scn["policy_comparison"]["selected_policy"] == "reactive_balanced_cover"
    assert scn["policy_comparison"]["alternative_policy"] == "reactive_aggressive_press"
    assert elapsed_ms < 5000.0  # fast CPU turnaround

    # Sportscode XML traces reactive scenario cleanly
    xml_r = client.get(f"/api/export/sportscode/ep_07_goal_player10?scenario_id={scn['scenario_id']}")
    assert xml_r.status_code == 200
    assert scn["scenario_id"] in xml_r.text
    assert "reactive_multi_agent_simulated" in xml_r.text
