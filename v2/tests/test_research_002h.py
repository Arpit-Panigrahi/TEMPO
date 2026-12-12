"""V2-002H tests: analytic kinematics, F0-F3 bounds, rigid/permutation invariances, scalar oracle & prefix leakage."""
from __future__ import annotations

import dataclasses
import math
from types import MappingProxyType

import numpy as np
import pytest

from v2.contracts.events import Anchor, Event
from v2.contracts.tracking import Match, Player
from v2.features.kinematics import backward_velocity
from v2.research.forecasting_baselines import (
    ForecastConfig,
    evaluate_anchor_forecast,
    rollout_baselines_over_steps,
)


def _make_forecast_match(
    n_frames: int = 80,
    *,
    mode: str = 'const_vel',
    close_pair: bool = False,
    fast_initial: bool = False,
    scramble_future_after: int | None = None,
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
    dt = 0.04
    ts = np.arange(n_frames, dtype=float) * dt
    xy = np.zeros((n_frames, 7, 2), dtype=float)
    valid = np.ones((n_frames, 7), dtype=bool)
    for k in range(n_frames):
        t = ts[k]
        if mode == 'stationary':
            xy[k, 0] = [20.0, 20.0]
        elif mode == 'const_vel':
            vx = 9.0 if fast_initial else 4.0
            xy[k, 0] = [20.0 + vx * t, 20.0]
        elif mode == 'const_accel':
            # Constant +2 m/s^2 acceleration
            xy[k, 0] = [20.0 + 0.5 * 2.0 * t * t, 20.0]
        xy[k, 1] = [21.5, 20.0] if close_pair else [25.0, 30.0]
        xy[k, 2] = [30.0, 40.0]
        xy[k, 3] = [60.0, 20.0]
        xy[k, 4] = [65.0, 30.0]
        xy[k, 5] = [70.0, 40.0]
        xy[k, 6] = [40.0, 30.0]

    if scramble_future_after is not None:
        # Scramble positions AFTER anchor_idx ONLY at index > anchor_idx? Keep evaluation valid mask intact or perturb ball/opponents
        xy[scramble_future_after + 1 :, 6] = [99.0, 5.0]  # future ball perturbation must NEVER change prediction!

    vel, vm = backward_velocity(xy, valid, np.ones(n_frames, dtype=int), ts)
    evs = () if scramble_future_after is not None else (
        Event('e1', (('t', 'SHOT'),), Anchor('exact', 1, n_frames - 1, float(ts[-1]), n_frames - 1, 0.0), Anchor('exact', 1, n_frames - 1, float(ts[-1]), n_frames - 1, 0.0)),
    )
    return Match(
        provider='syn', match_id='syn_fc', pitch_length_m=105.0, pitch_width_m=68.0,
        keys=keys, timestamps=ts, source_timestamps=ts[:, None], players=players,
        xy=xy, valid=valid, row_present=np.ones((n_frames, 1), dtype=bool),
        ball_conflict=np.zeros(n_frames, dtype=bool), on_pitch=np.full((n_frames, 6), -1, dtype=int),
        velocity=vel, velocity_valid=vm, events=evs,
        directions={(1, 'home'): 'unknown', (1, 'away'): 'unknown'},
        provenance=MappingProxyType({
            'raw_sha256': (('x', '5' * 64),), 'units': ('m', 's', 'm/s'),
            'source_convention': 'syn', 'transform_version': 't', 'kinematics': 'past_only',
            'pitch_source': 's', 'pitch_status': 'assumed',
            'direction_sources': ((1, 'home', 'unknown', None), (1, 'away', 'unknown', None)),
        }),
    )


def test_analytic_rollouts_zero_accel_fast_cap_scalar_oracle_and_prefix():
    cfg = ForecastConfig(accel_cap_mps2=3.0, nominal_vmax_mps=7.0)
    dts = [0.04] * 25

    # 1. Stationary and constant-velocity ground truth exact zero error on matching baseline
    m_stat = _make_forecast_match(mode='stationary')
    ev_s = evaluate_anchor_forecast(m_stat, 10, cfg)
    assert ev_s['horizons']['1s']['models']['F0_stationary']['fde_endpoint_m'] == pytest.approx(0.0, abs=1e-9)

    m_cv = _make_forecast_match(mode='const_vel')
    ev_cv = evaluate_anchor_forecast(m_cv, 10, cfg)
    assert ev_cv['horizons']['1s']['models']['F1_constant_velocity']['ade_all_valid_steps_m'] == pytest.approx(0.0, abs=1e-9)
    assert ev_cv['horizons']['1s']['models']['F1_constant_velocity']['fde_endpoint_m'] == pytest.approx(0.0, abs=1e-9)

    # 2. High initial speed s0 = 9.0 m/s (> 7.0 vmax) retained cleanly with effective ceiling c_eff = 9.0 & a <= 3.0!
    x0 = np.array([[10.0, 10.0], [12.0, 10.0]])
    v0 = np.array([[9.0, 0.0], [0.0, 0.0]])
    a0 = np.array([[5.0, 0.0], [0.0, 0.0]])  # raw accel 5.0 > cap 3.0 -> must clamp!
    ro = rollout_baselines_over_steps(x0, v0, a0, dts, cfg)
    for mname in ('F2_accel_limited_physics', 'F3_reactive_proximity'):
        spds = np.hypot(ro[mname]['vel'][:, :, 0], ro[mname]['vel'][:, :, 1])
        accs = np.hypot(ro[mname]['acc'][:, :, 0], ro[mname]['acc'][:, :, 1])
        assert np.max(spds[:, 0]) <= 9.0 + 1e-12
        assert np.max(spds[:, 1]) <= 7.0 + 1e-12
        assert np.max(accs) <= 3.0 + 1e-9

    # Zero acceleration limit collapses F2 velocity strictly to capped initial velocity
    cfg_zero_a = ForecastConfig(accel_cap_mps2=0.0, nominal_vmax_mps=7.0)
    ro_za = rollout_baselines_over_steps(np.array([[10.0, 10.0]]), np.array([[4.0, 0.0]]), np.array([[3.0, 0.0]]), dts, cfg_zero_a)
    assert ro_za['F2_accel_limited_physics']['pos'][-1, 0, 0] == pytest.approx(14.0, abs=1e-12)

    # 3. Prefix invariance & zero future ball leakage: future ball/events scramble leaves F0-F3 rollouts bit-identical
    ro1 = rollout_baselines_over_steps(x0, v0, a0, dts, cfg)
    m_base = _make_forecast_match(mode='const_vel', close_pair=True, scramble_future_after=None)
    m_fut = _make_forecast_match(mode='const_vel', close_pair=True, scramble_future_after=10)
    e1 = evaluate_anchor_forecast(m_base, 10, cfg)
    e2 = evaluate_anchor_forecast(m_fut, 10, cfg)
    assert e1['horizons']['1s']['models'] == e2['horizons']['1s']['models']


def test_permutation_and_rigid_transform_invariance_and_missing_context_guard():
    cfg = ForecastConfig(accel_cap_mps2=3.0, nominal_vmax_mps=7.0)
    rng = np.random.default_rng(7)
    x0 = np.array([[10.0, 20.0], [11.8, 20.5], [30.0, 25.0], [31.5, 24.0]])
    v0 = np.array([[2.0, -1.0], [-1.0, 2.0], [0.5, 0.5], [1.0, 1.0]])
    a0 = np.array([[1.0, 0.0], [0.0, -1.0], [0.2, 0.1], [-0.5, 0.5]])
    dts = [0.04] * 15

    base = rollout_baselines_over_steps(x0, v0, a0, dts, cfg)

    # Permutation invariance for simultaneous reactive F3
    perm = rng.permutation(4)
    inv_perm = np.argsort(perm)
    ro_p = rollout_baselines_over_steps(x0[perm], v0[perm], a0[perm], dts, cfg)
    assert np.allclose(ro_p['F3_reactive_proximity']['pos'][:, inv_perm, :], base['F3_reactive_proximity']['pos'], atol=1e-12)

    # Rigid rotation + translation invariance of F3 pairwise separation dynamics
    theta = math.radians(41.0)
    rot = np.array([[math.cos(theta), -math.sin(theta)], [math.sin(theta), math.cos(theta)]])
    shift = np.array([25.0, -12.0])
    ro_r = rollout_baselines_over_steps(x0 @ rot.T + shift, v0 @ rot.T, a0 @ rot.T, dts, cfg)
    assert np.allclose(ro_r['F3_reactive_proximity']['pos'], base['F3_reactive_proximity']['pos'] @ rot.T + shift, atol=1e-11)

    # Period-start index 0 lacks dt_prev -> safely returns unavailable
    m = _make_forecast_match(n_frames=70, mode='const_vel')
    assert evaluate_anchor_forecast(m, 0, cfg)['available'] is False
