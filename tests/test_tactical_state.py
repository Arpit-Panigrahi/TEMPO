"""
Phase 04 Verification Suite: Possession & Tactical State Engine (Gates T1–T5).

Tests:
- T1: Typed versioned contracts, config digest, explicit rule/heuristic labels & strict JSON.
- T2: Hand-labeled synthetic possession, causal hysteresis anti-flicker, contested duel,
      out-of-play, absent-ball abstention, and contiguous possession intervals.
- T3: Rule-based team structure/formation bands, pressing, rest defence (2+3), overload,
      and passing-lane + cover-shadow features (positive/negative, both attack directions).
- T4: Strict past-only prefix invariance under future tracking + future event mutations.
- T5: All 8 real Metrica Game 1 episodes API strict JSON, route errors, and no identity conflicts.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import numpy as np
import pytest
from fastapi.testclient import TestClient

from tempo.data.kinematics import KinematicsConfig, compute_kinematics
from tempo.data.metrica_adapter import METRICA_ADAPTER_VERSION
from tempo.data.world_state import (
    AttackDirection,
    EventReference,
    FeatureMode,
    MatchMetadata,
    MatchWorldState,
    ObservationStatus,
    PlayerRegistration,
    STATUS_TO_CODE,
    TeamSide,
    WorldStateProvenance,
)
from tempo.tactical import (
    TACTICAL_STATE_VERSION,
    TacticalStateConfig,
    TacticalStateEngine,
)


def _make_roster(match_id: str, team: TeamSide, n: int) -> tuple[PlayerRegistration, ...]:
    prefix = "Home" if team == TeamSide.HOME else "Away"
    return tuple(
        PlayerRegistration(
            player_id=f"{match_id}:{team.value}:Player{i + 1}",
            team=team,
            roster_index=i,
            source_player_label=f"{prefix}_{i + 1}",
            shirt_number=str(i + 1),
        )
        for i in range(n)
    )


def _build_synthetic_ws(
    *,
    match_id: str = "synth_tactical",
    T: int = 45,
    fps: float = 25.0,
    pitch_length: float = 105.0,
    pitch_width: float = 68.0,
    home_dir: AttackDirection = AttackDirection.LEFT_TO_RIGHT,
    away_dir: AttackDirection = AttackDirection.RIGHT_TO_LEFT,
    home_xy: np.ndarray,
    away_xy: np.ndarray,
    ball_xy: np.ndarray,
    ball_valid: np.ndarray,
    home_valid: np.ndarray | None = None,
    away_valid: np.ndarray | None = None,
    feature_mode: FeatureMode = FeatureMode.PAST_ONLY_CAUSAL,
) -> MatchWorldState:
    N_h = home_xy.shape[1]
    N_a = away_xy.shape[1]
    meta = MatchMetadata(
        match_id=match_id,
        source_provider="synthetic_tactical_test",
        is_synthetic=True,
        nominal_fps=fps,
        pitch_length_m=pitch_length,
        pitch_width_m=pitch_width,
        attack_directions={1: {TeamSide.HOME: home_dir, TeamSide.AWAY: away_dir}},
        home_roster=_make_roster(match_id, TeamSide.HOME, N_h),
        away_roster=_make_roster(match_id, TeamSide.AWAY, N_a),
    )
    periods = np.ones(T, dtype=np.int64)
    fids = np.arange(100, 100 + T, dtype=np.int64)
    times = np.arange(T, dtype=np.float64) / fps
    p_elapsed = times - times[0]
    dt = np.full(T, 1.0 / fps, dtype=np.float64)
    dt[0] = np.nan
    dt_valid = np.ones(T, dtype=bool)
    dt_valid[0] = False

    h_xm = home_valid if home_valid is not None else (np.isfinite(home_xy[..., 0]) & np.isfinite(home_xy[..., 1]))
    a_xm = away_valid if away_valid is not None else (np.isfinite(away_xy[..., 0]) & np.isfinite(away_xy[..., 1]))
    obs_code = STATUS_TO_CODE[ObservationStatus.OBSERVED]
    miss_code = STATUS_TO_CODE[ObservationStatus.MISSING]

    k_cfg = KinematicsConfig(mode=feature_mode)
    h_vel, h_vm, h_acc, h_am = compute_kinematics(home_xy, h_xm, periods, times, k_cfg)
    a_vel, a_vm, a_acc, a_am = compute_kinematics(away_xy, a_xm, periods, times, k_cfg)
    b_vel, b_vm, _, _ = compute_kinematics(ball_xy, ball_valid, periods, times, k_cfg)
    prov = WorldStateProvenance(
        adapter_version=METRICA_ADAPTER_VERSION,
        source_provider="synthetic_tactical_test",
        match_id=match_id,
        is_synthetic=True,
        feature_mode=feature_mode,
        kinematics_params={"mode": feature_mode.value},
    )
    return MatchWorldState(
        metadata=meta,
        provenance=prov,
        periods=periods,
        source_frame_ids=fids,
        source_timestamps_sec=times,
        period_elapsed_sec=p_elapsed,
        frame_durations_sec=dt,
        dt_valid=dt_valid,
        home_xy_m=home_xy,
        home_xy_valid=h_xm,
        home_status=np.where(h_xm, obs_code, miss_code).astype(np.uint8),
        away_xy_m=away_xy,
        away_xy_valid=a_xm,
        away_status=np.where(a_xm, obs_code, miss_code).astype(np.uint8),
        ball_xy_m=ball_xy,
        ball_xy_valid=ball_valid,
        ball_status=np.where(ball_valid, obs_code, miss_code).astype(np.uint8),
        home_vel_mps=h_vel,
        home_vel_valid=h_vm,
        away_vel_mps=a_vel,
        away_vel_valid=a_vm,
        ball_vel_mps=b_vel,
        ball_vel_valid=b_vm,
        home_accel_mps2=h_acc,
        home_accel_valid=h_am,
        away_accel_mps2=a_acc,
        away_accel_valid=a_am,
    )


def _base_442_home(T: int, L: float = 105.0, W: float = 68.0) -> np.ndarray:
    """GK + 4 defenders + 4 midfielders + 2 forwards (L->R)."""
    xy = np.zeros((T, 11, 2), dtype=float)
    base = [
        (6.0, W / 2),                          # GK
        (24.0, 10.0), (24.0, 26.0), (24.0, 42.0), (24.0, 58.0),  # 4 def
        (44.0, 12.0), (44.0, 28.0), (44.0, 40.0), (44.0, 56.0),  # 4 mid
        (68.0, 26.0), (68.0, 42.0),            # 2 fwd
    ]
    for i, (x, y) in enumerate(base):
        xy[:, i, 0] = x
        xy[:, i, 1] = y
    return xy


def _base_away(T: int, L: float = 105.0, W: float = 68.0) -> np.ndarray:
    xy = np.zeros((T, 11, 2), dtype=float)
    base = [
        (98.0, W / 2),
        (82.0, 12.0), (82.0, 28.0), (82.0, 40.0), (82.0, 56.0),
        (64.0, 14.0), (64.0, 28.0), (64.0, 40.0), (64.0, 54.0),
        (48.0, 26.0), (48.0, 42.0),
    ]
    for i, (x, y) in enumerate(base):
        xy[:, i, 0] = x
        xy[:, i, 1] = y
    return xy


def test_tactical_state_config_schema_and_provenance():
    c1 = TacticalStateConfig()
    c2 = TacticalStateConfig(control_radius_m=3.0)
    assert c1.model_version == TACTICAL_STATE_VERSION == "4.0.0"
    assert c1.config_digest() == TacticalStateConfig().config_digest()
    assert c1.config_digest() != c2.config_digest()

    ws = _build_synthetic_ws(
        T=6,
        home_xy=_base_442_home(6),
        away_xy=_base_away(6),
        ball_xy=np.tile([24.5, 26.0], (6, 1)),
        ball_valid=np.ones(6, dtype=bool),
        feature_mode=FeatureMode.PAST_ONLY_CAUSAL,
    )
    engine = TacticalStateEngine(config=c1)
    tl = engine.evaluate_world_state(ws)
    assert tl.schema_version == "4.0.0"
    assert tl.provenance["no_future_leakage_guaranteed"] is True
    assert tl.frames[0].possession.phase_confidence_label == "rule_based_candidate"
    assert tl.frames[0].pressing.model_label == "uncalibrated_heuristic"
    assert tl.frames[0].overload.model_label == "uncalibrated_heuristic"
    raw = tl.to_json_string()
    assert json.loads(raw)["schema_version"] == "4.0.0"


def test_hand_labeled_possession_hysteresis_contested_and_absent_ball():
    T = 46
    home_xy = _base_442_home(T)
    away_xy = _base_away(T)
    ball_xy = np.zeros((T, 2), dtype=float)
    ball_valid = np.ones(T, dtype=bool)

    # Seg 1 (0..9): Home player 1 (24.0, 26.0) holds ball cleanly -> HOME build_up
    ball_xy[0:10] = [24.6, 26.0]

    # Seg 2 (10..11): Brief 2-frame flicker (0.08s < 0.24s hysteresis) near Away_10 -> stays HOME (hysteresis_hold)
    away_xy[10:12, 9] = [50.0, 30.0]
    ball_xy[10:12] = [50.8, 30.0]

    # Seg 3 (12..25): Sustained Away takeaway from x=50 advancing to x=20 (Home half = Away final_third)
    away_xy[12:26, 9] = [50.0, 30.0]
    ball_xy[12:19] = [50.4, 30.0]     # transition_attack (~0.28s -> 0.56s after turnover)
    away_xy[19:26, 9] = [20.0, 30.0]  # Away attacks R->L so x=20m => 85m > 2*L/3 -> transition_attack (<4s)
    ball_xy[19:26] = [20.5, 30.0]

    # Seg 4 (26..34): Sustained contested duel (both within 1.5m & margin < 0.2m for >= 0.24s)
    home_xy[26:35, 6] = [52.0, 34.0]
    away_xy[26:35, 6] = [53.6, 34.0]
    ball_xy[26:35] = [52.8, 34.0]

    # Seg 5 (35..38): Out of play (x = -2.0m)
    ball_xy[35:39] = [-2.0, 34.0]

    # Seg 6 (39..42): Absent ball (NaN & invalid)
    ball_xy[39:43] = [np.nan, np.nan]
    ball_valid[39:43] = False

    # Seg 7 (43..45): Observed event override by Home PASS
    ball_xy[43:46] = [45.0, 28.0]
    ev_pass = EventReference(
        match_id="synth_poss",
        event_index=0,
        team=TeamSide.HOME,
        source_team_label="Home",
        event_type="PASS",
        subtype="PASS",
        period=1,
        start_frame_id=143,
        start_time_sec=43.0 / 25.0,
        actor_player_id="synth_poss:home:Player7",
    )

    ws = _build_synthetic_ws(
        match_id="synth_poss",
        T=T,
        home_xy=home_xy,
        away_xy=away_xy,
        ball_xy=ball_xy,
        ball_valid=ball_valid,
    )
    tl = TacticalStateEngine(config=TacticalStateConfig(switch_hysteresis_sec=0.24)).evaluate_world_state(
        ws, events=[ev_pass]
    )

    # Verify Segment 1: Home inferred build_up
    assert tl.frames[5].possession.possession_team == TeamSide.HOME
    assert tl.frames[5].possession.possession_status == "inferred"
    assert tl.frames[5].possession.home_phase == "build_up"
    assert tl.frames[5].possession.away_phase == "defensive_block"

    # Verify Segment 2: Hysteresis hold prevents 2-frame flip at frame 11
    assert tl.frames[11].possession.possession_team == TeamSide.HOME
    assert tl.frames[11].possession.evidence_source == "hysteresis_hold"

    # Verify Segment 3: Switch committed cleanly once dwell >= 0.24s (frame 12+0.24*25=18)
    assert tl.frames[19].possession.possession_team == TeamSide.AWAY
    assert tl.frames[19].possession.is_turnover_transition is True
    assert tl.frames[19].possession.away_phase == "transition_attack"
    assert tl.frames[19].possession.home_phase == "transition_defense"

    # Verify Segment 4: Contested duel after dwell >= 0.24s
    assert tl.frames[33].possession.possession_status == "contested"
    assert tl.frames[33].possession.possession_team is None
    assert tl.frames[33].possession.home_phase == "unknown"

    # Verify Segment 5: Out of play
    assert tl.frames[36].possession.ball_in_play_state == "out_of_play"
    assert tl.frames[36].possession.home_phase == "out_of_play"
    assert tl.frames[36].possession.possession_team is None

    # Verify Segment 6: Absent ball -> full abstention
    f_abs = tl.frames[40]
    assert f_abs.possession.ball_in_play_state == "unknown"
    assert f_abs.possession.possession_status == "unknown"
    assert f_abs.possession.possession_team is None
    assert f_abs.pressing.available is False and f_abs.rest_defence.available is False
    assert f_abs.overload.available is False and f_abs.passing.available is False

    # Verify Segment 7: Observed event
    assert tl.frames[43].possession.possession_team == TeamSide.HOME
    assert tl.frames[43].possession.possession_status == "observed_event"
    assert tl.frames[43].possession.source_event_index == 0

    # Contiguous intervals sum cleanly to T frames
    assert sum(iv.frame_count for iv in tl.intervals) == T


def test_structure_pressing_rest_defence_overload_and_both_directions():
    # Setup clean T=2 frame 100x64 pitch where Home attacks L->R and Away attacks R->L
    T = 2
    L, W = 100.0, 64.0
    home_xy = np.array([
        [
            [6.0, 32.0],                              # GK (deepest, excluded for line clustering)
            [35.0, 14.0], [35.0, 48.0],               # 2 deep rest defenders
            [50.0, 12.0], [50.0, 32.0], [50.0, 52.0], # 3 mid rest players (gap = 15m -> 2+3 rest defence!)
            [72.0, 16.0], [72.0, 28.0], [72.0, 40.0], # 3 forwards supporting ball (plus #9 carrier at [72, 30])
            [74.0, 30.0], [78.0, 22.0],               # ball carrier + advanced runner
        ]
    ] * T, dtype=float)
    # Away defenders: 1 presser near [74,30], 1 blocker in cover shadow of [78,22], rest scattered deeper
    away_xy = np.array([
        [
            [95.0, 32.0],
            [88.0, 12.0], [88.0, 24.0], [88.0, 44.0], [88.0, 56.0],
            [76.0, 26.0],                             # right between carrier [74,30] and [78,22] -> blocks + casts cover shadow
            [75.5, 31.2],                             # close presser (~1.9m) -> pressing_candidate=True
            [40.0, 12.0], [40.0, 52.0], [38.0, 30.0], [36.0, 44.0],
        ]
    ] * T, dtype=float)
    ball_xy = np.tile([74.2, 30.0], (T, 1))
    ball_valid = np.ones(T, dtype=bool)

    ws = _build_synthetic_ws(
        match_id="synth_tac_pos",
        T=T,
        pitch_length=L,
        pitch_width=W,
        home_dir=AttackDirection.LEFT_TO_RIGHT,
        away_dir=AttackDirection.RIGHT_TO_LEFT,
        home_xy=home_xy,
        away_xy=away_xy,
        ball_xy=ball_xy,
        ball_valid=ball_valid,
    )
    tl = TacticalStateEngine().evaluate_world_state(ws, include_ppcf=True)
    f0 = tl.frames[0]

    assert f0.possession.possession_team == TeamSide.HOME
    # Structure lines & formation bands
    assert f0.home_structure.formation_available is True
    assert f0.home_structure.candidate_formation_bands == "2-3-5"
    assert f0.home_structure.defensive_line_x_m < f0.home_structure.midfield_line_x_m < f0.home_structure.attacking_line_x_m
    # Pressing positive
    assert f0.pressing.available is True
    assert f0.pressing.pressing_candidate is True
    assert f0.pressing.nearest_presser_player_id == "synth_tac_pos:away:Player7"
    assert f0.pressing.defenders_within_3m >= 1
    # Rest defence "2+3" (2 at x=35, 3 at x=50 separated by 15m behind ball x=74.2)
    assert f0.rest_defence.available is True
    assert f0.rest_defence.structure_label == "2+3"
    assert f0.rest_defence.deep_cover_count == 2 and f0.rest_defence.mid_cover_count == 3
    # Local overload around ball [74.2, 30] (+-12 x +-10): 5 home forwards/mids vs 2 away pressers -> +3 overload
    assert f0.overload.available is True
    assert f0.overload.ball_zone_superiority >= 2
    assert f0.overload.overload_candidate is True
    assert f0.overload.ball_zone_control_share is not None and f0.overload.ball_zone_control_share > 0.5
    # Passing network & cover shadow
    assert f0.passing.available is True
    assert f0.passing.blocked_lane_count >= 1
    assert any(opt.in_cover_shadow for opt in f0.passing.top_options) or f0.passing.feasible_lane_count >= 1

    # Negative check: 180-deg reversed match where Away attacks L->R with sparse players & far defenders
    away_sparse_valid = np.ones((T, 11), dtype=bool)
    away_sparse_valid[:, 5:] = False  # only 5 valid players (<6 rest defence & <8 formation)
    ws_rev = _build_synthetic_ws(
        match_id="synth_tac_neg",
        T=T,
        pitch_length=L,
        pitch_width=W,
        home_dir=AttackDirection.RIGHT_TO_LEFT,
        away_dir=AttackDirection.LEFT_TO_RIGHT,
        home_xy=np.tile([15.0, 32.0], (T, 11, 1)),  # far defenders (~40m away)
        away_xy=home_xy,                            # Away uses same spatial pattern L->R!
        ball_xy=np.tile([50.4, 32.0], (T, 1)),      # held by valid Away_5 ([50, 32])
        ball_valid=ball_valid,
        away_valid=away_sparse_valid,
    )
    tl_rev = TacticalStateEngine().evaluate_world_state(ws_rev, include_ppcf=True)
    fr0 = tl_rev.frames[0]
    assert fr0.possession.possession_team == TeamSide.AWAY
    assert fr0.away_structure.formation_available is False  # < 8 outfielders
    assert fr0.rest_defence.available is False and fr0.rest_defence.status == "insufficient_players"
    assert fr0.pressing.available is True and fr0.pressing.pressing_candidate is False


def test_strict_past_only_prefix_invariance_including_future_events():
    T = 30
    home_xy_a = _base_442_home(T)
    away_xy_a = _base_away(T)
    ball_xy_a = np.tile([44.5, 28.0], (T, 1))
    ball_xy_a[20:] = [95.0, 34.0]
    ball_val = np.ones(T, dtype=bool)

    home_xy_b = home_xy_a.copy()
    away_xy_b = away_xy_a.copy()
    ball_xy_b = ball_xy_a.copy()
    # Mutate strictly after frame k=14
    home_xy_b[15:, 6] = [80.0, 10.0]
    away_xy_b[15:, :] = [60.0, 20.0]
    ball_xy_b[15:] = [-4.0, -4.0]  # out of bounds in future!

    ws_a = _build_synthetic_ws(match_id="pfx_a", T=T, home_xy=home_xy_a, away_xy=away_xy_a, ball_xy=ball_xy_a, ball_valid=ball_val)
    ws_b = _build_synthetic_ws(match_id="pfx_b", T=T, home_xy=home_xy_b, away_xy=away_xy_b, ball_xy=ball_xy_b, ball_valid=ball_val)

    ev_past_a = EventReference(
        match_id="pfx_a", event_index=0, team=TeamSide.HOME, event_type="PASS",
        period=1, start_frame_id=108, end_frame_id=118, start_time_sec=8 / 25.0,
    )
    ev_past_b = EventReference(
        match_id="pfx_b", event_index=0, team=TeamSide.HOME, event_type="PASS",
        period=1, start_frame_id=108, end_frame_id=126, start_time_sec=8 / 25.0,  # end_frame_id mutated in future!
    )
    ev_future_shot = EventReference(
        match_id="pfx_b", event_index=1, team=TeamSide.AWAY, event_type="SHOT",
        subtype="ON TARGET-GOAL", period=1, start_frame_id=117, start_time_sec=17 / 25.0,
    )

    eng = TacticalStateEngine()
    tl_a = eng.evaluate_world_state(ws_a, events=[ev_past_a], include_ppcf=True)
    tl_b = eng.evaluate_world_state(ws_b, events=[ev_past_b, ev_future_shot], include_ppcf=True)

    # Normalize match_id inside dumped dicts so frame 0..14 comparison verifies identical math/decisions
    for i in range(15):
        da = json.loads(tl_a.frames[i].model_dump_json().replace("pfx_a", "ID"))
        db = json.loads(tl_b.frames[i].model_dump_json().replace("pfx_b", "ID"))
        assert da == db, f"Future mutation leaked backward into frame {i}"


def test_real_metrica_tactical_state_api_routes_and_regression():
    metrica_dir = Path(__file__).resolve().parent.parent / "data" / "metrica"
    if not (metrica_dir / "Sample_Game_1_RawEventsData.csv").exists():
        pytest.skip("Real Metrica Game 1 files not present")

    from app.server import app

    client = TestClient(app)
    eps = client.get("/api/episodes").json()["episodes"]
    assert len(eps) == 8

    for item in eps:
        ep_id = item["id"]
        r_ep = client.get(f"/api/episode/{ep_id}")
        assert r_ep.status_code == 200
        ep_data = r_ep.json()
        assert ep_data["tactical_state_contract"]["schema_version"] == TACTICAL_STATE_VERSION
        assert ep_data["tactical_state_contract"]["default_feature_mode"] == "past_only_causal"

        r_tac = client.get(f"/api/tactical_state/{ep_id}")
        assert r_tac.status_code == 200
        tac = r_tac.json()
        json.dumps(tac, allow_nan=False)
        assert tac["schema_version"] == TACTICAL_STATE_VERSION
        assert tac["feature_mode"] == "past_only_causal"
        assert tac["provenance"]["no_future_leakage_guaranteed"] is True
        assert len(tac["frames"]) == ep_data["total_frames"]
        assert sum(iv["frame_count"] for iv in tac["intervals"]) == ep_data["total_frames"]

        # Single-frame query parity at threat_frame_idx
        t_idx = ep_data["threat_frame_idx"]
        r_one = client.get(f"/api/tactical_state/{ep_id}?frame_idx={t_idx}")
        assert r_one.status_code == 200
        one = r_one.json()
        assert one["frame"] == tac["frames"][t_idx]

    # Validation error paths
    assert client.get("/api/tactical_state/nonexistent_ep").status_code == 404
    assert client.get("/api/tactical_state/ep_07_goal_player10?frame_idx=99999").status_code == 400
    assert client.get("/api/tactical_state/ep_07_goal_player10?feature_mode=invalid_mode").status_code == 400
