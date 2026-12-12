"""
TEMPO Canonical Football World State Contract (Phase 02).

Defines a single, versioned, dataset-independent representation of observed football
match state anchored by (match_id, period, source_frame_id), with:
- Immutable match-fixed canonical coordinates (origin lower-left, meters/seconds)
- Explicit reversible attacking-direction-normalized projection (positions & velocities)
- Scoped player identity separate from jersey labels and array indices
- Explicit XY/velocity observation validity and missingness status masks
- Strict NaN/Inf-free JSON boundary serialization
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import json
from typing import Any, Dict, List, Literal, Optional, Tuple
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator


WORLD_STATE_SCHEMA_VERSION = "2.0.0"


class ObservationStatus(str, Enum):
    MISSING = "missing"
    OBSERVED = "observed"
    IMPUTED = "imputed"


STATUS_CODE_MAP = {
    0: ObservationStatus.MISSING.value,
    1: ObservationStatus.OBSERVED.value,
    2: ObservationStatus.IMPUTED.value,
}
STATUS_TO_CODE = {
    ObservationStatus.MISSING: 0,
    ObservationStatus.OBSERVED: 1,
    ObservationStatus.IMPUTED: 2,
}


class FeatureMode(str, Enum):
    NONE = "none"
    PAST_ONLY_CAUSAL = "past_only_causal"
    RETROSPECTIVE_CENTERED = "retrospective_centered"


class AttackDirection(str, Enum):
    LEFT_TO_RIGHT = "left_to_right"   # Attacking towards x = pitch_length_m
    RIGHT_TO_LEFT = "right_to_left"   # Attacking towards x = 0
    UNKNOWN = "unknown"


class TeamSide(str, Enum):
    HOME = "home"
    AWAY = "away"


class FrameKey(BaseModel):
    """Unique immutable frame address within a match."""
    model_config = ConfigDict(frozen=True)

    match_id: str = Field(..., min_length=1)
    period: int = Field(..., ge=1)
    source_frame_id: int = Field(..., ge=0)


class CoordinateConvention(BaseModel):
    """Documents canonical pitch geometry and transform from provider coordinates."""
    model_config = ConfigDict(frozen=True)

    origin: Literal["lower_left"] = "lower_left"
    x_axis: str = "left_to_right_touchline_to_goal"
    y_axis: str = "bottom_to_top_touchline"
    units_position: Literal["m"] = "m"
    units_time: Literal["s"] = "s"
    units_velocity: Literal["m/s"] = "m/s"
    units_acceleration: Literal["m/s^2"] = "m/s^2"
    source_origin: str = "metrica_top_left_normalized"
    source_handedness_transform: str = "x_m = x_raw * pitch_length_m; y_m = (1.0 - y_raw) * pitch_width_m"


class PlayerRegistration(BaseModel):
    """Match-scoped player identity decoupled from raw tracking array indices."""
    model_config = ConfigDict(frozen=True)

    player_id: str = Field(..., min_length=1)
    team: TeamSide
    roster_index: int = Field(..., ge=0)
    source_player_label: str = Field(..., min_length=1)
    shirt_number: Optional[str] = None
    identity_scope: str = "match_scoped_jersey_label"
    tactical_role: Optional[str] = None  # Reserved for Phase 04; None unless source declares


class MatchMetadata(BaseModel):
    """Validated metadata contract for a match dataset."""
    model_config = ConfigDict(frozen=True)

    schema_version: str = WORLD_STATE_SCHEMA_VERSION
    match_id: str = Field(..., min_length=1)
    source_provider: str = Field(..., min_length=1)
    is_synthetic: bool = False
    home_team_name: str = "Home"
    away_team_name: str = "Away"
    nominal_fps: Optional[float] = Field(default=None, gt=0.0)
    pitch_length_m: float = Field(default=105.0, gt=0.0)
    pitch_width_m: float = Field(default=68.0, gt=0.0)
    coordinate_convention: CoordinateConvention = Field(default_factory=CoordinateConvention)
    # period -> {"home": AttackDirection, "away": AttackDirection}
    attack_directions: Dict[int, Dict[TeamSide, AttackDirection]] = Field(default_factory=dict)
    home_roster: Tuple[PlayerRegistration, ...] = Field(default_factory=tuple)
    away_roster: Tuple[PlayerRegistration, ...] = Field(default_factory=tuple)

    @model_validator(mode="after")
    def _validate_unique_identities(self) -> "MatchMetadata":
        seen_ids: set[str] = set()
        for side, roster in ((TeamSide.HOME, self.home_roster), (TeamSide.AWAY, self.away_roster)):
            seen_labels: set[str] = set()
            for idx, reg in enumerate(roster):
                if reg.team != side:
                    raise ValueError(f"Roster team mismatch for {reg.player_id}: expected {side}, got {reg.team}")
                if reg.roster_index != idx:
                    raise ValueError(f"Roster index mismatch for {reg.player_id}: expected {idx}, got {reg.roster_index}")
                if reg.player_id in seen_ids:
                    raise ValueError(f"Duplicate canonical player_id detected: {reg.player_id}")
                seen_ids.add(reg.player_id)
                if reg.source_player_label in seen_labels:
                    raise ValueError(f"Duplicate source player label '{reg.source_player_label}' on {side.value}")
                seen_labels.add(reg.source_player_label)
        return self


class EventReference(BaseModel):
    """Canonical representation of an annotated match event anchored by source frames."""
    model_config = ConfigDict(frozen=True)

    match_id: str = Field(..., min_length=1)
    event_index: int = Field(..., ge=0)
    team: Optional[TeamSide] = None
    source_team_label: str = ""
    event_type: str = ""
    subtype: str = ""
    period: int = Field(..., ge=1)
    start_frame_id: Optional[int] = Field(default=None, ge=0)
    end_frame_id: Optional[int] = Field(default=None, ge=0)
    start_time_sec: Optional[float] = None
    end_time_sec: Optional[float] = None
    actor_player_id: Optional[str] = None
    actor_label: str = ""
    target_player_id: Optional[str] = None
    target_label: str = ""
    start_xy_m: Optional[Tuple[float, float]] = None
    end_xy_m: Optional[Tuple[float, float]] = None


class EventAnchor(BaseModel):
    """Explicit result of resolving an event's source_frame_id into an aligned window."""
    model_config = ConfigDict(frozen=True)

    match_id: str
    event_index: int
    period: int
    requested_source_frame_id: Optional[int]
    anchor_status: Literal["exact", "nearest_within_tolerance", "missing", "out_of_window"]
    aligned_frame_index: Optional[int] = None
    matched_source_frame_id: Optional[int] = None
    frame_delta: Optional[int] = None
    reason: Optional[str] = None


class PlayerObservation(BaseModel):
    """Single-frame view of a single player (created on demand, never pre-allocated in bulk)."""
    model_config = ConfigDict(frozen=True)

    player_id: str
    team: TeamSide
    shirt_number: Optional[str] = None
    x_m: Optional[float] = None
    y_m: Optional[float] = None
    xy_valid: bool = False
    status: ObservationStatus = ObservationStatus.MISSING
    vx_mps: Optional[float] = None
    vy_mps: Optional[float] = None
    vel_valid: bool = False
    ax_mps2: Optional[float] = None
    ay_mps2: Optional[float] = None
    accel_valid: bool = False
    tactical_role: Optional[str] = None


class BallObservation(BaseModel):
    """Single-frame view of the ball."""
    model_config = ConfigDict(frozen=True)

    x_m: Optional[float] = None
    y_m: Optional[float] = None
    xy_valid: bool = False
    status: ObservationStatus = ObservationStatus.MISSING
    vx_mps: Optional[float] = None
    vy_mps: Optional[float] = None
    vel_valid: bool = False
    carrier_player_id: Optional[str] = None  # Unknown / None unless explicitly declared


class WorldStateFrame(BaseModel):
    """Immutable single-frame canonical snapshot view."""
    model_config = ConfigDict(frozen=True)

    frame_key: FrameKey
    frame_index: int = Field(..., ge=0)
    source_timestamp_sec: float
    period_elapsed_sec: float
    frame_duration_sec: Optional[float] = None
    feature_mode: FeatureMode
    possession_team: Optional[TeamSide] = None  # Unknown unless explicitly observed
    home_players: Tuple[PlayerObservation, ...]
    away_players: Tuple[PlayerObservation, ...]
    ball: BallObservation


class WorldStateProvenance(BaseModel):
    """Audit and reproducibility provenance attached to every MatchWorldState."""
    model_config = ConfigDict(frozen=True)

    schema_version: str = WORLD_STATE_SCHEMA_VERSION
    adapter_version: str
    source_provider: str
    match_id: str
    is_synthetic: bool
    input_files: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    clock_convention: str = "source_match_clock_sec_and_per_period_elapsed_sec"
    feature_mode: FeatureMode = FeatureMode.NONE
    kinematics_params: Dict[str, Any] = Field(default_factory=dict)
    sync_diagnostics: Dict[str, Any] = Field(default_factory=dict)


def _freeze_array(arr: np.ndarray, dtype) -> np.ndarray:
    copy = np.array(arr, dtype=dtype, copy=True)
    copy.setflags(write=False)
    return copy


def _finite_pair(x: float, y: float) -> bool:
    return bool(np.isfinite(x) and np.isfinite(y))


@dataclass(frozen=True)
class DirectionTransform:
    """Explicit affine transform descriptor for attacking-direction normalization."""

    attacking_team: TeamSide
    period: int
    source_direction: AttackDirection
    flip_180_applied: bool
    pitch_length_m: float
    pitch_width_m: float

    def transform_xy(self, xy: np.ndarray) -> np.ndarray:
        """Maps canonical match-fixed positions (..., 2) into attacking L->R coordinates."""
        arr = np.asarray(xy, dtype=float)
        if not self.flip_180_applied:
            return arr.copy()
        out = arr.copy()
        out[..., 0] = self.pitch_length_m - out[..., 0]
        out[..., 1] = self.pitch_width_m - out[..., 1]
        return out

    def inverse_transform_xy(self, xy: np.ndarray) -> np.ndarray:
        """Exact inverse mapping back to canonical match-fixed coordinates."""
        return self.transform_xy(xy)  # 180-deg rotation about (L/2, W/2) is an involution

    def transform_vectors(self, vec: np.ndarray) -> np.ndarray:
        """Maps velocities/accelerations (..., 2) via linear rotation without translation."""
        arr = np.asarray(vec, dtype=float)
        if not self.flip_180_applied:
            return arr.copy()
        return -arr.copy()

    def inverse_transform_vectors(self, vec: np.ndarray) -> np.ndarray:
        """Exact inverse mapping for velocity/acceleration vectors."""
        return self.transform_vectors(vec)


@dataclass(frozen=True)
class NormalizedDirectionView:
    """Read-only attacking L->R view derived from an immutable MatchWorldState."""

    world_state: "MatchWorldState"
    transform: DirectionTransform
    home_xy_m: np.ndarray
    away_xy_m: np.ndarray
    ball_xy_m: np.ndarray
    home_vel_mps: np.ndarray
    away_vel_mps: np.ndarray
    ball_vel_mps: np.ndarray


class MatchWorldState:
    """
    Canonical, immutable multi-frame match representation stored in match-fixed
    lower-left meter coordinates with explicit validity masks and provenance.
    """

    def __init__(
        self,
        metadata: MatchMetadata,
        provenance: WorldStateProvenance,
        periods: np.ndarray,
        source_frame_ids: np.ndarray,
        source_timestamps_sec: np.ndarray,
        period_elapsed_sec: np.ndarray,
        frame_durations_sec: np.ndarray,
        dt_valid: np.ndarray,
        home_xy_m: np.ndarray,
        home_xy_valid: np.ndarray,
        home_status: np.ndarray,
        away_xy_m: np.ndarray,
        away_xy_valid: np.ndarray,
        away_status: np.ndarray,
        ball_xy_m: np.ndarray,
        ball_xy_valid: np.ndarray,
        ball_status: np.ndarray,
        home_vel_mps: Optional[np.ndarray] = None,
        home_vel_valid: Optional[np.ndarray] = None,
        away_vel_mps: Optional[np.ndarray] = None,
        away_vel_valid: Optional[np.ndarray] = None,
        ball_vel_mps: Optional[np.ndarray] = None,
        ball_vel_valid: Optional[np.ndarray] = None,
        home_accel_mps2: Optional[np.ndarray] = None,
        home_accel_valid: Optional[np.ndarray] = None,
        away_accel_mps2: Optional[np.ndarray] = None,
        away_accel_valid: Optional[np.ndarray] = None,
    ):
        T = int(len(source_frame_ids))
        N_h = len(metadata.home_roster)
        N_a = len(metadata.away_roster)

        self.metadata = metadata
        self.provenance = provenance

        self.periods = _freeze_array(periods, np.int64)
        self.source_frame_ids = _freeze_array(source_frame_ids, np.int64)
        self.source_timestamps_sec = _freeze_array(source_timestamps_sec, np.float64)
        self.period_elapsed_sec = _freeze_array(period_elapsed_sec, np.float64)
        self.frame_durations_sec = _freeze_array(frame_durations_sec, np.float64)
        self.dt_valid = _freeze_array(dt_valid, bool)

        self.home_xy_m = _freeze_array(home_xy_m, np.float64)
        self.home_xy_valid = _freeze_array(home_xy_valid, bool)
        self.home_status = _freeze_array(home_status, np.uint8)

        self.away_xy_m = _freeze_array(away_xy_m, np.float64)
        self.away_xy_valid = _freeze_array(away_xy_valid, bool)
        self.away_status = _freeze_array(away_status, np.uint8)

        self.ball_xy_m = _freeze_array(ball_xy_m, np.float64)
        self.ball_xy_valid = _freeze_array(ball_xy_valid, bool)
        self.ball_status = _freeze_array(ball_status, np.uint8)

        self.home_vel_mps = _freeze_array(
            home_vel_mps if home_vel_mps is not None else np.full((T, N_h, 2), np.nan), np.float64
        )
        self.home_vel_valid = _freeze_array(
            home_vel_valid if home_vel_valid is not None else np.zeros((T, N_h), dtype=bool), bool
        )
        self.away_vel_mps = _freeze_array(
            away_vel_mps if away_vel_mps is not None else np.full((T, N_a, 2), np.nan), np.float64
        )
        self.away_vel_valid = _freeze_array(
            away_vel_valid if away_vel_valid is not None else np.zeros((T, N_a), dtype=bool), bool
        )
        self.ball_vel_mps = _freeze_array(
            ball_vel_mps if ball_vel_mps is not None else np.full((T, 2), np.nan), np.float64
        )
        self.ball_vel_valid = _freeze_array(
            ball_vel_valid if ball_vel_valid is not None else np.zeros((T,), dtype=bool), bool
        )
        self.home_accel_mps2 = _freeze_array(
            home_accel_mps2 if home_accel_mps2 is not None else np.full((T, N_h, 2), np.nan), np.float64
        )
        self.home_accel_valid = _freeze_array(
            home_accel_valid if home_accel_valid is not None else np.zeros((T, N_h), dtype=bool), bool
        )
        self.away_accel_mps2 = _freeze_array(
            away_accel_mps2 if away_accel_mps2 is not None else np.full((T, N_a, 2), np.nan), np.float64
        )
        self.away_accel_valid = _freeze_array(
            away_accel_valid if away_accel_valid is not None else np.zeros((T, N_a), dtype=bool), bool
        )

        # Build fast O(1) lookup index from (period, source_frame_id) -> aligned index
        self._key_to_idx: Dict[Tuple[int, int], int] = {}
        self._validate_invariants(T, N_h, N_a)

    def _validate_invariants(self, T: int, N_h: int, N_a: int) -> None:
        assert self.periods.shape == (T,), "periods shape mismatch"
        assert self.source_frame_ids.shape == (T,), "source_frame_ids shape mismatch"
        assert self.source_timestamps_sec.shape == (T,), "source_timestamps_sec shape mismatch"
        assert self.period_elapsed_sec.shape == (T,), "period_elapsed_sec shape mismatch"
        assert self.frame_durations_sec.shape == (T,), "frame_durations_sec shape mismatch"
        assert self.dt_valid.shape == (T,), "dt_valid shape mismatch"

        assert self.home_xy_m.shape == (T, N_h, 2), "home_xy_m shape mismatch"
        assert self.home_xy_valid.shape == (T, N_h), "home_xy_valid shape mismatch"
        assert self.home_status.shape == (T, N_h), "home_status shape mismatch"
        assert self.away_xy_m.shape == (T, N_a, 2), "away_xy_m shape mismatch"
        assert self.away_xy_valid.shape == (T, N_a), "away_xy_valid shape mismatch"
        assert self.away_status.shape == (T, N_a), "away_status shape mismatch"
        assert self.ball_xy_m.shape == (T, 2), "ball_xy_m shape mismatch"
        assert self.ball_xy_valid.shape == (T,), "ball_xy_valid shape mismatch"
        assert self.ball_status.shape == (T,), "ball_status shape mismatch"

        assert self.home_vel_mps.shape == (T, N_h, 2), "home_vel_mps shape mismatch"
        assert self.home_vel_valid.shape == (T, N_h), "home_vel_valid shape mismatch"
        assert self.away_vel_mps.shape == (T, N_a, 2), "away_vel_mps shape mismatch"
        assert self.away_vel_valid.shape == (T, N_a), "away_vel_valid shape mismatch"
        assert self.ball_vel_mps.shape == (T, 2), "ball_vel_mps shape mismatch"
        assert self.ball_vel_valid.shape == (T,), "ball_vel_valid shape mismatch"

        if T > 0:
            if not np.all(np.isfinite(self.source_timestamps_sec)):
                raise ValueError("source_timestamps_sec must be strictly finite.")
            if not np.all(np.isfinite(self.period_elapsed_sec)):
                raise ValueError("period_elapsed_sec must be strictly finite.")

        for idx in range(T):
            p = int(self.periods[idx])
            fid = int(self.source_frame_ids[idx])
            if p < 1 or fid < 0:
                raise ValueError(f"Invalid frame key ({p}, {fid}) at index {idx}.")
            key = (p, fid)
            if key in self._key_to_idx:
                raise ValueError(f"Duplicate frame key {key} in MatchWorldState.")
            self._key_to_idx[key] = idx
            if idx > 0:
                prev_p = int(self.periods[idx - 1])
                if p < prev_p:
                    raise ValueError(f"Non-monotone periods at index {idx}: {prev_p} -> {p}.")
                if p == prev_p:
                    if int(fid) <= int(self.source_frame_ids[idx - 1]):
                        raise ValueError(
                            f"Non-increasing source_frame_id in period {p}: "
                            f"{self.source_frame_ids[idx - 1]} -> {fid}."
                        )
                    if float(self.source_timestamps_sec[idx]) <= float(self.source_timestamps_sec[idx - 1]):
                        raise ValueError(
                            f"Non-increasing timestamps in period {p} at frame {fid}: "
                            f"{self.source_timestamps_sec[idx - 1]} -> {self.source_timestamps_sec[idx]}."
                        )

        # Every slot marked valid MUST hold strictly finite numbers; invalid slots must NOT mask finite failures silently
        for name, vals, valid in (
            ("home_xy", self.home_xy_m, self.home_xy_valid),
            ("away_xy", self.away_xy_m, self.away_xy_valid),
            ("ball_xy", self.ball_xy_m, self.ball_xy_valid),
            ("home_vel", self.home_vel_mps, self.home_vel_valid),
            ("away_vel", self.away_vel_mps, self.away_vel_valid),
            ("ball_vel", self.ball_vel_mps, self.ball_vel_valid),
        ):
            if np.any(valid):
                finite_mask = np.isfinite(vals[..., 0]) & np.isfinite(vals[..., 1])
                if not np.all(finite_mask[valid]):
                    raise ValueError(f"{name} has valid=True entries containing NaN or Inf.")

    @property
    def num_frames(self) -> int:
        return int(len(self.source_frame_ids))

    @property
    def match_id(self) -> str:
        return self.metadata.match_id

    def index_of_key(self, period: int, source_frame_id: int) -> Optional[int]:
        return self._key_to_idx.get((int(period), int(source_frame_id)))

    def get_frame(self, index: int) -> WorldStateFrame:
        if index < 0 or index >= self.num_frames:
            raise IndexError(f"Frame index {index} out of bounds [0, {self.num_frames}).")
        fk = FrameKey(
            match_id=self.match_id,
            period=int(self.periods[index]),
            source_frame_id=int(self.source_frame_ids[index]),
        )
        home_obs = tuple(
            self._build_player_obs(
                reg,
                self.home_xy_m[index, i],
                bool(self.home_xy_valid[index, i]),
                int(self.home_status[index, i]),
                self.home_vel_mps[index, i],
                bool(self.home_vel_valid[index, i]),
                self.home_accel_mps2[index, i],
                bool(self.home_accel_valid[index, i]),
            )
            for i, reg in enumerate(self.metadata.home_roster)
        )
        away_obs = tuple(
            self._build_player_obs(
                reg,
                self.away_xy_m[index, i],
                bool(self.away_xy_valid[index, i]),
                int(self.away_status[index, i]),
                self.away_vel_mps[index, i],
                bool(self.away_vel_valid[index, i]),
                self.away_accel_mps2[index, i],
                bool(self.away_accel_valid[index, i]),
            )
            for i, reg in enumerate(self.metadata.away_roster)
        )
        b_valid = bool(self.ball_xy_valid[index])
        bv_valid = bool(self.ball_vel_valid[index])
        b_obs = BallObservation(
            x_m=float(self.ball_xy_m[index, 0]) if b_valid else None,
            y_m=float(self.ball_xy_m[index, 1]) if b_valid else None,
            xy_valid=b_valid,
            status=ObservationStatus(STATUS_CODE_MAP.get(int(self.ball_status[index]), "missing")),
            vx_mps=float(self.ball_vel_mps[index, 0]) if bv_valid else None,
            vy_mps=float(self.ball_vel_mps[index, 1]) if bv_valid else None,
            vel_valid=bv_valid,
            carrier_player_id=None,
        )
        dt_val = float(self.frame_durations_sec[index]) if bool(self.dt_valid[index]) else None
        return WorldStateFrame(
            frame_key=fk,
            frame_index=index,
            source_timestamp_sec=float(self.source_timestamps_sec[index]),
            period_elapsed_sec=float(self.period_elapsed_sec[index]),
            frame_duration_sec=dt_val,
            feature_mode=self.provenance.feature_mode,
            possession_team=None,
            home_players=home_obs,
            away_players=away_obs,
            ball=b_obs,
        )

    @staticmethod
    def _build_player_obs(
        reg: PlayerRegistration,
        xy: np.ndarray,
        xy_valid: bool,
        status_code: int,
        vel: np.ndarray,
        vel_valid: bool,
        accel: np.ndarray,
        accel_valid: bool,
    ) -> PlayerObservation:
        return PlayerObservation(
            player_id=reg.player_id,
            team=reg.team,
            shirt_number=reg.shirt_number,
            x_m=float(xy[0]) if xy_valid else None,
            y_m=float(xy[1]) if xy_valid else None,
            xy_valid=xy_valid,
            status=ObservationStatus(STATUS_CODE_MAP.get(status_code, "missing")),
            vx_mps=float(vel[0]) if vel_valid else None,
            vy_mps=float(vel[1]) if vel_valid else None,
            vel_valid=vel_valid,
            ax_mps2=float(accel[0]) if accel_valid else None,
            ay_mps2=float(accel[1]) if accel_valid else None,
            accel_valid=accel_valid,
            tactical_role=reg.tactical_role,
        )

    def get_frame_by_key(self, period: int, source_frame_id: int) -> WorldStateFrame:
        idx = self.index_of_key(period, source_frame_id)
        if idx is None:
            raise KeyError(f"FrameKey (period={period}, source_frame_id={source_frame_id}) not found.")
        return self.get_frame(idx)

    def get_direction_transform(
        self,
        attacking_team: TeamSide,
        period: Optional[int] = None,
    ) -> DirectionTransform:
        """
        Resolves explicit attacking direction for `attacking_team` in `period` from metadata.
        Never guesses direction from shot outcome; raises ValueError if unknown/unspecified.
        """
        target_period = int(period if period is not None else (self.periods[0] if self.num_frames > 0 else 1))
        period_dirs = self.metadata.attack_directions.get(target_period)
        if not period_dirs or attacking_team not in period_dirs:
            raise ValueError(
                f"Attack direction unspecified for match '{self.match_id}', period {target_period}, "
                f"team '{attacking_team.value}'."
            )
        src_dir = period_dirs[attacking_team]
        if src_dir == AttackDirection.UNKNOWN:
            raise ValueError(
                f"Attack direction is marked UNKNOWN for match '{self.match_id}', period {target_period}, "
                f"team '{attacking_team.value}'."
            )
        return DirectionTransform(
            attacking_team=attacking_team,
            period=target_period,
            source_direction=src_dir,
            flip_180_applied=(src_dir == AttackDirection.RIGHT_TO_LEFT),
            pitch_length_m=self.metadata.pitch_length_m,
            pitch_width_m=self.metadata.pitch_width_m,
        )

    def normalize_attack_direction(
        self,
        attacking_team: TeamSide,
        period: Optional[int] = None,
    ) -> NormalizedDirectionView:
        """Returns a non-mutating normalized L->R coordinate view (positions + linear velocities)."""
        if self.num_frames > 0 and period is None:
            unique_periods = np.unique(self.periods)
            if len(unique_periods) > 1:
                raise ValueError(
                    "Multi-period WorldState requires explicit `period` when normalizing direction."
                )
        tf = self.get_direction_transform(attacking_team, period=period)
        h_xy = _freeze_array(tf.transform_xy(self.home_xy_m), np.float64)
        a_xy = _freeze_array(tf.transform_xy(self.away_xy_m), np.float64)
        b_xy = _freeze_array(tf.transform_xy(self.ball_xy_m), np.float64)
        h_v = _freeze_array(tf.transform_vectors(self.home_vel_mps), np.float64)
        a_v = _freeze_array(tf.transform_vectors(self.away_vel_mps), np.float64)
        b_v = _freeze_array(tf.transform_vectors(self.ball_vel_mps), np.float64)
        return NormalizedDirectionView(
            world_state=self,
            transform=tf,
            home_xy_m=h_xy,
            away_xy_m=a_xy,
            ball_xy_m=b_xy,
            home_vel_mps=h_v,
            away_vel_mps=a_v,
            ball_vel_mps=b_v,
        )

    def sanitize_coords_for_json(self, coords: np.ndarray, valid_mask: np.ndarray, precision: int = 2) -> List:
        """Converts array + validity mask cleanly into JSON-safe nested lists with None for missing."""
        if coords.ndim == 3:
            out = []
            T, N, _ = coords.shape
            for t in range(T):
                row = []
                for i in range(N):
                    if bool(valid_mask[t, i]) and _finite_pair(coords[t, i, 0], coords[t, i, 1]):
                        row.append([round(float(coords[t, i, 0]), precision), round(float(coords[t, i, 1]), precision)])
                    else:
                        row.append(None)
                out.append(row)
            return out
        out = []
        T = coords.shape[0]
        for t in range(T):
            if bool(valid_mask[t]) and _finite_pair(coords[t, 0], coords[t, 1]):
                out.append([round(float(coords[t, 0]), precision), round(float(coords[t, 1]), precision)])
            else:
                out.append(None)
        return out

    def to_json_dict(self) -> Dict[str, Any]:
        """Strict-JSON representation (no NaN/Infinity; missing encoded as null + masks)."""
        return {
            "schema_version": WORLD_STATE_SCHEMA_VERSION,
            "metadata": self.metadata.model_dump(mode="json"),
            "provenance": self.provenance.model_dump(mode="json"),
            "periods": [int(p) for p in self.periods],
            "source_frame_ids": [int(f) for f in self.source_frame_ids],
            "source_timestamps_sec": [round(float(t), 4) for t in self.source_timestamps_sec],
            "period_elapsed_sec": [round(float(t), 4) for t in self.period_elapsed_sec],
            "frame_durations_sec": [
                round(float(d), 4) if bool(v) and np.isfinite(d) else None
                for d, v in zip(self.frame_durations_sec, self.dt_valid)
            ],
            "dt_valid": [bool(v) for v in self.dt_valid],
            "home_xy_m": self.sanitize_coords_for_json(self.home_xy_m, self.home_xy_valid),
            "home_xy_valid": [[bool(v) for v in row] for row in self.home_xy_valid],
            "away_xy_m": self.sanitize_coords_for_json(self.away_xy_m, self.away_xy_valid),
            "away_xy_valid": [[bool(v) for v in row] for row in self.away_xy_valid],
            "ball_xy_m": self.sanitize_coords_for_json(self.ball_xy_m, self.ball_xy_valid),
            "ball_xy_valid": [bool(v) for v in self.ball_xy_valid],
            "home_vel_mps": self.sanitize_coords_for_json(self.home_vel_mps, self.home_vel_valid, precision=3),
            "home_vel_valid": [[bool(v) for v in row] for row in self.home_vel_valid],
            "away_vel_mps": self.sanitize_coords_for_json(self.away_vel_mps, self.away_vel_valid, precision=3),
            "away_vel_valid": [[bool(v) for v in row] for row in self.away_vel_valid],
            "ball_vel_mps": self.sanitize_coords_for_json(self.ball_vel_mps, self.ball_vel_valid, precision=3),
            "ball_vel_valid": [bool(v) for v in self.ball_vel_valid],
        }

    def to_json_string(self) -> str:
        return json.dumps(self.to_json_dict(), allow_nan=False)
