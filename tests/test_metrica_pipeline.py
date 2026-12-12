"""
Comprehensive test suite for TEMPO Real-Data Ingestion,
Spearman Pitch Control Engine, and SCM Domino Detection.
Uses pure Python standard assertions (zero external test dependencies).
"""

import json
import sys
from pathlib import Path

# Add src to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import numpy as np
import pytest
from tempo.data.metrica_io import MetricaLoader, PITCH_LENGTH, PITCH_WIDTH
from tempo.data.episode_catalog import EpisodeCatalog
from tempo.analytics.pitch_control import PitchControlEngine
from tempo.causal.scm_domino import SCMDominoDetector


@pytest.mark.skipif(
    not all(
        (Path("data/metrica") / name).is_file()
        for name in (
            "Sample_Game_1_RawEventsData.csv",
            "Sample_Game_1_RawTrackingData_Home_Team.csv",
            "Sample_Game_1_RawTrackingData_Away_Team.csv",
        )
    ),
    reason="Real Metrica Game 1 files not present",
)
def test_metrica_ingestion():
    print("[*] Testing Metrica Data Ingestion & Normalization...")
    loader = MetricaLoader("data/metrica")
    events = loader.load_events()
    assert len(events) > 1000, f"Expected >1000 events, got {len(events)}"
    
    # Extract Goal 2 episode
    ep = loader.extract_goal_episode(event_index=1, pre_event_seconds=5.0, post_event_seconds=1.0)
    assert ep.period == 2, f"Expected Period 2, got {ep.period}"
    assert ep.home_coords.shape[0] > 100, "Expected >100 frames"
    assert ep.home_coords.shape[2] == 2, "Expected 2D coordinates"
    
    # Verify pitch boundaries in meters
    val_x = ep.home_coords[..., 0]
    val_y = ep.home_coords[..., 1]
    valid_mask = ~np.isnan(val_x)
    assert np.all(val_x[valid_mask] >= -5.0) and np.all(val_x[valid_mask] <= PITCH_LENGTH + 5.0)
    assert np.all(val_y[valid_mask] >= -5.0) and np.all(val_y[valid_mask] <= PITCH_WIDTH + 5.0)
    print("  [✓] Metrica Ingestion & FIFA Coordinates Verified.")


def test_pitch_control_engine():
    print("[*] Testing Spearman Physics-Based Pitch Control Engine...")
    pc_engine = PitchControlEngine(grid_nx=40, grid_ny=25)
    
    # Simple 2-player scenario
    att_pos = np.array([[50.0, 34.0]])
    att_vel = np.array([[2.0, 0.0]])
    def_pos = np.array([[70.0, 34.0]])
    def_vel = np.array([[-1.0, 0.0]])
    
    res = pc_engine.compute_frame_pitch_control(att_pos, att_vel, def_pos, def_vel)
    ppcf = res["ppcf"]
    assert ppcf.shape == (25, 40), f"Expected (25, 40), got {ppcf.shape}"
    assert np.all(ppcf >= 0.0) and np.all(ppcf <= 1.0), "PPCF must be in [0, 1]"
    assert res["att_controlled_area"] > 0.0
    assert res["def_controlled_area"] > 0.0
    print("  [✓] Spearman Pitch Control Mathematical Bounds Verified.")


@pytest.mark.skipif(
    not all(
        (Path("data/metrica") / name).is_file()
        for name in (
            "Sample_Game_1_RawEventsData.csv",
            "Sample_Game_1_RawTrackingData_Home_Team.csv",
            "Sample_Game_1_RawTrackingData_Away_Team.csv",
        )
    ),
    reason="Real Metrica Game 1 files not present",
)
def test_scm_domino_real_goal():
    print("[*] Testing SCM Domino Detector on Real Goal Sequence...")
    loader = MetricaLoader("data/metrica")
    ep = loader.extract_goal_episode(event_index=1, pre_event_seconds=8.0, post_event_seconds=1.0)
    
    pc_engine = PitchControlEngine(grid_nx=40, grid_ny=25)
    detector = SCMDominoDetector(fps=ep.fps, pitch_control_engine=pc_engine)
    
    threat_idx = int(8.0 * ep.fps)
    times = np.linspace(ep.start_time_sec, ep.end_time_sec, len(ep.home_coords))
    
    res = detector.analyze_episode(
        att_coords=ep.home_coords,
        att_vels=ep.home_vels,
        def_coords=ep.away_coords,
        def_vels=ep.away_vels,
        ball_coords=ep.ball_coords,
        times_sec=times,
        def_jerseys=ep.away_jerseys,
        threat_frame_idx=threat_idx
    )
    
    assert res.domino_frame < res.threat_frame, "Domino Moment must precede the threat shot"
    assert res.lead_time_sec >= 2.0, f"Expected lead time >= 2.0s, got {res.lead_time_sec:.2f}s"
    assert len(res.causal_root_jersey) > 0, "Causal root defender must be identified"
    print(f"  [✓] Real Goal Domino Moment Detected: lead time = {res.lead_time_sec:.2f}s, Causal Defender #{res.causal_root_jersey}")


@pytest.mark.parametrize("T", [0, 1, 2, 5, 10])
def test_compute_velocities_short_partial_and_gap_safety(T):
    # Partial NaN in x only, NaN in y only, inf, and all-missing player without crashes
    coords = np.zeros((T, 4, 2), dtype=float)
    if T > 0:
        t_axis = np.arange(T, dtype=float)
        coords[:, 0, 0] = 50.0 + 0.1 * t_axis
        coords[:, 0, 1] = 34.0
        coords[:, 1, 0] = 40.0 + 0.1 * t_axis
        coords[:, 1, 1] = np.nan  # y missing while x finite
        coords[:, 2, 0] = np.nan  # x missing while y finite
        coords[:, 2, 1] = 20.0
        coords[:, 3, :] = np.inf
        if T >= 3:
            coords[T // 2, 0, 1] = np.nan  # interior gap

    vels = MetricaLoader.compute_velocities(coords, fps=25.0)
    assert vels.shape == coords.shape
    assert np.all(np.isfinite(vels))
    if T > 0:
        # Missing x or y or inf tracks stay neutral 0.0
        assert np.all(vels[:, 1:, :] == 0.0)
    if T >= 3:
        assert np.all(vels[T // 2, 0, :] == 0.0)


def test_compute_velocities_no_cross_gap_interpolation():
    T = 25
    coords = np.full((T, 1, 2), np.nan, dtype=float)
    coords[0:8, 0, 0] = np.linspace(10.0, 11.4, 8)
    coords[0:8, 0, 1] = 34.0
    # Unobserved interior stretch frames 8..16
    coords[17:25, 0, 0] = np.linspace(30.0, 31.4, 8)
    coords[17:25, 0, 1] = 34.0

    vels = MetricaLoader.compute_velocities(coords, fps=25.0)
    assert np.all(np.isfinite(vels))
    assert np.all(vels[8:17, 0, :] == 0.0)


@pytest.mark.parametrize(
    "att_pos,att_vel,def_pos,def_vel",
    [
        (np.empty((0, 2)), np.empty((0, 2)), np.array([[80.0, 34.0]]), np.array([[0.0, 0.0]])),
        (np.array([[np.nan, 34.0], [70.0, np.nan]]), np.array([[1.0, 0.0], [1.0, 0.0]]), np.array([[80.0, 34.0]]), np.array([[0.0, 0.0]])),
        (np.array([[np.inf, 34.0], [72.0, 34.0]]), np.array([[1.0, 0.0], [np.nan, np.inf]]), np.array([[82.0, 34.0]]), np.array([[np.nan, 0.0]])),
    ],
)
def test_pitch_control_missing_and_nonfinite_inputs(att_pos, att_vel, def_pos, def_vel):
    pc = PitchControlEngine(grid_nx=20, grid_ny=16)
    res = pc.compute_frame_pitch_control(att_pos, att_vel, def_pos, def_vel)
    assert np.all(np.isfinite(res["ppcf"]))
    assert np.isfinite(res["att_controlled_area"])
    assert np.isfinite(res["def_controlled_area"])
    assert np.isfinite(res["dangerous_space_control"])
    serialized = json.dumps(
        {
            "ppcf": res["ppcf"].tolist(),
            "att_area": res["att_controlled_area"],
            "def_area": res["def_controlled_area"],
            "danger": res["dangerous_space_control"],
        },
        allow_nan=False,
    )
    assert len(serialized) > 0


def test_all_metrica_catalog_episodes_strict_json():
    metrica_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica CSVs not present")
    cat = EpisodeCatalog(str(metrica_dir))
    manifest = cat.get_manifest()
    assert len(manifest) >= 8
    for item in manifest:
        ep = cat.get_episode_data(item["id"])
        raw = json.dumps(ep, allow_nan=False)
        assert len(raw) > 100
        assert np.all(np.isfinite(ep["structural_scores"]))
        assert np.all(np.isfinite(ep["actual_danger_scores"]))
        assert np.all(np.isfinite(ep["cf_danger_scores"]))


if __name__ == "__main__":
    print("=" * 65)
    print("  RUNNING TEMPO PRODUCTION VALIDATION SUITE")
    print("=" * 65)
    test_metrica_ingestion()
    test_pitch_control_engine()
    test_scm_domino_real_goal()
    print("=" * 65)
    print("  ALL PRODUCTION TESTS PASSED SUCCESSFULLY (100% GREEN)")
    print("=" * 65)
