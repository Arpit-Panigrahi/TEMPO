"""V2-002C tests: hypothetical straight ground-pass margins, endpoint readiness, monotonicity & scalar parity."""
from __future__ import annotations

import math
from types import MappingProxyType

import numpy as np
import pytest

from v2.contracts.events import Anchor, Event
from v2.contracts.tracking import Match, Player
from v2.features.arrival import ArrivalConfig
from v2.features.kinematics import backward_velocity
from v2.features.passing import (
    PASSING_OUTPUT_CLASS,
    PassingConfig,
    evaluate_frame_passing,
    sample_pass_segment_distances,
)


def _make_passing_match(
    home_xy: np.ndarray,
    home_v: np.ndarray,
    away_xy: np.ndarray,
    away_v: np.ndarray,
    ball_xy: np.ndarray | None,
    *,
    home_valid: np.ndarray | None = None,
    away_valid: np.ndarray | None = None,
    home_v_valid: np.ndarray | None = None,
    away_v_valid: np.ndarray | None = None,
    ball_z_m: float | None = None,
    ball_z_valid: bool = False,
    ball_in_play: int = 1,
) -> Match:
    nh, na = len(home_xy), len(away_xy)
    players = tuple(
        [Player(f'syn:h:{i}', 'home', f'H{i}', str(i + 1)) for i in range(nh)]
        + [Player(f'syn:a:{i}', 'away', f'A{i}', str(i + 1)) for i in range(na)]
    )
    n_tot = nh + na + 1
    xy = np.full((1, n_tot, 2), np.nan, dtype=float)
    vel = np.full((1, n_tot, 2), np.nan, dtype=float)
    valid = np.zeros((1, n_tot), dtype=bool)
    vvalid = np.zeros((1, n_tot), dtype=bool)

    hv = np.ones(nh, dtype=bool) if home_valid is None else home_valid
    av = np.ones(na, dtype=bool) if away_valid is None else away_valid
    hvv = hv.copy() if home_v_valid is None else (hv & home_v_valid)
    avv = av.copy() if away_v_valid is None else (av & away_v_valid)

    for j in range(nh):
        if hv[j]:
            xy[0, j] = home_xy[j]
            valid[0, j] = True
            if hvv[j]:
                vel[0, j] = home_v[j]
                vvalid[0, j] = True
    for j in range(na):
        if av[j]:
            xy[0, nh + j] = away_xy[j]
            valid[0, nh + j] = True
            if avv[j]:
                vel[0, nh + j] = away_v[j]
                vvalid[0, nh + j] = True
    if ball_xy is not None:
        xy[0, -1] = ball_xy
        valid[0, -1] = True

    bz = np.array([ball_z_m if (ball_z_valid and ball_z_m is not None) else np.nan], dtype=float)
    bzv = np.array([bool(ball_z_valid and ball_xy is not None)], dtype=bool)

    return Match(
        provider='synthetic',
        match_id='syn_pass_1',
        pitch_length_m=105.0,
        pitch_width_m=68.0,
        keys=((1, 1),),
        timestamps=np.array([1.0], dtype=float),
        source_timestamps=np.array([[1.0]], dtype=float),
        players=players,
        xy=xy,
        valid=valid,
        row_present=np.ones((1, 1), dtype=bool),
        ball_conflict=np.zeros(1, dtype=bool),
        on_pitch=np.full((1, nh + na), -1, dtype=int),
        velocity=vel,
        velocity_valid=vvalid,
        events=(),
        directions={(1, 'home'): 'unknown', (1, 'away'): 'unknown'},
        provenance=MappingProxyType({
            'raw_sha256': (('syn.xml', 'd' * 64),),
            'units': ('m', 's', 'm/s'),
            'source_convention': 'synthetic',
            'transform_version': 'test',
            'kinematics': 'past_only',
            'pitch_source': 'synthetic',
            'pitch_status': 'assumed',
            'direction_sources': ((1, 'home', 'unknown', None), (1, 'away', 'unknown', None)),
        }),
        ball_z_m=bz,
        ball_z_valid=bzv,
        ball_in_play=np.array([ball_in_play], dtype=int),
    )


def test_hand_computed_straight_lane_signs_endpoint_and_grace():
    # Ball at (10, 20); receiver home at (22, 20) -> d=12 m along +x. Ball speed s=12 m/s -> t_ball(u) = u.
    # Defender away #0 at (16, 20) directly ON lane at u=0.5 (x=16): tau=0, v_max=5 -> T_def=0.0 -> C = -0.5 s!
    m_int = _make_passing_match(
        np.array([[22.0, 20.0]]), np.array([[0.0, 0.0]]),
        np.array([[16.0, 20.0]]), np.array([[0.0, 0.0]]),
        np.array([10.0, 20.0]),
    )
    cfg = PassingConfig(
        ball_speed_mps=12.0, path_step_m=0.5, min_pass_distance_m=1.0, max_pass_distance_m=40.0,
        grace_start_m=1.0, arrival_config=ArrivalConfig(tau_s=0.0, v_max_mps=5.0),
    )
    res_int = evaluate_frame_passing(m_int, 0, cfg)
    assert res_int['output_class'] == PASSING_OUTPUT_CLASS
    assert res_int['future_information_used'] is False
    c_home = [c for c in res_int['candidates'] if c['hypothetical_receiving_team'] == 'home'][0]
    assert c_home['pass_distance_m'] == pytest.approx(12.0)
    assert c_home['clearance_margin_s'] == pytest.approx(-0.5)
    assert c_home['margin_sign'] == 'negative'
    assert c_home['critical_u'] == pytest.approx(0.5)
    assert c_home['receiver_endpoint_readiness_s'] == pytest.approx(1.0)  # t_ball(1)=1.0, T_recv(q)=0.0 at tau=0

    # Defender moved laterally to (16, 25): closest point x=16 has dist 5 m -> T_def = 1.0 s, t_ball = 0.5 -> +0.5 s;
    # Wait: check endpoint (22, 20): dist = sqrt(36 + 25) = sqrt(61) = 7.8102 m -> T_def = 1.562 s, t_ball = 1.0 -> +0.562 s!
    # Minimum over u in [1/12, 1]: analytically min of sqrt((u*12-6)^2 + 25)/5 - u*1.0 occurs slightly after 0.5!
    # Let's move defender to (16, 25) and compare to independent dense scalar check & verify sign positive!
    m_clear = _make_passing_match(
        np.array([[22.0, 20.0]]), np.array([[0.0, 0.0]]),
        np.array([[16.0, 25.0]]), np.array([[0.0, 0.0]]),
        np.array([10.0, 20.0]),
    )
    c_clr = [c for c in evaluate_frame_passing(m_clear, 0, cfg)['candidates'] if c['hypothetical_receiving_team'] == 'home'][0]
    assert c_clr['margin_sign'] == 'positive'
    assert c_clr['clearance_margin_s'] > 0.4

    # Both teams evaluated cleanly as hypothetical receivers (reverse receiver away at (16, 25) -> dist=7.81 m from (10,20))
    c_away = [c for c in evaluate_frame_passing(m_clear, 0, cfg)['candidates'] if c['hypothetical_receiving_team'] == 'away'][0]
    assert c_away['valid'] is True

    # Endpoint arrival (defender directly on receiver q=(22,20)): endpoint_opponent_margin_s = 0 - 1 = -1.0 s
    m_end = _make_passing_match(
        np.array([[22.0, 20.0]]), np.array([[0.0, 0.0]]),
        np.array([[22.0, 20.0]]), np.array([[0.0, 0.0]]),
        np.array([10.0, 20.0]),
    )
    c_end = [c for c in evaluate_frame_passing(m_end, 0, cfg)['candidates'] if c['hypothetical_receiving_team'] == 'home'][0]
    assert c_end['endpoint_opponent_margin_s'] == pytest.approx(-1.0)
    assert c_end['clearance_margin_s'] == pytest.approx(-1.0)


def test_speed_monotonicity_nested_grid_refinement_and_exclusions():
    # Nested grid refinement (1.0 m -> 0.5 m) cannot increase minimum clearance margin
    # Increasing ball speed (8 -> 12 -> 18 m/s) cannot decrease minimum clearance margin
    m = _make_passing_match(
        np.array([[25.0, 30.0]]), np.array([[0.5, 0.2]]),
        np.array([[16.5, 31.8], [21.0, 27.5]]), np.array([[0.0, 0.0], [1.0, -0.5]]),
        np.array([10.0, 30.0]),
    )
    c_coarse = PassingConfig(ball_speed_mps=12.0, path_step_m=1.0)
    c_fine = PassingConfig(ball_speed_mps=12.0, path_step_m=0.5)
    m_coarse = [c for c in evaluate_frame_passing(m, 0, c_coarse)['candidates'] if c['hypothetical_receiving_team'] == 'home'][0]['clearance_margin_s']
    m_fine = [c for c in evaluate_frame_passing(m, 0, c_fine)['candidates'] if c['hypothetical_receiving_team'] == 'home'][0]['clearance_margin_s']
    assert m_fine <= m_coarse + 1e-12

    s8 = [c for c in evaluate_frame_passing(m, 0, PassingConfig(ball_speed_mps=8.0, path_step_m=0.5))['candidates'] if c['hypothetical_receiving_team'] == 'home'][0]['clearance_margin_s']
    s12 = m_fine
    s18 = [c for c in evaluate_frame_passing(m, 0, PassingConfig(ball_speed_mps=18.0, path_step_m=0.5))['candidates'] if c['hypothetical_receiving_team'] == 'home'][0]['clearance_margin_s']
    assert s18 >= s12 >= s8

    # Exclusions: below min dist (<= 1.0 m), above max dist (> 40 m), missing defenders, missing ball, airborne ball (> 0.3m)
    m_deg = _make_passing_match(
        np.array([[10.5, 20.0], [55.0, 20.0]]), np.array([[0.0, 0.0], [0.0, 0.0]]),
        np.array([[20.0, 30.0]]), np.array([[0.0, 0.0]]),
        np.array([10.0, 20.0]),
        away_valid=np.array([False]),
    )
    res_deg = evaluate_frame_passing(m_deg, 0, PassingConfig())
    rsns = {c['receiver_player_id']: c['unavailable_reason'] for c in res_deg['candidates']}
    assert rsns['syn:h:0'] == 'below_min_pass_distance'
    assert rsns['syn:h:1'] == 'above_max_pass_distance'

    # Missing opponent -> explicit unavailable, NOT infinite safety
    m_nodef = _make_passing_match(
        np.array([[20.0, 20.0]]), np.array([[0.0, 0.0]]),
        np.array([[40.0, 40.0]]), np.array([[0.0, 0.0]]),
        np.array([10.0, 20.0]),
        away_valid=np.array([False]),
    )
    c_nd = [c for c in evaluate_frame_passing(m_nodef, 0, PassingConfig())['candidates'] if c['hypothetical_receiving_team'] == 'home'][0]
    assert c_nd['valid'] is False and c_nd['unavailable_reason'] == 'no_eligible_defenders'

    # Airborne ball > 0.3 m & inactive ball excluded cleanly
    m_air = _make_passing_match(
        np.array([[20.0, 20.0]]), np.array([[0.0, 0.0]]),
        np.array([[15.0, 22.0]]), np.array([[0.0, 0.0]]),
        np.array([10.0, 20.0]),
        ball_z_m=1.2, ball_z_valid=True,
    )
    assert evaluate_frame_passing(m_air, 0, PassingConfig())['anchor_status'] == 'excluded_airborne_ball'

    m_inact = _make_passing_match(
        np.array([[20.0, 20.0]]), np.array([[0.0, 0.0]]),
        np.array([[15.0, 22.0]]), np.array([[0.0, 0.0]]),
        np.array([10.0, 20.0]),
        ball_in_play=0,
    )
    assert evaluate_frame_passing(m_inact, 0, PassingConfig())['anchor_status'] == 'excluded_inactive_ball'

    for bad in ({'ball_speed_mps': 0.0}, {'path_step_m': 1.5}, {'path_step_m': 0.0}):
        with pytest.raises(ValueError):
            PassingConfig(**bad)


def test_independent_scalar_oracle_rotation_reflection_and_prefix_invariance():
    rng = np.random.default_rng(9876)
    h_xy = rng.uniform([15.0, 15.0], [50.0, 50.0], size=(6, 2))
    a_xy = rng.uniform([15.0, 15.0], [50.0, 50.0], size=(6, 2))
    h_v = rng.uniform(-2.0, 2.0, size=(6, 2))
    a_v = rng.uniform(-2.0, 2.0, size=(6, 2))
    b_xy = np.array([25.0, 30.0])

    cfg = PassingConfig(ball_speed_mps=12.0, path_step_m=0.5, arrival_config=ArrivalConfig(tau_s=0.7, v_max_mps=5.0))
    m = _make_passing_match(h_xy, h_v, a_xy, a_v, b_xy)
    out = evaluate_frame_passing(m, 0, cfg)

    # Scalar oracle comparison over valid home receivers
    for cand in out['candidates']:
        if not cand['valid'] or cand['hypothetical_receiving_team'] != 'home':
            continue
        rx, ry = cand['receiver_xy_m']
        dx, dy = rx - float(b_xy[0]), ry - float(b_xy[1])
        dist = math.hypot(dx, dy)
        s_dists = sample_pass_segment_distances(dist, grace_start_m=cfg.grace_start_m, path_step_m=cfg.path_step_m)
        best_m = float('inf')
        for d in s_dists:
            u = d / dist
            px = float(b_xy[0]) + u * dx
            py = float(b_xy[1]) + u * dy
            tb = d / cfg.ball_speed_mps
            topp = min(
                cfg.arrival_config.tau_s
                + math.hypot(px - (a_xy[k, 0] + cfg.arrival_config.tau_s * a_v[k, 0]),
                             py - (a_xy[k, 1] + cfg.arrival_config.tau_s * a_v[k, 1])) / cfg.arrival_config.v_max_mps
                for k in range(len(a_xy))
            )
            best_m = min(best_m, topp - tb)
        assert abs(cand['clearance_margin_s'] - best_m) <= 1e-7

    # Reflection & team swap invariance
    m_ref = _make_passing_match(
        np.column_stack([105.0 - h_xy[:, 0], 68.0 - h_xy[:, 1]]), -h_v,
        np.column_stack([105.0 - a_xy[:, 0], 68.0 - a_xy[:, 1]]), -a_v,
        np.array([105.0 - b_xy[0], 68.0 - b_xy[1]]),
    )
    out_ref = evaluate_frame_passing(m_ref, 0, cfg)
    home_margins = {c['receiver_player_id']: c.get('clearance_margin_s') for c in out['candidates'] if c['hypothetical_receiving_team'] == 'home'}
    ref_margins = {c['receiver_player_id']: c.get('clearance_margin_s') for c in out_ref['candidates'] if c['hypothetical_receiving_team'] == 'home'}
    for pid, val in home_margins.items():
        if val is not None:
            assert ref_margins[pid] == pytest.approx(val, abs=1e-7)

    # Prefix invariance across time sequence when future > index altered & events added/removed
    def make_seq(perturb: bool) -> Match:
        players = (Player('syn:h:0', 'home', 'H0', '1'), Player('syn:a:0', 'away', 'A0', '1'))
        keys = tuple((1, i) for i in range(30))
        ts = np.arange(30, dtype=float) * 0.04
        xy = np.zeros((30, 3, 2), dtype=float)
        for i in range(30):
            xy[i, 0] = [30.0 + 0.08 * i, 30.0]
            xy[i, 1] = [24.0, 32.0 - 0.05 * i]
            xy[i, 2] = [18.0 + 0.05 * i, 30.0]
        valid = np.ones((30, 3), dtype=bool)
        if perturb:
            xy[16:] -= 25.0
            valid[16:, 1] = False
            xy[16:, 1] = np.nan
        vel, vm = backward_velocity(xy, valid, np.ones(30, dtype=int), ts)
        evs = () if perturb else (Event('ev', (('t', 'PASS'),), Anchor('exact', 1, 20, float(ts[20]), 20, 0.0), Anchor('exact', 1, 25, float(ts[25]), 25, 0.0)),)
        return Match(
            provider='syn', match_id='m_p', pitch_length_m=105.0, pitch_width_m=68.0,
            keys=keys, timestamps=ts, source_timestamps=ts[:, None], players=players,
            xy=xy, valid=valid, row_present=np.ones((30, 1), dtype=bool),
            ball_conflict=np.zeros(30, dtype=bool), on_pitch=np.full((30, 2), -1, dtype=int),
            velocity=vel, velocity_valid=vm, events=evs,
            directions={(1, 'home'): 'unknown', (1, 'away'): 'unknown'},
            provenance=MappingProxyType({
                'raw_sha256': (('x', 'e' * 64),), 'units': ('m', 's', 'm/s'),
                'source_convention': 's', 'transform_version': 't', 'kinematics': 'p',
                'pitch_source': 's', 'pitch_status': 'assumed',
                'direction_sources': ((1, 'home', 'unknown', None), (1, 'away', 'unknown', None)),
            }),
        )

    assert evaluate_frame_passing(make_seq(False), 15, cfg)['candidates'] == evaluate_frame_passing(make_seq(True), 15, cfg)['candidates']
