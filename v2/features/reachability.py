"""V2-002D Acceleration-aware reachability bounds and interval uncertainty.

Remediates V2-002B/C fast-player exclusion bias by retaining ALL observed valid players
regardless of observed speed using effective ceiling c_i = max(v_max, ||v_i||) and
explicit free-space lower/constructive-upper arrival time bounds [LB_i(q), UB_i(q)].

OUTPUT CLASS: ASSUMPTION_CONDITIONAL (free-space isotropic acceleration & reaction model;
NOT exact optimal control, NOT calibrated interception probability, NOT causal inference).
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from v2.contracts.tracking import Match
from v2.features.arrival import TIE_EPS_S, build_metric_grid
from v2.features.passing import (
    DEFAULT_BALL_SPEED_MPS,
    DEFAULT_GRACE_START_M,
    DEFAULT_MAX_BALL_Z_M,
    DEFAULT_MAX_PASS_DIST_M,
    DEFAULT_MIN_PASS_DIST_M,
    DEFAULT_PATH_STEP_M,
    sample_pass_segment_distances,
)

REACHABILITY_VERSION = 'v2-002d.reachability.1'
REACHABILITY_OUTPUT_CLASS = 'ASSUMPTION_CONDITIONAL'
DEFAULT_REACH_TAU_S = 0.3
DEFAULT_REACH_ACCEL_MPS2 = 3.0
DEFAULT_REACH_VMAX_MPS = 7.0
DEFAULT_REACH_GRID_STEP_M = 5.0


@dataclass(frozen=True)
class ReachabilityConfig:
    """Explicit assumption-conditional parameters for bounded acceleration reachability."""

    tau_s: float = DEFAULT_REACH_TAU_S
    accel_mps2: float = DEFAULT_REACH_ACCEL_MPS2
    nominal_vmax_mps: float = DEFAULT_REACH_VMAX_MPS
    velocity_mode: str = 'velocity_aware'  # 'velocity_aware' or 'position_only'
    grid_step_m: float = DEFAULT_REACH_GRID_STEP_M
    model_version: str = REACHABILITY_VERSION

    def __post_init__(self) -> None:
        if not math.isfinite(self.tau_s) or self.tau_s < 0.0:
            raise ValueError(f'tau_s must be finite >= 0, got {self.tau_s!r}')
        if not math.isfinite(self.accel_mps2) or self.accel_mps2 <= 0.0:
            raise ValueError(f'accel_mps2 must be finite > 0, got {self.accel_mps2!r}')
        if not math.isfinite(self.nominal_vmax_mps) or self.nominal_vmax_mps <= 0.0:
            raise ValueError(f'nominal_vmax_mps must be finite > 0, got {self.nominal_vmax_mps!r}')
        if self.velocity_mode not in ('velocity_aware', 'position_only'):
            raise ValueError(f'invalid velocity_mode {self.velocity_mode!r}')
        if not math.isfinite(self.grid_step_m) or self.grid_step_m <= 0.0:
            raise ValueError(f'grid_step_m must be finite > 0, got {self.grid_step_m!r}')

    def to_dict(self) -> Dict[str, Any]:
        return {
            'model_version': self.model_version,
            'output_class': REACHABILITY_OUTPUT_CLASS,
            'tau_s': float(self.tau_s),
            'accel_mps2': float(self.accel_mps2),
            'nominal_vmax_mps': float(self.nominal_vmax_mps),
            'velocity_mode': self.velocity_mode,
            'grid_step_m': float(self.grid_step_m),
            'fast_player_policy': 'retain_all_valid_with_effective_ceiling_max_vmax_s0_and_flag',
            'parameter_provenance': 'illustrative_uncalibrated_assumptions_not_fitted',
        }


def compute_player_target_bounds_matrix(
    pos_xy_m: np.ndarray,
    vel_xy_mps: np.ndarray,
    targets_xy_m: np.ndarray,
    config: ReachabilityConfig,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute vectorized (LB, UB, c_eff) of shape (P, M), (P, M), (P,) in free space.

    For observed state (x, v), s0 = ||v||, effective ceiling c = max(vmax, s0), r = x + tau*v:
    - LB(q) = tau + max( 2*d / (sqrt(s0^2 + 2*a*d) + s0), d / c ) where d = ||q - r||
    - UB(q) = tau + s0/a + T_rest(||q - p_stop||; a, c) where p_stop = r + v * s0 / (2*a)
    """
    pos = np.asarray(pos_xy_m, dtype=float)
    vel = np.asarray(vel_xy_mps, dtype=float)
    tgt = np.asarray(targets_xy_m, dtype=float)
    if pos.ndim != 2 or pos.shape[1] != 2 or vel.shape != pos.shape:
        raise ValueError(f'pos and vel must have shape (P, 2), got {pos.shape} vs {vel.shape}')
    if tgt.ndim != 2 or tgt.shape[1] != 2:
        raise ValueError(f'targets_xy_m must have shape (M, 2), got {tgt.shape}')
    if (pos.size and (not np.isfinite(pos).all() or not np.isfinite(vel).all())) or (tgt.size and not np.isfinite(tgt).all()):
        raise ValueError('non-finite coordinates or velocities')

    p_cnt = pos.shape[0]
    m_cnt = tgt.shape[0]
    if p_cnt == 0 or m_cnt == 0:
        return np.empty((p_cnt, m_cnt), dtype=float), np.empty((p_cnt, m_cnt), dtype=float), np.empty((p_cnt,), dtype=float)

    tau = float(config.tau_s)
    a = float(config.accel_mps2)
    vmax = float(config.nominal_vmax_mps)

    s0 = np.hypot(vel[:, 0], vel[:, 1])  # (P,)
    c = np.maximum(vmax, s0)  # (P,)

    r = pos + tau * vel  # (P, 2)
    diff_r = tgt[None, :, :] - r[:, None, :]  # (P, M, 2)
    d = np.hypot(diff_r[:, :, 0], diff_r[:, :, 1])  # (P, M)

    # Numerically stable (sqrt(s0^2 + 2*a*d) - s0)/a == 2*d / (sqrt(s0^2 + 2*a*d) + s0)
    s0_col = s0[:, None]
    rad = np.sqrt(s0_col * s0_col + 2.0 * a * d)
    denom = rad + s0_col
    t_accel = np.where((d <= 0.0) | (denom <= 0.0), 0.0, (2.0 * d) / np.maximum(denom, 1e-300))
    t_cap = d / c[:, None]
    lb = tau + np.maximum(t_accel, t_cap)

    # Constructive upper bound: brake at a opposite velocity -> stop at p_stop -> optimal rest move to q
    t_brake = s0 / a  # (P,)
    p_stop = r + vel * (s0 / (2.0 * a))[:, None]  # (P, 2)
    diff_stop = tgt[None, :, :] - p_stop[:, None, :]  # (P, M, 2)
    dist_stop = np.hypot(diff_stop[:, :, 0], diff_stop[:, :, 1])  # (P, M)

    d_crit = (c * c) / (2.0 * a)  # (P,)
    c_col = c[:, None]
    d_crit_col = d_crit[:, None]
    # Branchless safe rest time: sqrt branch below d_crit, linear coast above
    dist_under = np.minimum(dist_stop, d_crit_col)
    t_move = np.where(
        dist_stop <= d_crit_col,
        np.sqrt(2.0 * dist_under / a),
        (c_col / a) + (dist_stop - d_crit_col) / c_col,
    )
    ub = tau + t_brake[:, None] + t_move
    # Clamp tiny IEEE rounding below LB only if <= 1e-14 (asserted algebraically >= LB)
    ub = np.maximum(ub, lb)
    return lb, ub, c


def constructive_trajectory_state(
    x: Tuple[float, float],
    v: Tuple[float, float],
    q: Tuple[float, float],
    t: float,
    config: ReachabilityConfig,
) -> Dict[str, Any]:
    """Evaluate exact kinematic position, velocity, and acceleration along the constructive UB path at time t."""
    tau = float(config.tau_s)
    a = float(config.accel_mps2)
    vx, vy = (0.0, 0.0) if config.velocity_mode == 'position_only' else (float(v[0]), float(v[1]))
    xx, xy = float(x[0]), float(x[1])
    qx, qy = float(q[0]), float(q[1])
    s0 = math.hypot(vx, vy)
    c = max(float(config.nominal_vmax_mps), s0)

    rx, ry = xx + tau * vx, xy + tau * vy
    t_brake = s0 / a
    sx, sy = rx + vx * (s0 / (2.0 * a)), ry + vy * (s0 / (2.0 * a))
    dx, dy = qx - sx, qy - sy
    dist_stop = math.hypot(dx, dy)
    d_crit = (c * c) / (2.0 * a)
    t_accel = math.sqrt(2.0 * dist_stop / a) if dist_stop <= d_crit else (c / a)
    t_coast = 0.0 if dist_stop <= d_crit else (dist_stop - d_crit) / c
    t_total = tau + t_brake + t_accel + t_coast

    if t < -1e-12 or t > t_total + 1e-12:
        raise ValueError(f't={t} outside [0, {t_total}]')
    tt = min(max(float(t), 0.0), t_total)

    if tt <= tau:
        return {'pos': (xx + vx * tt, xy + vy * tt), 'vel': (vx, vy), 'accel': (0.0, 0.0), 't_total': t_total}
    if tt <= tau + t_brake and t_brake > 0.0:
        dt = tt - tau
        ux, uy = -vx / s0, -vy / s0
        ax, ay = a * ux, a * uy
        return {
            'pos': (rx + vx * dt + 0.5 * ax * dt * dt, ry + vy * dt + 0.5 * ay * dt * dt),
            'vel': (vx + ax * dt, vy + ay * dt),
            'accel': (ax, ay),
            't_total': t_total,
        }
    dt2 = tt - tau - t_brake
    if dist_stop <= 1e-15:
        return {'pos': (sx, sy), 'vel': (0.0, 0.0), 'accel': (0.0, 0.0), 't_total': t_total}
    ux, uy = dx / dist_stop, dy / dist_stop
    if dt2 <= t_accel:
        ax, ay = a * ux, a * uy
        return {
            'pos': (sx + 0.5 * ax * dt2 * dt2, sy + 0.5 * ay * dt2 * dt2),
            'vel': (ax * dt2, ay * dt2),
            'accel': (ax, ay),
            't_total': t_total,
        }
    dt3 = dt2 - t_accel
    p_end_acc_x = sx + d_crit * ux
    p_end_acc_y = sy + d_crit * uy
    return {
        'pos': (p_end_acc_x + c * ux * dt3, p_end_acc_y + c * uy * dt3),
        'vel': (c * ux, c * uy),
        'accel': (0.0, 0.0),
        't_total': t_total,
    }


def verify_constructive_trajectory(
    x: Tuple[float, float],
    v: Tuple[float, float],
    q: Tuple[float, float],
    config: ReachabilityConfig,
    *,
    n_samples: int = 200,
) -> Dict[str, float]:
    """Sample constructive UB path and return max speed, max accel, and endpoint residual."""
    st0 = constructive_trajectory_state(x, v, q, 0.0, config)
    t_total = st0['t_total']
    max_spd = 0.0
    max_acc = 0.0
    for k in range(n_samples + 1):
        tk = (t_total * k) / float(n_samples)
        st = constructive_trajectory_state(x, v, q, tk, config)
        max_spd = max(max_spd, math.hypot(st['vel'][0], st['vel'][1]))
        max_acc = max(max_acc, math.hypot(st['accel'][0], st['accel'][1]))
    st_end = constructive_trajectory_state(x, v, q, t_total, config)
    end_err = math.hypot(st_end['pos'][0] - q[0], st_end['pos'][1] - q[1])
    return {'t_total': t_total, 'max_speed_mps': max_spd, 'max_accel_mps2': max_acc, 'endpoint_err_m': end_err}


def extract_reachability_candidates(
    match: Match,
    index: int,
    team_id: str,
    config: ReachabilityConfig,
) -> Dict[str, Any]:
    """Extract all observed velocity-valid candidates for `team_id` at `index` WITHOUT fast-player exclusion."""
    if not isinstance(index, int) or not (0 <= index < len(match.keys)):
        raise IndexError(f'frame index {index} out of range')

    player_idxs = [j for j, p in enumerate(match.players) if p.team_id == team_id]
    observed_count = 0
    velocity_missing_count = 0
    flagged_fast_count = 0
    free_space_oob_count = 0
    max_observed_speed = 0.0
    eligible_ids: List[str] = []
    pos_list: List[Tuple[float, float]] = []
    vel_list: List[Tuple[float, float]] = []

    L = float(match.pitch_length_m)
    W = float(match.pitch_width_m)
    a = float(config.accel_mps2)
    tau = float(config.tau_s)

    for j in player_idxs:
        if not bool(match.valid[index, j]):
            continue
        observed_count += 1
        x = float(match.xy[index, j, 0])
        y = float(match.xy[index, j, 1])
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError(f'non-finite observed position at player {j} frame {index}')

        if config.velocity_mode == 'position_only':
            eligible_ids.append(match.players[j].player_id)
            pos_list.append((x, y))
            vel_list.append((0.0, 0.0))
            if x < 0.0 or x > L or y < 0.0 or y > W:
                free_space_oob_count += 1
            continue

        if not bool(match.velocity_valid[index, j]):
            velocity_missing_count += 1
            continue

        vx = float(match.velocity[index, j, 0])
        vy = float(match.velocity[index, j, 1])
        if not (math.isfinite(vx) and math.isfinite(vy)):
            raise ValueError(f'non-finite velocity at player {j} frame {index}')
        spd = math.hypot(vx, vy)
        if spd > max_observed_speed:
            max_observed_speed = spd
        if spd > config.nominal_vmax_mps + 1e-12:
            flagged_fast_count += 1

        rx, ry = x + tau * vx, y + tau * vy
        sx, sy = rx + vx * (spd / (2.0 * a)), ry + vy * (spd / (2.0 * a))
        if any(px < 0.0 or px > L or py < 0.0 or py > W for px, py in ((x, y), (rx, ry), (sx, sy))):
            free_space_oob_count += 1

        eligible_ids.append(match.players[j].player_id)
        pos_list.append((x, y))
        vel_list.append((vx, vy))

    if eligible_ids:
        order = sorted(range(len(eligible_ids)), key=lambda k: eligible_ids[k])
        sorted_ids = tuple(eligible_ids[k] for k in order)
        pos_arr = np.array([pos_list[k] for k in order], dtype=float)
        vel_arr = np.array([vel_list[k] for k in order], dtype=float)
    else:
        sorted_ids = ()
        pos_arr = np.empty((0, 2), dtype=float)
        vel_arr = np.empty((0, 2), dtype=float)

    return {
        'team_id': team_id,
        'roster_count': len(player_idxs),
        'observed_count': observed_count,
        'eligible_count': len(sorted_ids),
        'velocity_missing_count': velocity_missing_count,
        'flagged_fast_count': flagged_fast_count,
        'over_vmax_excluded_count': 0,  # Bias remediated: valid fast players are NEVER excluded
        'free_space_oob_flag_count': free_space_oob_count,
        'max_observed_speed_mps': round(max_observed_speed, 6) if observed_count > 0 and config.velocity_mode == 'velocity_aware' else None,
        'player_ids': sorted_ids,
        'pos_xy_m': pos_arr,
        'vel_xy_mps': vel_arr,
    }


def _argmin_with_tiebreak(values: np.ndarray, player_ids: Tuple[str, ...]) -> Tuple[np.ndarray, Tuple[Optional[str], ...]]:
    m = values.shape[1]
    if values.shape[0] == 0:
        return np.full((m,), np.nan, dtype=float), tuple([None] * m)
    mins = np.min(values, axis=0)
    # Candidate tuple is already sorted by player_id
    winners: List[Optional[str]] = [None] * m
    for q_idx in range(m):
        tmin = float(mins[q_idx])
        for p_idx, pid in enumerate(player_ids):
            if abs(float(values[p_idx, q_idx]) - tmin) <= TIE_EPS_S:
                winners[q_idx] = pid
                break
    return mins, tuple(winners)


def team_arrival_bound_intervals(
    cand: Dict[str, Any],
    targets_xy_m: np.ndarray,
    config: ReachabilityConfig,
) -> Dict[str, Any]:
    """Compute team minimum lower/upper arrival bounds across target queries (M, 2)."""
    pts = np.asarray(targets_xy_m, dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2:
        raise ValueError(f'targets_xy_m must have shape (M, 2), got {pts.shape}')
    m = pts.shape[0]
    if m == 0:
        empty_arr = np.empty((0,), dtype=float)
        return {'lb_s': empty_arr, 'ub_s': empty_arr, 'lb_winners': (), 'ub_winners': ()}
    if cand['eligible_count'] == 0:
        nan_arr = np.full((m,), np.nan, dtype=float)
        none_tup = tuple([None] * m)
        return {'lb_s': nan_arr, 'ub_s': nan_arr, 'lb_winners': none_tup, 'ub_winners': none_tup}

    lb_mat, ub_mat, _ = compute_player_target_bounds_matrix(cand['pos_xy_m'], cand['vel_xy_mps'], pts, config)
    lb_min, lb_win = _argmin_with_tiebreak(lb_mat, cand['player_ids'])
    ub_min, ub_win = _argmin_with_tiebreak(ub_mat, cand['player_ids'])
    return {'lb_s': lb_min, 'ub_s': ub_min, 'lb_winners': lb_win, 'ub_winners': ub_win}


def _classify_interval_sign(lo: float, hi: float, pos_label: str, neg_label: str) -> str:
    if lo > TIE_EPS_S:
        return pos_label
    if hi < -TIE_EPS_S:
        return neg_label
    if abs(lo) <= TIE_EPS_S and abs(hi) <= TIE_EPS_S:
        return 'exact_tie'
    return 'ambiguous_overlap'


def evaluate_frame_reachability(
    match: Match,
    index: int,
    config: Optional[ReachabilityConfig] = None,
    *,
    grid_points_xy_m: Optional[np.ndarray] = None,
    match_fingerprint_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute free-space bounded arrival intervals [LB, UB] and team relative margin intervals at `index`."""
    cfg = config or ReachabilityConfig()
    if len(match.team_ids) != 2 or 'home' not in match.team_ids or 'away' not in match.team_ids:
        raise ValueError(f'Reachability evaluator expects ("home", "away") teams, got {match.team_ids}')

    period, source_fid = match.keys[index]
    ts = float(match.timestamps[index])
    if grid_points_xy_m is None:
        _, _, grid_pts = build_metric_grid(match.pitch_length_m, match.pitch_width_m, cfg.grid_step_m)
    else:
        grid_pts = np.asarray(grid_points_xy_m, dtype=float)

    home_cand = extract_reachability_candidates(match, index, 'home', cfg)
    away_cand = extract_reachability_candidates(match, index, 'away', cfg)
    unavail: List[str] = []
    if home_cand['eligible_count'] == 0:
        unavail.append('home_no_eligible_candidates')
    if away_cand['eligible_count'] == 0:
        unavail.append('away_no_eligible_candidates')

    both_valid = len(unavail) == 0
    n_grid = int(grid_pts.shape[0])
    if both_valid:
        h_grid = team_arrival_bound_intervals(home_cand, grid_pts, cfg)
        a_grid = team_arrival_bound_intervals(away_cand, grid_pts, cfg)
        m_lo = a_grid['lb_s'] - h_grid['ub_s']
        m_hi = a_grid['ub_s'] - h_grid['lb_s']
        m_mid = 0.5 * (m_lo + m_hi)
        m_width = m_hi - m_lo

        home_rob = int(np.sum(m_lo > TIE_EPS_S))
        away_rob = int(np.sum(m_hi < -TIE_EPS_S))
        exact_tie = int(np.sum((np.abs(m_lo) <= TIE_EPS_S) & (np.abs(m_hi) <= TIE_EPS_S)))
        ambig = n_grid - home_rob - away_rob - exact_tie
        grid_summary: Dict[str, Any] = {
            'total_grid_points': n_grid,
            'valid_grid_points': n_grid,
            'home_robust_point_fraction': round(home_rob / float(n_grid), 6),
            'away_robust_point_fraction': round(away_rob / float(n_grid), 6),
            'ambiguous_point_fraction': round(ambig / float(n_grid), 6),
            'tie_point_fraction': round(exact_tie / float(n_grid), 6),
            'margin_midpoint_median_s': round(float(np.median(m_mid)), 6),
            'interval_width_median_s': round(float(np.median(m_width)), 6),
            'interval_width_max_s': round(float(np.max(m_width)), 6),
        }
    else:
        m_lo = np.full((n_grid,), np.nan, dtype=float)
        m_hi = np.full((n_grid,), np.nan, dtype=float)
        grid_summary = {
            'total_grid_points': n_grid,
            'valid_grid_points': 0,
            'home_robust_point_fraction': None,
            'away_robust_point_fraction': None,
            'ambiguous_point_fraction': None,
            'tie_point_fraction': None,
            'margin_midpoint_median_s': None,
            'interval_width_median_s': None,
            'interval_width_max_s': None,
        }

    ball_obs = bool(match.valid[index, -1])
    bip_val = 'unknown' if match.ball_in_play is None else (
        'active' if int(match.ball_in_play[index]) == 1 else ('inactive' if int(match.ball_in_play[index]) == 0 else 'unknown')
    )
    if not ball_obs:
        ball_eval: Dict[str, Any] = {
            'ball_observed': False,
            'ball_xy_m': None,
            'ball_out_of_bounds': None,
            'ball_in_play_status': bip_val,
            'margin_valid': False,
            'unavailable_reason': 'ball_position_missing',
            'margin_interval_s': None,
            'interval_width_s': None,
            'margin_sign': None,
            'home_interval_s': None,
            'away_interval_s': None,
        }
    else:
        bx, by = float(match.xy[index, -1, 0]), float(match.xy[index, -1, 1])
        ball_oob = bool(bx < 0.0 or bx > match.pitch_length_m or by < 0.0 or by > match.pitch_width_m)
        if not both_valid:
            ball_eval = {
                'ball_observed': True,
                'ball_xy_m': [bx, by],
                'ball_out_of_bounds': ball_oob,
                'ball_in_play_status': bip_val,
                'margin_valid': False,
                'unavailable_reason': '+'.join(unavail),
                'margin_interval_s': None,
                'interval_width_s': None,
                'margin_sign': None,
                'home_interval_s': None,
                'away_interval_s': None,
            }
        else:
            b_arr = np.array([[bx, by]], dtype=float)
            hb = team_arrival_bound_intervals(home_cand, b_arr, cfg)
            ab = team_arrival_bound_intervals(away_cand, b_arr, cfg)
            hl, hu = float(hb['lb_s'][0]), float(hb['ub_s'][0])
            al, au = float(ab['lb_s'][0]), float(ab['ub_s'][0])
            mlo, mhi = al - hu, au - hl
            sign = _classify_interval_sign(mlo, mhi, 'home_robust', 'away_robust')
            ball_eval = {
                'ball_observed': True,
                'ball_xy_m': [bx, by],
                'ball_out_of_bounds': ball_oob,
                'ball_in_play_status': bip_val,
                'margin_valid': True,
                'unavailable_reason': None,
                'margin_interval_s': [round(mlo, 8), round(mhi, 8)],
                'margin_midpoint_s': round(0.5 * (mlo + mhi), 8),
                'interval_width_s': round(mhi - mlo, 8),
                'margin_sign': sign,
                'home_interval_s': [round(hl, 8), round(hu, 8)],
                'away_interval_s': [round(al, 8), round(au, 8)],
                'earliest_lb_home_player_id': hb['lb_winners'][0],
                'earliest_lb_away_player_id': ab['lb_winners'][0],
            }

    return {
        'model_version': cfg.model_version,
        'output_class': REACHABILITY_OUTPUT_CLASS,
        'future_information_used': False,
        'units': {'time': 's', 'distance': 'm', 'speed': 'm/s', 'accel': 'm/s2', 'fraction': 'grid_point_fraction'},
        'match_id': match.match_id,
        'provider': match.provider,
        'match_fingerprint_sha256': match_fingerprint_sha256,
        'period': int(period),
        'source_frame_id': int(source_fid),
        'canonical_index': int(index),
        'source_timestamp_s': ts,
        'config': cfg.to_dict(),
        'margin_interval_convention': '[L_away - U_home, U_away - L_home] (positive excludes 0 => home robustly earlier under assumptions)',
        'evaluation_valid': both_valid,
        'unavailable_reasons': unavail,
        'team_candidates': {
            'home': {k: v for k, v in home_cand.items() if k not in ('player_ids', 'pos_xy_m', 'vel_xy_mps')},
            'away': {k: v for k, v in away_cand.items() if k not in ('player_ids', 'pos_xy_m', 'vel_xy_mps')},
        },
        'grid_summary': grid_summary,
        'ball_evaluation': ball_eval,
        '_margin_lo_grid': m_lo,
        '_margin_hi_grid': m_hi,
    }


def evaluate_frame_reachability_passing(
    match: Match,
    index: int,
    config: Optional[ReachabilityConfig] = None,
    *,
    ball_speed_mps: float = DEFAULT_BALL_SPEED_MPS,
    path_step_m: float = DEFAULT_PATH_STEP_M,
    min_pass_distance_m: float = DEFAULT_MIN_PASS_DIST_M,
    max_pass_distance_m: float = DEFAULT_MAX_PASS_DIST_M,
    grace_start_m: float = DEFAULT_GRACE_START_M,
    max_ball_z_m: float = DEFAULT_MAX_BALL_Z_M,
    match_fingerprint_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute bounded arrival clearance intervals along V2-002C hypothetical straight ground-pass paths."""
    cfg = config or ReachabilityConfig()
    if len(match.team_ids) != 2 or 'home' not in match.team_ids or 'away' not in match.team_ids:
        raise ValueError(f'Passing evaluator expects ("home", "away") teams, got {match.team_ids}')

    period, source_fid = match.keys[index]
    ts = float(match.timestamps[index])
    ball_obs = bool(match.valid[index, -1])
    bip_val = 'unknown' if match.ball_in_play is None else (
        'active' if int(match.ball_in_play[index]) == 1 else ('inactive' if int(match.ball_in_play[index]) == 0 else 'unknown')
    )
    ball_z_obs = bool(match.ball_z_valid is not None and bool(match.ball_z_valid[index]))
    ball_z_m = float(match.ball_z_m[index]) if ball_z_obs and match.ball_z_m is not None else None

    if not ball_obs:
        anchor_status = 'excluded_ball_missing'
        context_flag = 'ball_position_unavailable'
    elif bip_val == 'inactive':
        anchor_status = 'excluded_inactive_ball'
        context_flag = 'authoritative_inactive_ball'
    elif ball_z_m is not None and ball_z_m > max_ball_z_m + 1e-12:
        anchor_status = 'excluded_airborne_ball'
        context_flag = f'airborne_ball_z_{ball_z_m:.3f}m_exceeds_{max_ball_z_m}m'
    else:
        anchor_status = 'evaluated'
        context_flag = (
            'ground_pass_assumption_conditional_z_or_inplay_unknown'
            if (ball_z_m is None or bip_val == 'unknown')
            else 'authoritative_active_low_ball_height'
        )

    if anchor_status != 'evaluated':
        return {
            'model_version': cfg.model_version,
            'output_class': REACHABILITY_OUTPUT_CLASS,
            'future_information_used': False,
            'match_id': match.match_id,
            'provider': match.provider,
            'match_fingerprint_sha256': match_fingerprint_sha256,
            'period': int(period),
            'source_frame_id': int(source_fid),
            'canonical_index': int(index),
            'source_timestamp_s': ts,
            'anchor_status': anchor_status,
            'context_flag': context_flag,
            'candidates': [],
            'team_summary': {tid: {'total_observed_teammates': 0, 'valid_candidates': 0} for tid in ('home', 'away')},
        }

    bx, by = float(match.xy[index, -1, 0]), float(match.xy[index, -1, 1])
    ball_xy = np.array([bx, by], dtype=float)
    opp_cache = {
        'home': extract_reachability_candidates(match, index, 'away', cfg),
        'away': extract_reachability_candidates(match, index, 'home', cfg),
    }

    candidates: List[Dict[str, Any]] = []
    team_summary: Dict[str, Dict[str, Any]] = {}
    for recv_team in ('home', 'away'):
        opp_team = 'away' if recv_team == 'home' else 'home'
        opp_cand = opp_cache[recv_team]
        recv_idxs = [j for j, p in enumerate(match.players) if p.team_id == recv_team]
        valid_cnt = 0
        unavail_counts: Dict[str, int] = {}

        for j in recv_idxs:
            player = match.players[j]
            if not bool(match.valid[index, j]):
                unavail_counts['receiver_position_missing'] = unavail_counts.get('receiver_position_missing', 0) + 1
                continue
            rx, ry = float(match.xy[index, j, 0]), float(match.xy[index, j, 1])
            dx, dy = rx - bx, ry - by
            dist = math.hypot(dx, dy)
            if dist <= min_pass_distance_m + 1e-12:
                rsn = 'below_min_pass_distance'
                unavail_counts[rsn] = unavail_counts.get(rsn, 0) + 1
                candidates.append({'hypothetical_receiving_team': recv_team, 'receiver_player_id': player.player_id, 'valid': False, 'unavailable_reason': rsn})
                continue
            if dist > max_pass_distance_m + 1e-12:
                rsn = 'above_max_pass_distance'
                unavail_counts[rsn] = unavail_counts.get(rsn, 0) + 1
                candidates.append({'hypothetical_receiving_team': recv_team, 'receiver_player_id': player.player_id, 'valid': False, 'unavailable_reason': rsn})
                continue
            if opp_cand['eligible_count'] == 0:
                rsn = 'no_eligible_defenders'
                unavail_counts[rsn] = unavail_counts.get(rsn, 0) + 1
                candidates.append({'hypothetical_receiving_team': recv_team, 'receiver_player_id': player.player_id, 'valid': False, 'unavailable_reason': rsn})
                continue

            sample_dists = sample_pass_segment_distances(dist, grace_start_m=grace_start_m, path_step_m=path_step_m)
            u_vals = sample_dists / dist
            path_pts = ball_xy[None, :] + u_vals[:, None] * np.array([[dx, dy]], dtype=float)
            t_ball = sample_dists / float(ball_speed_mps)

            opp_bounds = team_arrival_bound_intervals(opp_cand, path_pts, cfg)
            m_lo_arr = opp_bounds['lb_s'] - t_ball
            m_hi_arr = opp_bounds['ub_s'] - t_ball

            lane_lo = float(np.min(m_lo_arr))
            lane_hi = float(np.min(m_hi_arr))
            end_lo = float(m_lo_arr[-1])
            end_hi = float(m_hi_arr[-1])
            t_ball_end = float(t_ball[-1])

            # Receiver readiness at endpoint q (without fast-player exclusion)
            if cfg.velocity_mode == 'position_only':
                rv = np.array([[0.0, 0.0]], dtype=float)
                r_valid = True
            elif bool(match.velocity_valid[index, j]):
                rv = np.array([[float(match.velocity[index, j, 0]), float(match.velocity[index, j, 1])]], dtype=float)
                r_valid = True
            else:
                rv = np.empty((0, 2), dtype=float)
                r_valid = False

            if r_valid:
                r_pos = np.array([[rx, ry]], dtype=float)
                rlb, rub, _ = compute_player_target_bounds_matrix(r_pos, rv, r_pos, cfg)
                readiness_lo = t_ball_end - float(rub[0, 0])
                readiness_hi = t_ball_end - float(rlb[0, 0])
                recv_readiness: Optional[List[float]] = [round(readiness_lo, 8), round(readiness_hi, 8)]
            else:
                recv_readiness = None

            lane_sign = _classify_interval_sign(lane_lo, lane_hi, 'positive_robust', 'negative_robust')
            valid_cnt += 1
            candidates.append({
                'hypothetical_receiving_team': recv_team,
                'opponent_team': opp_team,
                'receiver_player_id': player.player_id,
                'pass_distance_m': round(dist, 6),
                'sampled_point_count': int(sample_dists.size),
                'ball_flight_end_s': round(t_ball_end, 8),
                'valid': True,
                'unavailable_reason': None,
                'clearance_interval_s': [round(lane_lo, 8), round(lane_hi, 8)],
                'clearance_midpoint_s': round(0.5 * (lane_lo + lane_hi), 8),
                'clearance_width_s': round(lane_hi - lane_lo, 8),
                'lane_sign': lane_sign,
                'endpoint_interval_s': [round(end_lo, 8), round(end_hi, 8)],
                'receiver_readiness_interval_s': recv_readiness,
                'opponent_eligible_count': opp_cand['eligible_count'],
                'discretization_note': 'sampled_path_grace_upper_bound_free_space_not_continuous_guarantee',
            })

        team_summary[recv_team] = {
            'total_observed_teammates': sum(1 for j in recv_idxs if bool(match.valid[index, j])),
            'valid_candidates': valid_cnt,
            'unavailable_reasons': unavail_counts,
        }

    return {
        'model_version': cfg.model_version,
        'output_class': REACHABILITY_OUTPUT_CLASS,
        'future_information_used': False,
        'units': {'time': 's', 'distance': 'm', 'speed': 'm/s', 'accel': 'm/s2'},
        'match_id': match.match_id,
        'provider': match.provider,
        'match_fingerprint_sha256': match_fingerprint_sha256,
        'period': int(period),
        'source_frame_id': int(source_fid),
        'canonical_index': int(index),
        'source_timestamp_s': ts,
        'config': cfg.to_dict(),
        'anchor_status': anchor_status,
        'context_flag': context_flag,
        'candidates': candidates,
        'team_summary': team_summary,
    }
