"""
Physics-Constrained Single-Agent Simulation v1 (Phase 07).

Replaces instant positional teleports with variable-timestep semi-implicit Euler
integration bounded by uncalibrated heuristic speed, acceleration, deceleration, and
turn-rate limits (`SIMULATION_V1_VERSION = "7.0.0"`).

Explicitly distinguishes:
- Observed trajectory replay (`noop`) vs physics-constrained simulated trajectory
- Physical feasibility of movement vs whether an arbitrary target is reachable within horizon
- Uncalibrated parameter sensitivity sweeps (`seed`, `executed_samples`) vs empirical confidence
- Decoupled ground-pass ball travel baseline (never fabricates offside or pass completion)
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple
import numpy as np
from pydantic import BaseModel, ConfigDict, Field


SIMULATION_V1_VERSION = "7.0.0"


class PhysicsSimConfig(BaseModel):
    """Frozen, versioned kinematics constraints (uncalibrated defaults)."""
    model_config = ConfigDict(frozen=True)

    model_version: str = SIMULATION_V1_VERSION
    max_speed_mps: float = Field(default=8.5, gt=0.0)
    max_accel_mps2: float = Field(default=4.5, gt=0.0)
    max_decel_mps2: float = Field(default=5.5, gt=0.0)
    max_turn_rate_rad_s: float = Field(default=3.5, gt=0.0)
    stop_radius_m: float = Field(default=0.35, gt=0.0)
    pitch_boundary_policy: Literal["clamp", "reject"] = "clamp"
    model_label: Literal["uncalibrated_physics_v1"] = "uncalibrated_physics_v1"

    def config_digest(self) -> str:
        return hashlib.sha256(
            json.dumps(self.model_dump(mode="json"), sort_keys=True).encode("utf-8")
        ).hexdigest()[:12]


class PhysicsTrajectoryResult(BaseModel):
    """Output of bounded single-agent kinematic integration over `T` steps."""
    model_config = ConfigDict(frozen=True)

    schema_version: str = SIMULATION_V1_VERSION
    physically_feasible: bool
    target_reachable_within_horizon: bool
    reached_target: bool
    feasibility_reason: str
    time_to_reach_sec: Optional[float]
    final_distance_to_target_m: float
    min_required_speed_mps: float
    max_realized_speed_mps: float
    max_realized_accel_mps2: float
    clamped_steps: int
    initial_velocity_assumed_zero: bool
    positions_m: List[List[float]]
    velocities_mps: List[List[float]]
    dts_sec: List[float]


class BallPassBaselineResult(BaseModel):
    """Constant-speed ground-pass baseline without fake offside or pass completion claims."""
    model_config = ConfigDict(frozen=True)

    available: bool
    status: Literal["measured_ground_pass_baseline", "unavailable_ball", "invalid_target", "stopped_out_of_bounds"]
    speed_mps: float
    ball_positions_m: List[Optional[List[float]]]
    arrival_time_sec: Optional[float] = None
    stopped_out_of_bounds: bool = False
    model_assumption: str = "uncalibrated_constant_speed_ground_pass_no_spin_or_offside"


class SensitivitySummary(BaseModel):
    """Seeded parameter-range model sensitivity (strictly NOT empirical confidence intervals)."""
    model_config = ConfigDict(frozen=True)

    available: bool
    seed: int
    executed_samples: int
    status_label: Literal["model_parameter_sensitivity_not_empirical_confidence"] = (
        "model_parameter_sensitivity_not_empirical_confidence"
    )
    delta_ppcf_min: Optional[float] = None
    delta_ppcf_median: Optional[float] = None
    delta_ppcf_max: Optional[float] = None
    danger_delta_m2_min: Optional[float] = None
    danger_delta_m2_median: Optional[float] = None
    danger_delta_m2_max: Optional[float] = None


def step_agent_bounded_euler(
    *,
    p: np.ndarray,
    v: np.ndarray,
    desired_v: np.ndarray,
    dt: float,
    pitch_length_m: float,
    pitch_width_m: float,
    cfg: PhysicsSimConfig,
) -> Tuple[np.ndarray, np.ndarray, float, float, bool, bool]:
    """
    Shared single-step bounded semi-implicit Euler update obeying speed, accel/decel,
    sharp-reversal braking, turn-rate steering, and pitch boundaries.
    Returns `(p_next, v_next, step_speed, step_accel, clamped, rejected_oob)`.
    """
    cur_speed = float(np.hypot(v[0], v[1]))
    des_speed_mag = float(np.hypot(desired_v[0], desired_v[1]))
    steered_v = desired_v
    braking_reversal = False
    if cur_speed > 0.35 and des_speed_mag > 0.35:
        theta_cur = float(np.arctan2(v[1], v[0]))
        theta_des = float(np.arctan2(desired_v[1], desired_v[0]))
        dtheta = float((theta_des - theta_cur + np.pi) % (2.0 * np.pi) - np.pi)
        if abs(dtheta) > 0.5 * np.pi:
            steered_v = np.zeros(2, dtype=float)
            braking_reversal = True
        else:
            max_turn = cfg.max_turn_rate_rad_s * dt
            if abs(dtheta) > max_turn:
                theta_new = theta_cur + np.sign(dtheta) * max_turn
                steered_v = np.array([np.cos(theta_new), np.sin(theta_new)], dtype=float) * des_speed_mag

    dv = steered_v - v
    dv_mag = float(np.hypot(dv[0], dv[1]))
    braking = braking_reversal or (des_speed_mag < cur_speed)
    a_cap = cfg.max_decel_mps2 if braking else cfg.max_accel_mps2
    max_dv = a_cap * dt
    if dv_mag > max_dv and dv_mag > 1e-12:
        dv = dv * (max_dv / dv_mag)
    v_next = v + dv

    next_speed = float(np.hypot(v_next[0], v_next[1]))
    if next_speed > cfg.max_speed_mps and next_speed > 1e-12:
        v_next = v_next * (cfg.max_speed_mps / next_speed)
        next_speed = cfg.max_speed_mps

    accel_step = float(np.hypot(v_next[0] - v[0], v_next[1] - v[1])) / dt
    p_next = p + v_next * dt

    clamped = False
    rejected_oob = False
    oob = (
        p_next[0] < 0.0 or p_next[0] > pitch_length_m
        or p_next[1] < 0.0 or p_next[1] > pitch_width_m
    )
    if oob:
        if cfg.pitch_boundary_policy == "reject":
            rejected_oob = True
            return p.copy(), v.copy(), next_speed, accel_step, False, True
        if p_next[0] < 0.0 or p_next[0] > pitch_length_m:
            p_next[0] = float(np.clip(p_next[0], 0.0, pitch_length_m))
            v_next[0] = 0.0
        if p_next[1] < 0.0 or p_next[1] > pitch_width_m:
            p_next[1] = float(np.clip(p_next[1], 0.0, pitch_width_m))
            v_next[1] = 0.0
        clamped = True
    return p_next, v_next, next_speed, accel_step, clamped, rejected_oob


def integrate_single_agent_pursuit(
    *,
    p0_xy_m: np.ndarray,
    v0_mps: Optional[np.ndarray],
    v0_valid: bool,
    target_xy_m: np.ndarray,
    times_sec: np.ndarray,
    pitch_length_m: float,
    pitch_width_m: float,
    config: Optional[PhysicsSimConfig] = None,
) -> PhysicsTrajectoryResult:
    """
    Integrates a single agent from initial `(p0, v0)` toward `target_xy_m` along actual
    frame timestamps `times_sec` using semi-implicit Euler bounded by max speed,
    acceleration/deceleration, and angular turn-rate.
    """
    cfg = config or PhysicsSimConfig()
    ts = np.asarray(times_sec, dtype=float)
    n_steps = len(ts)
    if n_steps < 1:
        raise ValueError("times_sec must contain at least 1 timestamp.")

    p = np.asarray(p0_xy_m, dtype=float)[:2].copy()
    if not (np.isfinite(p[0]) and np.isfinite(p[1])):
        raise ValueError("Initial player position p0_xy_m must be finite.")
    tgt = np.asarray(target_xy_m, dtype=float)[:2].copy()
    if not (np.isfinite(tgt[0]) and np.isfinite(tgt[1])):
        raise ValueError("target_xy_m must be finite.")

    assumed_zero = False
    if v0_mps is not None and v0_valid and np.isfinite(v0_mps[0]) and np.isfinite(v0_mps[1]):
        v = np.asarray(v0_mps, dtype=float)[:2].copy()
        sp0 = float(np.hypot(v[0], v[1]))
        if sp0 > cfg.max_speed_mps:
            v *= cfg.max_speed_mps / sp0
    else:
        v = np.zeros(2, dtype=float)
        assumed_zero = True

    positions: List[List[float]] = [[float(p[0]), float(p[1])]]
    velocities: List[List[float]] = [[float(v[0]), float(v[1])]]
    dts: List[float] = [0.0]

    init_dist = float(np.hypot(tgt[0] - p[0], tgt[1] - p[1]))
    total_time = float(ts[-1] - ts[0]) if n_steps >= 2 else 0.0
    min_req_speed = (init_dist / total_time) if total_time > 1e-6 else (0.0 if init_dist <= cfg.stop_radius_m else float("inf"))

    reached = bool(init_dist <= cfg.stop_radius_m)
    time_to_reach: Optional[float] = 0.0 if reached else None
    clamped_steps = 0
    max_realized_speed = float(np.hypot(v[0], v[1]))
    max_realized_accel = 0.0
    rejected_oob = False

    t_elapsed = 0.0
    for k in range(1, n_steps):
        dt = float(ts[k] - ts[k - 1])
        if not np.isfinite(dt) or dt <= 1e-6:
            raise ValueError(f"Invalid non-positive or non-finite timestep dt={dt} at step {k}.")
        dts.append(dt)
        t_elapsed += dt

        to_tgt = tgt - p
        dist = float(np.hypot(to_tgt[0], to_tgt[1]))
        if dist <= cfg.stop_radius_m:
            # Smoothly decelerate to halt inside stop radius
            desired_v = np.zeros(2, dtype=float)
            if not reached:
                reached = True
                time_to_reach = round(t_elapsed, 4)
        else:
            direction = to_tgt / dist
            # Braking envelope so agent doesn't overshoot target continuously
            brake_cap = float(np.sqrt(2.0 * cfg.max_decel_mps2 * dist))
            des_speed = min(cfg.max_speed_mps, brake_cap)
            desired_v = direction * des_speed

        p_next, v_next, next_speed, accel_step, step_clamped, step_rejected = step_agent_bounded_euler(
            p=p,
            v=v,
            desired_v=desired_v,
            dt=dt,
            pitch_length_m=pitch_length_m,
            pitch_width_m=pitch_width_m,
            cfg=cfg,
        )
        if accel_step > max_realized_accel:
            max_realized_accel = accel_step
        if next_speed > max_realized_speed:
            max_realized_speed = next_speed
        if step_rejected:
            rejected_oob = True
            break
        if step_clamped:
            clamped_steps += 1

        p = p_next
        v = v_next
        positions.append([float(p[0]), float(p[1])])
        velocities.append([float(v[0]), float(v[1])])

        if not reached and float(np.hypot(tgt[0] - p[0], tgt[1] - p[1])) <= cfg.stop_radius_m:
            reached = True
            time_to_reach = round(t_elapsed, 4)

    final_dist = float(np.hypot(tgt[0] - p[0], tgt[1] - p[1]))
    phys_feasible = not rejected_oob
    reachable_horizon = bool(reached or final_dist <= cfg.stop_radius_m)

    if rejected_oob:
        reason = "rejected_out_of_pitch_bounds"
    elif reachable_horizon:
        reason = "target_reached_within_physics_bounds"
    else:
        reason = "bounded_pursuit_target_unreachable_within_horizon"

    return PhysicsTrajectoryResult(
        physically_feasible=phys_feasible,
        target_reachable_within_horizon=reachable_horizon,
        reached_target=reached,
        feasibility_reason=reason,
        time_to_reach_sec=time_to_reach,
        final_distance_to_target_m=round(final_dist, 4),
        min_required_speed_mps=round(min_req_speed, 4) if np.isfinite(min_req_speed) else 999.0,
        max_realized_speed_mps=round(max_realized_speed, 4),
        max_realized_accel_mps2=round(max_realized_accel, 4),
        clamped_steps=clamped_steps,
        initial_velocity_assumed_zero=assumed_zero,
        positions_m=positions,
        velocities_mps=velocities,
        dts_sec=dts,
    )


def simulate_ball_ground_pass_baseline(
    *,
    ball_xy_0: Optional[np.ndarray],
    ball_valid: bool,
    target_xy_m: np.ndarray,
    times_sec: np.ndarray,
    speed_mps: float = 15.0,
    pitch_length_m: float = 105.0,
    pitch_width_m: float = 68.0,
) -> BallPassBaselineResult:
    """Simple constant-speed linear ball travel-time trajectory stopping at target or OOB."""
    if not ball_valid or ball_xy_0 is None or not (np.isfinite(ball_xy_0[0]) and np.isfinite(ball_xy_0[1])):
        return BallPassBaselineResult(available=False, status="unavailable_ball", speed_mps=float(speed_mps), ball_positions_m=[])
    tgt = np.asarray(target_xy_m, dtype=float)[:2]
    if not (np.isfinite(tgt[0]) and np.isfinite(tgt[1])) or speed_mps <= 0.0:
        return BallPassBaselineResult(available=False, status="invalid_target", speed_mps=float(speed_mps), ball_positions_m=[])

    b0 = np.asarray(ball_xy_0, dtype=float)[:2]
    vec = tgt - b0
    dist = float(np.hypot(vec[0], vec[1]))
    u = vec / dist if dist > 1e-9 else np.zeros(2, dtype=float)
    total_dur = dist / float(speed_mps) if dist > 1e-9 else 0.0

    ts = np.asarray(times_sec, dtype=float)
    t0 = float(ts[0])
    out_pos: List[Optional[List[float]]] = []
    oob_hit = False
    for t in ts:
        elapsed = max(0.0, float(t - t0))
        if elapsed >= total_dur:
            pt = tgt.copy()
        else:
            pt = b0 + u * (float(speed_mps) * elapsed)
        if not (0.0 <= pt[0] <= pitch_length_m and 0.0 <= pt[1] <= pitch_width_m):
            oob_hit = True
            out_pos.append(None)
        else:
            out_pos.append([float(pt[0]), float(pt[1])])

    return BallPassBaselineResult(
        available=not oob_hit,
        status="stopped_out_of_bounds" if oob_hit else "measured_ground_pass_baseline",
        speed_mps=float(speed_mps),
        ball_positions_m=out_pos,
        arrival_time_sec=round(total_dur, 4) if not oob_hit else None,
        stopped_out_of_bounds=oob_hit,
    )


def run_seeded_parameter_sensitivity(
    *,
    seed: int,
    num_samples: int,
    base_config: PhysicsSimConfig,
    evaluator_fn: Callable[[PhysicsSimConfig], Tuple[Optional[float], Optional[float]]],
) -> SensitivitySummary:
    """
    Runs deterministic seeded sensitivity over physical speed/acceleration bounds
    (`max_speed +/- 1.0 m/s`, `max_accel +/- 0.8 m/s^2`). Never reports empirical CI.
    """
    if num_samples <= 0:
        return SensitivitySummary(available=False, seed=seed, executed_samples=0)

    rng = np.random.default_rng(int(seed))
    deltas_ppcf: List[float] = []
    deltas_danger: List[float] = []
    for _ in range(int(num_samples)):
        sp = float(np.clip(base_config.max_speed_mps + rng.uniform(-1.0, 1.0), 4.5, 11.5))
        ac = float(np.clip(base_config.max_accel_mps2 + rng.uniform(-0.8, 0.8), 2.0, 7.5))
        cfg_i = base_config.model_copy(update={"max_speed_mps": sp, "max_accel_mps2": ac})
        dp, dd = evaluator_fn(cfg_i)
        if dp is not None and np.isfinite(dp):
            deltas_ppcf.append(float(dp))
        if dd is not None and np.isfinite(dd):
            deltas_danger.append(float(dd))

    return SensitivitySummary(
        available=len(deltas_ppcf) > 0,
        seed=int(seed),
        executed_samples=int(num_samples),
        delta_ppcf_min=round(float(np.min(deltas_ppcf)), 4) if deltas_ppcf else None,
        delta_ppcf_median=round(float(np.median(deltas_ppcf)), 4) if deltas_ppcf else None,
        delta_ppcf_max=round(float(np.max(deltas_ppcf)), 4) if deltas_ppcf else None,
        danger_delta_m2_min=round(float(np.min(deltas_danger)), 2) if deltas_danger else None,
        danger_delta_m2_median=round(float(np.median(deltas_danger)), 2) if deltas_danger else None,
        danger_delta_m2_max=round(float(np.max(deltas_danger)), 2) if deltas_danger else None,
    )
