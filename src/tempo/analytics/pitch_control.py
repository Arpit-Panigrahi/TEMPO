"""
TEMPO Authoritative Spatial Intelligence Engine (Phase 03).

Provides versioned, deterministic Time-to-Intercept (TTI) arrival-time primitives
and Fastest-Arrival Logistic Pitch Control (approximation baseline inspired by Spearman
2018 reaction/speed kinematics, without full probabilistic ball-flight integration).

Equations:
  1. Reaction position: r_i = p_i + v_i * reaction_time_sec
  2. Agent arrival time: T_i(x) = reaction_time_sec + ||x - r_i||_2 / max_speed_mps
  3. Team arrival surface: T_team(x) = min_{i valid} T_i(x)
  4. Logistic pitch control: PPCF(x) = 1 / (1 + exp(-clip((T_def(x) - T_att(x)) / time_scale_sec, -60, 60)))
  5. Quadrature: cell-centered midpoint grid over [0, L] x [0, W] with exact cell_area = (L/nx)*(W/ny).
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any, Dict, Literal, Optional, Tuple
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from tempo.geometry.pitch import PITCH_LENGTH, PITCH_WIDTH


SPATIAL_ENGINE_VERSION = "3.0.0"


class SpatialConfig(BaseModel):
    """Validated, versioned configuration for deterministic spatial evaluation."""
    model_config = ConfigDict(frozen=True)

    model_version: str = SPATIAL_ENGINE_VERSION
    model_name: str = "fastest_arrival_logistic_baseline"
    pitch_length_m: float = Field(default=PITCH_LENGTH, gt=0.0)
    pitch_width_m: float = Field(default=PITCH_WIDTH, gt=0.0)
    grid_nx: int = Field(default=50, ge=2)
    grid_ny: int = Field(default=32, ge=2)
    reaction_time_sec: float = Field(default=0.7, ge=0.0)
    max_speed_mps: float = Field(default=5.5, gt=0.0)
    time_scale_sec: float = Field(default=0.45, gt=0.0)
    danger_decay_length_m: float = Field(default=28.0, gt=0.0)
    danger_x_power: float = Field(default=1.5, ge=0.0)
    velocity_fallback_policy: Literal["zero_with_count", "exclude_invalid_vel"] = "zero_with_count"
    out_of_bounds_policy: Literal["allow_with_count", "clamp", "exclude"] = "allow_with_count"

    def config_digest(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class ArrivalTimeResult:
    """Per-team minimum arrival-time surface over the evaluation grid."""
    available: bool
    min_arrival_sec: Optional[np.ndarray]    # (grid_ny, grid_nx) or None if zero valid agents
    valid_agent_count: int
    valid_velocity_count: int
    velocity_fallback_count: int
    out_of_bounds_count: int


def filter_and_prepare_agents(
    positions: np.ndarray,
    velocities: Optional[np.ndarray],
    config: SpatialConfig,
    xy_valid_mask: Optional[np.ndarray] = None,
    vel_valid_mask: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, int]]:
    """
    Applies explicit position/velocity masks and boundary policies without fabricating
    invalid zero-coordinate players or masking missing velocities silently.
    """
    pos_arr = np.asarray(positions, dtype=float)
    meta = {
        "input_count": int(pos_arr.shape[0]) if pos_arr.ndim == 2 else 0,
        "valid_agent_count": 0,
        "valid_velocity_count": 0,
        "velocity_fallback_count": 0,
        "out_of_bounds_count": 0,
    }
    if pos_arr.ndim != 2 or pos_arr.shape[0] == 0 or pos_arr.shape[1] < 2:
        return np.empty((0, 2), dtype=float), np.empty((0, 2), dtype=float), meta

    xy = pos_arr[:, :2]
    N = xy.shape[0]
    finite_xy = np.isfinite(xy[:, 0]) & np.isfinite(xy[:, 1])
    if xy_valid_mask is not None:
        xm = np.asarray(xy_valid_mask, dtype=bool)
        if xm.shape != (N,):
            raise ValueError(f"xy_valid_mask shape {xm.shape} does not match agents ({N},)")
        finite_xy = finite_xy & xm

    # Track/apply pitch boundary policy
    in_bounds = (
        (xy[:, 0] >= 0.0) & (xy[:, 0] <= config.pitch_length_m)
        & (xy[:, 1] >= 0.0) & (xy[:, 1] <= config.pitch_width_m)
    )
    oob_valid = finite_xy & (~in_bounds)
    meta["out_of_bounds_count"] = int(np.sum(oob_valid))

    if config.out_of_bounds_policy == "exclude":
        pos_keep_mask = finite_xy & in_bounds
    else:
        pos_keep_mask = finite_xy

    # Inspect velocity availability aligned to agent slots
    if velocities is None:
        vel_xy = np.full((N, 2), np.nan, dtype=float)
        finite_vel = np.zeros(N, dtype=bool)
    else:
        v_arr = np.asarray(velocities, dtype=float)
        if v_arr.ndim != 2 or v_arr.shape[0] != N or v_arr.shape[1] < 2:
            vel_xy = np.full((N, 2), np.nan, dtype=float)
            finite_vel = np.zeros(N, dtype=bool)
        else:
            vel_xy = v_arr[:, :2]
            finite_vel = np.isfinite(vel_xy[:, 0]) & np.isfinite(vel_xy[:, 1])

    if vel_valid_mask is not None:
        vm = np.asarray(vel_valid_mask, dtype=bool)
        if vm.shape != (N,):
            raise ValueError(f"vel_valid_mask shape {vm.shape} does not match agents ({N},)")
        finite_vel = finite_vel & vm

    if config.velocity_fallback_policy == "exclude_invalid_vel":
        keep_mask = pos_keep_mask & finite_vel
        kept_pos = xy[keep_mask].copy()
        kept_vel = vel_xy[keep_mask].copy()
        meta["valid_velocity_count"] = int(len(kept_pos))
        meta["velocity_fallback_count"] = 0
    else:
        keep_mask = pos_keep_mask
        kept_pos = xy[keep_mask].copy()
        kept_vel_raw = vel_xy[keep_mask]
        kept_vel_ok = finite_vel[keep_mask]
        kept_vel = np.where(kept_vel_ok[:, np.newaxis], kept_vel_raw, 0.0)
        meta["valid_velocity_count"] = int(np.sum(kept_vel_ok))
        meta["velocity_fallback_count"] = int(np.sum(~kept_vel_ok))

    if config.out_of_bounds_policy == "clamp" and len(kept_pos) > 0:
        kept_pos[:, 0] = np.clip(kept_pos[:, 0], 0.0, config.pitch_length_m)
        kept_pos[:, 1] = np.clip(kept_pos[:, 1], 0.0, config.pitch_width_m)

    meta["valid_agent_count"] = int(len(kept_pos))
    return kept_pos, kept_vel, meta


def compute_team_arrival_surface(
    grid_points: np.ndarray,
    positions: np.ndarray,
    velocities: Optional[np.ndarray],
    config: SpatialConfig,
    xy_valid_mask: Optional[np.ndarray] = None,
    vel_valid_mask: Optional[np.ndarray] = None,
) -> ArrivalTimeResult:
    """
    Computes the minimum arrival time T_team(x) over cell centers `grid_points`
    using reaction-projected positions and constant max_speed_mps.
    """
    p_valid, v_valid, meta = filter_and_prepare_agents(
        positions, velocities, config, xy_valid_mask, vel_valid_mask
    )
    if len(p_valid) == 0:
        return ArrivalTimeResult(
            available=False,
            min_arrival_sec=None,
            valid_agent_count=0,
            valid_velocity_count=0,
            velocity_fallback_count=meta["velocity_fallback_count"],
            out_of_bounds_count=meta["out_of_bounds_count"],
        )

    pts = grid_points[:, :, np.newaxis, :]
    react = (p_valid + v_valid * config.reaction_time_sec)[np.newaxis, np.newaxis, :, :]
    dist = np.linalg.norm(pts - react, axis=-1)
    tti_all = config.reaction_time_sec + dist / config.max_speed_mps
    min_tti = np.min(tti_all, axis=-1)
    return ArrivalTimeResult(
        available=True,
        min_arrival_sec=min_tti,
        valid_agent_count=meta["valid_agent_count"],
        valid_velocity_count=meta["valid_velocity_count"],
        velocity_fallback_count=meta["velocity_fallback_count"],
        out_of_bounds_count=meta["out_of_bounds_count"],
    )


def compute_ball_travel_time_surface(
    grid_points: np.ndarray,
    ball_xy: np.ndarray,
    ball_speed_mps: float = 15.0,
    ball_valid: bool = True,
) -> Optional[np.ndarray]:
    """Simple Euclidean ball travel-time primitive (separate from player PPCF)."""
    if ball_speed_mps <= 0 or not ball_valid:
        return None
    b = np.asarray(ball_xy, dtype=float)
    if b.shape[0] < 2 or not (np.isfinite(b[0]) and np.isfinite(b[1])):
        return None
    return np.linalg.norm(grid_points - b[:2], axis=-1) / float(ball_speed_mps)


class PitchControlEngine:
    """
    Authoritative deterministic spatial evaluation engine.
    Supports per-match pitch dimensions, explicit validity masks, separated arrival-time
    computation, and bounded cell-centered quadrature.
    """

    def __init__(
        self,
        grid_nx: int = 50,
        grid_ny: int = 32,
        reaction_time: float = 0.7,
        max_speed: float = 5.5,
        time_variance: float = 0.45,
        pitch_length: float = PITCH_LENGTH,
        pitch_width: float = PITCH_WIDTH,
        config: Optional[SpatialConfig] = None,
    ):
        if config is not None:
            self.config = config
        else:
            self.config = SpatialConfig(
                pitch_length_m=float(pitch_length),
                pitch_width_m=float(pitch_width),
                grid_nx=int(grid_nx),
                grid_ny=int(grid_ny),
                reaction_time_sec=float(reaction_time),
                max_speed_mps=float(max_speed),
                time_scale_sec=float(time_variance),
            )

        self.grid_nx = self.config.grid_nx
        self.grid_ny = self.config.grid_ny
        self.reaction_time = self.config.reaction_time_sec
        self.max_speed = self.config.max_speed_mps
        self.time_variance = self.config.time_scale_sec
        self.pitch_length = self.config.pitch_length_m
        self.pitch_width = self.config.pitch_width_m

        # Cell-centered midpoint quadrature: area(cell) = (L / nx) * (W / ny)
        x_edges = np.linspace(0.0, self.pitch_length, self.grid_nx + 1)
        y_edges = np.linspace(0.0, self.pitch_width, self.grid_ny + 1)
        self.cell_area = (self.pitch_length / float(self.grid_nx)) * (self.pitch_width / float(self.grid_ny))

        x_coords = (x_edges[:-1] + x_edges[1:]) / 2.0
        y_coords = (y_edges[:-1] + y_edges[1:]) / 2.0
        self.grid_X, self.grid_Y = np.meshgrid(x_coords, y_coords)        # (grid_ny, grid_nx)
        self.grid_points = np.stack([self.grid_X, self.grid_Y], axis=-1)  # (grid_ny, grid_nx, 2)

        # Target goal proximity heuristic weight (normalized to dynamic pitch_length)
        goal_pos = np.array([self.pitch_length, self.pitch_width / 2.0])
        dist_to_goal = np.linalg.norm(self.grid_points - goal_pos, axis=-1)
        x_ratio = np.clip(self.grid_points[..., 0] / self.pitch_length, 0.0, 1.0)
        self.danger_weights = (
            np.exp(-dist_to_goal / self.config.danger_decay_length_m)
            * (x_ratio ** self.config.danger_x_power)
        )

    def evaluate_pitch_control(
        self,
        att_positions: np.ndarray,
        att_velocities: Optional[np.ndarray],
        def_positions: np.ndarray,
        def_velocities: Optional[np.ndarray],
        att_xy_valid: Optional[np.ndarray] = None,
        att_vel_valid: Optional[np.ndarray] = None,
        def_xy_valid: Optional[np.ndarray] = None,
        def_vel_valid: Optional[np.ndarray] = None,
    ) -> Dict[str, Any]:
        """
        Canonical evaluation returning separated arrival surfaces, availability status,
        full quality/fallback diagnostics, and bounded areas (total <= pitch_length * pitch_width).
        When either team has zero valid agents, `available=False` and scalar areas are `None`
        (not mislabeled as measured 0.5 control).
        """
        att_tti = compute_team_arrival_surface(
            self.grid_points, att_positions, att_velocities, self.config, att_xy_valid, att_vel_valid
        )
        def_tti = compute_team_arrival_surface(
            self.grid_points, def_positions, def_velocities, self.config, def_xy_valid, def_vel_valid
        )

        quality = {
            "valid_att_count": att_tti.valid_agent_count,
            "valid_def_count": def_tti.valid_agent_count,
            "att_vel_valid_count": att_tti.valid_velocity_count,
            "def_vel_valid_count": def_tti.valid_velocity_count,
            "velocity_fallback_count": att_tti.velocity_fallback_count + def_tti.velocity_fallback_count,
            "out_of_bounds_count": att_tti.out_of_bounds_count + def_tti.out_of_bounds_count,
        }

        if not att_tti.available or not def_tti.available:
            status = "unavailable_empty" if (att_tti.valid_agent_count == 0 and def_tti.valid_agent_count == 0) else "unavailable_missing_team"
            return {
                "available": False,
                "status": status,
                "ppcf": None,
                "att_min_tti_sec": att_tti.min_arrival_sec,
                "def_min_tti_sec": def_tti.min_arrival_sec,
                "att_controlled_area": None,
                "def_controlled_area": None,
                "dangerous_space_control": None,
                "grid_X": self.grid_X,
                "grid_Y": self.grid_Y,
                "cell_area_m2": self.cell_area,
                "quality": quality,
            }

        assert att_tti.min_arrival_sec is not None and def_tti.min_arrival_sec is not None
        logit = np.clip((def_tti.min_arrival_sec - att_tti.min_arrival_sec) / self.config.time_scale_sec, -60.0, 60.0)
        ppcf = 1.0 / (1.0 + np.exp(-logit))

        att_area = float(np.sum(ppcf) * self.cell_area)
        def_area = float(np.sum(1.0 - ppcf) * self.cell_area)
        danger_control = float(np.sum(ppcf * self.danger_weights) * self.cell_area)

        return {
            "available": True,
            "status": "measured",
            "ppcf": ppcf,
            "att_min_tti_sec": att_tti.min_arrival_sec,
            "def_min_tti_sec": def_tti.min_arrival_sec,
            "att_controlled_area": att_area,
            "def_controlled_area": def_area,
            "dangerous_space_control": danger_control,
            "grid_X": self.grid_X,
            "grid_Y": self.grid_Y,
            "cell_area_m2": self.cell_area,
            "quality": quality,
        }

    def compute_frame_pitch_control(
        self,
        att_positions: np.ndarray,
        att_velocities: np.ndarray,
        def_positions: np.ndarray,
        def_velocities: np.ndarray,
        att_xy_valid: Optional[np.ndarray] = None,
        att_vel_valid: Optional[np.ndarray] = None,
        def_xy_valid: Optional[np.ndarray] = None,
        def_vel_valid: Optional[np.ndarray] = None,
    ) -> Dict[str, Any]:
        """
        Backward-compatible wrapper returning finite legacy arrays/floats alongside explicit
        `control_available` and `status` flags so unmeasured 0.5 fallbacks cannot masquerade as measured control.
        """
        res = self.evaluate_pitch_control(
            att_positions,
            att_velocities,
            def_positions,
            def_velocities,
            att_xy_valid=att_xy_valid,
            att_vel_valid=att_vel_valid,
            def_xy_valid=def_xy_valid,
            def_vel_valid=def_vel_valid,
        )
        if not res["available"]:
            neutral_ppcf = np.full((self.grid_ny, self.grid_nx), 0.5, dtype=float)
            return {
                "ppcf": neutral_ppcf,
                "control_available": False,
                "status": res["status"],
                "att_controlled_area": 0.0,
                "def_controlled_area": 0.0,
                "dangerous_space_control": 0.0,
                "grid_X": self.grid_X,
                "grid_Y": self.grid_Y,
                "valid_att_count": res["quality"]["valid_att_count"],
                "valid_def_count": res["quality"]["valid_def_count"],
                "velocity_fallback_count": res["quality"]["velocity_fallback_count"],
                "quality": res["quality"],
            }

        return {
            "ppcf": res["ppcf"],
            "control_available": True,
            "status": "measured",
            "att_controlled_area": res["att_controlled_area"],
            "def_controlled_area": res["def_controlled_area"],
            "dangerous_space_control": res["dangerous_space_control"],
            "grid_X": self.grid_X,
            "grid_Y": self.grid_Y,
            "valid_att_count": res["quality"]["valid_att_count"],
            "valid_def_count": res["quality"]["valid_def_count"],
            "velocity_fallback_count": res["quality"]["velocity_fallback_count"],
            "quality": res["quality"],
        }
