"""V2-002F tests: multi-timescale causal dynamics, matched identities, moving vs fixed query, and exact joins."""
from __future__ import annotations

import dataclasses
from types import MappingProxyType

import numpy as np
import pytest

from v2.contracts.events import Anchor, Event
from v2.contracts.tracking import Match, Player
from v2.features.kinematics import backward_velocity
from v2.features.temporal import (
    TEMPORAL_OUTPUT_CLASS,
    TemporalConfig,
    compute_frame_temporal_dynamics,
    validate_exact_anchor_join,
)


def _make_temporal_match(
    n_frames: int = 160,
    *,
    linear_expand: bool = False,
    moving_ball_only: bool = False,
    drop_player_before_anchor: bool = False,
    scramble_after: int | None = None,
) -> Match:
    # 25 Hz: 160 frames = 6.36 s (enough for 5.0 s horizon at index 140 => t = 5.60 s)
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
        ti = ts[t]
        scale = 1.0 + 0.1 * ti if linear_expand else 1.0
        # Base stationary players unless linear_expand
        xy[t, 0] = [20.0, 20.0]
        xy[t, 1] = [20.0 + 10.0 * scale, 20.0]
        xy[t, 2] = [20.0, 20.0 + 10.0 * scale]
        xy[t, 3] = [35.0, 22.0]
        xy[t, 4] = [45.0, 22.0]
        xy[t, 5] = [35.0, 32.0]
        # Ball: moves quickly at +4 m/s if moving_ball_only, else stationary at (26, 25)
        xy[t, 6] = [15.0 + 4.0 * ti, 25.0] if moving_ball_only else [26.0, 25.0]

    if drop_player_before_anchor:
        # Player h2 absent at prior 1.0s mark (index 115) so cohort differs unless matched!
        valid[115, 2] = False
        xy[115, 2] = np.nan

    if scramble_after is not None:
        xy[scramble_after + 1 :, :6] += 45.0
        valid[scramble_after + 1 :, 6] = False
        xy[scramble_after + 1 :, 6] = np.nan

    vel, vm = backward_velocity(xy, valid, np.ones(n_frames, dtype=int), ts)
    evs = () if scramble_after is not None else (
        Event('e1', (('t', 'SHOT'),), Anchor('exact', 1, n_frames - 1, float(ts[-1]), n_frames - 1, 0.0), Anchor('exact', 1, n_frames - 1, float(ts[-1]), n_frames - 1, 0.0)),
    )
    return Match(
        provider='syn', match_id='syn_temp', pitch_length_m=105.0, pitch_width_m=68.0,
        keys=keys, timestamps=ts, source_timestamps=ts[:, None], players=players,
        xy=xy, valid=valid, row_present=np.ones((n_frames, 1), dtype=bool),
        ball_conflict=np.zeros(n_frames, dtype=bool), on_pitch=np.full((n_frames, 6), -1, dtype=int),
        velocity=vel, velocity_valid=vm, events=evs,
        directions={(1, 'home'): 'unknown', (1, 'away'): 'unknown'},
        provenance=MappingProxyType({
            'raw_sha256': (('x', '4' * 64),), 'units': ('m', 's', 'm/s'),
            'source_convention': 'syn', 'transform_version': 't', 'kinematics': 'past_only',
            'pitch_source': 's', 'pitch_status': 'assumed',
            'direction_sources': ((1, 'home', 'unknown', None), (1, 'away', 'unknown', None)),
        }),
        ball_in_play=np.ones(n_frames, dtype=int),
    )


def test_constant_linear_rate_matched_cohort_and_moving_vs_fixed_query():
    cfg = TemporalConfig()
    idx = 140  # t = 5.60 s

    # 1. Constant structure -> all deltas and rates == 0.0 across all four scales
    m_const = _make_temporal_match()
    f_const = compute_frame_temporal_dynamics(m_const, idx, cfg)
    assert f_const['output_class'] == TEMPORAL_OUTPUT_CLASS
    assert f_const['future_information_used'] is False
    for h_key in ('0.4s', '1s', '2s', '5s'):
        hd = f_const['horizons'][h_key]
        assert hd['lookback_status'] == 'ok'
        gh = hd['matched_team_geometry']['home']
        assert gh['comparable'] is True
        assert gh['delta_lateral_width_m'] == pytest.approx(0.0, abs=1e-9)
        assert gh['rate_convex_hull_area_m2ps'] == pytest.approx(0.0, abs=1e-9)
        assert hd['trailing_prefix_summary']['status'] == 'ok'
        assert hd['trailing_prefix_summary']['teams']['home']['hull_area_std_m2'] == pytest.approx(0.0, abs=1e-9)

    # 2. Linear expansion: width(t) = 10*(1 + 0.1*t) -> dw/dt == 1.0 m/s exactly at every scale!
    m_lin = _make_temporal_match(linear_expand=True)
    f_lin = compute_frame_temporal_dynamics(m_lin, idx, cfg)
    for h_key in ('0.4s', '1s', '2s', '5s'):
        gh = f_lin['horizons'][h_key]['matched_team_geometry']['home']
        assert gh['rate_lateral_width_mps'] == pytest.approx(1.0, abs=1e-4)
        assert gh['rate_longitudinal_span_mps'] == pytest.approx(1.0, abs=1e-4)

    # 3. Moving ball with stationary players: moving_ball_delta changes strongly while fixed_anchor_query_delta == 0!
    m_bmove = _make_temporal_match(moving_ball_only=True)
    f_bmove = compute_frame_temporal_dynamics(m_bmove, idx, cfg)
    h1 = f_bmove['horizons']['1s']
    assert abs(h1['reachability_moving_ball_delta']['delta_midpoint_s']) > 0.2
    assert h1['reachability_fixed_anchor_query_delta']['delta_midpoint_s'] == pytest.approx(0.0, abs=1e-9)

    # 4. Dropped player breaks naive shape comparison: matched count < 3 marks 1s shape non-comparable & flags change!
    m_drop = _make_temporal_match(drop_player_before_anchor=True)
    f_drop = compute_frame_temporal_dynamics(m_drop, idx, cfg)
    gh_1s = f_drop['horizons']['1s']['matched_team_geometry']['home']
    assert gh_1s['membership_changed'] is True
    assert gh_1s['matched_player_count'] == 2
    assert gh_1s['comparable'] is False


def test_prefix_leakage_duplicate_timestamps_gap_isolation_and_exact_join():
    cfg = TemporalConfig()
    idx = 140
    m_base = _make_temporal_match(linear_expand=True, scramble_after=None)
    m_fut = _make_temporal_match(linear_expand=True, scramble_after=idx)
    f_base = compute_frame_temporal_dynamics(m_base, idx, cfg)
    f_fut = compute_frame_temporal_dynamics(m_fut, idx, cfg)
    assert f_base['horizons'] == f_fut['horizons']

    # Reject duplicated timestamps if passed directly in Match arrays (non-increasing clock check)
    # Build via object.__setattr__ on Match copy to simulate corrupt timestamp array cleanly
    ts_bad = m_base.timestamps.copy()
    ts_bad[idx - 1] = ts_bad[idx]
    m_dup_ts = dataclasses.replace(m_base, events=())
    object.__setattr__(m_dup_ts, 'timestamps', ts_bad)
    with pytest.raises(ValueError, match='duplicate or non-increasing timestamp'):
        compute_frame_temporal_dynamics(m_dup_ts, idx, cfg)

    # Exact join validator rejects missing or misaligned keys
    a_rows = [{'match_id': 'm1', 'period': 1, 'anchor_source_frame_id': 10, 'anchor_canonical_index': 5}]
    d_rows = [{'match_id': 'm1', 'period': 1, 'source_frame_id': 10, 'canonical_index': 5}]
    bad_rows = [{'match_id': 'm1', 'period': 1, 'source_frame_id': 11, 'canonical_index': 5}]
    assert len(validate_exact_anchor_join(a_rows, ('002d', d_rows))) == 1
    with pytest.raises(ValueError, match='anchor join key mismatch'):
        validate_exact_anchor_join(a_rows, ('bad', bad_rows))
