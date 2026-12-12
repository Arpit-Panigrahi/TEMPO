"""V2-002B tests: arrival reaction-shift/position-only math, tie-breaking, scalar parity & prefix invariance."""
from __future__ import annotations

import math
from types import MappingProxyType

import numpy as np
import pytest

from v2.contracts.events import Anchor, Event
from v2.contracts.tracking import Match, Player
from v2.features.arrival import (
    ARRIVAL_OUTPUT_CLASS,
    ArrivalConfig,
    build_metric_grid,
    evaluate_frame_arrival,
    extract_team_candidates,
    team_min_arrival_times,
)
from v2.features.kinematics import backward_velocity


def _make_arrival_test_match(
    home_xy: np.ndarray,
    home_v: np.ndarray,
    away_xy: np.ndarray,
    away_v: np.ndarray,
    ball_xy: np.ndarray | None,
    *,
    home_ids: tuple[str, ...] | None = None,
    away_ids: tuple[str, ...] | None = None,
    home_valid: np.ndarray | None = None,
    away_valid: np.ndarray | None = None,
    home_v_valid: np.ndarray | None = None,
    away_v_valid: np.ndarray | None = None,
    ball_in_play: int = 1,
    pitch_dims: tuple[float, float] = (105.0, 68.0),
) -> Match:
    nh = len(home_xy)
    na = len(away_xy)
    h_pids = home_ids or tuple(f'syn:h:{i}' for i in range(nh))
    a_pids = away_ids or tuple(f'syn:a:{i}' for i in range(na))
    players = tuple(
        [Player(h_pids[i], 'home', f'src_{h_pids[i]}', str(i + 1)) for i in range(nh)]
        + [Player(a_pids[i], 'away', f'src_{a_pids[i]}', str(i + 1)) for i in range(na)]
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

    return Match(
        provider='synthetic',
        match_id='syn_arr_1',
        pitch_length_m=pitch_dims[0],
        pitch_width_m=pitch_dims[1],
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
            'raw_sha256': (('syn.xml', 'b' * 64),),
            'units': ('m', 's', 'm/s'),
            'source_convention': 'synthetic',
            'transform_version': 'test',
            'kinematics': 'past_only',
            'pitch_source': 'synthetic',
            'pitch_status': 'assumed',
            'direction_sources': ((1, 'home', 'unknown', None), (1, 'away', 'unknown', None)),
        }),
        ball_in_play=np.array([ball_in_play], dtype=int),
    )


def test_analytic_345_reaction_tau0_tie_swap_and_param_validation():
    # Home at (10, 10) stationary; Away at (13, 14) stationary; ball at (13, 10)
    # Dist home->ball = 3.0 m; Dist away->ball = 4.0 m; tau=0, v_max=5 -> T_home=0.6 s, T_away=0.8 s, M=+0.2 s
    m = _make_arrival_test_match(
        np.array([[10.0, 10.0]]), np.array([[0.0, 0.0]]),
        np.array([[13.0, 14.0]]), np.array([[0.0, 0.0]]),
        np.array([13.0, 10.0]),
    )
    cfg0 = ArrivalConfig(tau_s=0.0, v_max_mps=5.0)
    ev0 = evaluate_frame_arrival(m, 0, cfg0)
    assert ev0['output_class'] == ARRIVAL_OUTPUT_CLASS
    assert ev0['future_information_used'] is False
    assert ev0['ball_evaluation']['t_home_ball_s'] == pytest.approx(0.6)
    assert ev0['ball_evaluation']['t_away_ball_s'] == pytest.approx(0.8)
    assert ev0['ball_evaluation']['margin_at_ball_s'] == pytest.approx(0.2)
    assert ev0['ball_evaluation']['earlier_team'] == 'home'

    # Stationary at ball itself: tau=0 gives 0.0 s, tau=0.7 gives 0.7 s
    m_own = _make_arrival_test_match(
        np.array([[20.0, 20.0]]), np.array([[0.0, 0.0]]),
        np.array([[25.0, 20.0]]), np.array([[0.0, 0.0]]),
        np.array([20.0, 20.0]),
    )
    assert evaluate_frame_arrival(m_own, 0, ArrivalConfig(tau_s=0.0, v_max_mps=5.0))['ball_evaluation']['t_home_ball_s'] == pytest.approx(0.0)
    assert evaluate_frame_arrival(m_own, 0, ArrivalConfig(tau_s=0.7, v_max_mps=5.0))['ball_evaluation']['t_home_ball_s'] == pytest.approx(0.7)

    # Nonzero velocity reaction shift: home at (10, 10) with vx=2, tau=0.5 -> r_home=(11, 10), ball at (14, 10) -> dist=3, T=0.5 + 3/5 = 1.1 s
    m_vel = _make_arrival_test_match(
        np.array([[10.0, 10.0]]), np.array([[2.0, 0.0]]),
        np.array([[14.0, 14.0]]), np.array([[0.0, 0.0]]),
        np.array([14.0, 10.0]),
    )
    cfg_v = ArrivalConfig(tau_s=0.5, v_max_mps=5.0)
    ev_v = evaluate_frame_arrival(m_vel, 0, cfg_v)
    assert ev_v['ball_evaluation']['t_home_ball_s'] == pytest.approx(1.1)
    assert ev_v['ball_evaluation']['t_away_ball_s'] == pytest.approx(0.5 + 4.0 / 5.0)
    assert ev_v['ball_evaluation']['margin_at_ball_s'] == pytest.approx((0.5 + 0.8) - 1.1)

    # Exact tie + team swap negation
    m_tie = _make_arrival_test_match(
        np.array([[10.0, 10.0], [10.0, 10.0]]), np.array([[0.0, 0.0], [0.0, 0.0]]),
        np.array([[16.0, 10.0]]), np.array([[0.0, 0.0]]),
        np.array([13.0, 10.0]),
    )
    ev_tie = evaluate_frame_arrival(m_tie, 0, ArrivalConfig(tau_s=0.7, v_max_mps=5.0))
    assert ev_tie['ball_evaluation']['margin_at_ball_s'] == pytest.approx(0.0)
    assert ev_tie['ball_evaluation']['earlier_team'] == 'tie'
    assert ev_tie['ball_evaluation']['earliest_home_player_id'] == 'syn:h:0'

    # Swapping teams flips sign exactly
    m_swap = _make_arrival_test_match(
        np.array([[13.0, 14.0]]), np.array([[0.0, 0.0]]),
        np.array([[10.0, 10.0]]), np.array([[0.0, 0.0]]),
        np.array([13.0, 10.0]),
    )
    ev_swap = evaluate_frame_arrival(m_swap, 0, cfg0)
    assert ev_swap['ball_evaluation']['margin_at_ball_s'] == pytest.approx(-ev0['ball_evaluation']['margin_at_ball_s'])

    # Increasing v_max strictly reduces fixed non-zero travel arrival times
    t_v4 = evaluate_frame_arrival(m_vel, 0, ArrivalConfig(tau_s=0.5, v_max_mps=4.0))['ball_evaluation']['t_home_ball_s']
    t_v5 = evaluate_frame_arrival(m_vel, 0, ArrivalConfig(tau_s=0.5, v_max_mps=5.0))['ball_evaluation']['t_home_ball_s']
    t_v7 = evaluate_frame_arrival(m_vel, 0, ArrivalConfig(tau_s=0.5, v_max_mps=7.0))['ball_evaluation']['t_home_ball_s']
    assert t_v4 > t_v5 > t_v7

    for bad in ({'tau_s': -0.1}, {'v_max_mps': 0.0}, {'v_max_mps': float('nan')}, {'grid_step_m': -5.0}, {'velocity_mode': 'bad'}):
        with pytest.raises(ValueError):
            ArrivalConfig(**bad)


def test_missing_velocity_over_vmax_zero_observed_and_grid_boundaries():
    # Away has valid position but invalid velocity; Home has 1 over-vmax player and 1 valid player
    m = _make_arrival_test_match(
        np.array([[10.0, 10.0], [20.0, 10.0]]),
        np.array([[6.5, 0.0], [1.0, 0.0]]),  # player 0 speed 6.5 > v_max=5.0
        np.array([[30.0, 10.0]]),
        np.array([[0.0, 0.0]]),
        np.array([110.0, 70.0]),  # out-of-bounds ball preserved!
        away_v_valid=np.array([False]),
    )
    ev_va = evaluate_frame_arrival(m, 0, ArrivalConfig(tau_s=0.7, v_max_mps=5.0, velocity_mode='velocity_aware'))
    assert ev_va['evaluation_valid'] is False
    assert ev_va['team_candidates']['home']['over_vmax_excluded_count'] == 1
    assert ev_va['team_candidates']['away']['velocity_missing_count'] == 1
    assert ev_va['ball_evaluation']['ball_out_of_bounds'] is True
    assert ev_va['ball_evaluation']['margin_valid'] is False

    # Position-only mode evaluates cleanly with zero-velocity assumption
    ev_po = evaluate_frame_arrival(m, 0, ArrivalConfig(tau_s=0.7, v_max_mps=5.0, velocity_mode='position_only'))
    assert ev_po['evaluation_valid'] is True
    assert ev_po['ball_evaluation']['margin_valid'] is True
    assert ev_po['ball_evaluation']['ball_out_of_bounds'] is True

    # Explicit 5m regular grid bounds on 105x68 includes (0,0) and (105,68)
    xs, ys, pts = build_metric_grid(105.0, 68.0, 5.0)
    assert xs[0] == 0.0 and xs[-1] == 105.0 and len(xs) == 22
    assert ys[0] == 0.0 and ys[-1] == 68.0 and len(ys) == 15
    assert pts.shape == (330, 2)


def test_reflection_rotation_permutation_and_independent_scalar_oracle_parity():
    rng = np.random.default_rng(12345)
    for trial in range(5):
        h_xy = rng.uniform([2.0, 2.0], [95.0, 65.0], size=(11, 2))
        a_xy = rng.uniform([2.0, 2.0], [95.0, 65.0], size=(11, 2))
        h_v = rng.uniform(-3.0, 3.0, size=(11, 2))
        a_v = rng.uniform(-3.0, 3.0, size=(11, 2))
        b_xy = rng.uniform([5.0, 5.0], [100.0, 63.0])

        m = _make_arrival_test_match(h_xy, h_v, a_xy, a_v, b_xy)
        cfg = ArrivalConfig(tau_s=0.7, v_max_mps=5.0, grid_step_m=10.0)
        ev = evaluate_frame_arrival(m, 0, cfg)
        _, _, grid_pts = build_metric_grid(105.0, 68.0, 10.0)

        # Independent pure-Python scalar oracle using math.hypot
        def scalar_team_min(pxy, pv, ids, qx, qy):
            best_t = float('inf')
            best_id = None
            for idx in range(len(ids)):
                rx = float(pxy[idx, 0]) + cfg.tau_s * float(pv[idx, 0])
                ry = float(pxy[idx, 1]) + cfg.tau_s * float(pv[idx, 1])
                t = cfg.tau_s + math.hypot(qx - rx, qy - ry) / cfg.v_max_mps
                if t < best_t - 1e-12 or (abs(t - best_t) <= 1e-12 and (best_id is None or ids[idx] < best_id)):
                    best_t = t
                    best_id = ids[idx]
            return best_t, best_id

        h_ids = [f'syn:h:{i}' for i in range(11)]
        a_ids = [f'syn:a:{i}' for i in range(11)]
        th_b, wh_b = scalar_team_min(h_xy, h_v, h_ids, float(b_xy[0]), float(b_xy[1]))
        ta_b, wa_b = scalar_team_min(a_xy, a_v, a_ids, float(b_xy[0]), float(b_xy[1]))
        assert abs(ev['ball_evaluation']['t_home_ball_s'] - th_b) <= 1e-7
        assert abs(ev['ball_evaluation']['t_away_ball_s'] - ta_b) <= 1e-7
        assert abs(ev['ball_evaluation']['margin_at_ball_s'] - (ta_b - th_b)) <= 1e-7
        assert ev['ball_evaluation']['earliest_home_player_id'] == wh_b
        assert ev['ball_evaluation']['earliest_away_player_id'] == wa_b

        scalar_grid = np.array([
            scalar_team_min(a_xy, a_v, a_ids, float(q[0]), float(q[1]))[0]
            - scalar_team_min(h_xy, h_v, h_ids, float(q[0]), float(q[1]))[0]
            for q in grid_pts
        ])
        assert np.max(np.abs(ev['_margin_grid_array'] - scalar_grid)) <= 1e-10

        # Permutation invariance on players preserving physical player_id identity
        perm_h = rng.permutation(11)
        perm_a = rng.permutation(11)
        m_perm = _make_arrival_test_match(
            h_xy[perm_h], h_v[perm_h], a_xy[perm_a], a_v[perm_a], b_xy,
            home_ids=tuple(h_ids[i] for i in perm_h),
            away_ids=tuple(a_ids[i] for i in perm_a),
        )
        ev_perm = evaluate_frame_arrival(m_perm, 0, cfg)
        assert ev_perm['ball_evaluation'] == ev['ball_evaluation']
        assert np.max(np.abs(ev_perm['_margin_grid_array'] - ev['_margin_grid_array'])) <= 1e-12

        # Reflection across pitch center (105 - x, 68 - y) with negated velocity preserves ball margin
        m_ref = _make_arrival_test_match(
            np.column_stack([105.0 - h_xy[:, 0], 68.0 - h_xy[:, 1]]), -h_v,
            np.column_stack([105.0 - a_xy[:, 0], 68.0 - a_xy[:, 1]]), -a_v,
            np.array([105.0 - b_xy[0], 68.0 - b_xy[1]]),
        )
        ev_ref = evaluate_frame_arrival(m_ref, 0, cfg)
        assert ev_ref['ball_evaluation']['margin_at_ball_s'] == pytest.approx(ev['ball_evaluation']['margin_at_ball_s'], abs=1e-7)

        # On a reflection-symmetric grid (100x60, step 10), grid fractions reflect identically
        m_sym = _make_arrival_test_match(h_xy, h_v, a_xy, a_v, b_xy, pitch_dims=(100.0, 60.0))
        m_sym_ref = _make_arrival_test_match(
            np.column_stack([100.0 - h_xy[:, 0], 60.0 - h_xy[:, 1]]), -h_v,
            np.column_stack([100.0 - a_xy[:, 0], 60.0 - a_xy[:, 1]]), -a_v,
            np.array([100.0 - b_xy[0], 60.0 - b_xy[1]]), pitch_dims=(100.0, 60.0),
        )
        assert (
            evaluate_frame_arrival(m_sym_ref, 0, cfg)['grid_summary']['home_earlier_point_fraction']
            == pytest.approx(evaluate_frame_arrival(m_sym, 0, cfg)['grid_summary']['home_earlier_point_fraction'])
        )


def test_arrival_past_only_prefix_invariance():
    # Two multi-frame matches equal through frame 20, diverging completely after frame 20
    def make_seq(perturb_future: bool) -> Match:
        players = (Player('syn:h:0', 'home', 'H0', '1'), Player('syn:a:0', 'away', 'A0', '1'))
        keys = tuple((1, i) for i in range(40))
        ts = np.arange(40, dtype=float) * 0.04
        xy = np.zeros((40, 3, 2), dtype=float)
        for i in range(40):
            xy[i, 0] = [20.0 + 0.1 * i, 30.0]
            xy[i, 1] = [30.0 - 0.1 * i, 34.0]
            xy[i, 2] = [25.0, 32.0 + 0.05 * i]
        valid = np.ones((40, 3), dtype=bool)
        if perturb_future:
            xy[21:] += 40.0
            valid[21:, -1] = False
            xy[21:, -1] = np.nan
        periods = np.ones(40, dtype=int)
        vel, vmask = backward_velocity(xy, valid, periods, ts)
        events = () if perturb_future else (
            Event('e1', (('type', 'SHOT'),), Anchor('exact', 1, 35, float(ts[35]), 35, 0.0), Anchor('exact', 1, 36, float(ts[36]), 36, 0.0)),
        )
        return Match(
            provider='synthetic', match_id='m_pref', pitch_length_m=105.0, pitch_width_m=68.0,
            keys=keys, timestamps=ts, source_timestamps=ts[:, None], players=players,
            xy=xy, valid=valid, row_present=np.ones((40, 1), dtype=bool),
            ball_conflict=np.zeros(40, dtype=bool), on_pitch=np.full((40, 2), -1, dtype=int),
            velocity=vel, velocity_valid=vmask, events=events,
            directions={(1, 'home'): 'unknown', (1, 'away'): 'unknown'},
            provenance=MappingProxyType({
                'raw_sha256': (('x', 'c' * 64),), 'units': ('m', 's', 'm/s'),
                'source_convention': 'syn', 'transform_version': 't', 'kinematics': 'past',
                'pitch_source': 'syn', 'pitch_status': 'assumed',
                'direction_sources': ((1, 'home', 'unknown', None), (1, 'away', 'unknown', None)),
            }),
        )

    m1 = make_seq(False)
    m2 = make_seq(True)
    ev1 = evaluate_frame_arrival(m1, 20, ArrivalConfig(tau_s=0.7, v_max_mps=5.0))
    ev2 = evaluate_frame_arrival(m2, 20, ArrivalConfig(tau_s=0.7, v_max_mps=5.0))
    assert ev1['ball_evaluation'] == ev2['ball_evaluation']
    assert ev1['grid_summary'] == ev2['grid_summary']
    assert np.array_equal(ev1['_margin_grid_array'], ev2['_margin_grid_array'])
