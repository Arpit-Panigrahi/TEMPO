"""
Comprehensive Phase 02 Verification Suite: Canonical Football World State.

Covers:
1. Schema validation, immutability, scoped player identity, unknown metadata, strict JSON.
2. Spatial lower-left coordinates, direction transforms + exact inverse roundtrip (1e-6m),
   and linear vector transform (velocities transformed without translation).
3. MetricaCanonicalAdapter key-based joining: shuffled rows, dropped/missing team rows,
   duplicate frame key errors, Home/Away clock mismatches, ball conflicts & missing streams,
   period boundaries without cross-period leakage, partial NaN/Inf, empty rosters.
4. Event anchoring by (period, source_frame_id), nearest tolerance, out-of-window / missing
   anchors (no fixed 250 fabrication), and real Game 1 Episode 07 frame 90005 verification.
5. Strictly past-only causal kinematics prefix invariance across arbitrary future mutations
   vs explicitly labeled retrospective centered kinematics, analytic constant velocity on
   irregular timestamps, stationarity, time gaps, and period boundaries.
6. Distinct second synthetic match (different match_id, fps, pitch dimensions, reversed
   directions, shuffled/dropped rows, substitutions/missing bench) + multi-match cache isolation.
7. Integration with EpisodeCatalog, MetricaLoader compatibility, and FastAPI routes.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pytest
from fastapi.testclient import TestClient

from tempo.data.world_state import (
    AttackDirection,
    WORLD_STATE_SCHEMA_VERSION,
    FeatureMode,
    FrameKey,
    MatchMetadata,
    TeamSide,
)
from tempo.data.kinematics import (
    KinematicsConfig,
    compute_kinematics,
    fill_neutral_velocities,
)
from tempo.data.metrica_adapter import (
    BallConflictError,
    ClockMismatchError,
    DuplicateFrameKeyError,
    METRICA_ADAPTER_VERSION,
    MetricaCanonicalAdapter,
    MetricaMatchConfig,
    anchor_event_to_world_state,
)
from tempo.data.episode_catalog import EpisodeCatalog
from tempo.data.metrica_io import MetricaLoader


def _write_metrica_csvs(
    directory: Path,
    home_file: str,
    away_file: str,
    events_file: str,
    home_jerseys: list[str],
    away_jerseys: list[str],
    home_rows: list[tuple],
    away_rows: list[tuple],
    event_rows: list[list],
) -> None:
    """
    Helper writing synthetic Metrica-format CSVs into tmp_path.
    Row tuple format: (period, frame_id, time_sec, [(x, y), ...], (bx, by))
    """
    directory.mkdir(parents=True, exist_ok=True)

    def _fmt(v):
        if isinstance(v, str):
            return v
        if isinstance(v, float) and not np.isfinite(v):
            return "NaN"
        return f"{v:.6f}" if isinstance(v, float) else str(v)

    def _write_team(filename: str, team_name: str, jerseys: list[str], rows: list[tuple]):
        with open(directory / filename, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            r_team = ["", "", ""]
            r_jer = ["", "", ""]
            r_col = ["Period", "Frame", "Time [s]"]
            for j in jerseys:
                r_team.extend([team_name, ""])
                r_jer.extend([j, ""])
                r_col.extend([f"Player{j}", ""])
            r_team.extend(["", ""])
            r_jer.extend(["", ""])
            r_col.extend(["Ball", ""])
            w.writerow(r_team)
            w.writerow(r_jer)
            w.writerow(r_col)
            for period, fid, t_sec, pts, ball in rows:
                flat = [period, fid, f"{t_sec:.4f}"]
                for x, y in pts:
                    flat.extend([_fmt(x), _fmt(y)])
                flat.extend([_fmt(ball[0]), _fmt(ball[1])])
                w.writerow(flat)

    _write_team(home_file, "Home", home_jerseys, home_rows)
    _write_team(away_file, "Away", away_jerseys, away_rows)

    with open(directory / events_file, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "Team", "Type", "Subtype", "Period", "Start Frame", "Start Time [s]",
            "End Frame", "End Time [s]", "From", "To", "Start X", "Start Y", "End X", "End Y"
        ])
        for er in event_rows:
            w.writerow(er)


def _create_second_synthetic_match(target_dir: Path) -> tuple[Path, MetricaMatchConfig]:
    """
    Creates a distinct synthetic match ("SYNTH_MATCH_2") in tmp_path:
    - Nominal 10 FPS (irregular intervals also tested separately)
    - Pitch 100m x 64m (custom positive dimensions)
    - Period 1 Home attacks RIGHT_TO_LEFT; Period 2 Home attacks LEFT_TO_RIGHT (reversed)
    - Non-1 starting frames (1000..1030, Period 2 2000..2030)
    - Same jersey numbers (#10, #21) across different scoped identities
    - Substitution/bench player swaps across frames (NaN -> active -> NaN)
    """
    home_file = "M2_Home.csv"
    away_file = "M2_Away.csv"
    events_file = "M2_Events.csv"
    home_jerseys = ["1", "4", "10", "21", "9"]
    away_jerseys = ["13", "2", "10", "21", "18"]

    home_rows = []
    away_rows = []
    # Period 1: frames 1000..1029 at 10 Hz (t=0.0..2.9s)
    for k in range(30):
        fid = 1000 + k
        t = k * 0.1
        # Player 4 subbed off at frame 1015 -> Player 9 enters at 1015
        p4 = (0.85, 0.40) if k < 15 else ("NaN", "NaN")
        p9 = ("NaN", "NaN") if k < 15 else (0.75 - 0.01 * (k - 15), 0.55)
        h_pts = [
            (0.95, 0.50),
            p4,
            (0.30 - 0.005 * k, 0.50),
            (0.80, 0.30),
            p9,
        ]
        a_pts = [
            (0.05, 0.50),
            (0.20, 0.25),
            (0.45, 0.50),
            (0.22 - (0.01 if k >= 10 else 0.0), 0.52),
            (0.20, 0.75),
        ]
        bx, by = 0.25 - 0.005 * k, 0.50
        home_rows.append((1, fid, t, h_pts, (bx, by)))
        away_rows.append((1, fid, t, a_pts, (bx, by)))

    # Period 2: frames 2000..2029 at 10 Hz (t=3000.0..3002.9s)
    for k in range(30):
        fid = 2000 + k
        t = 3000.0 + k * 0.1
        h_pts = [
            (0.05, 0.50),
            (0.82, 0.40),
            (0.75 + 0.004 * k, 0.50),
            (0.84, 0.30),
            (0.82, 0.65),
        ]
        a_pts = [
            (0.95, 0.50),
            (0.86, 0.25),
            (0.60, 0.50),
            (0.85 - (0.02 if k >= 10 else 0.0), 0.52),
            (0.86, 0.72),
        ]
        bx, by = 0.78 + 0.005 * k, 0.50
        home_rows.append((2, fid, t, h_pts, (bx, by)))
        away_rows.append((2, fid, t, a_pts, (bx, by)))

    # Shuffle Home Period 1 rows deterministically to verify adapter sorting
    p1_shuffled = list(reversed(home_rows[:30])) + home_rows[30:]

    event_rows = [
        ["Home", "SHOT", "ON TARGET-GOAL", 1, 1025, "2.5", 1028, "2.8", "Player10", "", "0.12", "0.50", "0.00", "0.50"],
        ["Home", "SHOT", "ON TARGET-GOAL", 2, 2025, "3002.5", 2028, "3002.8", "Player10", "", "0.90", "0.50", "1.00", "0.50"],
    ]

    _write_metrica_csvs(
        target_dir, home_file, away_file, events_file,
        home_jerseys, away_jerseys, p1_shuffled, away_rows, event_rows
    )
    cfg = MetricaMatchConfig(
        match_id="synth_match_2",
        source_provider="synthetic_metrica",
        is_synthetic=True,
        nominal_fps=10.0,
        pitch_length_m=100.0,
        pitch_width_m=64.0,
        home_file=home_file,
        away_file=away_file,
        events_file=events_file,
        attack_directions={
            1: {TeamSide.HOME: AttackDirection.RIGHT_TO_LEFT, TeamSide.AWAY: AttackDirection.LEFT_TO_RIGHT},
            2: {TeamSide.HOME: AttackDirection.LEFT_TO_RIGHT, TeamSide.AWAY: AttackDirection.RIGHT_TO_LEFT},
        },
    )
    return target_dir, cfg


def test_world_state_schema_immutability_and_strict_json(tmp_path):
    match_dir, cfg = _create_second_synthetic_match(tmp_path / "m2")
    adapter = MetricaCanonicalAdapter(match_dir, cfg)
    ws = adapter.load_world_state(kinematics=KinematicsConfig(mode=FeatureMode.PAST_ONLY_CAUSAL))

    assert ws.metadata.schema_version == WORLD_STATE_SCHEMA_VERSION
    assert ws.provenance.schema_version == WORLD_STATE_SCHEMA_VERSION
    assert ws.provenance.adapter_version == METRICA_ADAPTER_VERSION
    assert ws.provenance.is_synthetic is True
    assert ws.provenance.feature_mode == FeatureMode.PAST_ONLY_CAUSAL
    assert ws.metadata.nominal_fps == 10.0
    assert ws.metadata.pitch_length_m == 100.0
    assert ws.metadata.pitch_width_m == 64.0

    # Personal tmp_path directory name must NOT leak into public provenance input_files
    prov_str = json.dumps(ws.provenance.model_dump(mode="json"))
    assert str(tmp_path) not in prov_str
    assert "sha256" in ws.provenance.input_files["home_tracking"]

    # Possession & roles remain unknown/None (no Phase 04 inference)
    f0 = ws.get_frame(0)
    assert f0.possession_team is None
    assert f0.home_players[0].tactical_role is None
    assert f0.ball.carrier_player_id is None
    assert f0.frame_key == FrameKey(match_id="synth_match_2", period=1, source_frame_id=1000)

    # Scoped player IDs distinguish Home #10 vs Away #10 and preserve IDs across subs
    h10 = next(p for p in ws.metadata.home_roster if p.shirt_number == "10")
    a10 = next(p for p in ws.metadata.away_roster if p.shirt_number == "10")
    assert h10.player_id != a10.player_id
    assert h10.player_id == "synth_match_2:home:Player10"

    # Substituted player keeps scoped ID with missing mask cleanly
    f_before_sub = ws.get_frame_by_key(1, 1010)
    f_after_sub = ws.get_frame_by_key(1, 1020)
    assert f_before_sub.home_players[1].xy_valid is True   # Player4 active
    assert f_after_sub.home_players[1].xy_valid is False   # Player4 off (subbed)
    assert f_after_sub.home_players[1].x_m is None         # Never zero-filled as observed!
    assert f_after_sub.home_players[4].xy_valid is True    # Player9 active

    # Arrays are write-protected (immutable factual source state)
    with pytest.raises(ValueError):
        ws.home_xy_m[0, 0, 0] = 42.0
    with pytest.raises(ValueError):
        ws.home_vel_mps[0, 0, 0] = 9.0

    # Strict JSON (zero NaN / Infinity)
    serialized = ws.to_json_string()
    parsed = json.loads(serialized)
    assert parsed["home_xy_m"][20][1] is None


def test_coordinate_and_velocity_transforms_roundtrip_and_unknown_direction(tmp_path):
    match_dir, cfg = _create_second_synthetic_match(tmp_path / "m2_tf")
    adapter = MetricaCanonicalAdapter(match_dir, cfg)
    ws = adapter.load_world_state(period=1, kinematics=KinematicsConfig(mode=FeatureMode.PAST_ONLY_CAUSAL))

    # Home in Period 1 attacks R->L so flip_180_applied=True; canonical ws untouched
    orig_snapshot = ws.home_xy_m.copy()
    norm = ws.normalize_attack_direction(TeamSide.HOME, period=1)
    assert norm.transform.flip_180_applied is True
    assert np.allclose(ws.home_xy_m[ws.home_xy_valid], orig_snapshot[ws.home_xy_valid])

    # Corners and center roundtrip tolerance < 1e-6 m
    L, W = cfg.pitch_length_m, cfg.pitch_width_m
    corners = np.array([[0.0, 0.0], [L, 0.0], [0.0, W], [L, W], [L / 2.0, W / 2.0]])
    transformed = norm.transform.transform_xy(corners)
    recovered = norm.transform.inverse_transform_xy(transformed)
    assert np.max(np.abs(recovered - corners)) < 1e-6
    assert np.allclose(transformed[0], [L, W])       # lower-left -> upper-right
    assert np.allclose(transformed[4], [L / 2, W / 2])  # center invariant

    # Velocities rotate linearly (-vx, -vy) WITHOUT pitch translation!
    v_test = np.array([[3.5, -2.0], [0.0, 4.1]])
    v_rot = norm.transform.transform_vectors(v_test)
    assert np.allclose(v_rot, -v_test)
    assert np.max(np.abs(norm.transform.inverse_transform_vectors(v_rot) - v_test)) < 1e-6

    # Unspecified attack direction raises ValueError rather than guessing from shot outcomes
    cfg_unknown = cfg.model_copy(update={"attack_directions": None})
    ws_unknown = MetricaCanonicalAdapter(match_dir, cfg_unknown).load_world_state(period=1)
    with pytest.raises(ValueError, match="unspecified"):
        ws_unknown.normalize_attack_direction(TeamSide.HOME, period=1)


def test_key_join_duplicates_clocks_ball_conflicts_and_partial_missing(tmp_path):
    d = tmp_path / "sync_cases"
    hj = ["1", "2"]
    aj = ["11", "12"]

    # 1. Shuffled rows + dropped frame on Away + partial NaN/Inf + time gap + period boundary
    h_rows = [
        (1, 3, 0.12, [(10.0 / 105, 0.5), (float("inf"), 0.5)], (0.5, 0.5)),
        (1, 1, 0.04, [(10.0 / 105, 0.5), (0.2, "NaN")], (0.4, 0.5)),  # partial NaN y
        (1, 2, 0.08, [(10.2 / 105, 0.5), (0.2, 0.3)], (0.45, 0.5)),
        (1, 20, 2.00, [(12.0 / 105, 0.5), (0.2, 0.3)], (0.6, 0.5)),   # huge time gap (>0.25s)
        (2, 21, 2.04, [(80.0 / 105, 0.5), (0.8, 0.3)], (0.65, 0.5)),  # period 2 jump
    ]
    a_rows = [
        (1, 1, 0.04, [(0.9, 0.5), (0.8, 0.5)], (0.4, 0.5)),
        # Frame 2 deliberately dropped from Away!
        (1, 3, 0.12, [(0.9, 0.5), (0.8, 0.5)], (0.8, 0.2)),  # Ball disagrees (>0.05m)!
        (1, 20, 2.00, [(0.9, 0.5), (0.8, 0.5)], (float("nan"), float("nan"))),  # Home ball fallback
        (2, 21, 2.04, [(0.1, 0.5), (0.2, 0.3)], (0.65, 0.5)),
    ]
    _write_metrica_csvs(d, "h.csv", "a.csv", "e.csv", hj, aj, h_rows, a_rows, [])
    cfg = MetricaMatchConfig(
        match_id="sync_test",
        home_file="h.csv", away_file="a.csv", events_file="e.csv",
        ball_conflict_policy="primary_flagged",
    )
    ws = MetricaCanonicalAdapter(d, cfg).load_world_state(kinematics=KinematicsConfig(mode=FeatureMode.PAST_ONLY_CAUSAL))

    assert list(ws.source_frame_ids) == [1, 2, 3, 20, 21]
    assert list(ws.periods) == [1, 1, 1, 1, 2]
    assert ws.home_xy_valid[0, 1] is np.False_   # partial NaN y rejected cleanly
    assert ws.home_xy_valid[2, 1] is np.False_   # Inf rejected cleanly
    assert ws.away_xy_valid[1].sum() == 0        # Frame 2 dropped in Away outer join
    assert ws.provenance.sync_diagnostics["dropped_away_count"] == 1
    assert ws.provenance.sync_diagnostics["ball_conflict_count"] == 1
    assert ws.provenance.sync_diagnostics["ball_fallback_count"] == 1
    # Ball NOT averaged on conflict frame 3: stays at Home x = 0.5 * 105 = 52.5 (not average 68.25)
    assert np.isclose(ws.ball_xy_m[2, 0], 52.5)
    # Time gap at fid=20 (dt=1.88s) and period change at fid=21 invalidate velocity cleanly
    assert ws.home_vel_valid[3, 0] is np.False_
    assert ws.home_vel_valid[4, 0] is np.False_

    # Strict ball conflict policy raises typed BallConflictError
    cfg_strict_ball = cfg.model_copy(update={"ball_conflict_policy": "raise"})
    with pytest.raises(BallConflictError):
        MetricaCanonicalAdapter(d, cfg_strict_ball).load_world_state()

    # 2. Duplicate frame key raises DuplicateFrameKeyError
    d_dup = tmp_path / "dup"
    _write_metrica_csvs(d_dup, "h.csv", "a.csv", "e.csv", ["1"], ["11"],
                        [(1, 1, 0.04, [(0.1, 0.5)], (0.5, 0.5)), (1, 1, 0.08, [(0.2, 0.5)], (0.5, 0.5))],
                        [(1, 1, 0.04, [(0.9, 0.5)], (0.5, 0.5))], [])
    with pytest.raises(DuplicateFrameKeyError):
        MetricaCanonicalAdapter(d_dup, cfg.model_copy(update={"match_id": "dup"})).load_world_state()

    # 3. Home/Away clock mismatch raises ClockMismatchError
    d_clk = tmp_path / "clk"
    _write_metrica_csvs(d_clk, "h.csv", "a.csv", "e.csv", ["1"], ["11"],
                        [(1, 1, 0.04, [(0.1, 0.5)], (0.5, 0.5))],
                        [(1, 1, 0.90, [(0.9, 0.5)], (0.5, 0.5))], [])
    with pytest.raises(ClockMismatchError):
        MetricaCanonicalAdapter(d_clk, cfg.model_copy(update={"match_id": "clk"})).load_world_state()


def test_duplicate_roster_ids_and_invalid_metadata_rejected():
    with pytest.raises(ValueError, match="Duplicate"):
        from tempo.data.world_state import PlayerRegistration
        MatchMetadata(
            match_id="bad",
            source_provider="test",
            home_roster=(
                PlayerRegistration(player_id="bad:home:P1", team=TeamSide.HOME, roster_index=0, source_player_label="P1"),
                PlayerRegistration(player_id="bad:home:P1", team=TeamSide.HOME, roster_index=1, source_player_label="P2"),
            ),
        )
    with pytest.raises(ValueError):
        MatchMetadata(match_id="bad_dims", source_provider="test", pitch_length_m=-10.0)
    with pytest.raises(ValueError):
        MatchMetadata(match_id="bad_fps", source_provider="test", nominal_fps=0.0)


def test_past_only_prefix_invariance_vs_retrospective_and_analytic_motion():
    T = 20
    periods = np.ones(T, dtype=np.int64)
    # Deliberately non-uniform timestamps
    timestamps = np.array([
        0.00, 0.04, 0.09, 0.12, 0.18, 0.25, 0.29, 0.35, 0.41, 0.50,
        0.54, 0.60, 0.65, 0.72, 0.80, 0.85, 0.91, 0.96, 1.02, 1.10
    ])
    # Exact constant velocity: vx = 4.0 m/s, vy = -2.0 m/s
    coords = np.zeros((T, 2, 2), dtype=float)
    coords[:, 0, 0] = 20.0 + 4.0 * timestamps
    coords[:, 0, 1] = 34.0 - 2.0 * timestamps
    coords[:, 1, 0] = 60.0  # Stationary
    coords[:, 1, 1] = 15.0
    xy_valid = np.ones((T, 2), dtype=bool)

    cfg_causal = KinematicsConfig(mode=FeatureMode.PAST_ONLY_CAUSAL, causal_window_frames=3, max_speed_mps=15.0)
    v_full, val_full, a_full, aval_full = compute_kinematics(coords, xy_valid, periods, timestamps, cfg_causal)

    # First frame cannot be valid; t >= 1 matches exact analytic velocity even on irregular dt!
    assert val_full[0, 0] is np.False_
    assert np.all(val_full[1:, 0])
    assert np.allclose(v_full[1:, 0, 0], 4.0, atol=1e-9)
    assert np.allclose(v_full[1:, 0, 1], -2.0, atol=1e-9)
    assert np.allclose(v_full[1:, 1], 0.0, atol=1e-9)
    assert np.all(aval_full[2:, 0])
    assert np.allclose(a_full[2:, 0], 0.0, atol=1e-9)

    # Mutate everything strictly after split index t_cut = 9 (arbitrary jumps, NaNs, period flips)
    t_cut = 9
    coords_mut = coords.copy()
    coords_mut[t_cut + 1 :, 0, :] = np.nan
    periods_mut = periods.copy()
    periods_mut[t_cut + 1 :] = 2
    valid_mut = xy_valid.copy()
    valid_mut[t_cut + 1 :, 1] = False

    v_mut, val_mut, a_mut, aval_mut = compute_kinematics(coords_mut, valid_mut, periods_mut, timestamps, cfg_causal)
    # Prefix invariance: every value and validity bit up through t_cut MUST be bitwise identical!
    assert np.array_equal(val_full[: t_cut + 1], val_mut[: t_cut + 1])
    assert np.allclose(v_full[: t_cut + 1][val_full[: t_cut + 1]], v_mut[: t_cut + 1][val_mut[: t_cut + 1]])
    assert np.array_equal(aval_full[: t_cut + 1], aval_mut[: t_cut + 1])

    # Contrast: Retrospective mode changes before t_cut when future is mutated (honestly non-causal)
    coords_step = coords.copy()
    coords_step[t_cut + 1 :, 0, 0] += 8.0
    cfg_retro = KinematicsConfig(mode=FeatureMode.RETROSPECTIVE_CENTERED, max_speed_mps=25.0)
    v_ret_orig, _, _, _ = compute_kinematics(coords, xy_valid, periods, timestamps, cfg_retro)
    v_ret_mut, _, _, _ = compute_kinematics(coords_step, xy_valid, periods, timestamps, cfg_retro)
    assert not np.allclose(v_ret_orig[t_cut - 1 : t_cut + 1], v_ret_mut[t_cut - 1 : t_cut + 1])

    # Explicit neutral fill keeps mask metadata intact without faking validity
    filled, fb_cnt = fill_neutral_velocities(v_full, val_full, fallback=0.0)
    assert fb_cnt == 2  # frame 0 for both players
    assert np.all(np.isfinite(filled))


def test_event_anchoring_and_multi_match_catalog_isolation(tmp_path):
    from synthetic_fixture import create_synthetic_metrica_dir

    m1_dir = create_synthetic_metrica_dir(tmp_path / "m1")
    m2_dir, m2_cfg = _create_second_synthetic_match(tmp_path / "m2")

    # Anchor tolerance vs missing / out-of-window behavior
    adapter2 = MetricaCanonicalAdapter(m2_dir, m2_cfg)
    events2 = adapter2.load_events()
    ws_trunc = adapter2.load_world_state(frame_start=1000, frame_end=1015, period=1)
    anchor_oow = anchor_event_to_world_state(ws_trunc, events2[0], frame_tolerance=0)
    assert anchor_oow.anchor_status == "out_of_window"
    assert anchor_oow.aligned_frame_index is None

    # Register both matches in one catalog cleanly (no cache or key collisions!)
    cat = EpisodeCatalog(
        data_dir=str(m1_dir),
        config=MetricaMatchConfig(
            match_id="synth_match_1",
            is_synthetic=True,
            attack_directions={
                1: {TeamSide.HOME: AttackDirection.LEFT_TO_RIGHT, TeamSide.AWAY: AttackDirection.RIGHT_TO_LEFT},
                2: {TeamSide.HOME: AttackDirection.RIGHT_TO_LEFT, TeamSide.AWAY: AttackDirection.LEFT_TO_RIGHT},
            },
        ),
        feature_mode=FeatureMode.PAST_ONLY_CAUSAL,
    )
    cat.register_match(data_dir=str(m2_dir), config=m2_cfg)
    manifest = cat.get_manifest()
    m1_eps = [m for m in manifest if m["match_id"] == "synth_match_1"]
    m2_eps = [m for m in manifest if m["match_id"] == "synth_match_2"]
    assert len(m1_eps) == 2 and len(m2_eps) == 2

    ep_m1 = cat.get_episode_data(m1_eps[0]["id"])
    ep_m2 = cat.get_episode_data(m2_eps[0]["id"])
    assert ep_m1["match_id"] == "synth_match_1"
    assert ep_m2["match_id"] == "synth_match_2"
    assert ep_m2["fps"] == 10.0
    assert ep_m2["feature_mode"] == "past_only_causal"
    assert ep_m2["threat_source_frame_id"] == 1025
    assert ep_m2["pitch_dims"] == {"length": 100.0, "width": 64.0}
    assert set(ep_m1["home_player_ids"]).isdisjoint(set(ep_m2["home_player_ids"]))
    json.dumps(ep_m1, allow_nan=False)
    json.dumps(ep_m2, allow_nan=False)

    # Empty frame window (T=0) and empty roster edge cases remain valid & strict-JSON
    ws_empty = adapter2.load_world_state(frame_start=999999, frame_end=999999)
    assert ws_empty.num_frames == 0
    json.dumps(ws_empty.to_json_dict(), allow_nan=False)

    d_empty_roster = tmp_path / "empty_roster"
    _write_metrica_csvs(
        d_empty_roster, "h.csv", "a.csv", "e.csv",
        [], [],
        [(1, 10, 0.40, [], (0.5, 0.5)), (1, 11, 0.44, [], (0.51, 0.5))],
        [(1, 10, 0.40, [], (0.5, 0.5)), (1, 11, 0.44, [], (0.51, 0.5))],
        [["Home", "SHOT", "ON TARGET", 1, 10, "0.40", 11, "0.44", "", "", "0.5", "0.5", "0.5", "0.5"]],
    )
    ad_er = MetricaCanonicalAdapter(
        d_empty_roster,
        MetricaMatchConfig(match_id="empty_r", home_file="h.csv", away_file="a.csv", events_file="e.csv"),
    )
    ws_er = ad_er.load_world_state(kinematics=KinematicsConfig(mode=FeatureMode.PAST_ONLY_CAUSAL))
    assert ws_er.num_frames == 2
    assert len(ws_er.metadata.home_roster) == 0
    assert ws_er.ball_vel_valid[1] is np.True_
    json.dumps(ws_er.to_json_dict(), allow_nan=False)

    # Interior missing frame anchor vs nearest within tolerance
    d_gap_anchor = tmp_path / "gap_anchor"
    _write_metrica_csvs(
        d_gap_anchor, "h.csv", "a.csv", "e.csv", ["1"], ["11"],
        [(1, 100, 4.0, [(0.1, 0.5)], (0.5, 0.5)), (1, 102, 4.08, [(0.1, 0.5)], (0.5, 0.5))],
        [(1, 100, 4.0, [(0.9, 0.5)], (0.5, 0.5)), (1, 102, 4.08, [(0.9, 0.5)], (0.5, 0.5))],
        [["Home", "SHOT", "ON TARGET", 1, 101, "4.04", 102, "4.08", "Player1", "", "0.5", "0.5", "0.6", "0.5"]],
    )
    ad_ga = MetricaCanonicalAdapter(
        d_gap_anchor,
        MetricaMatchConfig(match_id="gap_a", home_file="h.csv", away_file="a.csv", events_file="e.csv"),
    )
    ws_ga = ad_ga.load_world_state()
    ev_ga = ad_ga.load_events()[0]
    assert anchor_event_to_world_state(ws_ga, ev_ga, frame_tolerance=0).anchor_status == "missing"
    near_res = anchor_event_to_world_state(ws_ga, ev_ga, frame_tolerance=2)
    assert near_res.anchor_status == "nearest_within_tolerance"
    assert abs(near_res.frame_delta) == 1


def test_real_metrica_game1_anchors_and_routes_isolated():
    """Verifies real Game 1 anchor 90005 and canonical payload across API routes under conftest guards."""
    metrica_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")

    from app.server import app

    client = TestClient(app)
    r_list = client.get("/api/episodes")
    assert r_list.status_code == 200
    eps = r_list.json()["episodes"]
    assert len(eps) == 8

    # Check Episode 07 anchors to exact source shot frame 90005
    r_ep7 = client.get("/api/episode/ep_07_goal_player10")
    assert r_ep7.status_code == 200
    ep7 = r_ep7.json()
    assert ep7["schema_version"] == WORLD_STATE_SCHEMA_VERSION
    assert ep7["threat_source_frame_id"] == 90005
    assert ep7["provenance"]["event_anchor"]["anchor_status"] == "exact"
    assert ep7["provenance"]["event_anchor"]["matched_source_frame_id"] == 90005
    assert ep7["source_frame_ids"][ep7["threat_frame_idx"]] == 90005
    assert len(ep7["source_frame_ids"]) == ep7["total_frames"]
    assert ep7["causal_defender_jersey"] == "21"
    assert ep7["causal_defender_player_id"] == "metrica_game_1:away:Player21"
    json.dumps(ep7, allow_nan=False)

    # Check /api/pitch_control maps relative frame_idx cleanly to canonical FrameKey
    r_pc = client.get(f"/api/pitch_control/ep_07_goal_player10/{ep7['domino_frame_idx']}")
    assert r_pc.status_code == 200
    pc = r_pc.json()
    assert pc["frame_key"]["match_id"] == "metrica_game_1"
    assert pc["frame_key"]["period"] == 2
    assert pc["frame_key"]["source_frame_id"] == ep7["domino_source_frame_id"]
    assert pc["velocities_assumed_zero"] is False
    assert pc["spatial_authority"] is True
    assert abs(pc["danger_space_m2_full"] - ep7["actual_danger_scores"][ep7["domino_frame_idx"]]) < 1e-9

    # Backward compatibility wrapper MetricaLoader.extract_goal_episode
    loader = MetricaLoader(str(metrica_dir))
    legacy_ep = loader.extract_goal_episode(event_index=1, pre_event_seconds=8.0, post_event_seconds=1.0)
    assert legacy_ep.period == 2
    assert legacy_ep.event_meta["start_frame"] == 90005
