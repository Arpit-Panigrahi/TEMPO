"""V2-002F Multi-timescale strictly past-only structural and relational dynamics.

Evaluates historical scales (0.4, 1.0, 2.0, 5.0 s) on V2-002A eligible anchor keys
with matched observed player identities, separated moving-ball vs fixed-query access
deltas, propagated reachability uncertainty intervals, and causal trailing statistics.

OUTPUT CLASS: DESCRIPTIVE / ASSUMPTION_CONDITIONAL (for 002D reachability deltas).
Zero future frames, zero cross-period lookups, zero global standardization.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np

from v2.contracts.tracking import Match
from v2.features.geometry import summarize_point_cloud
from v2.features.reachability import (
    ReachabilityConfig,
    compute_player_target_bounds_matrix,
    evaluate_frame_reachability_passing,
    team_arrival_bound_intervals,
)
from v2.features.relations import (
    GraphConfig,
    _build_edges_from_nodes,
    _edge_key_set,
    _extract_observed_nodes,
    _jaccard_similarity,
)
from v2.features.structure import DEFAULT_MAX_GAP_S, find_past_lookback_index

TEMPORAL_VERSION = 'v2-002f.temporal.1'
TEMPORAL_OUTPUT_CLASS = 'DESCRIPTIVE'
DEFAULT_HORIZONS_S: Tuple[float, ...] = (0.4, 1.0, 2.0, 5.0)
DEFAULT_HORIZON_TOLERANCE_S = 0.04
DEFAULT_PREFIX_SAMPLE_STEP_S = 0.2
DEFAULT_MIN_PREFIX_COVERAGE = 0.90


@dataclass(frozen=True)
class TemporalConfig:
    """Explicit predeclared configuration for multi-timescale past-only feature extraction."""

    horizons_s: Tuple[float, ...] = DEFAULT_HORIZONS_S
    horizon_tolerance_s: float = DEFAULT_HORIZON_TOLERANCE_S
    max_frame_gap_s: float = DEFAULT_MAX_GAP_S
    prefix_sample_step_s: float = DEFAULT_PREFIX_SAMPLE_STEP_S
    min_prefix_coverage: float = DEFAULT_MIN_PREFIX_COVERAGE
    min_matched_players_for_shape: int = 3
    reachability_config: ReachabilityConfig = ReachabilityConfig()
    graph_config: GraphConfig = GraphConfig()
    model_version: str = TEMPORAL_VERSION

    def __post_init__(self) -> None:
        hs = tuple(float(h) for h in self.horizons_s)
        if not hs or any((not math.isfinite(h) or h <= 0.0) for h in hs):
            raise ValueError('horizons_s must be non-empty positive finite tuple')
        object.__setattr__(self, 'horizons_s', tuple(sorted(set(hs))))
        if not math.isfinite(self.horizon_tolerance_s) or self.horizon_tolerance_s < 0.0:
            raise ValueError('horizon_tolerance_s must be non-negative finite')
        if not math.isfinite(self.max_frame_gap_s) or self.max_frame_gap_s <= 0.0:
            raise ValueError('max_frame_gap_s must be positive finite')
        if not math.isfinite(self.prefix_sample_step_s) or self.prefix_sample_step_s <= 0.0:
            raise ValueError('prefix_sample_step_s must be positive finite')
        if not (0.0 < self.min_prefix_coverage <= 1.0):
            raise ValueError('min_prefix_coverage must be in (0, 1]')
        if self.min_matched_players_for_shape < 3:
            raise ValueError('min_matched_players_for_shape must be >= 3')

    def to_dict(self) -> Dict[str, Any]:
        return {
            'model_version': self.model_version,
            'output_class': TEMPORAL_OUTPUT_CLASS,
            'horizons_s': list(self.horizons_s),
            'horizon_tolerance_s': float(self.horizon_tolerance_s),
            'max_frame_gap_s': float(self.max_frame_gap_s),
            'prefix_sample_step_s': float(self.prefix_sample_step_s),
            'min_prefix_coverage': float(self.min_prefix_coverage),
            'min_matched_players_for_shape': self.min_matched_players_for_shape,
            'reachability_config': self.reachability_config.to_dict(),
            'graph_config': self.graph_config.to_dict(),
            'lookback_policy': 'strict_same_period_past_only_nearest_within_tolerance_no_gap_bridging',
        }


def validate_exact_anchor_join(
    primary_rows: Iterable[Dict[str, Any]],
    *other_tables: Tuple[str, Iterable[Dict[str, Any]]],
) -> Tuple[Tuple[str, int, int, int], ...]:
    """Validate exact key-based 1-to-1 join across anchor tables; reject row-order assumptions."""
    def key_of(row: Dict[str, Any]) -> Tuple[str, int, int, int]:
        fid = row.get('source_frame_id', row.get('anchor_source_frame_id'))
        cidx = row.get('canonical_index', row.get('anchor_canonical_index'))
        return (str(row['match_id']), int(row['period']), int(fid), int(cidx))

    base_keys = [key_of(r) for r in primary_rows]
    if len(set(base_keys)) != len(base_keys):
        raise ValueError('duplicate keys in primary anchor table')
    base_set = set(base_keys)

    for name, rows in other_tables:
        keys = [key_of(r) for r in rows]
        if len(set(keys)) != len(keys):
            raise ValueError(f'duplicate keys in table {name}')
        kset = set(keys)
        if kset != base_set:
            missing = len(base_set - kset)
            extra = len(kset - base_set)
            raise ValueError(f'anchor join key mismatch for {name}: missing={missing}, extra={extra}')
    return tuple(base_keys)


def _check_monotonic_same_period_prefix(match: Match, index: int) -> None:
    period = match.keys[index][0]
    k = index
    while k > 0 and match.keys[k - 1][0] == period:
        if float(match.timestamps[k]) <= float(match.timestamps[k - 1]):
            raise ValueError(f'duplicate or non-increasing timestamp in same period near index {k}')
        k -= 1
        if float(match.timestamps[index]) - float(match.timestamps[k]) > 10.0:
            break


def _team_indices_by_id(match: Match) -> Dict[str, Tuple[int, ...]]:
    out: Dict[str, List[int]] = {tid: [] for tid in match.team_ids}
    for j, p in enumerate(match.players):
        out[p.team_id].append(j)
    return {tid: tuple(v) for tid, v in out.items()}


def _matched_team_geometry_delta(
    match: Match,
    cur_idx: int,
    prev_idx: int,
    dt_s: float,
    player_idxs: Tuple[int, ...],
    min_matched: int,
) -> Dict[str, Any]:
    cur_obs = {j for j in player_idxs if bool(match.valid[cur_idx, j])}
    prev_obs = {j for j in player_idxs if bool(match.valid[prev_idx, j])}
    common = sorted(cur_obs & prev_obs)
    membership_changed = cur_obs != prev_obs

    base_meta = {
        'cur_observed_count': len(cur_obs),
        'prev_observed_count': len(prev_obs),
        'matched_player_count': len(common),
        'membership_changed': membership_changed,
    }
    if len(common) < min_matched:
        return {
            **base_meta,
            'comparable': False,
            'unavailable_reason': 'insufficient_matched_players',
            'delta_lateral_width_m': None,
            'rate_lateral_width_mps': None,
            'delta_longitudinal_span_m': None,
            'rate_longitudinal_span_mps': None,
            'delta_convex_hull_area_m2': None,
            'rate_convex_hull_area_m2ps': None,
            'delta_centroid_dispersion_rms_m': None,
            'rate_centroid_dispersion_rms_mps': None,
            'delta_nn_max_m': None,
            'rate_nn_max_mps': None,
        }

    s_cur = summarize_point_cloud(match.xy[cur_idx, common, :])
    s_prev = summarize_point_cloud(match.xy[prev_idx, common, :])
    if not (s_cur.shape_valid and s_prev.shape_valid):
        return {
            **base_meta,
            'comparable': False,
            'unavailable_reason': 'invalid_matched_shape',
            'delta_lateral_width_m': None,
            'rate_lateral_width_mps': None,
            'delta_longitudinal_span_m': None,
            'rate_longitudinal_span_mps': None,
            'delta_convex_hull_area_m2': None,
            'rate_convex_hull_area_m2ps': None,
            'delta_centroid_dispersion_rms_m': None,
            'rate_centroid_dispersion_rms_mps': None,
            'delta_nn_max_m': None,
            'rate_nn_max_mps': None,
        }

    assert (
        s_cur.lateral_width_m is not None and s_prev.lateral_width_m is not None
        and s_cur.longitudinal_span_m is not None and s_prev.longitudinal_span_m is not None
        and s_cur.convex_hull_area_m2 is not None and s_prev.convex_hull_area_m2 is not None
        and s_cur.centroid_dispersion_rms_m is not None and s_prev.centroid_dispersion_rms_m is not None
        and s_cur.nn_max_m is not None and s_prev.nn_max_m is not None
    )
    dw = s_cur.lateral_width_m - s_prev.lateral_width_m
    ds = s_cur.longitudinal_span_m - s_prev.longitudinal_span_m
    da = s_cur.convex_hull_area_m2 - s_prev.convex_hull_area_m2
    dd = s_cur.centroid_dispersion_rms_m - s_prev.centroid_dispersion_rms_m
    dg = s_cur.nn_max_m - s_prev.nn_max_m
    return {
        **base_meta,
        'comparable': True,
        'unavailable_reason': None,
        'delta_lateral_width_m': round(dw, 6),
        'rate_lateral_width_mps': round(dw / dt_s, 6),
        'delta_longitudinal_span_m': round(ds, 6),
        'rate_longitudinal_span_mps': round(ds / dt_s, 6),
        'delta_convex_hull_area_m2': round(da, 6),
        'rate_convex_hull_area_m2ps': round(da / dt_s, 6),
        'delta_centroid_dispersion_rms_m': round(dd, 6),
        'rate_centroid_dispersion_rms_mps': round(dd / dt_s, 6),
        'delta_nn_max_m': round(dg, 6),
        'rate_nn_max_mps': round(dg / dt_s, 6),
    }


def _causal_trailing_prefix_summary(
    match: Match,
    index: int,
    horizon_s: float,
    team_map: Dict[str, Tuple[int, ...]],
    cfg: TemporalConfig,
) -> Dict[str, Any]:
    """Compute causal trailing means/stds on evenly spaced past samples in [ts - horizon_s, ts]."""
    period = match.keys[index][0]
    ts = float(match.timestamps[index])
    start_t = ts - horizon_s

    # Collect frame indices within [start_t - tol, ts] in same period without gap > max_frame_gap_s
    sample_indices: List[int] = [index]
    k = index - 1
    next_t = ts
    last_sample_t = ts
    gap_hit = False
    while k >= 0 and match.keys[k][0] == period:
        tk = float(match.timestamps[k])
        if next_t - tk > cfg.max_frame_gap_s or next_t - tk <= 0.0:
            gap_hit = True
            break
        if tk < start_t - cfg.horizon_tolerance_s:
            break
        if last_sample_t - tk >= cfg.prefix_sample_step_s - 1e-9:
            sample_indices.append(k)
            last_sample_t = tk
        next_t = tk
        k -= 1

    # Check whether enough prefix duration exists (reached near start_t without gap)
    earliest_t = float(match.timestamps[sample_indices[-1]])
    span_covered = ts - earliest_t
    if gap_hit or span_covered < horizon_s - cfg.horizon_tolerance_s - cfg.prefix_sample_step_s:
        return {
            'status': 'insufficient_causal_prefix',
            'sample_count': len(sample_indices),
            'teams': {tid: {'valid_count': 0, 'hull_area_mean_m2': None, 'hull_area_std_m2': None, 'nn_max_mean_m': None, 'nn_max_std_m': None} for tid in match.team_ids},
        }

    # Check common observed cohort across sample_indices per team so membership churn doesn't distort mean
    out_teams: Dict[str, Any] = {}
    for tid in match.team_ids:
        pidxs = team_map[tid]
        common_cols = [j for j in pidxs if all(bool(match.valid[s_idx, j]) for s_idx in sample_indices)]
        if len(common_cols) < cfg.min_matched_players_for_shape:
            out_teams[tid] = {
                'valid_count': 0,
                'common_cohort_size': len(common_cols),
                'hull_area_mean_m2': None,
                'hull_area_std_m2': None,
                'nn_max_mean_m': None,
                'nn_max_std_m': None,
            }
            continue
        areas: List[float] = []
        nn_maxs: List[float] = []
        for s_idx in sample_indices:
            summ = summarize_point_cloud(match.xy[s_idx, common_cols, :])
            if summ.shape_valid and summ.convex_hull_area_m2 is not None and summ.nn_max_m is not None:
                areas.append(summ.convex_hull_area_m2)
                nn_maxs.append(summ.nn_max_m)
        if not areas:
            out_teams[tid] = {'valid_count': 0, 'common_cohort_size': len(common_cols), 'hull_area_mean_m2': None, 'hull_area_std_m2': None, 'nn_max_mean_m': None, 'nn_max_std_m': None}
        else:
            a_arr = np.asarray(areas, dtype=float)
            g_arr = np.asarray(nn_maxs, dtype=float)
            out_teams[tid] = {
                'valid_count': len(areas),
                'common_cohort_size': len(common_cols),
                'hull_area_mean_m2': round(float(np.mean(a_arr)), 4),
                'hull_area_std_m2': round(float(np.std(a_arr)), 4),
                'nn_max_mean_m': round(float(np.mean(g_arr)), 4),
                'nn_max_std_m': round(float(np.std(g_arr)), 4),
            }
    return {'status': 'ok', 'sample_count': len(sample_indices), 'teams': out_teams}


def _common_cohort_reachability_interval(
    match: Match,
    cur_idx: int,
    prev_idx: int,
    query_xy_cur: np.ndarray,
    query_xy_prev: np.ndarray,
    cfg: ReachabilityConfig,
) -> Dict[str, Any]:
    """Evaluate [M_lo, M_hi] at t and t-h on players velocity-valid at BOTH t and t-h."""
    h_common: List[int] = []
    a_common: List[int] = []
    for j, p in enumerate(match.players):
        ok_cur = bool(match.valid[cur_idx, j]) and (cfg.velocity_mode == 'position_only' or bool(match.velocity_valid[cur_idx, j]))
        ok_prev = bool(match.valid[prev_idx, j]) and (cfg.velocity_mode == 'position_only' or bool(match.velocity_valid[prev_idx, j]))
        if ok_cur and ok_prev:
            if p.team_id == 'home':
                h_common.append(j)
            elif p.team_id == 'away':
                a_common.append(j)
    if not h_common or not a_common:
        return {'comparable': False, 'unavailable_reason': 'insufficient_common_velocity_cohort'}

    def _margin_at(f_idx: int, q_xy: np.ndarray) -> Tuple[float, float]:
        q_arr = q_xy.reshape(1, 2)
        h_v = np.zeros((len(h_common), 2)) if cfg.velocity_mode == 'position_only' else match.velocity[f_idx, h_common, :]
        a_v = np.zeros((len(a_common), 2)) if cfg.velocity_mode == 'position_only' else match.velocity[f_idx, a_common, :]
        hl, hu, _ = compute_player_target_bounds_matrix(match.xy[f_idx, h_common, :], h_v, q_arr, cfg)
        al, au, _ = compute_player_target_bounds_matrix(match.xy[f_idx, a_common, :], a_v, q_arr, cfg)
        return float(np.min(al[:, 0]) - np.min(hu[:, 0])), float(np.min(au[:, 0]) - np.min(hl[:, 0]))

    lo_c, hi_c = _margin_at(cur_idx, query_xy_cur)
    lo_p, hi_p = _margin_at(prev_idx, query_xy_prev)
    d_lo = lo_c - hi_p
    d_hi = hi_c - lo_p
    d_mid = 0.5 * (lo_c + hi_c) - 0.5 * (lo_p + hi_p)
    return {
        'comparable': True,
        'matched_home_count': len(h_common),
        'matched_away_count': len(a_common),
        'cur_margin_interval_s': [round(lo_c, 6), round(hi_c, 6)],
        'prev_margin_interval_s': [round(lo_p, 6), round(hi_p, 6)],
        'delta_interval_s': [round(d_lo, 6), round(d_hi, 6)],
        'delta_midpoint_s': round(d_mid, 6),
    }


def _evaluate_pass_accessibility_delta(
    match: Match,
    cur_idx: int,
    prev_idx: int,
    cfg: TemporalConfig,
) -> Dict[str, Any]:
    """Compare mean clearance midpoint of common receivers strictly when BOTH frames qualify cleanly."""
    p_cur = evaluate_frame_reachability_passing(match, cur_idx, cfg.reachability_config)
    p_prev = evaluate_frame_reachability_passing(match, prev_idx, cfg.reachability_config)
    if p_cur['anchor_status'] != 'evaluated' or p_prev['anchor_status'] != 'evaluated':
        return {
            'comparable': False,
            'unavailable_reason': f"{p_cur['anchor_status']}_vs_{p_prev['anchor_status']}",
            'query_type': 'moving_ball_origin_pass_accessibility',
            'teams': {},
        }
    bip_cur = p_cur.get('context_flag')
    bip_prev = p_prev.get('context_flag')
    if bip_cur != bip_prev:
        return {
            'comparable': False,
            'unavailable_reason': f'context_mismatch:{bip_cur}_vs_{bip_prev}',
            'query_type': 'moving_ball_origin_pass_accessibility',
            'teams': {},
        }

    teams_out: Dict[str, Any] = {}
    for tid in ('home', 'away'):
        m_cur = {c['receiver_player_id']: c for c in p_cur['candidates'] if c['hypothetical_receiving_team'] == tid and c.get('valid')}
        m_prev = {c['receiver_player_id']: c for c in p_prev['candidates'] if c['hypothetical_receiving_team'] == tid and c.get('valid')}
        common_pids = sorted(set(m_cur) & set(m_prev))
        if not common_pids:
            teams_out[tid] = {'comparable': False, 'common_valid_receivers': 0, 'delta_mean_clearance_midpoint_s': None}
        else:
            d_mids = [m_cur[pid]['clearance_midpoint_s'] - m_prev[pid]['clearance_midpoint_s'] for pid in common_pids]
            teams_out[tid] = {
                'comparable': True,
                'cur_valid_receivers': len(m_cur),
                'prev_valid_receivers': len(m_prev),
                'common_valid_receivers': len(common_pids),
                'delta_mean_clearance_midpoint_s': round(float(np.mean(d_mids)), 6),
                'delta_valid_receiver_count': len(m_cur) - len(m_prev),
            }
    return {
        'comparable': True,
        'unavailable_reason': None,
        'query_type': 'moving_ball_origin_pass_accessibility',
        'teams': teams_out,
    }


def compute_frame_temporal_dynamics(
    match: Match,
    index: int,
    config: Optional[TemporalConfig] = None,
    *,
    match_fingerprint_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute strictly past-only multi-timescale structural & relational features at `index`."""
    if not isinstance(index, int) or not (0 <= index < len(match.keys)):
        raise IndexError(f'frame index {index} out of range')
    cfg = config or TemporalConfig()
    _check_monotonic_same_period_prefix(match, index)

    period, source_fid = match.keys[index]
    ts = float(match.timestamps[index])
    team_map = _team_indices_by_id(match)
    ball_obs_cur = bool(match.valid[index, -1])

    obs_cur_graph = _extract_observed_nodes(match, index)
    ids_cur_graph = {n['node_id'] for n in obs_cur_graph['player_nodes']}

    horizons_out: Dict[str, Any] = {}
    for h in cfg.horizons_s:
        h_key = f'{h:g}s'
        prior_idx, actual_dt_s, lookback_status = find_past_lookback_index(
            match,
            index,
            lookback_s=h,
            tolerance_s=cfg.horizon_tolerance_s,
            max_gap_s=cfg.max_frame_gap_s,
        )
        trailing = _causal_trailing_prefix_summary(match, index, h, team_map, cfg)
        if prior_idx is None or actual_dt_s is None:
            horizons_out[h_key] = {
                'horizon_nominal_s': float(h),
                'lookback_status': lookback_status,
                'prior_canonical_index': None,
                'actual_dt_s': None,
                'matched_team_geometry': {},
                'trailing_prefix_summary': trailing,
                'graph_common_node_turnover': {'comparable': False, 'unavailable_reason': lookback_status},
                'reachability_moving_ball_delta': {'comparable': False, 'unavailable_reason': lookback_status},
                'reachability_fixed_anchor_query_delta': {'comparable': False, 'unavailable_reason': lookback_status},
                'pass_accessibility_delta': {'comparable': False, 'unavailable_reason': lookback_status},
            }
            continue

        # 1. Matched-cohort team geometry deltas
        geom_by_team = {
            tid: _matched_team_geometry_delta(match, index, prior_idx, float(actual_dt_s), team_map[tid], cfg.min_matched_players_for_shape)
            for tid in match.team_ids
        }

        # 2. Graph common-node edge turnover (recomputed on common nodes)
        obs_prev_graph = _extract_observed_nodes(match, prior_idx)
        ids_prev_graph = {n['node_id'] for n in obs_prev_graph['player_nodes']}
        common_ids = ids_cur_graph & ids_prev_graph
        added = sorted(ids_cur_graph - ids_prev_graph)
        removed = sorted(ids_prev_graph - ids_cur_graph)
        e_cur = _build_edges_from_nodes([n for n in obs_cur_graph['player_nodes'] if n['node_id'] in common_ids], None, cfg.graph_config)
        e_prev = _build_edges_from_nodes([n for n in obs_prev_graph['player_nodes'] if n['node_id'] in common_ids], None, cfg.graph_config)
        same_j = _jaccard_similarity(_edge_key_set(e_cur['same_team_knn']), _edge_key_set(e_prev['same_team_knn']))
        opp_j = _jaccard_similarity(_edge_key_set(e_cur['opposing_team_knn']), _edge_key_set(e_prev['opposing_team_knn']))
        graph_turn = {
            'comparable': len(common_ids) > 0,
            'common_player_count': len(common_ids),
            'node_membership_changed': bool(added or removed),
            'same_team_knn_jaccard': same_j,
            'opposing_team_knn_jaccard': opp_j,
            'same_team_edge_turnover_per_s': round((1.0 - same_j) / float(actual_dt_s), 6) if same_j is not None else None,
            'opposing_edge_turnover_per_s': round((1.0 - opp_j) / float(actual_dt_s), 6) if opp_j is not None else None,
        }

        # 3. Separated Moving-Ball Query vs Fixed-Spatial-Anchor Query reachability delta
        ball_obs_prev = bool(match.valid[prior_idx, -1])
        if ball_obs_cur and ball_obs_prev:
            b_cur = match.xy[index, -1, :]
            b_prev = match.xy[prior_idx, -1, :]
            moving_delta = _common_cohort_reachability_interval(match, index, prior_idx, b_cur, b_prev, cfg.reachability_config)
            moving_delta['query_type'] = 'moving_ball_location'
            moving_delta['ball_displacement_m'] = round(float(math.hypot(float(b_cur[0] - b_prev[0]), float(b_cur[1] - b_prev[1]))), 6)
        else:
            moving_delta = {'comparable': False, 'query_type': 'moving_ball_location', 'unavailable_reason': 'ball_missing_at_anchor_or_prior'}

        if ball_obs_cur:
            b_cur = match.xy[index, -1, :]
            fixed_delta = _common_cohort_reachability_interval(match, index, prior_idx, b_cur, b_cur, cfg.reachability_config)
            fixed_delta['query_type'] = 'fixed_spatial_query_at_anchor_ball_xy'
        else:
            fixed_delta = {'comparable': False, 'query_type': 'fixed_spatial_query_at_anchor_ball_xy', 'unavailable_reason': 'ball_missing_at_anchor'}

        pass_delta = _evaluate_pass_accessibility_delta(match, index, prior_idx, cfg)

        horizons_out[h_key] = {
            'horizon_nominal_s': float(h),
            'lookback_status': 'ok',
            'prior_canonical_index': int(prior_idx),
            'actual_dt_s': round(float(actual_dt_s), 6),
            'matched_team_geometry': geom_by_team,
            'trailing_prefix_summary': trailing,
            'graph_common_node_turnover': graph_turn,
            'reachability_moving_ball_delta': moving_delta,
            'reachability_fixed_anchor_query_delta': fixed_delta,
            'pass_accessibility_delta': pass_delta,
        }

    return {
        'model_version': cfg.model_version,
        'output_class': TEMPORAL_OUTPUT_CLASS,
        'future_information_used': False,
        'match_id': match.match_id,
        'provider': match.provider,
        'match_fingerprint_sha256': match_fingerprint_sha256,
        'period': int(period),
        'source_frame_id': int(source_fid),
        'canonical_index': int(index),
        'source_timestamp_s': ts,
        'horizons': horizons_out,
    }
