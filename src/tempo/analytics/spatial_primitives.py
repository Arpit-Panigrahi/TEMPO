"""
Composable Spatial Primitives (Phase 03).

Provides deterministic, assumption-explicit primitives built on canonical meters/seconds
coordinates and observation masks:
- Target Pressure (`compute_target_pressure`)
- Passing Corridor Feasibility (`compute_passing_corridor_feasibility`)
- Explicit Region Numerical Superiority & Controlled Space (`compute_region_superiority`)
- Geometric Cover-Shadow Wedge (`compute_cover_shadow_cone`)

No calibrated probability models, possession inference, or tactical roles claimed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Literal, Optional, Sequence, Tuple
import numpy as np

from tempo.analytics.pitch_control import (
    SpatialConfig,
    filter_and_prepare_agents,
)
from tempo.geometry.pitch import filter_valid_positions


@dataclass(frozen=True)
class PressureResult:
    """
    Transparent spatial pressure indicators around an explicitly provided target point.
    `pressure_index` is an uncalibrated [0, 1] heuristic combining distance decay and
    minimum opponent reaction/arrival time:
      0.5 * exp(-d_min / d0) + 0.5 * exp(-max(0, t_min - tau_react) / t0)
    """
    available: bool
    nearest_opponent_dist_m: Optional[float]
    nearest_opponent_idx: Optional[int]
    counts_within_radii: Dict[str, int]
    min_opponent_arrival_time_sec: Optional[float]
    pressure_index: Optional[float]
    valid_opponent_count: int
    velocity_fallback_count: int
    status: Literal["measured", "unavailable_target", "unavailable_opponents"]


def compute_target_pressure(
    target_xy: np.ndarray,
    opponent_positions: np.ndarray,
    opponent_velocities: Optional[np.ndarray] = None,
    target_valid: bool = True,
    opponent_xy_valid: Optional[np.ndarray] = None,
    opponent_vel_valid: Optional[np.ndarray] = None,
    radii_m: Sequence[float] = (3.0, 5.0, 10.0),
    config: Optional[SpatialConfig] = None,
    dist_scale_m: float = 4.0,
    time_scale_sec: float = 1.0,
) -> PressureResult:
    cfg = config or SpatialConfig()
    tgt = np.asarray(target_xy, dtype=float)
    zero_radii = {f"{float(r):g}m": 0 for r in radii_m}
    if not target_valid or tgt.shape[0] < 2 or not (np.isfinite(tgt[0]) and np.isfinite(tgt[1])):
        return PressureResult(
            available=False,
            nearest_opponent_dist_m=None,
            nearest_opponent_idx=None,
            counts_within_radii=zero_radii,
            min_opponent_arrival_time_sec=None,
            pressure_index=None,
            valid_opponent_count=0,
            velocity_fallback_count=0,
            status="unavailable_target",
        )

    valid_pts, orig_indices = filter_valid_positions(opponent_positions, opponent_xy_valid)
    opp_p, opp_v, q = filter_and_prepare_agents(
        opponent_positions, opponent_velocities, cfg, opponent_xy_valid, opponent_vel_valid
    )
    if len(opp_p) == 0:
        return PressureResult(
            available=False,
            nearest_opponent_dist_m=None,
            nearest_opponent_idx=None,
            counts_within_radii=zero_radii,
            min_opponent_arrival_time_sec=None,
            pressure_index=None,
            valid_opponent_count=0,
            velocity_fallback_count=q["velocity_fallback_count"],
            status="unavailable_opponents",
        )

    # Distance and arrival time evaluated cleanly relative to kept agents
    dists = np.linalg.norm(opp_p - tgt[:2], axis=1)
    min_local = int(np.argmin(dists))
    min_dist = float(dists[min_local])

    # Recover index carefully when exclude policy kept subset
    kept_indices = (
        orig_indices
        if cfg.out_of_bounds_policy != "exclude" and cfg.velocity_fallback_policy != "exclude_invalid_vel"
        else None
    )
    nearest_idx = int(kept_indices[min_local]) if kept_indices is not None and min_local < len(kept_indices) else min_local

    radii_counts = {f"{float(r):g}m": int(np.sum(dists <= float(r))) for r in radii_m}
    react = opp_p + opp_v * cfg.reaction_time_sec
    arrival_times = cfg.reaction_time_sec + np.linalg.norm(react - tgt[:2], axis=1) / cfg.max_speed_mps
    min_arrival = float(np.min(arrival_times))

    excess_t = max(0.0, min_arrival - cfg.reaction_time_sec)
    idx_val = float(
        0.5 * np.exp(-min_dist / max(dist_scale_m, 1e-6))
        + 0.5 * np.exp(-excess_t / max(time_scale_sec, 1e-6))
    )

    return PressureResult(
        available=True,
        nearest_opponent_dist_m=min_dist,
        nearest_opponent_idx=nearest_idx,
        counts_within_radii=radii_counts,
        min_opponent_arrival_time_sec=min_arrival,
        pressure_index=float(np.clip(idx_val, 0.0, 1.0)),
        valid_opponent_count=len(opp_p),
        velocity_fallback_count=q["velocity_fallback_count"],
        status="measured",
    )


@dataclass(frozen=True)
class PassFeasibilityResult:
    """
    Linear constant-speed geometric corridor heuristic along [passer_xy, target_xy].
    Does NOT model curved ball flight, pass outcome probability, or offside rules.
    """
    available: bool
    status: Literal["feasible", "contested", "blocked", "unavailable"]
    pass_distance_m: Optional[float]
    ball_travel_time_sec: Optional[float]
    min_interception_margin_sec: Optional[float]  # min_s (min_def_arrival(s) - t_ball(s))
    min_corridor_clearance_m: Optional[float]     # min orthogonal/endpoint distance to defender reaction path
    critical_point_m: Optional[Tuple[float, float]]
    receiver_arrival_margin_sec: Optional[float]  # t_ball_total - t_receiver(target), if receiver supplied
    sample_count: int
    valid_defender_count: int
    velocity_fallback_count: int
    reason: Optional[str] = None


def compute_passing_corridor_feasibility(
    passer_xy: np.ndarray,
    target_xy: np.ndarray,
    def_positions: np.ndarray,
    def_velocities: Optional[np.ndarray] = None,
    passer_valid: bool = True,
    target_valid: bool = True,
    def_xy_valid: Optional[np.ndarray] = None,
    def_vel_valid: Optional[np.ndarray] = None,
    receiver_xy: Optional[np.ndarray] = None,
    receiver_vel: Optional[np.ndarray] = None,
    receiver_valid: bool = False,
    pass_speed_mps: float = 15.0,
    sample_step_m: float = 1.0,
    contested_margin_sec: float = 0.25,
    config: Optional[SpatialConfig] = None,
) -> PassFeasibilityResult:
    cfg = config or SpatialConfig()
    if pass_speed_mps <= 0 or sample_step_m <= 0:
        raise ValueError("pass_speed_mps and sample_step_m must be strictly positive.")

    p0 = np.asarray(passer_xy, dtype=float)
    p1 = np.asarray(target_xy, dtype=float)
    if (
        not passer_valid
        or not target_valid
        or p0.shape[0] < 2
        or p1.shape[0] < 2
        or not (np.isfinite(p0[0]) and np.isfinite(p0[1]) and np.isfinite(p1[0]) and np.isfinite(p1[1]))
    ):
        return PassFeasibilityResult(
            available=False, status="unavailable", pass_distance_m=None, ball_travel_time_sec=None,
            min_interception_margin_sec=None, min_corridor_clearance_m=None, critical_point_m=None,
            receiver_arrival_margin_sec=None, sample_count=0, valid_defender_count=0,
            velocity_fallback_count=0, reason="Missing or non-finite passer/target coordinates.",
        )

    # Check explicit pitch bounds on endpoints
    for name, pt in (("passer", p0[:2]), ("target", p1[:2])):
        if not (0.0 <= pt[0] <= cfg.pitch_length_m and 0.0 <= pt[1] <= cfg.pitch_width_m):
            return PassFeasibilityResult(
                available=False, status="unavailable", pass_distance_m=None, ball_travel_time_sec=None,
                min_interception_margin_sec=None, min_corridor_clearance_m=None, critical_point_m=None,
                receiver_arrival_margin_sec=None, sample_count=0, valid_defender_count=0,
                velocity_fallback_count=0, reason=f"{name}_out_of_bounds",
            )

    pass_dist = float(np.hypot(p1[0] - p0[0], p1[1] - p0[1]))
    if pass_dist < 1e-6:
        return PassFeasibilityResult(
            available=False, status="unavailable", pass_distance_m=0.0, ball_travel_time_sec=0.0,
            min_interception_margin_sec=None, min_corridor_clearance_m=None, critical_point_m=None,
            receiver_arrival_margin_sec=None, sample_count=0, valid_defender_count=0,
            velocity_fallback_count=0, reason="zero_length_pass",
        )

    def_p, def_v, q = filter_and_prepare_agents(
        def_positions, def_velocities, cfg, def_xy_valid, def_vel_valid
    )
    if len(def_p) == 0:
        return PassFeasibilityResult(
            available=False, status="unavailable", pass_distance_m=pass_dist,
            ball_travel_time_sec=pass_dist / float(pass_speed_mps),
            min_interception_margin_sec=None, min_corridor_clearance_m=None, critical_point_m=None,
            receiver_arrival_margin_sec=None, sample_count=0, valid_defender_count=0,
            velocity_fallback_count=q["velocity_fallback_count"], reason="no_valid_defenders",
        )

    n_samples = max(2, int(np.ceil(pass_dist / float(sample_step_m))) + 1)
    alphas = np.linspace(0.0, 1.0, n_samples)
    seg_pts = p0[:2][np.newaxis, :] + alphas[:, np.newaxis] * (p1[:2] - p0[:2])[np.newaxis, :]  # (S, 2)
    t_ball = (alphas * pass_dist) / float(pass_speed_mps)  # (S,)

    react_def = def_p + def_v * cfg.reaction_time_sec  # (N_def, 2)
    dists_def = np.linalg.norm(seg_pts[:, np.newaxis, :] - react_def[np.newaxis, :, :], axis=-1)  # (S, N_def)
    t_def = cfg.reaction_time_sec + dists_def / cfg.max_speed_mps
    min_t_def = np.min(t_def, axis=1)        # (S,)
    margins = min_t_def - t_ball             # (S,)

    crit_idx = int(np.argmin(margins))
    min_margin = float(margins[crit_idx])
    crit_pt = (float(seg_pts[crit_idx, 0]), float(seg_pts[crit_idx, 1]))
    min_clearance = float(np.min(np.linalg.norm(seg_pts[:, np.newaxis, :] - def_p[np.newaxis, :, :], axis=-1)))

    # Optional receiver arrival margin at target point
    rec_margin: Optional[float] = None
    if receiver_valid and receiver_xy is not None:
        r_xy = np.asarray(receiver_xy, dtype=float)
        if r_xy.shape[0] >= 2 and np.isfinite(r_xy[0]) and np.isfinite(r_xy[1]):
            if receiver_vel is not None:
                rv = np.asarray(receiver_vel, dtype=float)
                r_vel = rv[:2] if (rv.shape[0] >= 2 and np.isfinite(rv[0]) and np.isfinite(rv[1])) else np.zeros(2)
            else:
                r_vel = np.zeros(2)
            r_react = r_xy[:2] + r_vel * cfg.reaction_time_sec
            t_rec = cfg.reaction_time_sec + float(np.linalg.norm(r_react - p1[:2])) / cfg.max_speed_mps
            rec_margin = float((pass_dist / float(pass_speed_mps)) - t_rec)

    if min_margin > contested_margin_sec:
        status: Literal["feasible", "contested", "blocked"] = "feasible"
    elif min_margin >= -contested_margin_sec:
        status = "contested"
    else:
        status = "blocked"

    return PassFeasibilityResult(
        available=True,
        status=status,
        pass_distance_m=pass_dist,
        ball_travel_time_sec=pass_dist / float(pass_speed_mps),
        min_interception_margin_sec=min_margin,
        min_corridor_clearance_m=min_clearance,
        critical_point_m=crit_pt,
        receiver_arrival_margin_sec=rec_margin,
        sample_count=n_samples,
        valid_defender_count=len(def_p),
        velocity_fallback_count=q["velocity_fallback_count"],
    )


@dataclass(frozen=True)
class RectRegion:
    x_min_m: float
    x_max_m: float
    y_min_m: float
    y_max_m: float


@dataclass(frozen=True)
class CircleRegion:
    center_x_m: float
    center_y_m: float
    radius_m: float


@dataclass(frozen=True)
class RegionSuperiorityResult:
    """Numerical counts and optional modelled control inside an explicit 2D pitch region."""
    available: bool
    att_count_in_region: int
    def_count_in_region: int
    numerical_difference: int              # att - def
    att_ratio_in_region: Optional[float]   # att / (att + def), None when 0 in region
    valid_att_total: int
    valid_def_total: int
    coverage_quality: float                # valid_total / total_roster_slots in [0, 1]
    modelled_att_control_share: Optional[float] = None
    modelled_att_controlled_m2: Optional[float] = None
    region_grid_cells: int = 0


def compute_region_superiority(
    region: RectRegion | CircleRegion,
    att_positions: np.ndarray,
    def_positions: np.ndarray,
    att_xy_valid: Optional[np.ndarray] = None,
    def_xy_valid: Optional[np.ndarray] = None,
    ppcf_grid: Optional[np.ndarray] = None,
    grid_X: Optional[np.ndarray] = None,
    grid_Y: Optional[np.ndarray] = None,
    cell_area_m2: Optional[float] = None,
) -> RegionSuperiorityResult:
    att_pts, _ = filter_valid_positions(att_positions, att_xy_valid)
    def_pts, _ = filter_valid_positions(def_positions, def_xy_valid)
    n_att_slots = int(att_positions.shape[0]) if np.asarray(att_positions).ndim == 2 else 0
    n_def_slots = int(def_positions.shape[0]) if np.asarray(def_positions).ndim == 2 else 0
    total_slots = n_att_slots + n_def_slots
    cov = float(len(att_pts) + len(def_pts)) / float(total_slots) if total_slots > 0 else 0.0

    def _in_region(pts: np.ndarray) -> np.ndarray:
        if len(pts) == 0:
            return np.zeros((0,), dtype=bool)
        if isinstance(region, RectRegion):
            return (
                (pts[:, 0] >= region.x_min_m) & (pts[:, 0] <= region.x_max_m)
                & (pts[:, 1] >= region.y_min_m) & (pts[:, 1] <= region.y_max_m)
            )
        return (
            (pts[:, 0] - region.center_x_m) ** 2 + (pts[:, 1] - region.center_y_m) ** 2
        ) <= float(region.radius_m) ** 2

    att_in = int(np.sum(_in_region(att_pts)))
    def_in = int(np.sum(_in_region(def_pts)))
    total_in = att_in + def_in
    ratio = float(att_in) / float(total_in) if total_in > 0 else None

    ctrl_share: Optional[float] = None
    ctrl_area: Optional[float] = None
    n_cells = 0
    if ppcf_grid is not None and grid_X is not None and grid_Y is not None and cell_area_m2 is not None:
        if isinstance(region, RectRegion):
            gmask = (
                (grid_X >= region.x_min_m) & (grid_X <= region.x_max_m)
                & (grid_Y >= region.y_min_m) & (grid_Y <= region.y_max_m)
            )
        else:
            gmask = (
                (grid_X - region.center_x_m) ** 2 + (grid_Y - region.center_y_m) ** 2
            ) <= float(region.radius_m) ** 2
        n_cells = int(np.sum(gmask))
        if n_cells > 0:
            sub_ppcf = ppcf_grid[gmask]
            ctrl_share = float(np.mean(sub_ppcf))
            ctrl_area = float(np.sum(sub_ppcf) * float(cell_area_m2))

    return RegionSuperiorityResult(
        available=(len(att_pts) > 0 or len(def_pts) > 0),
        att_count_in_region=att_in,
        def_count_in_region=def_in,
        numerical_difference=att_in - def_in,
        att_ratio_in_region=ratio,
        valid_att_total=len(att_pts),
        valid_def_total=len(def_pts),
        coverage_quality=cov,
        modelled_att_control_share=ctrl_share,
        modelled_att_controlled_m2=ctrl_area,
        region_grid_cells=n_cells,
    )


@dataclass(frozen=True)
class CoverShadowResult:
    """Pure 2D geometric shadow cone behind an observed blocker from a ball reference point."""
    available: bool
    in_shadow: np.ndarray           # (K,) bool mask for candidate target points
    cone_half_angle_rad: Optional[float]
    blocker_distance_m: Optional[float]


def compute_cover_shadow_cone(
    ball_xy: np.ndarray,
    blocker_xy: np.ndarray,
    target_points: np.ndarray,
    blocker_radius_m: float = 0.75,
    max_shadow_depth_m: Optional[float] = None,
) -> CoverShadowResult:
    """
    Evaluates which `target_points` (K, 2) lie strictly behind `blocker_xy` within
    the 2D angular shadow wedge cast from `ball_xy` for a blocker radius `blocker_radius_m`.
    """
    b = np.asarray(ball_xy, dtype=float)
    d = np.asarray(blocker_xy, dtype=float)
    targets = np.asarray(target_points, dtype=float)
    if targets.ndim == 1:
        targets = targets[np.newaxis, :]
    K = len(targets)

    if (
        b.shape[0] < 2 or d.shape[0] < 2 or blocker_radius_m <= 0
        or not (np.isfinite(b[0]) and np.isfinite(b[1]) and np.isfinite(d[0]) and np.isfinite(d[1]))
    ):
        return CoverShadowResult(False, np.zeros(K, dtype=bool), None, None)

    vec_bd = d[:2] - b[:2]
    dist_bd = float(np.hypot(vec_bd[0], vec_bd[1]))
    if dist_bd <= blocker_radius_m:
        return CoverShadowResult(False, np.zeros(K, dtype=bool), None, dist_bd)

    u_bd = vec_bd / dist_bd
    half_angle = float(np.arcsin(np.clip(blocker_radius_m / dist_bd, 0.0, 1.0)))
    cos_thresh = float(np.cos(half_angle))

    finite_t = np.isfinite(targets[:, 0]) & np.isfinite(targets[:, 1])
    vec_bt = targets[:, :2] - b[:2]
    dist_bt = np.linalg.norm(vec_bt, axis=1)
    safe_bt = np.where(dist_bt > 1e-9, dist_bt, 1.0)
    cos_ang = np.sum(vec_bt * u_bd[np.newaxis, :], axis=1) / safe_bt

    shadow = finite_t & (dist_bt > dist_bd) & (cos_ang >= cos_thresh)
    if max_shadow_depth_m is not None:
        shadow = shadow & ((dist_bt - dist_bd) <= float(max_shadow_depth_m))

    return CoverShadowResult(True, shadow, half_angle, dist_bd)
