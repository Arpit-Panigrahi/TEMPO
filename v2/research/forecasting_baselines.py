"""V2-002H Fixed-baseline short-horizon observed-trajectory forecasting & case-study evaluation.

Evaluates four unfitted, strictly past-only rollout baselines on V2-002A anchor keys:
- F0: stationary x(t+h) = x(t)
- F1: constant velocity x(t) + v(t) * h (unclipped raw past-only v)
- F2: acceleration-limited semi-implicit Euler physics (capped past-only backward a <= a_cap,
      1-Lipschitz projection onto effective speed cap c_i = max(v_max, ||v_0||))
- F3: simple reactive symmetric multi-player baseline (velocity damping + bounded pairwise separation,
      predicted-state-only rollouts, NO learned tactical roles, NO future ground truth)

OUTPUT CLASS: ASSUMPTION_CONDITIONAL / HYPOTHETICAL case study (`exploratory` only;
interventions and counterfactual scenarios remain HARD-BLOCKED).
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from v2.contracts.tracking import Match
from v2.features.geometry import summarize_point_cloud

FORECASTING_VERSION = 'v2-002h.forecasting.1'
FORECASTING_OUTPUT_CLASS = 'ASSUMPTION_CONDITIONAL'
DEFAULT_HORIZON_STEPS: Tuple[Tuple[float, int], ...] = ((0.4, 10), (1.0, 25), (2.0, 50))
DEFAULT_HORIZON_TIME_TOL_S = 0.04
DEFAULT_MAX_FRAME_GAP_S = 0.25
DEFAULT_ACCEL_CAP_MPS2 = 3.0
DEFAULT_VMAX_MPS = 7.0
DEFAULT_SEPARATION_RADIUS_M = 4.0
DEFAULT_SEPARATION_GAIN_MPS2 = 2.0
DEFAULT_VELOCITY_DAMPING_PER_S = 0.5
DEFAULT_PROXIMITY_THRESHOLD_M = 1.0
MODEL_NAMES: Tuple[str, ...] = ('F0_stationary', 'F1_constant_velocity', 'F2_accel_limited_physics', 'F3_reactive_proximity')


@dataclass(frozen=True)
class ForecastConfig:
    """Explicit predeclared constants for F0-F3 short-horizon observed trajectory evaluation."""

    horizon_steps: Tuple[Tuple[float, int], ...] = DEFAULT_HORIZON_STEPS
    horizon_time_tolerance_s: float = DEFAULT_HORIZON_TIME_TOL_S
    max_frame_gap_s: float = DEFAULT_MAX_FRAME_GAP_S
    accel_cap_mps2: float = DEFAULT_ACCEL_CAP_MPS2
    nominal_vmax_mps: float = DEFAULT_VMAX_MPS
    reactive_separation_radius_m: float = DEFAULT_SEPARATION_RADIUS_M
    reactive_separation_gain_mps2: float = DEFAULT_SEPARATION_GAIN_MPS2
    reactive_velocity_damping_per_s: float = DEFAULT_VELOCITY_DAMPING_PER_S
    proximity_violation_m: float = DEFAULT_PROXIMITY_THRESHOLD_M
    model_version: str = FORECASTING_VERSION

    def __post_init__(self) -> None:
        if not math.isfinite(self.accel_cap_mps2) or self.accel_cap_mps2 < 0.0:
            raise ValueError('accel_cap_mps2 must be finite >= 0')
        if not math.isfinite(self.nominal_vmax_mps) or self.nominal_vmax_mps <= 0.0:
            raise ValueError('nominal_vmax_mps must be finite > 0')
        if not math.isfinite(self.max_frame_gap_s) or self.max_frame_gap_s <= 0.0:
            raise ValueError('max_frame_gap_s must be positive finite')
        if not math.isfinite(self.reactive_separation_radius_m) or self.reactive_separation_radius_m <= 0.0:
            raise ValueError('reactive_separation_radius_m must be positive finite')

    def to_dict(self) -> Dict[str, Any]:
        return {
            'model_version': self.model_version,
            'output_class': FORECASTING_OUTPUT_CLASS,
            'horizon_steps_at_25hz': [{'horizon_s': float(h), 'step_offset': int(s)} for h, s in self.horizon_steps],
            'horizon_time_tolerance_s': float(self.horizon_time_tolerance_s),
            'max_frame_gap_s': float(self.max_frame_gap_s),
            'accel_cap_mps2': float(self.accel_cap_mps2),
            'nominal_vmax_mps': float(self.nominal_vmax_mps),
            'reactive_params': {
                'separation_radius_m': float(self.reactive_separation_radius_m),
                'separation_gain_mps2': float(self.reactive_separation_gain_mps2),
                'velocity_damping_per_s': float(self.reactive_velocity_damping_per_s),
                'role_policy': 'symmetric_no_roles_predicted_state_only',
            },
            'integration_method': 'semi_implicit_euler_native_cadence_with_lipschitz_speed_ball_projection',
            'proximity_violation_m': float(self.proximity_violation_m),
            'intervention_gate_status': 'BLOCKED_INSUFFICIENT_CORPUS_AND_LABELS',
        }


def _cap_vector_norms(arr: np.ndarray, max_norms: np.ndarray) -> np.ndarray:
    """1-Lipschitz Euclidean ball projection row-wise for shape (P, 2)."""
    norms = np.hypot(arr[:, 0], arr[:, 1])
    scale = np.where(norms > max_norms, max_norms / np.maximum(norms, 1e-300), 1.0)
    return arr * scale[:, None]


def extract_past_kinematics_for_anchor(
    match: Match,
    anchor_idx: int,
    config: ForecastConfig,
) -> Dict[str, Any]:
    """Extract strictly past-only (x0, v0, a0_raw) in canonical sorted player_id order."""
    if not isinstance(anchor_idx, int) or not (0 <= anchor_idx < len(match.keys)):
        raise IndexError(f'anchor_idx {anchor_idx} out of range')

    period = match.keys[anchor_idx][0]
    t0 = float(match.timestamps[anchor_idx])
    has_prev = (
        anchor_idx >= 1
        and match.keys[anchor_idx - 1][0] == period
        and 0.0 < (t0 - float(match.timestamps[anchor_idx - 1])) <= config.max_frame_gap_s
    )
    dt_prev = (t0 - float(match.timestamps[anchor_idx - 1])) if has_prev else None

    eligible_cols: List[int] = []
    eligible_pids: List[str] = []
    eligible_teams: List[str] = []
    x0_list: List[np.ndarray] = []
    v0_list: List[np.ndarray] = []
    a0_list: List[np.ndarray] = []

    for j, p in enumerate(match.players):
        if not bool(match.valid[anchor_idx, j]) or not bool(match.velocity_valid[anchor_idx, j]):
            continue
        if not has_prev or not bool(match.velocity_valid[anchor_idx - 1, j]):
            continue
        assert dt_prev is not None
        x_j = np.asarray(match.xy[anchor_idx, j], dtype=float)
        v_j = np.asarray(match.velocity[anchor_idx, j], dtype=float)
        v_prev = np.asarray(match.velocity[anchor_idx - 1, j], dtype=float)
        if not (np.isfinite(x_j).all() and np.isfinite(v_j).all() and np.isfinite(v_prev).all()):
            continue
        a_j = (v_j - v_prev) / float(dt_prev)
        eligible_cols.append(j)
        eligible_pids.append(p.player_id)
        eligible_teams.append(p.team_id)
        x0_list.append(x_j)
        v0_list.append(v_j)
        a0_list.append(a_j)

    if eligible_cols:
        order = sorted(range(len(eligible_pids)), key=lambda k: eligible_pids[k])
        cols = tuple(eligible_cols[k] for k in order)
        pids = tuple(eligible_pids[k] for k in order)
        teams = tuple(eligible_teams[k] for k in order)
        x0 = np.stack([x0_list[k] for k in order], axis=0)
        v0 = np.stack([v0_list[k] for k in order], axis=0)
        a0 = np.stack([a0_list[k] for k in order], axis=0)
    else:
        cols = ()
        pids = ()
        teams = ()
        x0 = np.empty((0, 2), dtype=float)
        v0 = np.empty((0, 2), dtype=float)
        a0 = np.empty((0, 2), dtype=float)

    return {
        'cols': cols,
        'player_ids': pids,
        'team_ids': teams,
        'x0': x0,
        'v0': v0,
        'a0_raw': a0,
        'dt_prev_s': dt_prev,
    }


def rollout_baselines_over_steps(
    x0: np.ndarray,
    v0: np.ndarray,
    a0_raw: np.ndarray,
    step_dts_s: Sequence[float],
    config: ForecastConfig,
) -> Dict[str, Dict[str, np.ndarray]]:
    """Roll out F0-F3 strictly forward from (x0, v0, a0_raw) over native dt steps without future state."""
    p_cnt = x0.shape[0]
    n_steps = len(step_dts_s)
    if p_cnt == 0 or n_steps == 0:
        empty_pos = np.empty((n_steps, p_cnt, 2), dtype=float)
        empty_vel = np.empty((n_steps, p_cnt, 2), dtype=float)
        empty_acc = np.empty((n_steps, p_cnt, 2), dtype=float)
        return {m: {'pos': empty_pos.copy(), 'vel': empty_vel.copy(), 'acc': empty_acc.copy()} for m in MODEL_NAMES}

    dts = np.asarray(step_dts_s, dtype=float)
    if (dts <= 0.0).any() or not np.isfinite(dts).all():
        raise ValueError('step_dts_s must all be positive finite')
    elapsed = np.cumsum(dts)

    s0 = np.hypot(v0[:, 0], v0[:, 1])
    c_eff = np.maximum(float(config.nominal_vmax_mps), s0)
    a_cap_arr = np.full((p_cnt,), float(config.accel_cap_mps2), dtype=float)

    # F0 Stationary
    f0_pos = np.broadcast_to(x0[None, :, :], (n_steps, p_cnt, 2)).copy()
    f0_vel = np.zeros((n_steps, p_cnt, 2), dtype=float)
    f0_acc = np.zeros((n_steps, p_cnt, 2), dtype=float)

    # F1 Constant Velocity (unclipped raw past-only v0)
    f1_pos = x0[None, :, :] + elapsed[:, None, None] * v0[None, :, :]
    f1_vel = np.broadcast_to(v0[None, :, :], (n_steps, p_cnt, 2)).copy()
    f1_acc = np.zeros((n_steps, p_cnt, 2), dtype=float)

    # F2 Acceleration-limited physics (semi-implicit Euler with 1-Lipschitz speed cap)
    f2_pos = np.zeros((n_steps, p_cnt, 2), dtype=float)
    f2_vel = np.zeros((n_steps, p_cnt, 2), dtype=float)
    f2_acc = np.zeros((n_steps, p_cnt, 2), dtype=float)
    a2_const = _cap_vector_norms(a0_raw, a_cap_arr)
    cur_x2 = x0.copy()
    cur_v2 = v0.copy()
    for k, dt in enumerate(dts):
        cand_v = cur_v2 + a2_const * float(dt)
        next_v = _cap_vector_norms(cand_v, c_eff)
        eff_a = (next_v - cur_v2) / float(dt)
        next_x = cur_x2 + next_v * float(dt)
        f2_pos[k] = next_x
        f2_vel[k] = next_v
        f2_acc[k] = eff_a
        cur_x2, cur_v2 = next_x, next_v

    # F3 Simple Reactive Multi-Player Proximity (symmetric pairwise repulsion + velocity damping)
    f3_pos = np.zeros((n_steps, p_cnt, 2), dtype=float)
    f3_vel = np.zeros((n_steps, p_cnt, 2), dtype=float)
    f3_acc = np.zeros((n_steps, p_cnt, 2), dtype=float)
    r_sep = float(config.reactive_separation_radius_m)
    k_sep = float(config.reactive_separation_gain_mps2)
    gamma = float(config.reactive_velocity_damping_per_s)
    cur_x3 = x0.copy()
    cur_v3 = v0.copy()
    for k, dt in enumerate(dts):
        # Symmetric pairwise separation from current predicted positions ONLY (no future state)
        diff = cur_x3[:, None, :] - cur_x3[None, :, :]  # (P, P, 2): vector from j to i
        dists = np.hypot(diff[:, :, 0], diff[:, :, 1])
        mask = (dists > 1e-12) & (dists < r_sep)
        # Force weight: k_sep * (r_sep - d) / r_sep * unit_vec
        w = np.where(mask, k_sep * ((r_sep - dists) / r_sep) / np.maximum(dists, 1e-12), 0.0)
        a_rep = np.sum(w[:, :, None] * diff, axis=1)
        a_total = a_rep - gamma * cur_v3
        a_clamped = _cap_vector_norms(a_total, a_cap_arr)
        next_v = _cap_vector_norms(cur_v3 + a_clamped * float(dt), c_eff)
        eff_a = (next_v - cur_v3) / float(dt)
        next_x = cur_x3 + next_v * float(dt)
        f3_pos[k] = next_x
        f3_vel[k] = next_v
        f3_acc[k] = eff_a
        cur_x3, cur_v3 = next_x, next_v

    return {
        'F0_stationary': {'pos': f0_pos, 'vel': f0_vel, 'acc': f0_acc},
        'F1_constant_velocity': {'pos': f1_pos, 'vel': f1_vel, 'acc': f1_acc},
        'F2_accel_limited_physics': {'pos': f2_pos, 'vel': f2_vel, 'acc': f2_acc},
        'F3_reactive_proximity': {'pos': f3_pos, 'vel': f3_vel, 'acc': f3_acc},
    }


def _close_proximity_pair_count(xy: np.ndarray, threshold_m: float) -> int:
    if xy.shape[0] < 2:
        return 0
    diff = xy[:, None, :] - xy[None, :, :]
    d = np.hypot(diff[:, :, 0], diff[:, :, 1])
    iu = np.triu_indices(xy.shape[0], k=1)
    return int(np.sum(d[iu] < threshold_m))


def evaluate_anchor_forecast(
    match: Match,
    anchor_idx: int,
    config: Optional[ForecastConfig] = None,
) -> Dict[str, Any]:
    """Evaluate F0-F3 at `anchor_idx` across exact future steps using strict paired target masking."""
    cfg = config or ForecastConfig()
    period = match.keys[anchor_idx][0]
    t0 = float(match.timestamps[anchor_idx])

    max_step = max(s for _, s in cfg.horizon_steps)
    # Check future timestamps in SAME period up to max_step (for step times & ground-truth evaluation ONLY)
    step_dts: List[float] = []
    prev_t = t0
    for s in range(1, max_step + 1):
        f_idx = anchor_idx + s
        if f_idx >= len(match.keys) or match.keys[f_idx][0] != period:
            break
        tf = float(match.timestamps[f_idx])
        dt = tf - prev_t
        if dt <= 0.0 or dt > cfg.max_frame_gap_s:
            break
        step_dts.append(dt)
        prev_t = tf

    if len(step_dts) < min(s for _, s in cfg.horizon_steps):
        return {'anchor_canonical_index': anchor_idx, 'available': False, 'reason': 'insufficient_future_continuation'}

    ctx = extract_past_kinematics_for_anchor(match, anchor_idx, cfg)
    cols = ctx['cols']
    if not cols:
        return {'anchor_canonical_index': anchor_idx, 'available': False, 'reason': 'no_past_context_players'}

    # Generate predictions strictly from prefix state (ctx + step_dts cadence) BEFORE reading future targets
    rollouts = rollout_baselines_over_steps(ctx['x0'], ctx['v0'], ctx['a0_raw'], step_dts, cfg)
    cols_arr = np.asarray(cols, dtype=int)
    p_cnt = len(cols)
    avail_steps = len(step_dts)

    L, W = float(match.pitch_length_m), float(match.pitch_width_m)
    horizons_eval: Dict[str, Any] = {}

    for h_s, s_off in cfg.horizon_steps:
        h_key = f'{h_s:g}s'
        if avail_steps < s_off:
            horizons_eval[h_key] = {'horizon_available': False, 'reason': 'future_window_truncated'}
            continue
        actual_dt_h = float(match.timestamps[anchor_idx + s_off] - t0)
        if abs(actual_dt_h - h_s) > cfg.horizon_time_tolerance_s + 1e-9:
            horizons_eval[h_key] = {'horizon_available': False, 'reason': f'horizon_clock_drift_{actual_dt_h:.3f}s'}
            continue

        # Common paired ground-truth mask across steps 1..s_off (never mask failed model predictions!)
        gt_valid = match.valid[anchor_idx + 1 : anchor_idx + s_off + 1, cols_arr]  # (s_off, P)
        gt_xy = match.xy[anchor_idx + 1 : anchor_idx + s_off + 1, cols_arr, :]      # (s_off, P, 2)
        gt_vel_valid = match.velocity_valid[anchor_idx + 1 : anchor_idx + s_off + 1, cols_arr]
        gt_vel = match.velocity[anchor_idx + 1 : anchor_idx + s_off + 1, cols_arr, :]

        # Paired complete players: valid across ALL steps 1..s_off in this horizon
        complete_player_mask = np.all(gt_valid, axis=0)  # (P,)
        endpoint_player_mask = gt_valid[-1]              # (P,)
        n_paired_complete = int(np.sum(complete_player_mask))
        n_paired_end = int(np.sum(endpoint_player_mask))

        # Observed GT physical stats at endpoint & steps
        obs_spd_violations = 0
        obs_vel_count = int(np.sum(gt_vel_valid))
        if obs_vel_count > 0:
            v_obs_mag = np.hypot(gt_vel[gt_vel_valid, 0], gt_vel[gt_vel_valid, 1])
            obs_spd_violations = int(np.sum(v_obs_mag > cfg.nominal_vmax_mps + 1e-12))
        obs_oob_count = 0
        if np.any(gt_valid):
            gx = gt_xy[gt_valid, 0]
            gy = gt_xy[gt_valid, 1]
            obs_oob_count = int(np.sum((gx < 0.0) | (gx > L) | (gy < 0.0) | (gy > W)))
        obs_prox_pairs = _close_proximity_pair_count(gt_xy[-1, endpoint_player_mask], cfg.proximity_violation_m) if n_paired_end >= 2 else 0

        models_out: Dict[str, Any] = {}
        for mname in MODEL_NAMES:
            pred_pos = rollouts[mname]['pos'][:s_off]  # (s_off, P, 2)
            pred_vel = rollouts[mname]['vel'][:s_off]
            pred_acc = rollouts[mname]['acc'][:s_off]

            # All-valid-step displacement error + complete-player paired ADE/FDE
            step_errs = np.where(
                gt_valid,
                np.hypot(pred_pos[:, :, 0] - gt_xy[:, :, 0], pred_pos[:, :, 1] - gt_xy[:, :, 1]),
                np.nan,
            )
            ade_all = float(np.nanmean(step_errs)) if np.any(gt_valid) else None
            ade_complete = float(np.mean(step_errs[:, complete_player_mask])) if n_paired_complete > 0 else None
            fde_end = float(np.mean(step_errs[-1, endpoint_player_mask])) if n_paired_end > 0 else None

            # Physical diagnostics on ALL context-eligible players (s_off * P steps)
            spds = np.hypot(pred_vel[:, :, 0], pred_vel[:, :, 1])
            accs = np.hypot(pred_acc[:, :, 0], pred_acc[:, :, 1])
            spd_viol = int(np.sum(spds > cfg.nominal_vmax_mps + 1e-12))
            acc_viol = int(np.sum(accs > cfg.accel_cap_mps2 + 1e-9))
            oob_viol = int(np.sum((pred_pos[:, :, 0] < 0.0) | (pred_pos[:, :, 0] > L) | (pred_pos[:, :, 1] < 0.0) | (pred_pos[:, :, 1] > W)))
            prox_end = _close_proximity_pair_count(pred_pos[-1], cfg.proximity_violation_m)

            # Team structure error at endpoint over observed team players
            hull_errs: List[float] = []
            cent_errs: List[float] = []
            disp_errs: List[float] = []
            for tid in match.team_ids:
                t_idx = [i for i, tm in enumerate(ctx['team_ids']) if tm == tid and bool(endpoint_player_mask[i])]
                if len(t_idx) >= 3:
                    sg = summarize_point_cloud(gt_xy[-1, t_idx, :])
                    sp = summarize_point_cloud(pred_pos[-1, t_idx, :])
                    if sg.hull_valid and sp.hull_valid and sg.convex_hull_area_m2 is not None and sp.convex_hull_area_m2 is not None:
                        hull_errs.append(abs(sp.convex_hull_area_m2 - sg.convex_hull_area_m2))
                    if sg.centroid_xy_m is not None and sp.centroid_xy_m is not None:
                        cent_errs.append(math.hypot(sp.centroid_xy_m[0] - sg.centroid_xy_m[0], sp.centroid_xy_m[1] - sg.centroid_xy_m[1]))
                    if sg.centroid_dispersion_rms_m is not None and sp.centroid_dispersion_rms_m is not None:
                        disp_errs.append(abs(sp.centroid_dispersion_rms_m - sg.centroid_dispersion_rms_m))

            models_out[mname] = {
                'ade_all_valid_steps_m': round(ade_all, 6) if ade_all is not None else None,
                'ade_complete_cohort_m': round(ade_complete, 6) if ade_complete is not None else None,
                'fde_endpoint_m': round(fde_end, 6) if fde_end is not None else None,
                'valid_step_player_count': int(np.sum(gt_valid)),
                'speed_gt_nominal_vmax_count': spd_viol,
                'accel_gt_cap_count': acc_viol,
                'oob_step_player_count': oob_viol,
                'total_rollout_step_player_count': int(s_off * p_cnt),
                'endpoint_close_proximity_pairs': prox_end,
                'mean_team_hull_area_abs_err_m2': round(float(np.mean(hull_errs)), 4) if hull_errs else None,
                'mean_team_centroid_err_m': round(float(np.mean(cent_errs)), 4) if cent_errs else None,
                'mean_team_dispersion_abs_err_m': round(float(np.mean(disp_errs)), 4) if disp_errs else None,
            }

        horizons_eval[h_key] = {
            'horizon_available': True,
            'actual_dt_s': round(actual_dt_h, 6),
            'paired_context_players': p_cnt,
            'paired_complete_players': n_paired_complete,
            'paired_endpoint_players': n_paired_end,
            'observed_gt_diagnostics': {
                'speed_gt_nominal_vmax_count': obs_spd_violations,
                'observed_vel_step_count': obs_vel_count,
                'oob_step_player_count': obs_oob_count,
                'endpoint_close_proximity_pairs': obs_prox_pairs,
            },
            'models': models_out,
        }

    return {
        'anchor_canonical_index': int(anchor_idx),
        'period': int(match.keys[anchor_idx][0]),
        'source_frame_id': int(match.keys[anchor_idx][1]),
        'source_timestamp_s': t0,
        'available': True,
        'paired_context_players': p_cnt,
        'horizons': horizons_eval,
    }
