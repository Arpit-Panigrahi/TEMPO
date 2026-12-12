"""
Regression tests for SCMDominoDetector mathematical integrity, edge cases,
synthetic multi-direction Metrica ingestion, and EpisodeCatalog invariants.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
import pytest

from tempo.analytics.pitch_control import PitchControlEngine
from tempo.causal.scm_domino import SCMDominoDetector, compute_backline_gap_m
from tempo.data.episode_catalog import EpisodeCatalog
from synthetic_fixture import create_synthetic_metrica_dir


def _build_base_scenario(T: int = 30, fps: float = 10.0):
    """Helper producing deterministic (T, N, 2) tracking arrays with 5 defenders & 2 attackers."""
    times = np.arange(T, dtype=float) / fps
    att_coords = np.zeros((T, 2, 2))
    att_vels = np.zeros((T, 2, 2))
    def_coords = np.zeros((T, 5, 2))
    def_vels = np.zeros((T, 5, 2))
    ball_coords = np.full((T, 2), [90.0, 34.0])

    for t in range(T):
        # Attackers moving near (90, 34)
        att_coords[t, 0] = [88.0 + 0.1 * t, 34.0]
        att_coords[t, 1] = [84.0, 26.0]
        # GK + 4 backline defenders
        def_coords[t, 0] = [102.0, 34.0]  # GK
        def_coords[t, 1] = [95.0, 20.0]
        def_coords[t, 2] = [95.0, 29.0]
        def_coords[t, 3] = [95.0, 38.0]
        def_coords[t, 4] = [95.0, 47.0]

    jerseys = ["1", "2", "4", "5", "6"]
    return att_coords, att_vels, def_coords, def_vels, ball_coords, times, jerseys


def test_noop_counterfactual_returns_exact_zero_delta():
    pc = PitchControlEngine(grid_nx=30, grid_ny=20)
    detector = SCMDominoDetector(fps=10.0, pitch_control_engine=pc, lead_time_min_sec=0.5, lead_time_max_sec=2.0)
    att_c, att_v, def_c, def_v, ball_c, times, jerseys = _build_base_scenario()
    # Give defender 2 a step-out so candidate detection triggers
    def_c[10:, 2, 0] = 89.0

    res = detector.analyze_episode(
        att_c, att_v, def_c, def_v, ball_c, times, jerseys,
        threat_frame_idx=25, counterfactual_mode="noop"
    )
    assert res.counterfactual_mode == "noop"
    assert res.detection_mode == "retrospective_shot_conditioned_candidate"
    assert res.shot_zone_delta_ppcf == 0.0
    assert res.danger_space_delta_m2 == 0.0
    assert res.risk_reduction_pct == 0.0
    assert res.actual_gap_width_m == res.cf_gap_width_m
    assert np.allclose(res.actual_threat_scores, res.cf_threat_scores)
    assert np.allclose(res.cf_def_coords, def_c)


def test_beneficial_and_harmful_counterfactuals_preserve_sign_without_floor():
    pc = PitchControlEngine(grid_nx=30, grid_ny=20)
    detector = SCMDominoDetector(fps=10.0, pitch_control_engine=pc, lead_time_min_sec=0.5, lead_time_max_sec=2.0)

    # Case 1: Beneficial — defender #4 (idx 2, y=29) stepped out to x=84 (leaving shot zone x=95,y=34 open);
    # holding anchor at backline median x=95 moves defender closer to shot zone -> lowers attacking PPCF
    att_c, att_v, def_c, def_v, ball_c, times, jerseys = _build_base_scenario()
    ball_c[:] = [94.0, 29.0]
    att_c[:, 0] = [88.0, 29.0]
    for t in range(9, 17):
        def_c[t, 2, 0] = 95.0 - 1.5 * (t - 8)
        def_v[t, 2] = [-4.0, 0.0]
    for t in range(17, 30):
        def_c[t, 2, 0] = 83.0
        def_v[t, 2] = [-1.0, 0.0]

    res_ben = detector.analyze_episode(
        att_c, att_v, def_c, def_v, ball_c, times, jerseys, threat_frame_idx=25
    )
    assert res_ben.causal_root_idx == 2
    assert res_ben.shot_zone_delta_ppcf > 0.0
    assert res_ben.risk_reduction_pct is not None and res_ben.risk_reduction_pct > 0.0
    assert res_ben.actual_gap_width_m is not None and res_ben.cf_gap_width_m is not None
    assert np.isclose(
        res_ben.cf_gap_width_m,
        compute_backline_gap_m(res_ben.cf_def_coords[res_ben.domino_frame], res_ben.backline_indices),
    )

    # Case 2: Harmful — defender #4 dropped deeper at domino frame (x=96) then ran to cover ball (x=90.5) by shot frame;
    # freezing at median x=95 leaves shot zone less defended -> negative risk_reduction_pct (NO 29.0 floor!)
    att_c2, att_v2, def_c2, def_v2, ball_c2, times2, jerseys2 = _build_base_scenario()
    ball_c2[:] = [90.0, 29.0]
    att_c2[:, 0] = [89.0, 29.0]
    for t in range(5, 18):
        def_c2[t, 2, 0] = 97.5
        def_v2[t, 2] = [2.0, 0.0]
    for t in range(18, 30):
        def_c2[t, 2] = [90.0, 29.0]
        def_v2[t, 2] = [-2.0, 0.0]

    res_harm = detector.analyze_episode(
        att_c2, att_v2, def_c2, def_v2, ball_c2, times2, jerseys2, threat_frame_idx=25
    )
    assert res_harm.shot_zone_delta_ppcf < 0.0
    assert res_harm.risk_reduction_pct is not None and res_harm.risk_reduction_pct < 0.0


def test_near_zero_denominator_marks_relative_unavailable():
    pc = PitchControlEngine(grid_nx=30, grid_ny=20)
    detector = SCMDominoDetector(fps=10.0, pitch_control_engine=pc, lead_time_min_sec=0.5, lead_time_max_sec=2.0)
    att_c, att_v, def_c, def_v, ball_c, times, jerseys = _build_base_scenario()
    # Place attackers far away at x=5 so shot-zone PPCF near (95, 34) is < 1e-3
    att_c[:, 0] = [5.0, 34.0]
    att_c[:, 1] = [8.0, 20.0]
    ball_c[:] = [95.0, 34.0]
    def_c[10:, 2, 0] = 89.0

    res = detector.analyze_episode(
        att_c, att_v, def_c, def_v, ball_c, times, jerseys, threat_frame_idx=25
    )
    assert res.shot_zone_ppcf_actual < 1e-3
    assert res.risk_reduction_available is False
    assert res.risk_reduction_pct is None
    assert np.isfinite(res.shot_zone_delta_ppcf)


def test_missing_observations_and_finite_outputs():
    pc = PitchControlEngine(grid_nx=30, grid_ny=20)
    detector = SCMDominoDetector(fps=10.0, pitch_control_engine=pc, lead_time_min_sec=0.5, lead_time_max_sec=2.0)
    att_c, att_v, def_c, def_v, ball_c, times, jerseys = _build_base_scenario()

    # Make 4 of 5 defenders NaN everywhere -> fewer than 2 valid defenders
    def_c[:, 1:5, :] = np.nan
    ball_c[:, :] = np.nan

    res = detector.analyze_episode(
        att_c, att_v, def_c, def_v, ball_c, times, jerseys, threat_frame_idx=25
    )
    assert res.actual_gap_width_m is None
    assert res.cf_gap_width_m is None
    assert np.all(np.isfinite(res.structural_breakdown_scores))
    assert np.all(np.isfinite(res.actual_threat_scores))
    # Active player 0 must remain finite
    assert np.all(np.isfinite(res.cf_def_coords[:, 0, :]))


def test_synthetic_catalog_both_directions_and_shape(tmp_path):
    synth_dir = create_synthetic_metrica_dir(tmp_path / "metrica_synth")
    catalog = EpisodeCatalog(str(synth_dir))
    manifest = catalog.get_manifest()
    assert len(manifest) == 2

    # Episode 1: Period 1, Away attacking -> Home defending
    ep1 = catalog.get_episode_data(manifest[0]["id"])
    assert ep1["attacking_team"] == "Away"
    assert ep1["defending_team"] == "Home"
    assert ep1["direction_flipped"] is True
    assert ep1["episode_id"] == manifest[0]["id"]
    T1 = ep1["total_frames"]
    n_def1 = len(ep1["home_jerseys"])
    assert len(ep1["cf_def_coords"]) == T1
    assert len(ep1["cf_def_coords"][0]) == n_def1
    # Check finite coords for active causal defender across all frames
    c_idx1 = ep1["causal_defender_idx"]
    assert 0 <= c_idx1 < n_def1
    for f in range(T1):
        pt = ep1["cf_def_coords"][f][c_idx1]
        assert pt is not None and len(pt) == 2 and np.isfinite(pt[0]) and np.isfinite(pt[1])

    # Episode 2: Period 2, Home attacking -> Away defending
    ep2 = catalog.get_episode_data(manifest[1]["id"])
    assert ep2["attacking_team"] == "Home"
    assert ep2["defending_team"] == "Away"
    assert ep2["direction_flipped"] is True
    assert ep2["episode_id"] == manifest[1]["id"]
    T2 = ep2["total_frames"]
    n_def2 = len(ep2["away_jerseys"])
    assert len(ep2["cf_def_coords"]) == T2
    assert len(ep2["cf_def_coords"][0]) == n_def2

    # Unknown episode raises KeyError and does not insert into cache
    with pytest.raises(KeyError):
        catalog.get_episode_data("ep_99_missing")
    assert "ep_99_missing" not in catalog._cache
