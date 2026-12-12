"""V2-002E Versioned spatial relational and temporal proximity graph primitives.

Constructs deterministic in-memory graphs G_t = (V_t, E_t, X_t, E_attr) strictly from
observed positions and past-only velocities at t and same-period lookback frame t - dt.

OUTPUT CLASS: DESCRIPTIVE (explicit observed proximity relations;
NOT proven tactical interaction, NOT actual defensive marking assignment, NOT GNN/learned weights).
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from v2.contracts.tracking import Match
from v2.features.structure import (
    DEFAULT_LOOKBACK_S,
    DEFAULT_LOOKBACK_TOLERANCE_S,
    DEFAULT_MAX_GAP_S,
    find_past_lookback_index,
)

RELATIONS_VERSION = 'v2-002e.relations.1'
RELATIONS_OUTPUT_CLASS = 'DESCRIPTIVE'
DEFAULT_K_SAME = 2
DEFAULT_K_OPP = 2
DEFAULT_K_BALL = 3
DIST_TIE_EPS_M = 1e-12
ZERO_DIST_RATE_EPS_M = 1e-12


@dataclass(frozen=True)
class GraphConfig:
    """Deterministic relational graph construction and lookback configuration."""

    k_same_team: int = DEFAULT_K_SAME
    k_opposing_team: int = DEFAULT_K_OPP
    k_ball: int = DEFAULT_K_BALL
    lookback_s: float = DEFAULT_LOOKBACK_S
    lookback_tolerance_s: float = DEFAULT_LOOKBACK_TOLERANCE_S
    max_frame_gap_s: float = DEFAULT_MAX_GAP_S
    empty_union_jaccard_policy: str = 'none_when_both_empty'
    model_version: str = RELATIONS_VERSION

    def __post_init__(self) -> None:
        if self.k_same_team < 1 or self.k_opposing_team < 1 or self.k_ball < 1:
            raise ValueError('k_same_team, k_opposing_team, and k_ball must be >= 1')
        if not math.isfinite(self.lookback_s) or self.lookback_s <= 0.0:
            raise ValueError('lookback_s must be positive finite')
        if not math.isfinite(self.lookback_tolerance_s) or self.lookback_tolerance_s < 0.0:
            raise ValueError('lookback_tolerance_s must be non-negative finite')
        if not math.isfinite(self.max_frame_gap_s) or self.max_frame_gap_s <= 0.0:
            raise ValueError('max_frame_gap_s must be positive finite')

    def to_dict(self) -> Dict[str, Any]:
        return {
            'model_version': self.model_version,
            'output_class': RELATIONS_OUTPUT_CLASS,
            'k_same_team': self.k_same_team,
            'k_opposing_team': self.k_opposing_team,
            'k_ball': self.k_ball,
            'lookback_s': float(self.lookback_s),
            'lookback_tolerance_s': float(self.lookback_tolerance_s),
            'max_frame_gap_s': float(self.max_frame_gap_s),
            'empty_union_jaccard_policy': self.empty_union_jaccard_policy,
            'adjacency_method': 'deterministic_knn_and_mutual_nearest_opponent_no_delaunay_required',
        }


def _extract_observed_nodes(
    match: Match,
    index: int,
    allowed_player_ids: Optional[set[str]] = None,
) -> Dict[str, Any]:
    vel_prov = str(match.provenance.get('kinematics', 'past_only'))
    nodes: List[Dict[str, Any]] = []
    missing_player_ids: List[str] = []

    for j, p in enumerate(match.players):
        if allowed_player_ids is not None and p.player_id not in allowed_player_ids:
            continue
        if not bool(match.valid[index, j]):
            missing_player_ids.append(p.player_id)
            continue
        x = float(match.xy[index, j, 0])
        y = float(match.xy[index, j, 1])
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError(f'non-finite player coordinate at index {index} player {p.player_id}')
        v_valid = bool(match.velocity_valid[index, j])
        if v_valid:
            vx, vy = float(match.velocity[index, j, 0]), float(match.velocity[index, j, 1])
            if not (math.isfinite(vx) and math.isfinite(vy)):
                raise ValueError(f'non-finite valid velocity at index {index} player {p.player_id}')
            vel_val: Optional[Tuple[float, float]] = (vx, vy)
        else:
            vel_val = None
        nodes.append({
            'node_id': p.player_id,
            'node_type': 'player',
            'team_id': p.team_id,
            'xy_m': (x, y),
            'velocity_mps': vel_val,
            'velocity_valid': v_valid,
            'velocity_provenance': vel_prov,
            'observed': True,
        })

    nodes.sort(key=lambda n: n['node_id'])

    ball_node: Optional[Dict[str, Any]] = None
    if bool(match.valid[index, -1]):
        bx, by = float(match.xy[index, -1, 0]), float(match.xy[index, -1, 1])
        if not (math.isfinite(bx) and math.isfinite(by)):
            raise ValueError(f'non-finite valid ball coordinate at index {index}')
        bv_valid = bool(match.velocity_valid[index, -1])
        b_vel = (float(match.velocity[index, -1, 0]), float(match.velocity[index, -1, 1])) if bv_valid else None
        ball_node = {
            'node_id': 'BALL',
            'node_type': 'ball',
            'team_id': 'ball',
            'xy_m': (bx, by),
            'velocity_mps': b_vel,
            'velocity_valid': bv_valid,
            'velocity_provenance': vel_prov,
            'observed': True,
        }

    return {
        'player_nodes': nodes,
        'ball_node': ball_node,
        'missing_player_ids': tuple(sorted(missing_player_ids)),
    }


def _edge_attributes(edge_type: str, src: Dict[str, Any], dst: Dict[str, Any], *, undirected: bool = False) -> Dict[str, Any]:
    dx = dst['xy_m'][0] - src['xy_m'][0]
    dy = dst['xy_m'][1] - src['xy_m'][1]
    dist = math.hypot(dx, dy)
    if src['velocity_valid'] and dst['velocity_valid']:
        sv = src['velocity_mps']
        dv = dst['velocity_mps']
        dvx = dv[0] - sv[0]
        dvy = dv[1] - sv[1]
        rel_vel: Optional[List[float]] = [round(dvx, 6), round(dvy, 6)]
        if dist > ZERO_DIST_RATE_EPS_M:
            rate: Optional[float] = round((dx * dvx + dy * dvy) / dist, 6)
            rate_status = 'ok'
        else:
            rate = None
            rate_status = 'zero_distance_rate_unavailable'
    else:
        rel_vel = None
        rate = None
        rate_status = 'velocity_missing'

    return {
        'edge_type': edge_type,
        'directed': not undirected,
        'src_id': src['node_id'],
        'dst_id': dst['node_id'],
        'src_team': src['team_id'],
        'dst_team': dst['team_id'],
        'distance_m': round(dist, 6),
        'delta_xy_m': [round(dx, 6), round(dy, 6)],
        'rel_velocity_mps': rel_vel,
        'closing_rate_mps': rate,
        'rate_status': rate_status,
        'semantic_note': 'observed_proximity_relation_only_not_tactical_intention',
    }


def _build_edges_from_nodes(
    player_nodes: Sequence[Dict[str, Any]],
    ball_node: Optional[Dict[str, Any]],
    cfg: GraphConfig,
) -> Dict[str, List[Dict[str, Any]]]:
    by_team: Dict[str, List[Dict[str, Any]]] = {}
    for n in player_nodes:
        by_team.setdefault(n['team_id'], []).append(n)

    same_edges: List[Dict[str, Any]] = []
    opp_edges: List[Dict[str, Any]] = []
    nearest_opp: Dict[str, str] = {}

    for u in player_nodes:
        # Same-team kNN (excluding self)
        mates = [v for v in by_team.get(u['team_id'], ()) if v['node_id'] != u['node_id']]
        mates_sorted = sorted(
            mates,
            key=lambda v: (round(math.hypot(v['xy_m'][0] - u['xy_m'][0], v['xy_m'][1] - u['xy_m'][1]), 12), v['node_id']),
        )
        for v in mates_sorted[: cfg.k_same_team]:
            same_edges.append(_edge_attributes('same_team_knn', u, v, undirected=False))

        # Opposing-team kNN
        opps = [v for tid, group in by_team.items() if tid != u['team_id'] for v in group]
        opps_sorted = sorted(
            opps,
            key=lambda v: (round(math.hypot(v['xy_m'][0] - u['xy_m'][0], v['xy_m'][1] - u['xy_m'][1]), 12), v['node_id']),
        )
        if opps_sorted:
            nearest_opp[u['node_id']] = opps_sorted[0]['node_id']
        for v in opps_sorted[: cfg.k_opposing_team]:
            opp_edges.append(_edge_attributes('opposing_team_knn', u, v, undirected=False))

    # Undirected mutual nearest opponent candidates
    node_map = {n['node_id']: n for n in player_nodes}
    mutual_pairs_seen: set[Tuple[str, str]] = set()
    mutual_edges: List[Dict[str, Any]] = []
    for uid in sorted(nearest_opp):
        vid = nearest_opp[uid]
        if nearest_opp.get(vid) == uid:
            pair = (uid, vid) if uid < vid else (vid, uid)
            if pair not in mutual_pairs_seen:
                mutual_pairs_seen.add(pair)
                mutual_edges.append(
                    _edge_attributes('mutual_nearest_opponent_candidate', node_map[pair[0]], node_map[pair[1]], undirected=True)
                )

    # Ball proximity candidates (only when ball observed)
    ball_edges: List[Dict[str, Any]] = []
    if ball_node is not None and player_nodes:
        ball_sorted = sorted(
            player_nodes,
            key=lambda v: (
                round(math.hypot(v['xy_m'][0] - ball_node['xy_m'][0], v['xy_m'][1] - ball_node['xy_m'][1]), 12),
                v['node_id'],
            ),
        )
        for v in ball_sorted[: cfg.k_ball]:
            ball_edges.append(_edge_attributes('ball_proximity', ball_node, v, undirected=False))

    return {
        'same_team_knn': same_edges,
        'opposing_team_knn': opp_edges,
        'mutual_nearest_opponent_candidate': mutual_edges,
        'ball_proximity': ball_edges,
    }


def _edge_key_set(edges: Sequence[Dict[str, Any]], *, undirected: bool = False) -> set[Tuple[str, str]]:
    out: set[Tuple[str, str]] = set()
    for e in edges:
        a, b = e['src_id'], e['dst_id']
        out.add((a, b) if not undirected or a <= b else (b, a))
    return out


def _jaccard_similarity(set_a: set[Tuple[str, str]], set_b: set[Tuple[str, str]]) -> Optional[float]:
    union = set_a | set_b
    if not union:
        return None
    return round(len(set_a & set_b) / float(len(union)), 6)


def _summarize_team_edges(edges: Sequence[Dict[str, Any]], team_ids: Tuple[str, ...]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for tid in team_ids:
        t_edges = [e for e in edges if e['src_team'] == tid]
        dists = [float(e['distance_m']) for e in t_edges]
        out[tid] = {
            'edge_count': len(t_edges),
            'mean_distance_m': round(float(np.mean(dists)), 6) if dists else None,
            'median_distance_m': round(float(np.median(dists)), 6) if dists else None,
            'min_distance_m': round(float(np.min(dists)), 6) if dists else None,
            'max_distance_m': round(float(np.max(dists)), 6) if dists else None,
        }
    return out


def build_frame_relational_graph(
    match: Match,
    index: int,
    config: Optional[GraphConfig] = None,
    *,
    match_fingerprint_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Construct observed spatial graph G_t and same-period lookback temporal turnover at `index`."""
    if not isinstance(index, int) or not (0 <= index < len(match.keys)):
        raise IndexError(f'frame index {index} out of range')
    cfg = config or GraphConfig()
    period, source_fid = match.keys[index]
    ts = float(match.timestamps[index])

    obs_cur = _extract_observed_nodes(match, index)
    p_nodes = obs_cur['player_nodes']
    b_node = obs_cur['ball_node']
    edges = _build_edges_from_nodes(p_nodes, b_node, cfg)

    prior_idx, actual_dt_s, prior_status = find_past_lookback_index(
        match,
        index,
        lookback_s=cfg.lookback_s,
        tolerance_s=cfg.lookback_tolerance_s,
        max_gap_s=cfg.max_frame_gap_s,
    )

    if prior_idx is None:
        temporal_persistence: Dict[str, Any] = {
            'lookback_status': prior_status,
            'prior_canonical_index': None,
            'lookback_dt_s': None,
            'node_membership_changed': None,
            'common_player_count': None,
            'added_player_ids': [],
            'removed_player_ids': [],
            'same_team_knn_jaccard_common': None,
            'opposing_team_knn_jaccard_common': None,
            'mutual_nearest_jaccard_common': None,
            'edge_turnover_rate_same_per_s': None,
            'edge_turnover_rate_opp_per_s': None,
        }
    else:
        obs_prev = _extract_observed_nodes(match, prior_idx)
        ids_cur = {n['node_id'] for n in p_nodes}
        ids_prev = {n['node_id'] for n in obs_prev['player_nodes']}
        common_ids = ids_cur & ids_prev
        added = sorted(ids_cur - ids_prev)
        removed = sorted(ids_prev - ids_cur)

        # Build induced graphs strictly on common_ids so missing tracks cannot create fake neighbor swaps
        cur_common_nodes = [n for n in p_nodes if n['node_id'] in common_ids]
        prev_common_nodes = [n for n in obs_prev['player_nodes'] if n['node_id'] in common_ids]
        e_cur_common = _build_edges_from_nodes(cur_common_nodes, None, cfg)
        e_prev_common = _build_edges_from_nodes(prev_common_nodes, None, cfg)

        same_j = _jaccard_similarity(
            _edge_key_set(e_cur_common['same_team_knn']),
            _edge_key_set(e_prev_common['same_team_knn']),
        )
        opp_j = _jaccard_similarity(
            _edge_key_set(e_cur_common['opposing_team_knn']),
            _edge_key_set(e_prev_common['opposing_team_knn']),
        )
        mut_j = _jaccard_similarity(
            _edge_key_set(e_cur_common['mutual_nearest_opponent_candidate'], undirected=True),
            _edge_key_set(e_prev_common['mutual_nearest_opponent_candidate'], undirected=True),
        )
        dt_val = float(actual_dt_s) if actual_dt_s is not None and actual_dt_s > 0.0 else None
        temporal_persistence = {
            'lookback_status': 'ok',
            'prior_canonical_index': int(prior_idx),
            'lookback_dt_s': round(dt_val, 6) if dt_val is not None else None,
            'node_membership_changed': bool(added or removed),
            'common_player_count': len(common_ids),
            'added_player_ids': added,
            'removed_player_ids': removed,
            'same_team_knn_jaccard_common': same_j,
            'opposing_team_knn_jaccard_common': opp_j,
            'mutual_nearest_jaccard_common': mut_j,
            'edge_turnover_rate_same_per_s': round((1.0 - same_j) / dt_val, 6) if (same_j is not None and dt_val is not None) else None,
            'edge_turnover_rate_opp_per_s': round((1.0 - opp_j) / dt_val, 6) if (opp_j is not None and dt_val is not None) else None,
        }

    # Summarize deterministic spacing/degree distributions
    same_by_team = _summarize_team_edges(edges['same_team_knn'], match.team_ids)
    opp_by_team = _summarize_team_edges(edges['opposing_team_knn'], match.team_ids)
    rate_valid_same = sum(1 for e in edges['same_team_knn'] if e['closing_rate_mps'] is not None)
    rate_valid_opp = sum(1 for e in edges['opposing_team_knn'] if e['closing_rate_mps'] is not None)

    return {
        'model_version': cfg.model_version,
        'output_class': RELATIONS_OUTPUT_CLASS,
        'future_information_used': False,
        'units': {'distance': 'm', 'speed': 'm/s', 'time': 's', 'turnover': '1_minus_jaccard_per_s'},
        'match_id': match.match_id,
        'provider': match.provider,
        'match_fingerprint_sha256': match_fingerprint_sha256,
        'period': int(period),
        'source_frame_id': int(source_fid),
        'canonical_index': int(index),
        'source_timestamp_s': ts,
        'config': cfg.to_dict(),
        'node_coverage': {
            'observed_player_count': len(p_nodes),
            'velocity_valid_player_count': sum(1 for n in p_nodes if n['velocity_valid']),
            'missing_player_count': len(obs_cur['missing_player_ids']),
            'ball_observed': b_node is not None,
        },
        'nodes': p_nodes + ([b_node] if b_node is not None else []),
        'edges': edges,
        'summary': {
            'same_team_knn_by_team': same_by_team,
            'opposing_team_knn_by_team': opp_by_team,
            'mutual_nearest_opponent_count': len(edges['mutual_nearest_opponent_candidate']),
            'ball_proximity_count': len(edges['ball_proximity']),
            'closing_rate_valid_counts': {'same_team_knn': rate_valid_same, 'opposing_team_knn': rate_valid_opp},
        },
        'temporal_persistence': temporal_persistence,
    }
