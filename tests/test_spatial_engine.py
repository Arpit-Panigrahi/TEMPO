"""
Comprehensive Phase 03 Verification Suite: Spatial Intelligence Engine & Primitives.

Covers:
1. Authoritative PitchControlEngine / SpatialEngine: analytic stationary/moving cases,
   monotonic distance, team-swap complement symmetry, 180-deg direction-rotation symmetry,
   dynamic pitch dimensions, quadrature area conservation, grid convergence, unavailable
   team policy, velocity fallback vs exclude policy, ball travel time primitive.
2. Composable primitives: TeamShapeMetrics & DefensiveLineGeometry (rectangle, triangle,
   collinear, empty, 2D vs lateral gaps, dynamic entropy), TargetPressure, PassFeasibility,
   RegionSuperiority (rect/circle + PPCF share), and CoverShadowCone.
3. End-to-end parity across EpisodeCatalog, SCMDominoDetector, and /api/pitch_control/{id}/{f}
   for both factual and fixed-context CF, both feature_modes, both attacking directions,
   non-default synthetic match dimensions, no-op equality, bounded SpatialFrameCache keys,
   strict JSON, and all 8 real Metrica Game 1 episodes.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pytest
from fastapi.testclient import TestClient

from tempo.analytics.pitch_control import (
    PitchControlEngine,
    SPATIAL_ENGINE_VERSION,
    SpatialConfig,
    compute_ball_travel_time_surface,
)
from tempo.analytics.spatial_primitives import (
    CircleRegion,
    RectRegion,
    compute_cover_shadow_cone,
    compute_passing_corridor_feasibility,
    compute_region_superiority,
    compute_target_pressure,
)
from tempo.analytics.spatial_service import (
    SpatialEngine,
    SpatialFrameCache,
    SpatialFrameInput,
)
from tempo.causal.scm_domino import SCMDominoDetector
from tempo.data.episode_catalog import EpisodeCatalog
from tempo.data.world_state import FeatureMode, FrameKey
from tempo.geometry.pitch import (
    compute_backline_line_geometry,
    compute_relative_coordinates,
    compute_spatial_entropy,
    compute_team_shape_metrics,
)


def test_ppcf_analytic_symmetry_monotonicity_area_and_missing():
    cfg = SpatialConfig(pitch_length_m=100.0, pitch_width_m=60.0, grid_nx=40, grid_ny=24)
    pc = PitchControlEngine(config=cfg)

    # Exact area conservation of midpoint quadrature
    assert abs(pc.grid_nx * pc.grid_ny * pc.cell_area - 6000.0) < 1e-9

    # Stationary symmetric agents around x=50m center line
    att_p = np.array([[40.0, 30.0]])
    att_v = np.array([[0.0, 0.0]])
    def_p = np.array([[60.0, 30.0]])
    def_v = np.array([[0.0, 0.0]])

    res = pc.evaluate_pitch_control(att_p, att_v, def_p, def_v)
    assert res["available"] is True
    assert res["status"] == "measured"
    ppcf = res["ppcf"]
    assert abs(res["att_controlled_area"] + res["def_controlled_area"] - 6000.0) < 1e-6
    assert abs(res["att_controlled_area"] - 3000.0) < 1e-6
    # Mirror antisymmetry across center x=50m -> PPCF(left) + PPCF(right) == 1.0
    assert np.allclose(ppcf + ppcf[:, ::-1], 1.0, atol=1e-12)
    # Monotonic decrease along center y row moving toward defender
    mid_row = ppcf[12, :]
    assert np.all(np.diff(mid_row) < 0.0)

    # Team swap complement symmetry
    res_swap = pc.evaluate_pitch_control(def_p, def_v, att_p, att_v)
    assert np.allclose(res_swap["ppcf"], 1.0 - ppcf, atol=1e-12)

    # 180-deg coordinate & linear velocity rotation symmetry
    att_p_m = np.array([[42.0, 22.0]])
    att_v_m = np.array([[3.0, 1.5]])
    def_p_m = np.array([[66.0, 40.0]])
    def_v_m = np.array([[-2.0, -0.5]])
    r_orig = pc.evaluate_pitch_control(att_p_m, att_v_m, def_p_m, def_v_m)
    att_p_rot = np.array([[100.0 - 42.0, 60.0 - 22.0]])
    def_p_rot = np.array([[100.0 - 66.0, 60.0 - 40.0]])
    r_rot = pc.evaluate_pitch_control(att_p_rot, -att_v_m, def_p_rot, -def_v_m)
    assert np.allclose(r_rot["ppcf"], r_orig["ppcf"][::-1, ::-1], atol=1e-12)

    # Grid convergence check on non-default pitch dims
    areas = []
    for nx, ny in ((20, 12), (40, 24), (80, 48)):
        g_pc = PitchControlEngine(config=cfg.model_copy(update={"grid_nx": nx, "grid_ny": ny}))
        g_res = g_pc.evaluate_pitch_control(att_p_m, att_v_m, def_p_m, def_v_m)
        assert 0.0 <= g_res["att_controlled_area"] <= 6000.0
        areas.append(g_res["att_controlled_area"])
    assert abs(areas[2] - areas[1]) < abs(areas[1] - areas[0]) + 1e-6

    # Missing team -> available=False (never masquerades 0.5 as measured control)
    r_miss = pc.evaluate_pitch_control(np.empty((0, 2)), np.empty((0, 2)), def_p, def_v)
    assert r_miss["available"] is False
    assert r_miss["status"] == "unavailable_missing_team"
    assert r_miss["ppcf"] is None
    assert r_miss["att_controlled_area"] is None

    # Legacy compatibility flags unmeasured explicitly
    r_leg_miss = pc.compute_frame_pitch_control(np.empty((0, 2)), np.empty((0, 2)), def_p, def_v)
    assert r_leg_miss["control_available"] is False
    assert r_leg_miss["status"] == "unavailable_missing_team"

    # Explicit velocity fallback count vs exclude policy
    cfg_excl = cfg.model_copy(update={"velocity_fallback_policy": "exclude_invalid_vel"})
    pc_excl = PitchControlEngine(config=cfg_excl)
    two_att = np.array([[40.0, 30.0], [55.0, 30.0]])
    two_vel = np.array([[2.0, 0.0], [np.nan, 0.0]])
    r_fb = pc.evaluate_pitch_control(two_att, two_vel, def_p, def_v)
    assert r_fb["quality"]["valid_att_count"] == 2
    assert r_fb["quality"]["velocity_fallback_count"] == 1
    r_ex = pc_excl.evaluate_pitch_control(two_att, two_vel, def_p, def_v)
    assert r_ex["quality"]["valid_att_count"] == 1
    assert r_ex["quality"]["velocity_fallback_count"] == 0

    # Ball travel time primitive separates cleanly from PPCF
    b_t = compute_ball_travel_time_surface(pc.grid_points, np.array([50.0, 30.0]), ball_speed_mps=10.0)
    assert b_t is not None and b_t.shape == (24, 40)
    assert np.all(b_t >= 0.0)
    assert compute_ball_travel_time_surface(pc.grid_points, np.array([50.0, 30.0]), ball_valid=False) is None


def test_geometry_primitives_hand_calculated_and_degeneracies():
    # Exact rectangle (10,10) to (30,20)
    rect = np.array([[10.0, 10.0], [30.0, 10.0], [30.0, 20.0], [10.0, 20.0]])
    s_rect = compute_team_shape_metrics(rect)
    assert s_rect.valid_count == 4
    assert np.isclose(s_rect.depth_m, 20.0)
    assert np.isclose(s_rect.width_m, 10.0)
    assert np.allclose(s_rect.centroid_m, (20.0, 15.0))
    assert np.isclose(s_rect.hull_area_m2, 200.0)
    assert np.isclose(s_rect.hull_perimeter_m, 60.0)
    assert np.isclose(s_rect.bbox_compactness, 1.0)
    assert np.isclose(s_rect.min_inter_player_dist_m, 10.0)

    # Exact 3-4-5 right triangle
    tri = np.array([[0.0, 0.0], [4.0, 0.0], [0.0, 3.0]])
    s_tri = compute_team_shape_metrics(tri)
    assert np.isclose(s_tri.hull_area_m2, 6.0)
    assert np.isclose(s_tri.hull_perimeter_m, 12.0)

    # 180-deg flip preserves shape invariants
    tri_flip = np.column_stack([100.0 - tri[:, 0], 64.0 - tri[:, 1]])
    s_flip = compute_team_shape_metrics(tri_flip)
    assert np.isclose(s_flip.hull_area_m2, s_tri.hull_area_m2)
    assert np.isclose(s_flip.width_m, s_tri.width_m)
    assert np.isclose(s_flip.depth_m, s_tri.depth_m)

    # Collinear & empty degenerate inputs do not fail
    coll = np.array([[10.0, 20.0], [20.0, 20.0], [30.0, 20.0]])
    s_coll = compute_team_shape_metrics(coll)
    assert s_coll.hull_area_m2 == 0.0 and s_coll.bbox_compactness is None
    assert compute_team_shape_metrics(np.empty((0, 2))).valid_count == 0

    # Backline 2D gap vs lateral gap distinction
    backline = np.array([[90.0, 20.0], [82.0, 26.0], [90.0, 35.0]])
    line_geom = compute_backline_line_geometry(backline, [0, 1, 2])
    assert np.isclose(line_geom.max_adjacent_2d_gap_m, np.hypot(8.0, 9.0))
    assert np.isclose(line_geom.max_adjacent_lateral_gap_m, 9.0)

    # Relative coords and variable pitch entropy
    rel, rmask = compute_relative_coordinates(np.array([[12.0, 14.0], [np.nan, 2.0]]), np.array([10.0, 10.0]))
    assert bool(rmask[0]) is True and bool(rmask[1]) is False
    assert np.allclose(rel[0], [2.0, 4.0])
    assert compute_spatial_entropy(rect, pitch_length=40.0, pitch_width=30.0) >= 0.0


def test_pressure_passing_region_and_cover_shadow_primitives():
    cfg = SpatialConfig(pitch_length_m=100.0, pitch_width_m=64.0)
    target = np.array([60.0, 32.0])

    opp_near = np.array([[62.0, 32.0], [72.0, 32.0]])
    opp_far = np.array([[68.0, 32.0], [85.0, 32.0]])
    p_near = compute_target_pressure(target, opp_near, np.zeros_like(opp_near), config=cfg)
    p_far = compute_target_pressure(target, opp_far, np.zeros_like(opp_far), config=cfg)
    assert p_near.available and p_far.available
    assert p_near.nearest_opponent_dist_m == 2.0
    assert p_near.counts_within_radii["3m"] == 1
    assert p_near.pressure_index > p_far.pressure_index

    # Opponent sprinting toward target increases pressure vs stationary at same pos
    opp_chase = compute_target_pressure(target, opp_far, np.array([[-5.0, 0.0], [0.0, 0.0]]), config=cfg)
    assert opp_chase.min_opponent_arrival_time_sec < p_far.min_opponent_arrival_time_sec
    assert opp_chase.pressure_index > p_far.pressure_index

    assert compute_target_pressure(np.array([np.nan, 10.0]), opp_near, target_valid=True).status == "unavailable_target"
    assert compute_target_pressure(target, np.empty((0, 2))).status == "unavailable_opponents"

    # Passing corridor: feasible vs contested vs blocked + ball speed sensitivity & reversal
    passer = np.array([40.0, 32.0])
    dest = np.array([70.0, 32.0])
    def_clear = np.array([[55.0, 52.0]])
    def_contested = np.array([[55.0, 32.5]])
    dest_deep = np.array([80.0, 32.0])
    def_block = np.array([[62.0, 32.1]])
    r_clear = compute_passing_corridor_feasibility(passer, dest, def_clear, np.zeros((1, 2)), config=cfg)
    r_contested = compute_passing_corridor_feasibility(passer, dest, def_contested, np.zeros((1, 2)), config=cfg)
    r_block = compute_passing_corridor_feasibility(passer, dest_deep, def_block, np.zeros((1, 2)), config=cfg)
    assert r_clear.status == "feasible" and r_clear.min_interception_margin_sec > 0.25
    assert r_contested.status == "contested" and -0.25 <= r_contested.min_interception_margin_sec <= 0.25
    assert r_block.status == "blocked" and r_block.min_interception_margin_sec < -0.25

    # Sensitivity to ball speed & 180-deg flip invariance
    def_side = np.array([[58.0, 39.0]])
    r_slow = compute_passing_corridor_feasibility(passer, dest, def_side, np.zeros((1, 2)), pass_speed_mps=8.0, config=cfg)
    r_fast = compute_passing_corridor_feasibility(passer, dest, def_side, np.zeros((1, 2)), pass_speed_mps=25.0, config=cfg)
    assert r_fast.min_interception_margin_sec > r_slow.min_interception_margin_sec

    passer_rot = np.array([100.0 - passer[0], 64.0 - passer[1]])
    dest_rot = np.array([100.0 - dest[0], 64.0 - dest[1]])
    def_rot = np.array([[100.0 - def_side[0, 0], 64.0 - def_side[0, 1]]])
    r_rot = compute_passing_corridor_feasibility(passer_rot, dest_rot, def_rot, np.zeros((1, 2)), pass_speed_mps=25.0, config=cfg)
    assert abs(r_rot.min_interception_margin_sec - r_fast.min_interception_margin_sec) < 1e-9

    # Degenerate zero-length & out-of-bounds pass
    assert compute_passing_corridor_feasibility(passer, passer, def_clear, config=cfg).reason == "zero_length_pass"
    assert compute_passing_corridor_feasibility(np.array([105.0, 32.0]), dest, def_clear, config=cfg).reason == "passer_out_of_bounds"

    # Region superiority + PPCF integration
    pc = PitchControlEngine(config=cfg)
    att_p = np.array([[85.0, 30.0], [88.0, 36.0], [50.0, 32.0]])
    def_p = np.array([[90.0, 32.0], [45.0, 20.0]])
    pc_res = pc.evaluate_pitch_control(att_p, np.zeros_like(att_p), def_p, np.zeros_like(def_p))
    reg_box = compute_region_superiority(
        RectRegion(80.0, 100.0, 20.0, 44.0), att_p, def_p,
        ppcf_grid=pc_res["ppcf"], grid_X=pc.grid_X, grid_Y=pc.grid_Y, cell_area_m2=pc.cell_area,
    )
    assert reg_box.att_count_in_region == 2 and reg_box.def_count_in_region == 1
    assert reg_box.numerical_difference == 1
    assert reg_box.coverage_quality == 1.0
    assert reg_box.modelled_att_control_share is not None
    reg_circle = compute_region_superiority(CircleRegion(86.0, 32.0, 6.0), att_p, def_p)
    assert reg_circle.att_count_in_region == 2 and reg_circle.def_count_in_region == 1

    # Cover shadow geometry
    cs = compute_cover_shadow_cone(
        ball_xy=np.array([50.0, 32.0]),
        blocker_xy=np.array([60.0, 32.0]),
        target_points=np.array([[75.0, 32.0], [60.0, 45.0], [45.0, 32.0]]),
        blocker_radius_m=1.0,
    )
    assert cs.available is True
    assert list(cs.in_shadow) == [True, False, False]


def test_spatial_cache_isolation_and_multi_match_parity(tmp_path):
    from test_world_state import _create_second_synthetic_match

    m2_dir, m2_cfg = _create_second_synthetic_match(tmp_path / "m2_spatial")

    for fmode in (FeatureMode.RETROSPECTIVE_CENTERED, FeatureMode.PAST_ONLY_CAUSAL):
        cat = EpisodeCatalog(data_dir=str(m2_dir), config=m2_cfg, feature_mode=fmode)
        manifest = cat.get_manifest()
        assert len(manifest) == 2

        for ep_item in manifest:
            ep_id = ep_item["id"]
            ep_data = cat.get_episode_data(ep_id)
            assert ep_data["spatial_model"]["model_version"] == SPATIAL_ENGINE_VERSION
            assert ep_data["pitch_dims"] == {"length": 100.0, "width": 64.0}
            json.dumps(ep_data, allow_nan=False)

            f_idx = ep_data["domino_frame_idx"]
            api_obs = cat.get_frame_pitch_control_payload(ep_id, f_idx, counterfactual=False)
            api_cf = cat.get_frame_pitch_control_payload(ep_id, f_idx, counterfactual=True)
            assert api_obs["spatial_authority"] is True
            assert api_obs["velocities_assumed_zero"] is False
            assert api_obs["feature_mode"] == fmode.value
            assert abs(api_obs["danger_space_m2_full"] - ep_data["actual_danger_scores"][f_idx]) < 1e-9
            assert abs(api_cf["danger_space_m2_full"] - ep_data["cf_danger_scores"][f_idx]) < 1e-9

            # Pre-intervention equality (frame 0 < domino_frame_idx)
            if f_idx > 0:
                p0_obs = cat.get_frame_pitch_control_payload(ep_id, 0, counterfactual=False)
                p0_cf = cat.get_frame_pitch_control_payload(ep_id, 0, counterfactual=True)
                assert abs(p0_obs["att_area_m2_full"] - p0_cf["att_area_m2_full"]) < 1e-12
                assert p0_obs["ppcf"] == p0_cf["ppcf"]

    # Cache keys differentiate feature_mode, scenario & config digest cleanly
    cache = SpatialFrameCache(maxsize=4)
    fk = FrameKey(match_id="m", period=1, source_frame_id=10)
    inp1 = SpatialFrameInput(
        fk, FeatureMode.PAST_ONLY_CAUSAL, "observed",
        np.array([[40.0, 30.0]]), np.zeros((1, 2)), None, None,
        np.array([[60.0, 30.0]]), np.zeros((1, 2)), None, None,
    )
    inp2 = SpatialFrameInput(
        fk, FeatureMode.RETROSPECTIVE_CENTERED, "observed",
        np.array([[40.0, 30.0]]), np.zeros((1, 2)), None, None,
        np.array([[60.0, 30.0]]), np.zeros((1, 2)), None, None,
    )
    c_cfg = SpatialConfig()
    assert cache.build_key("ep", inp1, c_cfg) != cache.build_key("ep", inp2, c_cfg)


def test_real_metrica_all_episodes_api_parity_and_both_directions():
    metrica_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")

    from app.server import app
    client = TestClient(app)

    eps = client.get("/api/episodes").json()["episodes"]
    assert len(eps) == 8

    seen_directions = set()
    for item in eps:
        ep_id = item["id"]
        ep_resp = client.get(f"/api/episode/{ep_id}")
        assert ep_resp.status_code == 200
        ep = ep_resp.json()
        json.dumps(ep, allow_nan=False)
        seen_directions.add((ep["attacking_team"], ep["period"]))

        for f_idx in (ep["domino_frame_idx"], ep["threat_frame_idx"]):
            r_obs = client.get(f"/api/pitch_control/{ep_id}/{f_idx}?counterfactual=false")
            r_cf = client.get(f"/api/pitch_control/{ep_id}/{f_idx}?counterfactual=true")
            assert r_obs.status_code == 200 and r_cf.status_code == 200
            po, pc = r_obs.json(), r_cf.json()
            assert po["spatial_authority"] is True and pc["spatial_authority"] is True
            assert po["velocities_assumed_zero"] is False
            assert po["frame_key"]["source_frame_id"] == ep["source_frame_ids"][f_idx]
            assert abs(po["danger_space_m2_full"] - ep["actual_danger_scores"][f_idx]) < 1e-9
            assert abs(pc["danger_space_m2_full"] - ep["cf_danger_scores"][f_idx]) < 1e-9
            assert abs(po["att_area_m2_full"] + po["def_area_m2_full"] - 105.0 * 68.0) < 1e-6

    assert len(seen_directions) >= 2
