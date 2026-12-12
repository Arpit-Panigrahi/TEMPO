"""V2-002C Hypothetical straight ground-pass arrival clearances and endpoint margins.

OUTPUT CLASS: ASSUMPTION_CONDITIONAL (discrete path-sampled baseline using B arrival heuristics;
NOT calibrated pass completion probability, possession inference, or guaranteed clearance).
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from v2.contracts.tracking import Match
from v2.features.arrival import (
    ArrivalConfig,
    TIE_EPS_S,
    extract_team_candidates,
    team_min_arrival_times,
)

PASSING_VERSION = 'v2-002c.passing.1'
PASSING_OUTPUT_CLASS = 'ASSUMPTION_CONDITIONAL'
DEFAULT_BALL_SPEED_MPS = 12.0
DEFAULT_PATH_STEP_M = 0.5
DEFAULT_MIN_PASS_DIST_M = 1.0
DEFAULT_MAX_PASS_DIST_M = 40.0
DEFAULT_GRACE_START_M = 1.0
DEFAULT_MAX_BALL_Z_M = 0.30


@dataclass(frozen=True)
class PassingConfig:
    """Explicit assumption-conditional parameters for hypothetical ground-pass evaluation."""

    ball_speed_mps: float = DEFAULT_BALL_SPEED_MPS
    path_step_m: float = DEFAULT_PATH_STEP_M
    min_pass_distance_m: float = DEFAULT_MIN_PASS_DIST_M
    max_pass_distance_m: float = DEFAULT_MAX_PASS_DIST_M
    grace_start_m: float = DEFAULT_GRACE_START_M
    max_ball_z_m: float = DEFAULT_MAX_BALL_Z_M
    arrival_config: ArrivalConfig = ArrivalConfig()
    model_version: str = PASSING_VERSION

    def __post_init__(self) -> None:
        if not math.isfinite(self.ball_speed_mps) or self.ball_speed_mps <= 0.0:
            raise ValueError(f'ball_speed_mps must be finite > 0, got {self.ball_speed_mps!r}')
        if not math.isfinite(self.path_step_m) or self.path_step_m <= 0.0 or self.path_step_m > 1.0:
            raise ValueError(f'path_step_m must be finite in (0, 1.0], got {self.path_step_m!r}')
        if not math.isfinite(self.min_pass_distance_m) or self.min_pass_distance_m <= 0.0:
            raise ValueError('min_pass_distance_m must be finite > 0')
        if not math.isfinite(self.max_pass_distance_m) or self.max_pass_distance_m <= self.min_pass_distance_m:
            raise ValueError('max_pass_distance_m must exceed min_pass_distance_m')
        if not math.isfinite(self.grace_start_m) or self.grace_start_m < 0.0 or self.grace_start_m > self.min_pass_distance_m:
            raise ValueError('grace_start_m must be in [0, min_pass_distance_m]')
        if not math.isfinite(self.max_ball_z_m) or self.max_ball_z_m < 0.0:
            raise ValueError('max_ball_z_m must be finite >= 0')

    def to_dict(self) -> Dict[str, Any]:
        return {
            'model_version': self.model_version,
            'output_class': PASSING_OUTPUT_CLASS,
            'ball_speed_mps': float(self.ball_speed_mps),
            'path_step_m': float(self.path_step_m),
            'min_pass_distance_m': float(self.min_pass_distance_m),
            'max_pass_distance_m': float(self.max_pass_distance_m),
            'grace_start_m': float(self.grace_start_m),
            'max_ball_z_m': float(self.max_ball_z_m),
            'arrival_config': self.arrival_config.to_dict(),
            'parameter_provenance': 'explicitly_assumed_pilot_constants_not_empirical_pass_speed',
        }


def sample_pass_segment_distances(
    distance_m: float,
    *,
    grace_start_m: float = DEFAULT_GRACE_START_M,
    path_step_m: float = DEFAULT_PATH_STEP_M,
) -> np.ndarray:
    """Deterministic distance samples along [grace_start_m, distance_m] including endpoint.

    Uses fixed step multiples from grace_start_m so halving path_step_m strictly refines samples.
    """
    if not math.isfinite(distance_m) or distance_m <= grace_start_m:
        raise ValueError(f'distance_m {distance_m} must exceed grace_start_m {grace_start_m}')
    samples = np.arange(float(grace_start_m), float(distance_m) - 1e-9, float(path_step_m), dtype=float)
    if samples.size == 0 or abs(float(samples[-1]) - float(distance_m)) > 1e-9:
        samples = np.append(samples, float(distance_m))
    return samples


def _receiver_endpoint_arrival(
    match: Match,
    index: int,
    player_idx: int,
    arrival_cfg: ArrivalConfig,
) -> Tuple[Optional[float], str]:
    rx = float(match.xy[index, player_idx, 0])
    ry = float(match.xy[index, player_idx, 1])
    if arrival_cfg.velocity_mode == 'position_only':
        return 0.0, 'ok_position_only_zero_velocity'

    if not bool(match.velocity_valid[index, player_idx]):
        return None, 'receiver_velocity_missing'
    vx = float(match.velocity[index, player_idx, 0])
    vy = float(match.velocity[index, player_idx, 1])
    spd = math.hypot(vx, vy)
    if spd > arrival_cfg.v_max_mps + 1e-12:
        return None, 'receiver_speed_exceeds_vmax'
    # With reaction delay tau, player at current position shifts by tau * v before accelerating at v_max
    disp_to_target = math.hypot(arrival_cfg.tau_s * vx, arrival_cfg.tau_s * vy)
    t_recv = arrival_cfg.tau_s + disp_to_target / float(arrival_cfg.v_max_mps)
    return t_recv, 'ok_velocity_aware_reaction_shift'


def evaluate_frame_passing(
    match: Match,
    index: int,
    config: Optional[PassingConfig] = None,
    *,
    match_fingerprint_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Evaluate hypothetical straight ground passes from ball to observed players on BOTH teams at `index`."""
    cfg = config or PassingConfig()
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
    elif ball_z_m is not None and ball_z_m > cfg.max_ball_z_m + 1e-12:
        anchor_status = 'excluded_airborne_ball'
        context_flag = f'airborne_ball_z_{ball_z_m:.3f}m_exceeds_{cfg.max_ball_z_m}m'
    else:
        anchor_status = 'evaluated'
        if ball_z_m is None or bip_val == 'unknown':
            context_flag = 'ground_pass_assumption_conditional_z_or_inplay_unknown'
        else:
            context_flag = 'authoritative_active_low_ball_height'

    if anchor_status != 'evaluated':
        return {
            'model_version': cfg.model_version,
            'output_class': PASSING_OUTPUT_CLASS,
            'future_information_used': False,
            'units': {'time': 's', 'distance': 'm', 'speed': 'm/s'},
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
            'ball_xy_m': [float(match.xy[index, -1, 0]), float(match.xy[index, -1, 1])] if ball_obs else None,
            'ball_z_m': ball_z_m,
            'ball_in_play_status': bip_val,
            'candidates': [],
            'team_summary': {
                tid: {'total_candidates': 0, 'valid_candidates': 0, 'unavailable_reasons': {anchor_status: 1}}
                for tid in ('home', 'away')
            },
        }

    bx = float(match.xy[index, -1, 0])
    by = float(match.xy[index, -1, 1])
    ball_xy = np.array([bx, by], dtype=float)

    opp_cache = {
        'home': extract_team_candidates(match, index, 'away', cfg.arrival_config),
        'away': extract_team_candidates(match, index, 'home', cfg.arrival_config),
    }

    candidates: List[Dict[str, Any]] = []
    team_summary: Dict[str, Dict[str, Any]] = {}

    for recv_team in ('home', 'away'):
        opp_team = 'away' if recv_team == 'home' else 'home'
        opp_cand = opp_cache[recv_team]
        recv_idxs = [j for j, p in enumerate(match.players) if p.team_id == recv_team]
        unavail_counts: Dict[str, int] = {}
        valid_count = 0

        for j in recv_idxs:
            player = match.players[j]
            if not bool(match.valid[index, j]):
                rsn = 'receiver_position_missing'
                unavail_counts[rsn] = unavail_counts.get(rsn, 0) + 1
                continue

            rx = float(match.xy[index, j, 0])
            ry = float(match.xy[index, j, 1])
            dx = rx - bx
            dy = ry - by
            dist = math.hypot(dx, dy)

            if dist <= cfg.min_pass_distance_m + 1e-12:
                rsn = 'below_min_pass_distance'
                unavail_counts[rsn] = unavail_counts.get(rsn, 0) + 1
                candidates.append({
                    'hypothetical_receiving_team': recv_team,
                    'opponent_team': opp_team,
                    'receiver_player_id': player.player_id,
                    'receiver_xy_m': [rx, ry],
                    'pass_distance_m': round(dist, 6),
                    'valid': False,
                    'unavailable_reason': rsn,
                })
                continue

            if dist > cfg.max_pass_distance_m + 1e-12:
                rsn = 'above_max_pass_distance'
                unavail_counts[rsn] = unavail_counts.get(rsn, 0) + 1
                candidates.append({
                    'hypothetical_receiving_team': recv_team,
                    'opponent_team': opp_team,
                    'receiver_player_id': player.player_id,
                    'receiver_xy_m': [rx, ry],
                    'pass_distance_m': round(dist, 6),
                    'valid': False,
                    'unavailable_reason': rsn,
                })
                continue

            if opp_cand['eligible_count'] == 0:
                rsn = 'no_eligible_defenders'
                unavail_counts[rsn] = unavail_counts.get(rsn, 0) + 1
                candidates.append({
                    'hypothetical_receiving_team': recv_team,
                    'opponent_team': opp_team,
                    'receiver_player_id': player.player_id,
                    'receiver_xy_m': [rx, ry],
                    'pass_distance_m': round(dist, 6),
                    'valid': False,
                    'unavailable_reason': rsn,
                })
                continue

            sample_dists = sample_pass_segment_distances(
                dist,
                grace_start_m=cfg.grace_start_m,
                path_step_m=cfg.path_step_m,
            )
            u_vals = sample_dists / dist
            path_pts = ball_xy[None, :] + u_vals[:, None] * np.array([[dx, dy]], dtype=float)
            t_ball = sample_dists / float(cfg.ball_speed_mps)

            t_opp, opp_ids = team_min_arrival_times(
                opp_cand['reaction_xy_m'],
                opp_cand['player_ids'],
                path_pts,
                cfg.arrival_config,
            )
            margins = t_opp - t_ball  # positive => modeled opponent arrives AFTER modeled ball
            # Earliest sample achieves argmin deterministically
            min_margin = float(np.min(margins))
            crit_idx = int(np.flatnonzero(np.abs(margins - min_margin) <= TIE_EPS_S)[0])
            endpoint_opp_margin = float(margins[-1])
            t_ball_end = float(t_ball[-1])

            t_recv_end, recv_r_status = _receiver_endpoint_arrival(match, index, j, cfg.arrival_config)
            readiness_s = (t_ball_end - t_recv_end) if t_recv_end is not None else None

            valid_count += 1
            candidates.append({
                'hypothetical_receiving_team': recv_team,
                'opponent_team': opp_team,
                'receiver_player_id': player.player_id,
                'receiver_xy_m': [rx, ry],
                'pass_distance_m': round(dist, 6),
                'sampled_point_count': int(sample_dists.size),
                'ball_flight_end_s': round(t_ball_end, 8),
                'valid': True,
                'unavailable_reason': None,
                'clearance_margin_s': round(min_margin, 8),
                'margin_sign': 'positive' if min_margin > TIE_EPS_S else ('zero' if abs(min_margin) <= TIE_EPS_S else 'negative'),
                'critical_u': round(float(u_vals[crit_idx]), 6),
                'critical_point_xy_m': [round(float(path_pts[crit_idx, 0]), 6), round(float(path_pts[crit_idx, 1]), 6)],
                'earliest_intercept_opponent_id': opp_ids[crit_idx],
                'endpoint_opponent_margin_s': round(endpoint_opp_margin, 8),
                'receiver_endpoint_readiness_s': round(float(readiness_s), 8) if readiness_s is not None else None,
                'receiver_readiness_status': recv_r_status,
                'opponent_eligible_count': opp_cand['eligible_count'],
                'discretization_note': 'sampled_minimum_is_upper_bound_to_continuous_path_minimum',
            })

        team_summary[recv_team] = {
            'total_observed_teammates': sum(1 for j in recv_idxs if bool(match.valid[index, j])),
            'valid_candidates': valid_count,
            'unavailable_reasons': unavail_counts,
        }

    return {
        'model_version': cfg.model_version,
        'output_class': PASSING_OUTPUT_CLASS,
        'future_information_used': False,
        'units': {'time': 's', 'distance': 'm', 'speed': 'm/s'},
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
        'ball_xy_m': [bx, by],
        'ball_z_m': ball_z_m,
        'ball_in_play_status': bip_val,
        'candidates': candidates,
        'team_summary': team_summary,
    }
