"""P3b leakage tests (results/p3b_plan.md, "Leakage tests").

These would have caught P3's bugs: they mutate every tracking row after t* and every
outcome / receiver / end / next-event field, and run the pipeline with those fields absent.
"""
import numpy as np
import pytest

from experiments.p3_pass_robustness import labels as L
from experiments.p3b_moments import calibrate as C
from experiments.p3b_moments import dataset as D
from experiments.p3b_moments import features as Fe
from experiments.p3b_moments import moments as M
from experiments.p3b_moments import optionrun as O
from experiments.p3b_moments.tests import synth

ST = L.RtonSettings(contact_radius_m='3/2')
OUTCOME_KEYS = ('outcome', 'outcome_source', 'receiver_id', 'intended_receiver_id', 'end_xy', 'end_xy_att',
                'end_index', 'end_frame', 'end_dt_s', 'end_sync', 'end_source', 'kind')


def _full(trk, rows):
    moments, feats, excl, diag = D.build_match(trk, rows)
    opts = O.label_moments(moments, ST, tag='test', trk=trk)
    return moments, D.with_options(trk, moments, feats, opts), opts, excl, diag['offsets_s']


def _same_options(a, b):
    return ({k: v['options'] for k, v in a.items()} == {k: v['options'] for k, v in b.items()})


@pytest.fixture(scope='module')
def base():
    trk = synth.match()
    return trk, synth.pass_rows(), _full(trk, synth.pass_rows())


def test_two_moments_detected(base):
    _, _, (moments, feats, _, excl, _) = base
    assert [m.event_id for m in moments] == ['e1', 'e2'] and excl == {}
    for m, kick in zip(moments, synth.KICK_ROWS):
        assert kick - 5 <= m.release_idx <= kick
        assert m.tstar_idx == m.release_idx - 5            # t* = r - 0.2 s at 25 Hz
    assert all(set(Fe.RTON_FEATURES) <= set(f) for f in feats.values())


@pytest.mark.parametrize('seed', [0, 1, 2])
def test_features_bitwise_identical_after_mutating_all_rows_after_tstar(base, seed):
    trk, rows, (moments, feats, opts, _, _) = base
    for m in moments:
        mutated = synth.mutate_after(trk, m.tstar_idx, seed)
        f, reason = D.moment_features(mutated, m)
        assert reason == 'ok'
        o = O.label_in_process(mutated, [m], ST)
        full = D.with_options(mutated, [m], {m.key(): f}, o)[m.key()]
        assert full == feats[m.key()]                     # float == : bitwise for finite values
        assert o[m.key()]['options'] == opts[m.key()]['options']


@pytest.mark.parametrize('seed', [0, 1, 2])
def test_moments_and_features_identical_after_mutating_every_event_field(base, seed):
    trk, rows, (moments, feats, opts, excl, offsets) = base
    m2, f2, o2, e2, off2 = _full(trk, synth.mutate_events(rows, seed))
    assert m2 == moments and f2 == feats and e2 == excl and off2 == offsets
    assert _same_options(o2, opts)


def test_pipeline_runs_with_outcomes_absent_from_input(base):
    trk, rows, (moments, feats, opts, excl, offsets) = base
    stripped = [{k: v for k, v in r.items() if k not in OUTCOME_KEYS} for r in rows]
    assert all(not (set(OUTCOME_KEYS) & set(r)) for r in stripped)
    m2, f2, o2, e2, off2 = _full(trk, stripped)
    assert m2 == moments and f2 == feats and e2 == excl and off2 == offsets and _same_options(o2, opts)


def test_locator_reads_only_locator_fields():
    row = {**synth.pass_rows()[0], 'secret': 1}
    assert set(M.locator(row)) == set(M.LOCATOR_FIELDS)
    assert not set(M.LOCATOR_FIELDS) & set(OUTCOME_KEYS)


def test_calibration_runs_with_no_outcome_column():
    trk = synth.match()
    rows = [M.locator(r) for r in synth.pass_rows()]
    assert all('outcome' not in r for r in rows)
    grid = C.grid()[:2]
    out = C.run(trk, rows, settings=grid, size=2, write=False, in_process=True)
    assert out['outcomes_used'] is False
    assert out['sample_moments'] == 2 and len(out['grid']) == 2
    full = C.run(trk, synth.pass_rows(), settings=grid, size=2, write=False, in_process=True)
    assert [g['counts'] for g in out['grid']] == [g['counts'] for g in full['grid']]


def test_snapshot_is_one_row_and_velocity_is_backward():
    trk = synth.match()
    idx = 92
    snap = Fe.snapshot(trk, idx)
    assert snap.xy.shape[0] == 1 and snap.valid.shape[0] == 1 and snap.vel.shape[0] == 1
    v, ok = Fe.backward_velocity(trk, idx)
    v2, ok2 = Fe.backward_velocity(synth.mutate_after(trk, idx, 5), idx)
    assert np.array_equal(v, v2) and np.array_equal(ok, ok2)
    # it does read the row 0.2 s earlier: mutating that row changes it (control)
    xy = trk.xy.copy()
    xy[idx - 5, 0] += 3.0
    v3, _ = Fe.backward_velocity(synth.with_arrays(trk, xy=xy), idx)
    assert not np.array_equal(v, v3)


def test_velocity_invalid_across_period_boundary():
    trk = synth.match(period_split=150)
    v, ok = Fe.backward_velocity(trk, 151)
    assert not ok.any() and not v.any()


def test_offsets_use_every_pass_whatever_the_outcome(base):
    trk, rows, _ = base
    only_known = [r for r in rows if r['outcome'] != 'unknown']
    _, _, d_all = M.detect_moments(trk, rows)
    _, _, d_known = M.detect_moments(trk, only_known)
    assert d_all['stage_a_detected'] == 2 and d_known['stage_a_detected'] == 1


def test_feature_change_at_tstar_is_detected(base):
    """Control: the invariance tests would catch reading the t* row itself."""
    trk, _, (moments, feats, _, _, _) = base
    m = moments[0]
    xy = trk.xy.copy()
    opp = trk.column('away:1')
    xy[m.tstar_idx, opp] = xy[m.tstar_idx, 0] + [1.0, 0.0]
    f, _ = D.moment_features(synth.with_arrays(trk, xy=xy), m)
    assert f['opp_within_5m'] != feats[m.key()]['opp_within_5m']
