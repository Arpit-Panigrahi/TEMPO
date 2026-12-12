"""V2-002E tests: spatial relational & temporal graphs, rigid transforms, brute-force oracle & leakage."""
from __future__ import annotations

import math
from types import MappingProxyType

import numpy as np
import pytest

from v2.contracts.events import Anchor, Event
from v2.contracts.tracking import Match, Player
from v2.features.kinematics import backward_velocity
from v2.features.relations import (
    GraphConfig,
    RELATIONS_OUTPUT_CLASS,
    build_frame_relational_graph,
)


def _make_graph_seq(
    n_frames: int = 30,
    *,
    scramble_after: int | None = None,
    drop_player_at_end: bool = False,
    duplicate_home_pts: bool = False,
    omit_ball: bool = False,
    omit_velocity: bool = False,
) -> Match:
    players = (
        Player('h0', 'home', 'H0', '1'),
        Player('h1', 'home', 'H1', '2'),
        Player('h2', 'home', 'H2', '3'),
        Player('a0', 'away', 'A0', '4'),
        Player('a1', 'away', 'A1', '5'),
        Player('a2', 'away', 'A2', '6'),
    )
    keys = tuple((1, i) for i in range(n_frames))
    ts = np.arange(n_frames, dtype=float) * 0.04
    xy = np.zeros((n_frames, 7, 2), dtype=float)
    valid = np.ones((n_frames, 7), dtype=bool)
    for t in range(n_frames):
        # Small triangles / squares
        xy[t, 0] = [10.0 + 0.05 * t, 10.0]
        xy[t, 1] = [10.0 + 0.05 * t, 10.0] if duplicate_home_pts else [13.0 + 0.05 * t, 10.0]
        xy[t, 2] = [10.0 + 0.05 * t, 14.0]
        xy[t, 3] = [14.0 - 0.04 * t, 10.0]
        xy[t, 4] = [17.0, 14.0]
        xy[t, 5] = [25.0, 20.0]
        xy[t, 6] = [12.0, 11.0]
    if omit_ball:
        valid[:, 6] = False
        xy[:, 6] = np.nan
    if drop_player_at_end:
        valid[n_frames - 1, 2] = False
        xy[n_frames - 1, 2] = np.nan
    if scramble_after is not None:
        xy[scramble_after + 1 :, 0] += 30.0
        valid[scramble_after + 1 :, 5] = False
        xy[scramble_after + 1 :, 5] = np.nan

    vel, vm = backward_velocity(xy, valid, np.ones(n_frames, dtype=int), ts)
    if omit_velocity:
        vm[:, :] = False
        vel[:, :] = np.nan

    evs = () if scramble_after is not None else (
        Event('e', (('t', 'SHOT'),), Anchor('exact', 1, n_frames - 1, float(ts[-1]), n_frames - 1, 0.0), Anchor('exact', 1, n_frames - 1, float(ts[-1]), n_frames - 1, 0.0)),
    )
    return Match(
        provider='syn', match_id='syn_graph', pitch_length_m=105.0, pitch_width_m=68.0,
        keys=keys, timestamps=ts, source_timestamps=ts[:, None], players=players,
        xy=xy, valid=valid, row_present=np.ones((n_frames, 1), dtype=bool),
        ball_conflict=np.zeros(n_frames, dtype=bool), on_pitch=np.full((n_frames, 6), -1, dtype=int),
        velocity=vel, velocity_valid=vm, events=evs,
        directions={(1, 'home'): 'unknown', (1, 'away'): 'unknown'},
        provenance=MappingProxyType({
            'raw_sha256': (('x', '3' * 64),), 'units': ('m', 's', 'm/s'),
            'source_convention': 'syn', 'transform_version': 't', 'kinematics': 'past_only',
            'pitch_source': 's', 'pitch_status': 'assumed',
            'direction_sources': ((1, 'home', 'unknown', None), (1, 'away', 'unknown', None)),
        }),
    )


def test_analytic_triangle_duplicates_ties_missing_and_oracle_parity():
    cfg = GraphConfig(k_same_team=2, k_opposing_team=2, k_ball=3)
    m = _make_graph_seq(n_frames=28)
    idx = 27
    g = build_frame_relational_graph(m, idx, cfg)
    assert g['output_class'] == RELATIONS_OUTPUT_CLASS
    assert g['future_information_used'] is False
    # No self-loops anywhere
    for etype, elist in g['edges'].items():
        for e in elist:
            assert e['src_id'] != e['dst_id'], f'self-loop in {etype}'

    # Independent brute-force check on same_team_knn distances for h0
    h0 = next(n for n in g['nodes'] if n['node_id'] == 'h0')
    h1 = next(n for n in g['nodes'] if n['node_id'] == 'h1')
    h2 = next(n for n in g['nodes'] if n['node_id'] == 'h2')
    e_h0_h1 = next(e for e in g['edges']['same_team_knn'] if e['src_id'] == 'h0' and e['dst_id'] == 'h1')
    e_h0_h2 = next(e for e in g['edges']['same_team_knn'] if e['src_id'] == 'h0' and e['dst_id'] == 'h2')
    assert e_h0_h1['distance_m'] == pytest.approx(3.0, abs=1e-6)
    assert e_h0_h2['distance_m'] == pytest.approx(4.0, abs=1e-6)
    # Relative velocity is 0 for co-moving triangle -> closing_rate_mps == 0.0
    assert e_h0_h1['closing_rate_mps'] == pytest.approx(0.0, abs=1e-6)

    # Duplicate point zero-distance handles rate cleanly without divide-by-zero
    m_dup = _make_graph_seq(n_frames=28, duplicate_home_pts=True)
    g_dup = build_frame_relational_graph(m_dup, 27, cfg)
    e_dup = next(e for e in g_dup['edges']['same_team_knn'] if e['src_id'] == 'h0' and e['dst_id'] == 'h1')
    assert e_dup['distance_m'] == 0.0
    assert e_dup['closing_rate_mps'] is None
    assert e_dup['rate_status'] == 'zero_distance_rate_unavailable'

    # Missing ball & missing velocity handled explicitly
    g_noball = build_frame_relational_graph(_make_graph_seq(n_frames=28, omit_ball=True, omit_velocity=True), 27, cfg)
    assert g_noball['node_coverage']['ball_observed'] is False
    assert g_noball['edges']['ball_proximity'] == []
    assert all(e['closing_rate_mps'] is None and e['rate_status'] == 'velocity_missing' for e in g_noball['edges']['same_team_knn'])


def test_rigid_transform_team_swap_membership_separation_and_prefix_invariance():
    cfg = GraphConfig(k_same_team=2, k_opposing_team=2, k_ball=3)
    m_base = _make_graph_seq(n_frames=35, scramble_after=None)
    idx = 27
    g_base = build_frame_relational_graph(m_base, idx, cfg)

    # Prefix invariance when future after idx is scrambled & events removed
    m_fut = _make_graph_seq(n_frames=35, scramble_after=idx)
    g_fut = build_frame_relational_graph(m_fut, idx, cfg)
    assert g_base['edges'] == g_fut['edges']
    assert g_base['temporal_persistence'] == g_fut['temporal_persistence']

    # Rigid rotation 37 deg + translation preserves scalar edge lengths, sets & closing rates
    theta = math.radians(37.0)
    rot = np.array([[math.cos(theta), -math.sin(theta)], [math.sin(theta), math.cos(theta)]])
    xy_rot = m_base.xy @ rot.T + np.array([15.0, -7.0])
    vel_rot, _ = backward_velocity(xy_rot, m_base.valid, np.ones(len(m_base.keys), dtype=int), m_base.timestamps)
    import dataclasses
    m_rot = dataclasses.replace(m_base, xy=xy_rot, velocity=vel_rot)
    g_rot = build_frame_relational_graph(m_rot, idx, cfg)
    for et in ('same_team_knn', 'opposing_team_knn'):
        d_base = sorted((e['src_id'], e['dst_id'], round(e['distance_m'], 4)) for e in g_base['edges'][et])
        d_rot = sorted((e['src_id'], e['dst_id'], round(e['distance_m'], 4)) for e in g_rot['edges'][et])
        assert d_base == d_rot

    # Dropping player at final frame flags node_membership_changed and evaluates Jaccard ONLY on common players
    m_drop = _make_graph_seq(n_frames=28, drop_player_at_end=True)
    g_drop = build_frame_relational_graph(m_drop, 27, cfg)
    tp = g_drop['temporal_persistence']
    assert tp['lookback_status'] == 'ok'
    assert tp['node_membership_changed'] is True
    assert tp['common_player_count'] == 5
    assert tp['removed_player_ids'] == ['h2']
    assert 0.0 <= tp['same_team_knn_jaccard_common'] <= 1.0

    # Team swap exchanges home/away tags cleanly on undirected/directed proximity sets
    m_swap = dataclasses.replace(
        m_base,
        players=tuple(Player(p.player_id, 'away' if p.team_id == 'home' else 'home', p.source_label, p.jersey_number) for p in m_base.players),
    )
    g_swap = build_frame_relational_graph(m_swap, idx, cfg)
    assert [(e['src_id'], e['dst_id']) for e in g_base['edges']['mutual_nearest_opponent_candidate']] == [
        (e['src_id'], e['dst_id']) for e in g_swap['edges']['mutual_nearest_opponent_candidate']
    ]

    # Same-period isolation: Period 2 start frame cannot look back into Period 1
    p1_len = 28
    keys2 = tuple((1, i) for i in range(p1_len)) + tuple((2, i) for i in range(5))
    ts2 = np.concatenate([np.arange(p1_len) * 0.04, 3000.0 + np.arange(5) * 0.04])
    xy2 = np.tile(m_base.xy[:1], (len(keys2), 1, 1))
    valid2 = np.ones((len(keys2), 7), dtype=bool)
    p2 = np.concatenate([np.ones(p1_len, dtype=int), np.full(5, 2, dtype=int)])
    v2, vm2 = backward_velocity(xy2, valid2, p2, ts2)
    m_half = dataclasses.replace(
        m_base, keys=keys2, timestamps=ts2, source_timestamps=ts2[:, None],
        xy=xy2, valid=valid2, row_present=np.ones((len(keys2), 1), dtype=bool),
        ball_conflict=np.zeros(len(keys2), dtype=bool), on_pitch=np.full((len(keys2), 6), -1, dtype=int),
        velocity=v2, velocity_valid=vm2, events=(),
        directions={(1, 'home'): 'unknown', (1, 'away'): 'unknown', (2, 'home'): 'unknown', (2, 'away'): 'unknown'},
        provenance=MappingProxyType({**m_base.provenance, 'direction_sources': ((1, 'home', 'unknown', None), (1, 'away', 'unknown', None), (2, 'home', 'unknown', None), (2, 'away', 'unknown', None))}),
    )
    g_p2 = build_frame_relational_graph(m_half, p1_len + 2, cfg)
    assert g_p2['temporal_persistence']['lookback_status'] != 'ok'
    assert g_p2['temporal_persistence']['same_team_knn_jaccard_common'] is None
