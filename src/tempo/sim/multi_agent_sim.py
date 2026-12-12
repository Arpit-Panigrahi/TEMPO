"""
Reactive Multi-Agent Simulation (Phase 08).

Executes simultaneous, order-invariant multi-agent rollouts over attacking and defending
players using ONLY initial observed state + simulated rollout states (never consulting
future observed trajectories). Enforces bounded speed, acceleration, deceleration,
turn-rate, pitch boundaries, and personal-space separation via `step_agent_bounded_euler`.

Provides two distinct rule-based policy baselines (`reactive_balanced_cover` vs
`reactive_aggressive_press`) without claiming learned tactical behavior or fake offside
verdicts. Handles missing/uncertain ball states explicitly.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Literal, Optional, Tuple
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from tempo.sim.physics_sim import PhysicsSimConfig, step_agent_bounded_euler


MULTI_AGENT_SIM_VERSION = "8.0.0"

ReactivePolicyName = Literal["reactive_balanced_cover", "reactive_aggressive_press"]


class MultiAgentSimConfig(BaseModel):
    """Versioned frozen configuration for simultaneous reactive rollouts."""
    model_config = ConfigDict(frozen=True)

    model_version: str = MULTI_AGENT_SIM_VERSION
    policy_name: ReactivePolicyName = "reactive_balanced_cover"
    physics: PhysicsSimConfig = Field(default_factory=PhysicsSimConfig)
    personal_space_m: float = Field(default=1.4, gt=0.0)
    repulsion_strength_mps: float = Field(default=2.2, ge=0.0)
    carrier_control_radius_m: float = Field(default=2.5, gt=0.0)
    ball_friction_per_sec: float = Field(default=0.85, gt=0.0, le=1.0)
    jitter_mps: float = Field(default=0.0, ge=0.0)
    model_label: Literal["rule_based_reactive_uncalibrated_v1"] = "rule_based_reactive_uncalibrated_v1"

    def config_digest(self) -> str:
        return hashlib.sha256(
            json.dumps(self.model_dump(mode="json"), sort_keys=True).encode("utf-8")
        ).hexdigest()[:12]


class MultiAgentRolloutResult(BaseModel):
    """Simulated multi-agent rollout across `T` timesteps strictly from initial snapshot."""
    model_config = ConfigDict(frozen=True)

    schema_version: str = MULTI_AGENT_SIM_VERSION
    policy_name: ReactivePolicyName
    seed: int
    physically_feasible: bool
    max_realized_speed_mps: float
    max_realized_accel_mps2: float
    min_inter_agent_dist_m: Optional[float]
    ball_available: bool
    ball_fallback_reason: Optional[str] = None
    att_positions_m: np.ndarray
    att_velocities_mps: np.ndarray
    def_positions_m: np.ndarray
    def_velocities_mps: np.ndarray
    ball_positions_m: np.ndarray

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)


def _separation_repulsion(
    idx: int,
    own_pos: np.ndarray,
    all_pts: np.ndarray,
    min_space_m: float,
    strength: float,
) -> np.ndarray:
    """Computes simultaneous personal-space repulsion without order dependence."""
    if len(all_pts) <= 1 or strength <= 0.0:
        return np.zeros(2, dtype=float)
    diffs = own_pos - all_pts  # (M, 2)
    dists = np.linalg.norm(diffs, axis=1)
    rep = np.zeros(2, dtype=float)
    for j, d in enumerate(dists):
        if j == idx or d >= min_space_m:
            continue
        if d > 1e-6:
            rep += (diffs[j] / d) * strength * ((min_space_m - d) / min_space_m)
    return rep


def simulate_reactive_multi_agent(
    *,
    att_p0_m: np.ndarray,
    att_v0_mps: np.ndarray,
    att_xy_valid: np.ndarray,
    att_vel_valid: np.ndarray,
    def_p0_m: np.ndarray,
    def_v0_mps: np.ndarray,
    def_xy_valid: np.ndarray,
    def_vel_valid: np.ndarray,
    ball_p0_m: Optional[np.ndarray],
    ball_v0_mps: Optional[np.ndarray],
    ball_xy_valid0: bool,
    ball_vel_valid0: bool,
    times_sec: np.ndarray,
    pitch_length_m: float,
    pitch_width_m: float,
    intervened_def_idx: Optional[int] = None,
    intervened_target_xy_m: Optional[np.ndarray] = None,
    seed: int = 0,
    config: Optional[MultiAgentSimConfig] = None,
) -> MultiAgentRolloutResult:
    """
    Integrates all valid attacking and defending agents simultaneously from initial frame 0
    over `times_sec`. Strictly never accesses observed frames > 0 (zero future leakage).
    """
    cfg = config or MultiAgentSimConfig()
    ts = np.asarray(times_sec, dtype=float)
    T = len(ts)
    if T < 1:
        raise ValueError("times_sec must contain at least 1 timestamp.")

    Na = len(att_p0_m)
    Nd = len(def_p0_m)
    att_pos = np.full((T, Na, 2), np.nan, dtype=float)
    att_vel = np.full((T, Na, 2), np.nan, dtype=float)
    def_pos = np.full((T, Nd, 2), np.nan, dtype=float)
    def_vel = np.full((T, Nd, 2), np.nan, dtype=float)
    ball_pos = np.full((T, 2), np.nan, dtype=float)

    a_mask = np.asarray(att_xy_valid, dtype=bool) & np.isfinite(att_p0_m[:, 0]) & np.isfinite(att_p0_m[:, 1])
    d_mask = np.asarray(def_xy_valid, dtype=bool) & np.isfinite(def_p0_m[:, 0]) & np.isfinite(def_p0_m[:, 1])

    att_pos[0, a_mask] = att_p0_m[a_mask, :2]
    def_pos[0, d_mask] = def_p0_m[d_mask, :2]

    for i in range(Na):
        if a_mask[i]:
            v0 = att_v0_mps[i, :2] if (att_vel_valid[i] and np.isfinite(att_v0_mps[i, 0]) and np.isfinite(att_v0_mps[i, 1])) else np.zeros(2)
            sp = float(np.hypot(v0[0], v0[1]))
            att_vel[0, i] = v0 * (cfg.physics.max_speed_mps / sp) if sp > cfg.physics.max_speed_mps else v0
    for i in range(Nd):
        if d_mask[i]:
            v0 = def_v0_mps[i, :2] if (def_vel_valid[i] and np.isfinite(def_v0_mps[i, 0]) and np.isfinite(def_v0_mps[i, 1])) else np.zeros(2)
            sp = float(np.hypot(v0[0], v0[1]))
            def_vel[0, i] = v0 * (cfg.physics.max_speed_mps / sp) if sp > cfg.physics.max_speed_mps else v0

    b_ok = bool(ball_xy_valid0 and ball_p0_m is not None and np.isfinite(ball_p0_m[0]) and np.isfinite(ball_p0_m[1]))
    ball_v = np.zeros(2, dtype=float)
    if b_ok:
        ball_pos[0] = np.asarray(ball_p0_m, dtype=float)[:2]
        if ball_vel_valid0 and ball_v0_mps is not None and np.isfinite(ball_v0_mps[0]) and np.isfinite(ball_v0_mps[1]):
            ball_v = np.asarray(ball_v0_mps, dtype=float)[:2].copy()
    ball_fallback_reason = None if b_ok else "ball_invalid_at_start_goal_reference_fallback"

    goal_xy = np.array([pitch_length_m, pitch_width_m * 0.5], dtype=float)
    rng = np.random.default_rng(int(seed))
    max_speed = 0.0
    max_accel = 0.0
    min_pair_dist: Optional[float] = None
    feasible = True

    is_aggressive = cfg.policy_name == "reactive_aggressive_press"
    press_radius = 18.0 if is_aggressive else 12.0
    press_speed = 7.2 if is_aggressive else 5.8
    att_support_speed = 6.5 if is_aggressive else 5.5

    for k in range(1, T):
        dt = float(ts[k] - ts[k - 1])
        if not np.isfinite(dt) or dt <= 1e-6:
            raise ValueError(f"Invalid timestep dt={dt} at step {k}.")

        # Frozen previous snapshot guarantees zero order dependence
        ap_prev = att_pos[k - 1]
        av_prev = att_vel[k - 1]
        dp_prev = def_pos[k - 1]
        dv_prev = def_vel[k - 1]
        bp_prev = ball_pos[k - 1] if b_ok else None

        valid_att_idxs = np.where(a_mask)[0]
        valid_def_idxs = np.where(d_mask)[0]
        all_valid_pts = np.vstack([
            ap_prev[valid_att_idxs] if len(valid_att_idxs) else np.empty((0, 2)),
            dp_prev[valid_def_idxs] if len(valid_def_idxs) else np.empty((0, 2)),
        ])

        if len(all_valid_pts) >= 2:
            dmat = np.linalg.norm(all_valid_pts[:, None, :] - all_valid_pts[None, :, :], axis=-1)
            np.fill_diagonal(dmat, np.inf)
            cur_min = float(np.min(dmat))
            if min_pair_dist is None or cur_min < min_pair_dist:
                min_pair_dist = cur_min

        # Identify simulated ball carrier if ball valid
        carrier_att_idx: Optional[int] = None
        if bp_prev is not None and len(valid_att_idxs) > 0:
            dists_ball = np.linalg.norm(ap_prev[valid_att_idxs] - bp_prev, axis=1)
            best_a = int(np.argmin(dists_ball))
            if dists_ball[best_a] <= cfg.carrier_control_radius_m:
                carrier_att_idx = int(valid_att_idxs[best_a])

        # Compute defending team's approximate line height for support runs
        def_line_x = float(np.median(dp_prev[valid_def_idxs, 0])) if len(valid_def_idxs) > 0 else pitch_length_m * 0.75

        # Update attackers simultaneously from frozen state
        for slot_pos, a_idx in enumerate(valid_att_idxs):
            p_cur = ap_prev[a_idx]
            v_cur = av_prev[a_idx]
            rep = _separation_repulsion(slot_pos, p_cur, all_valid_pts, cfg.personal_space_m, cfg.repulsion_strength_mps)

            if carrier_att_idx == a_idx and bp_prev is not None:
                # Carrier drives toward attacking goal while steering around closest presser
                to_goal = goal_xy - p_cur
                d_g = float(np.linalg.norm(to_goal))
                dir_g = to_goal / d_g if d_g > 1e-6 else np.array([1.0, 0.0])
                evade = np.zeros(2, dtype=float)
                if len(valid_def_idxs) > 0:
                    d_defs = np.linalg.norm(dp_prev[valid_def_idxs] - p_cur, axis=1)
                    close_i = int(np.argmin(d_defs))
                    if d_defs[close_i] < 6.0:
                        away_vec = p_cur - dp_prev[valid_def_idxs[close_i]]
                        dn = float(np.linalg.norm(away_vec))
                        if dn > 1e-6:
                            evade = (away_vec / dn) * 2.5
                des_v = dir_g * 5.8 + evade + rep
            else:
                # Support attackers advance into open vertical/diagonal channels toward def_line
                target_x = min(pitch_length_m - 4.0, max(p_cur[0] + 2.0, def_line_x + (1.5 if is_aggressive else -1.5)))
                tgt_pt = np.array([target_x, p_cur[1]], dtype=float)
                to_t = tgt_pt - p_cur
                dn = float(np.linalg.norm(to_t))
                des_v = ((to_t / dn) * att_support_speed if dn > 1.0 else np.zeros(2)) + rep

            if cfg.jitter_mps > 0.0:
                des_v = des_v + rng.normal(0.0, cfg.jitter_mps, size=2)

            p_next, v_next, sp, ac, _, rej = step_agent_bounded_euler(
                p=p_cur, v=v_cur, desired_v=des_v, dt=dt,
                pitch_length_m=pitch_length_m, pitch_width_m=pitch_width_m, cfg=cfg.physics,
            )
            if rej:
                feasible = False
            max_speed = max(max_speed, sp)
            max_accel = max(max_accel, ac)
            att_pos[k, a_idx] = p_next
            att_vel[k, a_idx] = v_next

        # Determine pressing defender (nearest valid non-intervened defender to ball)
        press_def_idxs: set[int] = set()
        if bp_prev is not None and len(valid_def_idxs) > 0:
            non_int = [int(di) for di in valid_def_idxs if di != intervened_def_idx]
            if non_int:
                dists_d = np.linalg.norm(dp_prev[non_int] - bp_prev, axis=1)
                order_d = np.argsort(dists_d)
                if dists_d[order_d[0]] <= press_radius:
                    press_def_idxs.add(non_int[int(order_d[0])])
                if is_aggressive and len(order_d) > 1 and dists_d[order_d[1]] <= press_radius * 0.85:
                    press_def_idxs.add(non_int[int(order_d[1])])

        # Intervened defender reference position to coordinate line cover
        int_pos_prev = (
            dp_prev[intervened_def_idx]
            if (intervened_def_idx is not None and 0 <= intervened_def_idx < Nd and d_mask[intervened_def_idx])
            else None
        )

        # Update defenders simultaneously
        for slot_offset, d_idx in enumerate(valid_def_idxs):
            p_cur = dp_prev[d_idx]
            v_cur = dv_prev[d_idx]
            rep = _separation_repulsion(
                len(valid_att_idxs) + slot_offset, p_cur, all_valid_pts,
                cfg.personal_space_m, cfg.repulsion_strength_mps,
            )

            if intervened_def_idx is not None and d_idx == intervened_def_idx and intervened_target_xy_m is not None:
                tgt = np.asarray(intervened_target_xy_m, dtype=float)[:2]
                to_t = tgt - p_cur
                dist = float(np.linalg.norm(to_t))
                if dist <= cfg.physics.stop_radius_m:
                    des_v = np.zeros(2, dtype=float)
                else:
                    brake = float(np.sqrt(2.0 * cfg.physics.max_decel_mps2 * dist))
                    des_v = (to_t / dist) * min(cfg.physics.max_speed_mps, brake)
            elif d_idx in press_def_idxs and bp_prev is not None:
                to_b = bp_prev - p_cur
                db = float(np.linalg.norm(to_b))
                des_v = ((to_b / db) * press_speed if db > 0.5 else np.zeros(2)) + rep
            else:
                # Line cover & compactness reaction relative to ball / intervened teammate
                if int_pos_prev is not None:
                    # Subtle lateral/depth shift toward stabilizing channel between int_pos and ball/goal
                    ref_x = 0.5 * (int_pos_prev[0] + (bp_prev[0] if bp_prev is not None else def_line_x))
                    tgt_x = 0.6 * p_cur[0] + 0.4 * float(np.clip(ref_x + 4.0, 5.0, pitch_length_m - 2.0))
                else:
                    tgt_x = p_cur[0] + (0.8 if is_aggressive else -0.5)
                # Also shadow closest attacker vertically
                tgt_y = p_cur[1]
                if len(valid_att_idxs) > 0:
                    nearest_a = valid_att_idxs[int(np.argmin(np.linalg.norm(ap_prev[valid_att_idxs] - p_cur, axis=1)))]
                    tgt_y = 0.7 * p_cur[1] + 0.3 * ap_prev[nearest_a, 1]
                to_cov = np.array([tgt_x, tgt_y], dtype=float) - p_cur
                dc = float(np.linalg.norm(to_cov))
                des_v = ((to_cov / dc) * 4.5 if dc > 0.5 else np.zeros(2)) + rep

            if cfg.jitter_mps > 0.0:
                des_v = des_v + rng.normal(0.0, cfg.jitter_mps, size=2)

            p_next, v_next, sp, ac, _, rej = step_agent_bounded_euler(
                p=p_cur, v=v_cur, desired_v=des_v, dt=dt,
                pitch_length_m=pitch_length_m, pitch_width_m=pitch_width_m, cfg=cfg.physics,
            )
            if rej:
                feasible = False
            max_speed = max(max_speed, sp)
            max_accel = max(max_accel, ac)
            def_pos[k, d_idx] = p_next
            def_vel[k, d_idx] = v_next

        # Update simulated ball cleanly (carries with carrier or coasts damped)
        if b_ok and bp_prev is not None:
            if carrier_att_idx is not None:
                c_pos = att_pos[k, carrier_att_idx]
                c_vel = att_vel[k, carrier_att_idx]
                ball_v = c_vel.copy()
                vn = float(np.hypot(c_vel[0], c_vel[1]))
                offset = (c_vel / vn * 0.4) if vn > 0.2 else np.array([0.4, 0.0])
                b_next = c_pos + offset
            else:
                ball_v = ball_v * (cfg.ball_friction_per_sec ** dt)
                b_next = bp_prev + ball_v * dt
            ball_pos[k, 0] = float(np.clip(b_next[0], 0.0, pitch_length_m))
            ball_pos[k, 1] = float(np.clip(b_next[1], 0.0, pitch_width_m))

    return MultiAgentRolloutResult(
        policy_name=cfg.policy_name,
        seed=int(seed),
        physically_feasible=feasible,
        max_realized_speed_mps=round(max_speed, 4),
        max_realized_accel_mps2=round(max_accel, 4),
        min_inter_agent_dist_m=round(min_pair_dist, 4) if min_pair_dist is not None else None,
        ball_available=b_ok,
        ball_fallback_reason=ball_fallback_reason,
        att_positions_m=att_pos,
        att_velocities_mps=att_vel,
        def_positions_m=def_pos,
        def_velocities_mps=def_vel,
        ball_positions_m=ball_pos,
    )
