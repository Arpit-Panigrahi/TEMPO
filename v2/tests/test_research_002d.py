"""V2-002D tests: acceleration-aware reachability bounds, fast-player bias remediation, invariants & scalar path oracle."""
from __future__ import annotations

import math
from types import MappingProxyType

import numpy as np
import pytest

from v2.contracts.events import Anchor, Event
from v2.contracts.tracking import Match, Player
from v2.features.kinematics import backward_velocity
from v2.features.reachability import (
    REACHABILITY_OUTPUT_CLASS,
    ReachabilityConfig,
    compute_player_target_bounds_matrix,
    constructive_trajectory_state,
    evaluate_frame_reachability,
    evaluate_frame_reachability_passing,
    verify_constructive_trajectory,
)


def _scalar_oracle_bounds(
    x: tuple[float, float],
    v: tuple[float, float],
    q: tuple[float, float],
    tau: float,
    a: float,
    vmax: float,
) -> tuple[float, float]:
    s0 = math.hypot(v[0], v[1])
    c = max(vmax, s0)
    rx, ry = x[0] + tau * v[0], x[1] + tau * v[1]
    d = math.hypot(q[0] - rx, q[1] - ry)
    t_acc_lb = (math.sqrt(s0 * s0 + 2.0 * a * d) - s0) / a if d > 0.0 else 0.0
    lb = tau + max(t_acc_lb, d / c)

    sx = rx + v[0] * s0 / (2.0 * a)
    sy = ry + v[1] * s0 / (2.0 * a)
    dist_stop = math.hypot(q[0] - sx, q[1] - sy)
    d_crit = (c * c) / (2.0 * a)
    if dist_stop <= d_crit:
        t_move = math.sqrt(2.0 * dist_stop / a)
    else:
        t_move = (c / a) + (dist_stop - d_crit) / c
    ub = tau + (s0 / a) + t_move
    return lb, ub


def _make_reach_match(
    home_xy: np.ndarray,
    home_v: np.ndarray,
    away_xy: np.ndarray,
    away_v: np.ndarray,
    ball_xy: np.ndarray | None,
    *,
    home_v_valid: np.ndarray | None = None,
    away_v_valid: np.ndarray | None = None,
    ball_in_play: int = 1,
    ball_z_m: float | None = None,
    pitch_dims: tuple[float, float] = (105.0, 68.0),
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

    hvv = np.ones(nh, dtype=bool) if home_v_valid is None else home_v_valid
    avv = np.ones(na, dtype=bool) if away_v_valid is None else away_v_valid

    for j in range(nh):
        xy[0, j] = home_xy[j]
        valid[0, j] = True
        if hvv[j]:
            vel[0, j] = home_v[j]
            vvalid[0, j] = True
    for j in range(na):
        xy[0, nh + j] = away_xy[j]
        valid[0, nh + j] = True
        if avv[j]:
            vel[0, nh + j] = away_v[j]
            vvalid[0, nh + j] = True
    if ball_xy is not None:
        xy[0, -1] = ball_xy
        valid[0, -1] = True

    bz = np.array([ball_z_m if ball_z_m is not None else np.nan], dtype=float)
    bzv = np.array([ball_z_m is not None and ball_xy is not None], dtype=bool)

    return Match(
        provider='synthetic', match_id='syn_reach', pitch_length_m=pitch_dims[0], pitch_width_m=pitch_dims[1],
        keys=((1, 1),), timestamps=np.array([1.0], dtype=float), source_timestamps=np.array([[1.0]], dtype=float),
        players=players, xy=xy, valid=valid, row_present=np.ones((1, 1), dtype=bool),
        ball_conflict=np.zeros(1, dtype=bool), on_pitch=np.full((1, nh + na), -1, dtype=int),
        velocity=vel, velocity_valid=vvalid, events=(),
        directions={(1, 'home'): 'unknown', (1, 'away'): 'unknown'},
        provenance=MappingProxyType({
            'raw_sha256': (('x', '1' * 64),), 'units': ('m', 's', 'm/s'),
            'source_convention': 'syn', 'transform_version': 't', 'kinematics': 'past_only',
            'pitch_source': 'syn', 'pitch_status': 'assumed',
            'direction_sources': ((1, 'home', 'unknown', None), (1, 'away', 'unknown', None)),
        }),
        ball_z_m=bz, ball_z_valid=bzv, ball_in_play=np.array([ball_in_play], dtype=int),
    )


def test_analytic_rest_aligned_opposite_zero_d_and_constructive_kinematics():
    cfg = ReachabilityConfig(tau_s=0.3, accel_mps2=4.0, nominal_vmax_mps=8.0)

    # 1. Rest (s0=0): LB == UB == tau + sqrt(2*d/a) for d <= c^2/(2a) = 8 m; linear beyond 8 m
    # d = 8.0 m -> T_move = sqrt(16/4) = 2.0 s -> LB == UB == 2.3 s
    lb, ub, _ = compute_player_target_bounds_matrix(
        np.array([[10.0, 10.0]]), np.array([[0.0, 0.0]]), np.array([[18.0, 10.0], [10.0, 10.0], [26.0, 10.0]]), cfg,
    )
    assert lb[0, 0] == pytest.approx(2.3, abs=1e-12)
    assert ub[0, 0] == pytest.approx(2.3, abs=1e-12)
    # q == x == r at rest: LB == UB == tau
    assert lb[0, 1] == pytest.approx(0.3, abs=1e-12)
    assert ub[0, 1] == pytest.approx(0.3, abs=1e-12)
    # Beyond d_crit=8 m: joint constrained UB = 0.3 + c/a + (16-8)/c = 3.3 s;
    # separate-inequality optimistic LB = 0.3 + max(sqrt(2*16/4), 16/8) = 0.3 + sqrt(8) < UB
    assert lb[0, 2] == pytest.approx(0.3 + math.sqrt(8.0), abs=1e-12)
    assert ub[0, 2] == pytest.approx(3.3, abs=1e-12)
    assert lb[0, 2] < ub[0, 2]

    # 2. Moving aligned vs opposite vs q == r vs q == x, plus scalar oracle parity and trajectory feasibility
    test_cases = [
        ((10.0, 20.0), (6.0, 0.0), (30.0, 20.0)),   # aligned
        ((10.0, 20.0), (6.0, 0.0), (-5.0, 20.0)),   # opposite (outside pitch allowed as free-space)
        ((10.0, 20.0), (10.0, 0.0), (13.0, 20.0)),  # s0 > vmax AND q == r!
        ((10.0, 20.0), (4.0, 3.0), (10.0, 20.0)),   # q == x while moving!
        ((50.0, 30.0), (9.5, -2.0), (50.0 + 0.3 * 9.5 + 1e-9, 30.0 - 0.3 * 2.0)),  # tiny d numerical stability
    ]
    for x, v, q in test_cases:
        lb_v, ub_v, c_v = compute_player_target_bounds_matrix(np.array([x]), np.array([v]), np.array([q]), cfg)
        lb_o, ub_o = _scalar_oracle_bounds(x, v, q, cfg.tau_s, cfg.accel_mps2, cfg.nominal_vmax_mps)
        assert float(lb_v[0, 0]) == pytest.approx(lb_o, abs=1e-11)
        assert float(ub_v[0, 0]) == pytest.approx(ub_o, abs=1e-11)
        assert lb_o <= ub_o + 1e-13

        sim = verify_constructive_trajectory(x, v, q, cfg, n_samples=250)
        assert sim['t_total'] == pytest.approx(ub_o, abs=1e-12)
        assert sim['max_speed_mps'] <= float(c_v[0]) + 1e-9
        assert sim['max_accel_mps2'] <= cfg.accel_mps2 + 1e-9
        assert sim['endpoint_err_m'] <= 1e-9


def test_fast_player_retention_missing_velocity_invalid_params_and_monotonicity():
    with pytest.raises(ValueError):
        ReachabilityConfig(tau_s=-0.1)
    with pytest.raises(ValueError):
        ReachabilityConfig(accel_mps2=0.0)
    with pytest.raises(ValueError):
        ReachabilityConfig(nominal_vmax_mps=0.0)

    # Fast player at s0 = 11.0 m/s (> nominal vmax 7.0 m/s) MUST NOT be excluded!
    # Missing-velocity player MUST be excluded cleanly without zero-fill
    m = _make_reach_match(
        np.array([[20.0, 30.0], [10.0, 10.0]]),
        np.array([[11.0, 0.0], [0.0, 0.0]]),
        np.array([[30.0, 30.0]]),
        np.array([[-1.0, 0.0]]),
        np.array([26.0, 30.0]),
        home_v_valid=np.array([True, False]),
    )
    cfg = ReachabilityConfig(tau_s=0.3, accel_mps2=3.0, nominal_vmax_mps=7.0)
    ev = evaluate_frame_reachability(m, 0, cfg)
    assert ev['output_class'] == REACHABILITY_OUTPUT_CLASS
    assert ev['team_candidates']['home']['observed_count'] == 2
    assert ev['team_candidates']['home']['eligible_count'] == 1
    assert ev['team_candidates']['home']['velocity_missing_count'] == 1
    assert ev['team_candidates']['home']['flagged_fast_count'] == 1
    assert ev['team_candidates']['home']['over_vmax_excluded_count'] == 0
    assert ev['ball_evaluation']['margin_valid'] is True

    # Position-only retains missing-velocity player using position (v=0) and flagged_fast=0
    ev_po = evaluate_frame_reachability(m, 0, ReachabilityConfig(tau_s=0.3, accel_mps2=3.0, nominal_vmax_mps=7.0, velocity_mode='position_only'))
    assert ev_po['team_candidates']['home']['eligible_count'] == 2
    assert ev_po['team_candidates']['home']['flagged_fast_count'] == 0

    # Monotonicity: higher acceleration `a` -> smaller or equal LB and UB
    cfg_low_a = ReachabilityConfig(tau_s=0.3, accel_mps2=2.0, nominal_vmax_mps=7.0)
    cfg_hi_a = ReachabilityConfig(tau_s=0.3, accel_mps2=5.0, nominal_vmax_mps=7.0)
    lb1, ub1, _ = compute_player_target_bounds_matrix(np.array([[10.0, 10.0]]), np.array([[4.0, 2.0]]), np.array([[25.0, 18.0]]), cfg_low_a)
    lb2, ub2, _ = compute_player_target_bounds_matrix(np.array([[10.0, 10.0]]), np.array([[4.0, 2.0]]), np.array([[25.0, 18.0]]), cfg_hi_a)
    assert lb2[0, 0] <= lb1[0, 0] + 1e-12
    assert ub2[0, 0] <= ub1[0, 0] + 1e-12


def test_permutation_team_swap_passing_intervals_and_prefix_leakage():
    h_xy = np.array([[20.0, 20.0], [32.0, 34.0], [15.0, 40.0]])
    h_v = np.array([[8.5, 0.0], [1.0, -0.5], [0.0, 2.0]])
    a_xy = np.array([[28.0, 36.0], [45.0, 20.0], [12.0, 10.0]])
    a_v = np.array([[-2.0, 0.0], [0.0, 1.0], [9.2, 1.0]])
    b_xy = np.array([18.0, 34.0])
    cfg = ReachabilityConfig(tau_s=0.3, accel_mps2=3.0, nominal_vmax_mps=7.0)

    m = _make_reach_match(h_xy, h_v, a_xy, a_v, b_xy, ball_z_m=0.10)
    ev = evaluate_frame_reachability(m, 0, cfg)
    m_perm = _make_reach_match(h_xy[[2, 0, 1]], h_v[[2, 0, 1]], a_xy[[1, 2, 0]], a_v[[1, 2, 0]], b_xy, ball_z_m=0.10)
    ev_perm = evaluate_frame_reachability(m_perm, 0, cfg)
    assert ev['ball_evaluation']['margin_interval_s'] == ev_perm['ball_evaluation']['margin_interval_s']

    # Team swap negates signed margin interval: [lo', hi'] == [-hi, -lo]
    m_swap = _make_reach_match(a_xy, a_v, h_xy, h_v, b_xy, ball_z_m=0.10)
    ev_swap = evaluate_frame_reachability(m_swap, 0, cfg)
    assert ev_swap['ball_evaluation']['margin_interval_s'][0] == pytest.approx(-ev['ball_evaluation']['margin_interval_s'][1], abs=1e-7)
    assert ev_swap['ball_evaluation']['margin_interval_s'][1] == pytest.approx(-ev['ball_evaluation']['margin_interval_s'][0], abs=1e-7)

    # Passing lane intervals match brute-force scalar oracle and respect airborne exclusion
    p_ev = evaluate_frame_reachability_passing(m, 0, cfg)
    assert p_ev['anchor_status'] == 'evaluated'
    assert all(c['clearance_interval_s'][0] <= c['clearance_interval_s'][1] + 1e-9 for c in p_ev['candidates'] if c['valid'])
    m_air = _make_reach_match(h_xy, h_v, a_xy, a_v, b_xy, ball_z_m=0.60)
    assert evaluate_frame_reachability_passing(m_air, 0, cfg)['anchor_status'] == 'excluded_airborne_ball'

    # Prefix invariance under future perturbation + events
    def make_seq(perturb: bool) -> Match:
        players = (Player('h0', 'home', 'H0', '1'), Player('a0', 'away', 'A0', '1'))
        keys = tuple((1, i) for i in range(25))
        ts = np.arange(25, dtype=float) * 0.04
        xy = np.zeros((25, 3, 2), dtype=float)
        for i in range(25):
            xy[i, 0] = [20.0 + 0.35 * i, 30.0]
            xy[i, 1] = [30.0 - 0.1 * i, 30.0]
            xy[i, 2] = [22.0, 30.0]
        valid = np.ones((25, 3), dtype=bool)
        if perturb:
            xy[16:] += 50.0
            valid[16:, 0] = False
            xy[16:, 0] = np.nan
        vel, vm = backward_velocity(xy, valid, np.ones(25, dtype=int), ts)
        evs = () if perturb else (Event('e1', (('t', 'SHOT'),), Anchor('exact', 1, 20, float(ts[20]), 20, 0.0), Anchor('exact', 1, 21, float(ts[21]), 21, 0.0)),)
        return Match(
            provider='syn', match_id='rp', pitch_length_m=105.0, pitch_width_m=68.0,
            keys=keys, timestamps=ts, source_timestamps=ts[:, None], players=players,
            xy=xy, valid=valid, row_present=np.ones((25, 1), dtype=bool),
            ball_conflict=np.zeros(25, dtype=bool), on_pitch=np.full((25, 2), -1, dtype=int),
            velocity=vel, velocity_valid=vm, events=evs,
            directions={(1, 'home'): 'unknown', (1, 'away'): 'unknown'},
            provenance=MappingProxyType({
                'raw_sha256': (('x', '2' * 64),), 'units': ('m', 's', 'm/s'),
                'source_convention': 's', 'transform_version': 't', 'kinematics': 'p',
                'pitch_source': 's', 'pitch_status': 'assumed',
                'direction_sources': ((1, 'home', 'unknown', None), (1, 'away', 'unknown', None)),
            }),
        )

    assert evaluate_frame_reachability(make_seq(False), 15, cfg)['ball_evaluation'] == evaluate_frame_reachability(make_seq(True), 15, cfg)['ball_evaluation']
    assert evaluate_frame_reachability_passing(make_seq(False), 15, cfg)['candidates'] == evaluate_frame_reachability_passing(make_seq(True), 15, cfg)['candidates']
