"""
Typed Versioned Contracts for Phase 04 Possession & Tactical State Representation.

All prospective outputs stamp `schema_version = "4.0.0"`, `feature_mode`, `config_digest`,
and explicit confidence/unavailability labels (`rule_based_candidate`, `uncalibrated_heuristic`,
`observed_event`, `inferred`, `contested`, `unknown`). No calibrated probabilities or fabricated
player roles are emitted.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Literal, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field

from tempo.data.world_state import FeatureMode, FrameKey, TeamSide


TACTICAL_STATE_VERSION = "4.0.0"

PossessionStatus = Literal["observed_event", "inferred", "contested", "unknown"]
BallInPlayState = Literal["in_play", "out_of_play", "unknown"]
TeamPhaseLabel = Literal[
    "build_up",
    "progression",
    "final_third",
    "defensive_block",
    "transition_attack",
    "transition_defense",
    "out_of_play",
    "unknown",
]
BlockHeightLabel = Literal["high_block", "mid_block", "low_block", "unknown"]


class TacticalStateConfig(BaseModel):
    """Validated, frozen configuration governing causal possession & tactical state rules."""
    model_config = ConfigDict(frozen=True)

    model_version: str = TACTICAL_STATE_VERSION
    # Possession & ball thresholds
    control_radius_m: float = Field(default=2.5, gt=0.0)
    contested_radius_m: float = Field(default=3.2, gt=0.0)
    distance_tie_margin_m: float = Field(default=0.8, ge=0.0)
    arrival_tie_margin_sec: float = Field(default=0.25, ge=0.0)
    ball_high_speed_mps: float = Field(default=12.0, gt=0.0)
    event_carryover_sec: float = Field(default=1.0, ge=0.0)
    in_flight_carry_sec: float = Field(default=1.5, ge=0.0)
    switch_hysteresis_sec: float = Field(default=0.24, ge=0.0)
    transition_window_sec: float = Field(default=4.0, ge=0.0)
    oob_tolerance_m: float = Field(default=0.5, ge=0.0)
    # Spatial tactical thresholds
    press_distance_m: float = Field(default=4.0, gt=0.0)
    press_arrival_sec: float = Field(default=1.2, gt=0.0)
    rest_defence_min_lag_m: float = Field(default=6.0, ge=0.0)
    rest_defence_band_gap_m: float = Field(default=7.5, gt=0.0)
    overload_box_half_x_m: float = Field(default=12.0, gt=0.0)
    overload_box_half_y_m: float = Field(default=10.0, gt=0.0)
    min_formation_outfield_players: int = Field(default=8, ge=4)
    formation_band_gap_m: float = Field(default=6.5, gt=0.0)
    pass_speed_mps: float = Field(default=15.0, gt=0.0)
    max_pass_options: int = Field(default=5, ge=1)
    max_speed_mps: float = Field(default=5.5, gt=0.0)
    reaction_time_sec: float = Field(default=0.7, ge=0.0)

    def config_digest(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


class TeamStructureSnapshot(BaseModel):
    """Team geometry & candidate line structure in the team's own L->R attacking coordinates."""
    model_config = ConfigDict(frozen=True)

    team: TeamSide
    valid_count: int = Field(..., ge=0)
    centroid_m: Optional[Tuple[float, float]] = None
    width_m: Optional[float] = None
    depth_m: Optional[float] = None
    hull_area_m2: float = 0.0
    compactness: float = 0.0
    defensive_line_x_m: Optional[float] = None
    midfield_line_x_m: Optional[float] = None
    attacking_line_x_m: Optional[float] = None
    candidate_formation_bands: Optional[str] = None
    formation_available: bool = False
    formation_reason: Optional[str] = None
    deepest_gk_excluded: bool = False
    label_provenance: Literal["geometric_line_cluster_candidate"] = "geometric_line_cluster_candidate"


class PressingSnapshot(BaseModel):
    """Defensive pressure around ball / carrier using SpatialPrimitives target pressure."""
    model_config = ConfigDict(frozen=True)

    available: bool
    status: Literal["measured", "unavailable_ball", "unavailable_defenders", "unavailable_possession"]
    defending_team: Optional[TeamSide] = None
    nearest_presser_player_id: Optional[str] = None
    nearest_defender_dist_m: Optional[float] = None
    min_defender_arrival_sec: Optional[float] = None
    defenders_within_3m: int = 0
    defenders_within_5m: int = 0
    defenders_within_10m: int = 0
    pressure_index: Optional[float] = None
    pressing_candidate: Optional[bool] = None
    block_height: BlockHeightLabel = "unknown"
    model_label: Literal["uncalibrated_heuristic"] = "uncalibrated_heuristic"


class RestDefenceSnapshot(BaseModel):
    """Possessing team's defensive cover behind the ball under explicit sufficient-evidence rules."""
    model_config = ConfigDict(frozen=True)

    available: bool
    status: Literal[
        "measured",
        "unavailable_possession",
        "unavailable_ball",
        "insufficient_players",
        "ambiguous_bands",
    ]
    covered_team: Optional[TeamSide] = None
    rest_players_count: int = 0
    rest_player_ids: Tuple[str, ...] = Field(default_factory=tuple)
    deep_cover_count: Optional[int] = None
    mid_cover_count: Optional[int] = None
    structure_label: Optional[str] = None
    rest_depth_m: Optional[float] = None
    rest_width_m: Optional[float] = None
    reason: Optional[str] = None


class OverloadAndTransitionSnapshot(BaseModel):
    """Local ball-zone superiority, half-pitch balance & uncalibrated transition exposure."""
    model_config = ConfigDict(frozen=True)

    available: bool
    status: Literal["measured", "unavailable_possession", "unavailable_ball", "insufficient_players"]
    attacking_team: Optional[TeamSide] = None
    ball_zone_att_count: Optional[int] = None
    ball_zone_def_count: Optional[int] = None
    ball_zone_superiority: Optional[int] = None
    ball_zone_control_share: Optional[float] = None
    attacking_half_superiority: Optional[int] = None
    defenders_behind_ball_count: Optional[int] = None
    attackers_ahead_of_def_line_count: Optional[int] = None
    transition_exposure_index: Optional[float] = None
    overload_candidate: Optional[bool] = None
    model_label: Literal["uncalibrated_heuristic"] = "uncalibrated_heuristic"


class PassingOptionSummary(BaseModel):
    """Feasibility & cover-shadow check for one teammate passing lane."""
    model_config = ConfigDict(frozen=True)

    receiver_player_id: str
    receiver_distance_m: float
    corridor_status: Literal["feasible", "contested", "blocked", "unavailable"]
    min_interception_margin_sec: Optional[float] = None
    in_cover_shadow: Optional[bool] = None
    blocking_defender_player_id: Optional[str] = None


class PassingNetworkSnapshot(BaseModel):
    """Authoritative spatial passing-corridor & cover-shadow summary for resolved carrier."""
    model_config = ConfigDict(frozen=True)

    available: bool
    status: Literal[
        "measured",
        "unavailable_carrier",
        "unavailable_ball",
        "unavailable_possession",
        "no_valid_receivers",
    ]
    carrier_player_id: Optional[str] = None
    feasible_lane_count: int = 0
    contested_lane_count: int = 0
    blocked_lane_count: int = 0
    best_forward_margin_sec: Optional[float] = None
    top_options: Tuple[PassingOptionSummary, ...] = Field(default_factory=tuple)


class PossessionStateSnapshot(BaseModel):
    """Causal possession, ball-in-play, carrier ID, and rule-based team phases."""
    model_config = ConfigDict(frozen=True)

    possession_team: Optional[TeamSide] = None
    possession_status: PossessionStatus
    ball_in_play_state: BallInPlayState
    carrier_player_id: Optional[str] = None
    home_phase: TeamPhaseLabel
    away_phase: TeamPhaseLabel
    phase_confidence_label: Literal["rule_based_candidate"] = "rule_based_candidate"
    evidence_source: Literal[
        "source_event",
        "tracking_distance_arrival",
        "hysteresis_hold",
        "ball_out_of_play",
        "insufficient_evidence",
    ]
    source_event_index: Optional[int] = None
    nearest_home_player_id: Optional[str] = None
    nearest_home_dist_m: Optional[float] = None
    nearest_away_player_id: Optional[str] = None
    nearest_away_dist_m: Optional[float] = None
    interval_id: int = Field(..., ge=1)
    is_turnover_transition: bool = False


class PossessionInterval(BaseModel):
    """Contiguous frame/time interval sharing possession & team assignment."""
    model_config = ConfigDict(frozen=True)

    interval_id: int = Field(..., ge=1)
    period: int = Field(..., ge=1)
    start_frame_idx: int = Field(..., ge=0)
    end_frame_idx: int = Field(..., ge=0)
    start_source_frame_id: int = Field(..., ge=0)
    end_source_frame_id: int = Field(..., ge=0)
    start_time_sec: float
    end_time_sec: float
    duration_sec: float
    possession_team: Optional[TeamSide] = None
    possession_status: PossessionStatus
    ball_in_play_state: BallInPlayState
    dominant_phase_home: TeamPhaseLabel
    dominant_phase_away: TeamPhaseLabel
    frame_count: int = Field(..., ge=1)


class FrameTacticalState(BaseModel):
    """Complete typed per-frame tactical state snapshot."""
    model_config = ConfigDict(frozen=True)

    frame_key: FrameKey
    frame_idx: int = Field(..., ge=0)
    period: int = Field(..., ge=1)
    source_timestamp_sec: float
    period_elapsed_sec: float
    feature_mode: FeatureMode
    possession: PossessionStateSnapshot
    home_structure: TeamStructureSnapshot
    away_structure: TeamStructureSnapshot
    pressing: PressingSnapshot
    rest_defence: RestDefenceSnapshot
    overload: OverloadAndTransitionSnapshot
    passing: PassingNetworkSnapshot


class MatchTacticalStateTimeline(BaseModel):
    """Top-level temporal tactical state sequence with full strict-JSON serialization."""
    model_config = ConfigDict(frozen=True)

    schema_version: str = TACTICAL_STATE_VERSION
    match_id: str
    feature_mode: FeatureMode
    config: TacticalStateConfig
    provenance: Dict[str, Any] = Field(default_factory=dict)
    frames: Tuple[FrameTacticalState, ...]
    intervals: Tuple[PossessionInterval, ...]

    def to_json_dict(self) -> Dict[str, Any]:
        return self.model_dump(mode="json")

    def to_json_string(self) -> str:
        return json.dumps(self.to_json_dict(), allow_nan=False)
