"""V2-002B Physics-inspired player arrival times and relative spatial access margins.

OUTPUT CLASS: ASSUMPTION_CONDITIONAL (heuristic reaction-shift and position-only arrival baselines;
NOT calibrated interception probability, NOT Spearman PPCF, NOT player trajectory forecasting).
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from v2.contracts.tracking import Match

ARRIVAL_VERSION = 'v2-002b.arrival.1'
ARRIVAL_OUTPUT_CLASS = 'ASSUMPTION_CONDITIONAL'
DEFAULT_TAU_S = 0.7
DEFAULT_V_MAX_MPS = 5.0
DEFAULT_GRID_STEP_M = 5.0
TIE_EPS_S = 1e-12


@dataclass(frozen=True)
class ArrivalConfig:
    """Explicit assumption-conditional parameters for player arrival estimation."""

    tau_s: float = DEFAULT_TAU_S
    v_max_mps: float = DEFAULT_V_MAX_MPS
    velocity_mode: str = 'velocity_aware'  # 'velocity_aware' or 'position_only'
    over_vmax_policy: str = 'exclude_and_flag'
    grid_step_m: float = DEFAULT_GRID_STEP_M
    model_version: str = ARRIVAL_VERSION

    def __post_init__(self) -> None:
        if not math.isfinite(self.tau_s) or self.tau_s < 0.0:
            raise ValueError(f'tau_s must be finite >= 0, got {self.tau_s!r}')
        if not math.isfinite(self.v_max_mps) or self.v_max_mps <= 0.0:
            raise ValueError(f'v_max_mps must be finite > 0, got {self.v_max_mps!r}')
        if self.velocity_mode not in ('velocity_aware', 'position_only'):
            raise ValueError(f'invalid velocity_mode {self.velocity_mode!r}')
        if self.over_vmax_policy != 'exclude_and_flag':
            raise ValueError(f'unsupported over_vmax_policy {self.over_vmax_policy!r}')
        if not math.isfinite(self.grid_step_m) or self.grid_step_m <= 0.0:
            raise ValueError(f'grid_step_m must be finite > 0, got {self.grid_step_m!r}')

    @property
    def effective_tau_s(self) -> float:
        return 0.0 if self.velocity_mode == 'position_only' else float(self.tau_s)

    def to_dict(self) -> Dict[str, Any]:
        return {
            'model_version': self.model_version,
            'output_class': ARRIVAL_OUTPUT_CLASS,
            'tau_s': float(self.tau_s),
            'effective_tau_s': self.effective_tau_s,
            'v_max_mps': float(self.v_max_mps),
            'velocity_mode': self.velocity_mode,
            'over_vmax_policy': self.over_vmax_policy,
            'grid_step_m': float(self.grid_step_m),
            'parameter_provenance': 'explicitly_assumed_pilot_constants_not_fitted_or_calibrated',
        }


def build_metric_grid(pitch_length_m: float, pitch_width_m: float, step_m: float = DEFAULT_GRID_STEP_M) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build exact regular metric grid coordinates including pitch upper boundaries."""
    if not (math.isfinite(pitch_length_m) and math.isfinite(pitch_width_m)) or pitch_length_m <= 0.0 or pitch_width_m <= 0.0:
        raise ValueError('pitch dimensions must be positive finite')
    if not math.isfinite(step_m) or step_m <= 0.0:
        raise ValueError('step_m must be positive finite')

    def axis_coords(bound: float) -> np.ndarray:
        coords = np.arange(0.0, bound + 1e-9, step_m, dtype=float)
        if coords.size == 0 or abs(coords[-1] - bound) > 1e-6:
            coords = np.append(coords, float(bound))
        else:
            coords[-1] = float(bound)
        return coords

    xs = axis_coords(float(pitch_length_m))
    ys = axis_coords(float(pitch_width_m))
    gx, gy = np.meshgrid(xs, ys, indexing='xy')  # shape (len(ys), len(xs))
    points = np.column_stack([gx.ravel(), gy.ravel()])
    return xs, ys, points


def extract_team_candidates(
    match: Match,
    index: int,
    team_id: str,
    config: ArrivalConfig,
) -> Dict[str, Any]:
    """Extract eligible candidate reaction positions & player IDs for one team at `index` strictly past-only."""
    if not isinstance(index, int) or not (0 <= index < len(match.keys)):
        raise IndexError(f'frame index {index} out of range')

    player_idxs = [j for j, p in enumerate(match.players) if p.team_id == team_id]
    observed_count = 0
    velocity_missing_count = 0
    over_vmax_excluded_count = 0
    eligible_player_ids: List[str] = []
    reaction_pts: List[Tuple[float, float]] = []
    max_observed_speed = 0.0

    for j in player_idxs:
        if not bool(match.valid[index, j]):
            continue
        observed_count += 1
        x = float(match.xy[index, j, 0])
        y = float(match.xy[index, j, 1])
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError(f'non-finite observed position for player index {j} at frame {index}')

        if config.velocity_mode == 'position_only':
            eligible_player_ids.append(match.players[j].player_id)
            reaction_pts.append((x, y))
            continue

        if not bool(match.velocity_valid[index, j]):
            velocity_missing_count += 1
            continue

        vx = float(match.velocity[index, j, 0])
        vy = float(match.velocity[index, j, 1])
        if not (math.isfinite(vx) and math.isfinite(vy)):
            raise ValueError(f'non-finite valid velocity for player index {j} at frame {index}')
        spd = math.hypot(vx, vy)
        if spd > max_observed_speed:
            max_observed_speed = spd
        if spd > config.v_max_mps + 1e-12:
            over_vmax_excluded_count += 1
            continue

        rx = x + config.tau_s * vx
        ry = y + config.tau_s * vy
        eligible_player_ids.append(match.players[j].player_id)
        reaction_pts.append((rx, ry))

    # Canonical sort by player_id so tie-breaking & distance sums are invariant to iteration order
    if eligible_player_ids:
        order = sorted(range(len(eligible_player_ids)), key=lambda k: eligible_player_ids[k])
        sorted_ids = tuple(eligible_player_ids[k] for k in order)
        r_arr = np.array([reaction_pts[k] for k in order], dtype=float)
    else:
        sorted_ids = ()
        r_arr = np.empty((0, 2), dtype=float)

    return {
        'team_id': team_id,
        'roster_count': len(player_idxs),
        'observed_count': observed_count,
        'eligible_count': len(sorted_ids),
        'velocity_missing_count': velocity_missing_count,
        'over_vmax_excluded_count': over_vmax_excluded_count,
        'max_observed_speed_mps': round(max_observed_speed, 6) if observed_count > 0 and config.velocity_mode == 'velocity_aware' else None,
        'player_ids': sorted_ids,
        'reaction_xy_m': r_arr,
    }


def team_min_arrival_times(
    reaction_xy_m: np.ndarray,
    player_ids: Tuple[str, ...],
    targets_xy_m: np.ndarray,
    config: ArrivalConfig,
) -> Tuple[np.ndarray, Tuple[Optional[str], ...]]:
    """Vectorized minimum arrival time (s) and deterministic tie-broken player_id at targets (M, 2)."""
    pts = np.asarray(targets_xy_m, dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2:
        raise ValueError(f'targets_xy_m must have shape (M, 2), got {pts.shape}')
    if not np.isfinite(pts).all():
        raise ValueError('targets_xy_m contains non-finite coordinates')
    m = pts.shape[0]
    if m == 0:
        return np.empty((0,), dtype=float), ()
    if reaction_xy_m.shape[0] == 0:
        return np.full((m,), np.nan, dtype=float), tuple([None] * m)

    if len(player_ids) != reaction_xy_m.shape[0]:
        raise ValueError('player_ids length mismatch')

    tau = config.effective_tau_s
    v_max = float(config.v_max_mps)
    diff = pts[None, :, :] - reaction_xy_m[:, None, :]  # (P, M, 2)
    dists = np.sqrt(np.sum(diff * diff, axis=2))  # (P, M)
    times = tau + dists / v_max

    min_times = np.min(times, axis=0)  # (M,)
    # Deterministic tie-breaking via sorted player_ids order
    pid_order = sorted(range(len(player_ids)), key=lambda idx: player_ids[idx])
    winners: List[Optional[str]] = [None] * m
    for q_idx in range(m):
        tmin = float(min_times[q_idx])
        for p_idx in pid_order:
            if abs(float(times[p_idx, q_idx]) - tmin) <= TIE_EPS_S:
                winners[q_idx] = player_ids[p_idx]
                break
    return min_times, tuple(winners)


def evaluate_frame_arrival(
    match: Match,
    index: int,
    config: Optional[ArrivalConfig] = None,
    *,
    grid_points_xy_m: Optional[np.ndarray] = None,
    match_fingerprint_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute grid and actual-ball arrival margins strictly from state at `index`."""
    cfg = config or ArrivalConfig()
    if len(match.team_ids) != 2 or 'home' not in match.team_ids or 'away' not in match.team_ids:
        raise ValueError(f'Arrival evaluator expects ("home", "away") teams, got {match.team_ids}')

    period, source_fid = match.keys[index]
    ts = float(match.timestamps[index])
    if grid_points_xy_m is None:
        xs, ys, grid_pts = build_metric_grid(match.pitch_length_m, match.pitch_width_m, cfg.grid_step_m)
    else:
        grid_pts = np.asarray(grid_points_xy_m, dtype=float)
        xs, ys = None, None

    home_cand = extract_team_candidates(match, index, 'home', cfg)
    away_cand = extract_team_candidates(match, index, 'away', cfg)

    unavailable_reasons: List[str] = []
    if home_cand['eligible_count'] == 0:
        unavailable_reasons.append('home_no_eligible_candidates')
    if away_cand['eligible_count'] == 0:
        unavailable_reasons.append('away_no_eligible_candidates')

    t_home_grid, _ = team_min_arrival_times(home_cand['reaction_xy_m'], home_cand['player_ids'], grid_pts, cfg)
    t_away_grid, _ = team_min_arrival_times(away_cand['reaction_xy_m'], away_cand['player_ids'], grid_pts, cfg)

    both_valid = len(unavailable_reasons) == 0
    n_grid = int(grid_pts.shape[0])
    if both_valid:
        margin_grid = t_away_grid - t_home_grid  # positive => home arrives earlier
        home_faster = int(np.sum(margin_grid > TIE_EPS_S))
        away_faster = int(np.sum(margin_grid < -TIE_EPS_S))
        tie_cells = n_grid - home_faster - away_faster
        grid_summary: Optional[Dict[str, Any]] = {
            'total_grid_points': n_grid,
            'valid_grid_points': n_grid,
            'invalid_grid_points': 0,
            'home_earlier_point_fraction': round(home_faster / float(n_grid), 6),
            'away_earlier_point_fraction': round(away_faster / float(n_grid), 6),
            'tie_point_fraction': round(tie_cells / float(n_grid), 6),
            'margin_median_s': round(float(np.median(margin_grid)), 6),
            'margin_q25_s': round(float(np.percentile(margin_grid, 25.0)), 6),
            'margin_q75_s': round(float(np.percentile(margin_grid, 75.0)), 6),
            'margin_min_s': round(float(np.min(margin_grid)), 6),
            'margin_max_s': round(float(np.max(margin_grid)), 6),
        }
    else:
        margin_grid = np.full((n_grid,), np.nan, dtype=float)
        grid_summary = {
            'total_grid_points': n_grid,
            'valid_grid_points': 0,
            'invalid_grid_points': n_grid,
            'home_earlier_point_fraction': None,
            'away_earlier_point_fraction': None,
            'tie_point_fraction': None,
            'margin_median_s': None,
            'margin_q25_s': None,
            'margin_q75_s': None,
            'margin_min_s': None,
            'margin_max_s': None,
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
            't_home_ball_s': None,
            't_away_ball_s': None,
            'margin_at_ball_s': None,
            'earliest_home_player_id': None,
            'earliest_away_player_id': None,
            'earlier_team': None,
        }
    else:
        bx = float(match.xy[index, -1, 0])
        by = float(match.xy[index, -1, 1])
        ball_oob = bool(bx < 0.0 or bx > match.pitch_length_m or by < 0.0 or by > match.pitch_width_m)
        if not both_valid:
            ball_eval = {
                'ball_observed': True,
                'ball_xy_m': [bx, by],
                'ball_out_of_bounds': ball_oob,
                'ball_in_play_status': bip_val,
                'margin_valid': False,
                'unavailable_reason': '+'.join(unavailable_reasons),
                't_home_ball_s': None,
                't_away_ball_s': None,
                'margin_at_ball_s': None,
                'earliest_home_player_id': None,
                'earliest_away_player_id': None,
                'earlier_team': None,
            }
        else:
            b_arr = np.array([[bx, by]], dtype=float)
            th_b, wh_b = team_min_arrival_times(home_cand['reaction_xy_m'], home_cand['player_ids'], b_arr, cfg)
            ta_b, wa_b = team_min_arrival_times(away_cand['reaction_xy_m'], away_cand['player_ids'], b_arr, cfg)
            th_val = float(th_b[0])
            ta_val = float(ta_b[0])
            m_val = ta_val - th_val
            if abs(m_val) <= TIE_EPS_S:
                m_val = 0.0
                earlier = 'tie'
            elif m_val > 0.0:
                earlier = 'home'
            else:
                earlier = 'away'
            ball_eval = {
                'ball_observed': True,
                'ball_xy_m': [bx, by],
                'ball_out_of_bounds': ball_oob,
                'ball_in_play_status': bip_val,
                'margin_valid': True,
                'unavailable_reason': None,
                't_home_ball_s': round(th_val, 8),
                't_away_ball_s': round(ta_val, 8),
                'margin_at_ball_s': round(m_val, 8),
                'earliest_home_player_id': wh_b[0],
                'earliest_away_player_id': wa_b[0],
                'earlier_team': earlier,
            }

    return {
        'model_version': cfg.model_version,
        'output_class': ARRIVAL_OUTPUT_CLASS,
        'future_information_used': False,
        'units': {'time': 's', 'distance': 'm', 'speed': 'm/s', 'fraction': 'grid_point_fraction'},
        'match_id': match.match_id,
        'provider': match.provider,
        'match_fingerprint_sha256': match_fingerprint_sha256,
        'period': int(period),
        'source_frame_id': int(source_fid),
        'canonical_index': int(index),
        'source_timestamp_s': ts,
        'config': cfg.to_dict(),
        'margin_sign_convention': 'T_away - T_home (positive => home arrives earlier under model assumptions)',
        'evaluation_valid': both_valid,
        'unavailable_reasons': unavailable_reasons,
        'team_candidates': {
            'home': {k: v for k, v in home_cand.items() if k not in ('player_ids', 'reaction_xy_m')},
            'away': {k: v for k, v in away_cand.items() if k not in ('player_ids', 'reaction_xy_m')},
        },
        'grid_summary': grid_summary,
        'ball_evaluation': ball_eval,
        '_margin_grid_array': margin_grid,  # internal for bounded NPZ pilot export; stripped before JSON
    }


def format_arrival_json_record(raw_eval: Dict[str, Any]) -> Dict[str, Any]:
    """Strip numpy grid payload before deterministic JSON serialization."""
    return {k: v for k, v in raw_eval.items() if k != '_margin_grid_array'}
