"""P5 leakage tests (results/p5_plan.md, tests 1 and 2).

Every P5 feature (S, P, the option sets at t* - 1 s and t* - 2 s, D, mechanism pressure) must be
bitwise identical after mutating every tracking row after t*, and after mutating every event field.
"""
import numpy as np
import pytest

from experiments.p3_pass_robustness import labels as L
from experiments.p3b_moments import optionrun as O3
from experiments.p3b_moments.tests import synth
from experiments.p5_pressing import dataset as D
from experiments.p5_pressing import trajectory as Tr
from experiments.p5_pressing import window as W

ST = L.RtonSettings(contact_radius_m='3/2')
OUTCOME_KEYS = ('outcome', 'outcome_source', 'receiver_id', 'intended_receiver_id', 'end_xy', 'end_xy_att',
                'end_index', 'end_frame', 'end_dt_s', 'end_sync', 'end_source', 'kind')


def _pipeline(trk, rows):
    sel = D.select(trk, rows, 0)
    opts = O3.label_in_process(trk, sel['sampled'], ST)
    traj = Tr.label_in_process(trk, sel['sampled'], sel['rows'], ST)
    kept, feats = D.assemble(trk, sel['sampled'], sel['rows'], sel['feats'], opts, traj)
    return sel, opts, traj, kept, feats


def _options(traj):
    return {k: v['options'] for k, v in traj.items()}


@pytest.fixture(scope='module')
def base():
    trk = synth.match()
    rows = synth.pass_rows()
    return trk, rows, _pipeline(trk, rows)


def test_both_moments_eligible_with_one_and_two_second_rows(base):
    trk, _, (sel, _, traj, kept, feats) = base
    assert [m.event_id for m in kept] == ['e1', 'e2'] and sel['p5_exclusions'] == {}
    for m in kept:
        r = sel['rows'][m.key()]
        assert r['m1'] == m.tstar_idx - 25 and r['m2'] == m.tstar_idx - 50
        f = feats[m.key()]
        assert f['d_safe_1s'] == f['n_robust'] - f['n_safe_m1']
        assert f['min_safe_2s'] == min(f['n_robust'], f['n_safe_m1'], f['n_safe_m2'])
        assert np.isfinite(f['def_hull_m2']) and np.isfinite(f['def_hull_d1s_m2'])
    assert len(traj) == 4


@pytest.mark.parametrize('seed', [0, 1, 2])
def test_every_feature_bitwise_identical_after_mutating_all_rows_after_tstar(base, seed):
    trk, _, (sel, opts, traj, kept, feats) = base
    for m in kept:
        mutated = synth.mutate_after(trk, m.tstar_idx, seed)
        rows, reason = W.window(mutated, m)
        assert reason == 'ok' and rows == sel['rows'][m.key()]
        o = O3.label_in_process(mutated, [m], ST)
        t2 = Tr.label_in_process(mutated, [m], {m.key(): rows}, ST)
        _, f2 = D.assemble(mutated, [m], {m.key(): rows}, sel['feats'], o, t2)
        assert f2[m.key()] == feats[m.key()]           # float ==: bitwise for finite values
        assert {k: v['options'] for k, v in t2.items()} == {k: v['options'] for k, v in traj.items()
                                                             if k[0] == m.key()}


@pytest.mark.parametrize('seed', [0, 1, 2])
def test_every_feature_and_the_sample_identical_after_mutating_every_event_field(base, seed):
    trk, rows, (sel, opts, traj, kept, feats) = base
    sel2, _, traj2, kept2, feats2 = _pipeline(trk, synth.mutate_events(rows, seed))
    assert kept2 == kept and feats2 == feats and sel2['rows'] == sel['rows']
    assert sel2['sampled'] == sel['sampled'] and _options(traj2) == _options(traj)


def test_pipeline_runs_on_locator_only_rows(base):
    trk, rows, (sel, _, traj, kept, feats) = base
    stripped = [{k: v for k, v in r.items() if k not in OUTCOME_KEYS} for r in rows]
    sel2, _, traj2, kept2, feats2 = _pipeline(trk, stripped)
    assert kept2 == kept and feats2 == feats and _options(traj2) == _options(traj)


def test_control_mutating_the_earlier_row_changes_mechanism_pressure(base):
    """The invariance tests would catch a change: rows at or before t* do move the features."""
    trk, _, (sel, opts, traj, kept, feats) = base
    m = kept[0]
    k1 = sel['rows'][m.key()]['m1']
    xy = trk.xy.copy()
    c, opp = trk.column(m.carrier_id), trk.column('away:2')
    assert np.linalg.norm(xy[k1, opp] - xy[k1, c]) > 5.0
    xy[k1, opp] = xy[k1, c] + [1.0, 0.0]
    f = D.outcome_free_features(synth.with_arrays(trk, xy=xy), m, sel['rows'][m.key()], sel['feats'][m.key()],
                                opts[m.key()])
    assert f['opp_within_5m_m1'] != feats[m.key()]['opp_within_5m_m1']
    assert f['def_hull_d1s_m2'] != feats[m.key()]['def_hull_d1s_m2']


def test_control_mutating_the_m2_row_changes_its_option_set(base):
    trk, _, (sel, _, traj, kept, _) = base
    m = kept[0]
    k2 = sel['rows'][m.key()]['m2']
    xy = trk.xy.copy()
    for name in ('away:0', 'away:1', 'away:2'):                # crowd every teammate of the carrier
        xy[k2, trk.column(name)] = xy[k2, trk.column('home:1')] + [0.5, 0.0]
    t2 = Tr.label_in_process(synth.with_arrays(trk, xy=xy), [m], {m.key(): sel['rows'][m.key()]}, ST)
    assert t2[(m.key(), 'm2')]['options'] != traj[(m.key(), 'm2')]['options']
    assert t2[(m.key(), 'm1')]['options'] == traj[(m.key(), 'm1')]['options']


def test_window_outside_period_is_excluded():
    trk = synth.match(period_split=180)                          # moment 2's t* - 2 s falls in period 1
    sel = D.select(trk, synth.pass_rows(), 0)
    assert sel['p5_exclusions'].get('window_outside_period', 0) >= 1
    for m in sel['eligible']:
        r = sel['rows'][m.key()]
        assert trk.period[r['m2']] == trk.period[m.tstar_idx]


def test_earlier_row_never_after_tstar():
    trk = synth.match()
    for idx in (60, 95, 215):
        for lag in W.LAGS_S:
            k = W.earlier_row(trk, idx, lag)
            assert k is not None and k < idx and abs(trk.t[idx] - trk.t[k] - lag) <= 0.02


def test_sample_is_seeded_sorted_and_outcome_blind():
    items = list(range(1000))
    a, b = W.sample(items, 3), W.sample(items, 3)
    assert a == b and len(a) == W.SAMPLE_PER_MATCH and a == sorted(a)
    assert W.sample(items, 4) != a                              # strata draw independently
    assert W.sample(items[:500], 3) == items[:500]              # fewer than the size: all
