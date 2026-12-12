"""
Backward-compatible Metrica Sports wrapper over the canonical Phase 02
ingestion (`MetricaCanonicalAdapter`) and kinematics (`tempo.data.kinematics`) pipeline.
Maintains one canonical parser/synchronizer so legacy callers and scripts share
the exact same aligned coordinates and validation rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional
import numpy as np

from tempo.data.world_state import (
    FeatureMode,
    TeamSide,
)
from tempo.data.kinematics import (
    KinematicsConfig,
    compute_kinematics,
    fill_neutral_velocities,
)
from tempo.data.metrica_adapter import (
    MetricaCanonicalAdapter,
    MetricaMatchConfig,
    anchor_event_to_world_state,
    metrica_sample_game1_directions,
)


PITCH_LENGTH = 105.0
PITCH_WIDTH = 68.0


@dataclass
class TacticalEpisode:
    """Represents an extracted, attacking-direction-normalized match sequence."""
    game_id: str
    period: int
    start_frame: int
    end_frame: int
    start_time_sec: float
    end_time_sec: float
    fps: float
    home_coords: np.ndarray
    home_vels: np.ndarray
    away_coords: np.ndarray
    away_vels: np.ndarray
    ball_coords: np.ndarray
    ball_vels: np.ndarray
    home_jerseys: List[str]
    away_jerseys: List[str]
    event_meta: Dict
    attacking_team: str


class MetricaLoader:
    """Compatibility wrapper delegating all ingestion to MetricaCanonicalAdapter."""

    def __init__(self, data_dir: str = "data/metrica", config: Optional[MetricaMatchConfig] = None):
        self.data_dir = Path(data_dir)
        self.adapter = MetricaCanonicalAdapter(data_dir=self.data_dir, config=config)

    def load_events(self, filename: str = "Sample_Game_1_RawEventsData.csv") -> List[Dict]:
        """Loads and parses Metrica synchronized match events via the canonical adapter."""
        cfg = self.adapter.config
        if filename != cfg.events_file:
            temp_adapter = MetricaCanonicalAdapter(
                self.data_dir,
                cfg.model_copy(update={"events_file": filename}),
            )
            refs = temp_adapter.load_events()
        else:
            refs = self.adapter.load_events()

        events: List[Dict] = []
        for ev in refs:
            events.append({
                "team": ev.source_team_label,
                "type": ev.event_type,
                "subtype": ev.subtype,
                "period": ev.period,
                "start_frame": ev.start_frame_id if ev.start_frame_id is not None else 0,
                "start_time": ev.start_time_sec if ev.start_time_sec is not None else 0.0,
                "end_frame": ev.end_frame_id if ev.end_frame_id is not None else 0,
                "end_time": ev.end_time_sec if ev.end_time_sec is not None else 0.0,
                "from_player": ev.actor_label,
                "to_player": ev.target_label,
                "start_x": (ev.start_xy_m[0] / self.adapter.config.pitch_length_m) if ev.start_xy_m else None,
                "start_y": (1.0 - ev.start_xy_m[1] / self.adapter.config.pitch_width_m) if ev.start_xy_m else None,
                "end_x": (ev.end_xy_m[0] / self.adapter.config.pitch_length_m) if ev.end_xy_m else None,
                "end_y": (1.0 - ev.end_xy_m[1] / self.adapter.config.pitch_width_m) if ev.end_xy_m else None,
            })
        return events

    def load_tracking(
        self,
        home_file: str = "Sample_Game_1_RawTrackingData_Home_Team.csv",
        away_file: str = "Sample_Game_1_RawTrackingData_Away_Team.csv",
        frame_start: Optional[int] = None,
        frame_end: Optional[int] = None,
        period: Optional[int] = None,
    ) -> Dict:
        """
        Parses and key-joins Metrica Home and Away tracking CSVs via the canonical adapter.
        Coordinates are in canonical lower-left FIFA meters: [0, 105] x [0, 68].
        """
        cfg = self.adapter.config
        if home_file != cfg.home_file or away_file != cfg.away_file:
            adapter = MetricaCanonicalAdapter(
                self.data_dir,
                cfg.model_copy(update={"home_file": home_file, "away_file": away_file}),
            )
        else:
            adapter = self.adapter

        ws = adapter.load_world_state(
            frame_start=frame_start,
            frame_end=frame_end,
            period=period,
            kinematics=KinematicsConfig(mode=FeatureMode.NONE),
        )
        return {
            "world_state": ws,
            "frames": ws.source_frame_ids.copy(),
            "times": ws.source_timestamps_sec.copy(),
            "periods": ws.periods.copy(),
            "home_coords": ws.home_xy_m.copy(),
            "home_jerseys": [p.shirt_number or p.source_player_label for p in ws.metadata.home_roster],
            "away_coords": ws.away_xy_m.copy(),
            "away_jerseys": [p.shirt_number or p.source_player_label for p in ws.metadata.away_roster],
            "ball_coords": ws.ball_xy_m.copy(),
        }

    @staticmethod
    def compute_velocities(
        coords: np.ndarray,
        fps: float = 25.0,
        max_speed: float = 11.5,
        mode: FeatureMode = FeatureMode.RETROSPECTIVE_CENTERED,
    ) -> np.ndarray:
        """
        Compatibility velocity helper delegating to `tempo.data.kinematics.compute_kinematics`
        and returning explicit neutral `0.0` filled finite velocities for legacy callers.
        Defaults to descriptive `FeatureMode.RETROSPECTIVE_CENTERED`; pass
        `FeatureMode.PAST_ONLY_CAUSAL` for strictly causal derivatives.
        """
        arr = np.asarray(coords, dtype=float)
        if arr.ndim not in (2, 3) or arr.shape[0] <= 1 or fps <= 0:
            return np.zeros_like(arr, dtype=float)
        if arr.ndim == 3 and arr.shape[1] == 0:
            return np.zeros_like(arr, dtype=float)

        T = arr.shape[0]
        xy_valid = np.isfinite(arr[..., 0]) & np.isfinite(arr[..., 1])
        periods = np.ones(T, dtype=np.int64)
        timestamps = np.arange(T, dtype=float) / float(fps)
        cfg = KinematicsConfig(mode=mode, max_speed_mps=max_speed)
        vels, vel_valid, _, _ = compute_kinematics(arr, xy_valid, periods, timestamps, cfg)
        filled, _ = fill_neutral_velocities(vels, vel_valid, fallback=0.0)
        return filled

    def extract_goal_episode(
        self,
        event_index: int = 1,
        pre_event_seconds: float = 10.0,
        post_event_seconds: float = 1.0,
        fps: float = 25.0,
        normalize_attack_direction: bool = True,
        feature_mode: FeatureMode = FeatureMode.RETROSPECTIVE_CENTERED,
    ) -> TacticalEpisode:
        """
        Extracts a tactical episode via MetricaCanonicalAdapter using exact source
        event anchoring and non-mutating direction normalization.
        """
        refs = self.adapter.load_events()
        goal_refs = [e for e in refs if "GOAL" in (e.subtype or "") and e.event_type == "SHOT"]
        if not goal_refs:
            raise ValueError("No goal events found in events dataset.")

        sel_ref = goal_refs[min(event_index, len(goal_refs) - 1)]
        target_frame = sel_ref.start_frame_id
        if target_frame is None:
            raise ValueError("Selected goal event has no start_frame_id.")
        period = sel_ref.period
        attacking_team = sel_ref.source_team_label or ("Home" if sel_ref.team == TeamSide.HOME else "Away")

        frame_start = max(1, target_frame - int(pre_event_seconds * fps))
        frame_end = target_frame + int(post_event_seconds * fps)

        ws = self.adapter.load_world_state(
            frame_start=frame_start,
            frame_end=frame_end,
            period=period,
            kinematics=KinematicsConfig(mode=feature_mode, max_speed_mps=11.5),
        )
        anchor = anchor_event_to_world_state(ws, sel_ref)
        if anchor.aligned_frame_index is None:
            raise ValueError(f"Could not anchor event {sel_ref.event_index} frame {target_frame}: {anchor.reason}")

        att_side = sel_ref.team or (TeamSide.HOME if attacking_team.lower() == "home" else TeamSide.AWAY)
        if normalize_attack_direction:
            norm = ws.normalize_attack_direction(att_side, period=period)
            h_coords, a_coords, b_coords = norm.home_xy_m.copy(), norm.away_xy_m.copy(), norm.ball_xy_m.copy()
            h_vels_raw, a_vels_raw, b_vels_raw = norm.home_vel_mps, norm.away_vel_mps, norm.ball_vel_mps
        else:
            h_coords, a_coords, b_coords = ws.home_xy_m.copy(), ws.away_xy_m.copy(), ws.ball_xy_m.copy()
            h_vels_raw, a_vels_raw, b_vels_raw = ws.home_vel_mps, ws.away_vel_mps, ws.ball_vel_mps

        h_vels, _ = fill_neutral_velocities(h_vels_raw, ws.home_vel_valid, fallback=0.0)
        a_vels, _ = fill_neutral_velocities(a_vels_raw, ws.away_vel_valid, fallback=0.0)
        b_vels, _ = fill_neutral_velocities(b_vels_raw, ws.ball_vel_valid, fallback=0.0)

        ev_meta = {
            "team": attacking_team,
            "type": sel_ref.event_type,
            "subtype": sel_ref.subtype,
            "period": sel_ref.period,
            "start_frame": target_frame,
            "start_time": sel_ref.start_time_sec or 0.0,
            "end_frame": sel_ref.end_frame_id or 0,
            "end_time": sel_ref.end_time_sec or 0.0,
            "from_player": sel_ref.actor_label,
            "to_player": sel_ref.target_label,
        }

        return TacticalEpisode(
            game_id=ws.match_id,
            period=period,
            start_frame=int(ws.source_frame_ids[0]),
            end_frame=int(ws.source_frame_ids[-1]),
            start_time_sec=float(ws.source_timestamps_sec[0]),
            end_time_sec=float(ws.source_timestamps_sec[-1]),
            fps=float(ws.metadata.nominal_fps or fps),
            home_coords=h_coords,
            home_vels=h_vels,
            away_coords=a_coords,
            away_vels=a_vels,
            ball_coords=b_coords,
            ball_vels=b_vels,
            home_jerseys=[p.shirt_number or p.source_player_label for p in ws.metadata.home_roster],
            away_jerseys=[p.shirt_number or p.source_player_label for p in ws.metadata.away_roster],
            event_meta=ev_meta,
            attacking_team=attacking_team,
        )
