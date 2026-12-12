"""Past-only direction-neutral team structural descriptors from canonical Match (V2-002A)."""
from __future__ import annotations

import hashlib
import json
import math
from typing import Dict, Optional, Tuple

import numpy as np

from v2.contracts.features import (
    FEATURE_VERSION,
    FrameDescriptiveFeatures,
    GEOMETRY_UNITS,
    OUTPUT_CLASS,
    SHAPE_LIMITATION_NOTE,
    TeamShapeFeatures,
)
from v2.contracts.tracking import Match
from v2.features.geometry import PointCloudSummary, summarize_point_cloud

DEFAULT_LOOKBACK_S = 1.0
DEFAULT_LOOKBACK_TOLERANCE_S = 0.08
DEFAULT_MAX_GAP_S = 0.25


def compute_match_fingerprint(match: Match) -> str:
    """Stable SHA-256 fingerprint derived strictly from raw file SHA-256 provenance."""
    raw_hashes = tuple(tuple(pair) for pair in match.provenance.get('raw_sha256', ()))
    if not raw_hashes:
        raise ValueError('Match provenance lacks raw_sha256 fingerprint')
    payload = json.dumps(
        {'provider': match.provider, 'match_id': match.match_id, 'raw_sha256': list(raw_hashes)},
        sort_keys=True,
    ).encode('utf-8')
    return hashlib.sha256(payload).hexdigest()


def _team_player_indices(match: Match) -> Dict[str, Tuple[int, ...]]:
    grouped: Dict[str, list[int]] = {tid: [] for tid in match.team_ids}
    for j, player in enumerate(match.players):
        grouped[player.team_id].append(j)
    return {tid: tuple(idxs) for tid, idxs in grouped.items()}


def _ball_in_play_label(match: Match, index: int) -> str:
    if match.ball_in_play is None:
        return 'unknown'
    val = int(match.ball_in_play[index])
    if val == 1:
        return 'active'
    if val == 0:
        return 'inactive'
    return 'unknown'


def _team_roster_membership_status(match: Match, index: int, player_idxs: Tuple[int, ...]) -> str:
    if not player_idxs:
        return 'unknown'
    vals = match.on_pitch[index, list(player_idxs)]
    if (vals == -1).all():
        return 'unknown'
    if (vals == -1).any():
        return 'partial_unknown'
    return 'authoritative'


def find_past_lookback_index(
    match: Match,
    index: int,
    *,
    lookback_s: float = DEFAULT_LOOKBACK_S,
    tolerance_s: float = DEFAULT_LOOKBACK_TOLERANCE_S,
    max_gap_s: float = DEFAULT_MAX_GAP_S,
) -> Tuple[Optional[int], Optional[float], str]:
    """Find nearest prior same-period frame within [lookback_s - tol, lookback_s + tol] and no gap > max_gap_s.

    Never reads timestamps or keys after `index`.
    """
    if not isinstance(index, int) or not (0 <= index < len(match.keys)):
        raise IndexError(f'frame index {index} out of range')
    if not math.isfinite(lookback_s) or lookback_s <= 0.0:
        raise ValueError('lookback_s must be positive finite')
    if not math.isfinite(tolerance_s) or tolerance_s < 0.0:
        raise ValueError('tolerance_s must be non-negative finite')
    if not math.isfinite(max_gap_s) or max_gap_s <= 0.0:
        raise ValueError('max_gap_s must be positive finite')

    cur_period = match.keys[index][0]
    cur_t = float(match.timestamps[index])
    min_dt = max(0.0, lookback_s - tolerance_s)
    max_dt = lookback_s + tolerance_s

    best_k: Optional[int] = None
    best_err = float('inf')
    best_dt: Optional[float] = None

    k = index - 1
    saw_same_period_prior = False
    next_t = cur_t
    while k >= 0 and match.keys[k][0] == cur_period:
        saw_same_period_prior = True
        t_k = float(match.timestamps[k])
        step_dt = next_t - t_k
        if step_dt <= 0.0 or step_dt > max_gap_s:
            if best_k is not None:
                return best_k, best_dt, 'ok'
            return None, None, 'prior_tracking_gap'
        dt = cur_t - t_k
        if dt > max_dt + 1e-9:
            break
        if dt >= min_dt - 1e-9:
            err = abs(dt - lookback_s)
            if err < best_err - 1e-12 or (abs(err - best_err) <= 1e-12 and (best_k is None or k < best_k)):
                best_k = k
                best_err = err
                best_dt = dt
        next_t = t_k
        k -= 1

    if best_k is not None:
        return best_k, best_dt, 'ok'
    if not saw_same_period_prior:
        return None, None, 'period_start_no_prior'
    return None, None, 'insufficient_prior_window_or_tolerance'


def _summarize_team_at(
    match: Match,
    index: int,
    team_id: str,
    player_idxs: Tuple[int, ...],
) -> Tuple[PointCloudSummary, Optional[float]]:
    if not player_idxs:
        pts = np.empty((0, 2), dtype=float)
    else:
        mask = match.valid[index, list(player_idxs)]
        raw_pts = match.xy[index, list(player_idxs), :][mask]
        if raw_pts.size and not np.isfinite(raw_pts).all():
            raise ValueError(f'non-finite valid player coordinates at index {index}')
        pts = raw_pts
    summary = summarize_point_cloud(pts)

    ball_nearest: Optional[float] = None
    if bool(match.valid[index, -1]) and len(pts) > 0:
        ball_xy = match.xy[index, -1, :]
        if not np.isfinite(ball_xy).all():
            raise ValueError(f'non-finite valid ball coordinate at index {index}')
        diffs = pts - ball_xy[None, :]
        ball_nearest = float(np.min(np.sqrt(np.sum(diffs * diffs, axis=1))))
    return summary, ball_nearest


def compute_frame_descriptive_features(
    match: Match,
    index: int,
    *,
    match_fingerprint_sha256: Optional[str] = None,
    lookback_s: float = DEFAULT_LOOKBACK_S,
    lookback_tolerance_s: float = DEFAULT_LOOKBACK_TOLERANCE_S,
    max_gap_s: float = DEFAULT_MAX_GAP_S,
) -> FrameDescriptiveFeatures:
    """Compute strictly past-only direction-neutral descriptive features for `match` at `index`."""
    if not isinstance(index, int) or not (0 <= index < len(match.keys)):
        raise IndexError(f'frame index {index} out of range')

    fp = match_fingerprint_sha256 or compute_match_fingerprint(match)
    period, source_frame_id = match.keys[index]
    ts = float(match.timestamps[index])
    team_map = _team_player_indices(match)

    prior_idx, actual_dt_s, prior_status = find_past_lookback_index(
        match,
        index,
        lookback_s=lookback_s,
        tolerance_s=lookback_tolerance_s,
        max_gap_s=max_gap_s,
    )

    ball_obs = bool(match.valid[index, -1])
    ball_xy = (float(match.xy[index, -1, 0]), float(match.xy[index, -1, 1])) if ball_obs else None
    ball_in_play = _ball_in_play_label(match, index)

    cur_summaries: Dict[str, Tuple[PointCloudSummary, Optional[float]]] = {}
    team_records: list[TeamShapeFeatures] = []

    for tid in match.team_ids:
        pidxs = team_map[tid]
        cur_sum, ball_nearest = _summarize_team_at(match, index, tid, pidxs)
        cur_summaries[tid] = (cur_sum, ball_nearest)

        delta_status = prior_status
        d_width: Optional[float] = None
        d_span: Optional[float] = None
        d_area: Optional[float] = None
        d_disp: Optional[float] = None
        d_nn_max: Optional[float] = None
        used_dt: Optional[float] = actual_dt_s if prior_idx is not None else None

        if prior_idx is not None:
            prev_sum, _ = _summarize_team_at(match, prior_idx, tid, pidxs)
            if not cur_sum.shape_valid or not prev_sum.shape_valid:
                delta_status = 'invalid_shape_at_anchor_or_prior'
            else:
                assert (
                    cur_sum.lateral_width_m is not None
                    and prev_sum.lateral_width_m is not None
                    and cur_sum.longitudinal_span_m is not None
                    and prev_sum.longitudinal_span_m is not None
                    and cur_sum.convex_hull_area_m2 is not None
                    and prev_sum.convex_hull_area_m2 is not None
                    and cur_sum.centroid_dispersion_rms_m is not None
                    and prev_sum.centroid_dispersion_rms_m is not None
                    and cur_sum.nn_max_m is not None
                    and prev_sum.nn_max_m is not None
                )
                d_width = cur_sum.lateral_width_m - prev_sum.lateral_width_m
                d_span = cur_sum.longitudinal_span_m - prev_sum.longitudinal_span_m
                d_area = cur_sum.convex_hull_area_m2 - prev_sum.convex_hull_area_m2
                d_disp = cur_sum.centroid_dispersion_rms_m - prev_sum.centroid_dispersion_rms_m
                d_nn_max = cur_sum.nn_max_m - prev_sum.nn_max_m
                delta_status = 'ok'

        team_records.append(
            TeamShapeFeatures(
                team_id=tid,
                roster_count=len(pidxs),
                observed_count=cur_sum.observed_count,
                unique_observed_count=cur_sum.unique_observed_count,
                roster_membership_status=_team_roster_membership_status(match, index, pidxs),
                shape_valid=cur_sum.shape_valid,
                hull_valid=cur_sum.hull_valid,
                hull_degenerate=cur_sum.hull_degenerate,
                validity_reason=cur_sum.validity_reason,
                lateral_width_m=cur_sum.lateral_width_m,
                longitudinal_span_m=cur_sum.longitudinal_span_m,
                centroid_xy_m=cur_sum.centroid_xy_m,
                convex_hull_area_m2=cur_sum.convex_hull_area_m2,
                centroid_dispersion_rms_m=cur_sum.centroid_dispersion_rms_m,
                nn_min_m=cur_sum.nn_min_m,
                nn_median_m=cur_sum.nn_median_m,
                nn_mean_m=cur_sum.nn_mean_m,
                nn_max_m=cur_sum.nn_max_m,
                ball_nearest_player_distance_m=ball_nearest,
                lookback_dt_s=used_dt,
                delta_status=delta_status,
                delta_lateral_width_m=d_width,
                delta_longitudinal_span_m=d_span,
                delta_convex_hull_area_m2=d_area,
                delta_centroid_dispersion_rms_m=d_disp,
                delta_nn_max_m=d_nn_max,
                limitation_note=SHAPE_LIMITATION_NOTE,
            )
        )

    between_centroid_dist: Optional[float] = None
    if len(match.team_ids) == 2:
        c0 = cur_summaries[match.team_ids[0]][0].centroid_xy_m
        c1 = cur_summaries[match.team_ids[1]][0].centroid_xy_m
        if c0 is not None and c1 is not None:
            between_centroid_dist = float(math.hypot(c0[0] - c1[0], c0[1] - c1[1]))

    return FrameDescriptiveFeatures(
        feature_version=FEATURE_VERSION,
        output_class=OUTPUT_CLASS,
        match_id=match.match_id,
        provider=match.provider,
        match_fingerprint_sha256=fp,
        period=int(period),
        source_frame_id=int(source_frame_id),
        canonical_index=int(index),
        source_timestamp_s=ts,
        ball_observed=ball_obs,
        ball_xy_m=ball_xy,
        ball_in_play_status=ball_in_play,
        between_team_centroid_distance_m=between_centroid_dist,
        method=(
            f'direction_neutral_monotonic_chain_hull+past_only_{lookback_s:.2f}s_'
            f'tol_{lookback_tolerance_s:.2f}s_maxgap_{max_gap_s:.2f}s'
        ),
        units=dict(GEOMETRY_UNITS),
        teams=tuple(team_records),
        future_information_used=False,
    )
