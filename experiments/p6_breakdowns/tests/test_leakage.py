"""P6 leakage and outcome-blindness (plan tests 2 and 3).

Every B, D and R feature, each moment's eligibility and the option-set records must be bitwise
identical after mutating every tracking row (and ball status) after t, and the outcome-free stage
must not depend on any event field.
"""
import ast
from dataclasses import fields
from pathlib import Path

import numpy as np
import pytest

from experiments.p3_pass_robustness import labels as L
from experiments.p6_breakdowns import dataset as D
from experiments.p6_breakdowns import features as F
from experiments.p6_breakdowns import moments as Mo
from experiments.p6_breakdowns import optionrun as OR
from experiments.p6_breakdowns import possession as Po
from experiments.p6_breakdowns import structure as St
from experiments.p6_breakdowns.tests import synth6

ST = L.RtonSettings(contact_radius_m='3/2')
CFG = Po.PossessionConfig(dwell_s=0.32, tie_margin_m=0.5)
X = 13.0
PICK = (100, 350, 725)
OUTCOME_NAMES = ('box_entry_10s', 'shot_10s', 'regain_5s', 'entry_row', 'entry_after_s', 'regain_after_s',
                 'box_entry_reason', 'regain_reason', 'shot_reason', 'outcome', 'y')
PKG = Path(__file__).resolve().parents[1]
OUTCOME_FREE_MODULES = ('inplay', 'possession', 'structure', 'moments', 'features', 'optionrun', 'dataset')


def pipeline(trk, status, picks=PICK):
    p = D.prepare(trk, status, CFG, X, 0, 400)
    ms = [m for m in p['sampled'] if m.idx in picks]
    tasks = D.option_tasks(trk, ms, p['states'])
    recs = OR.label_in_process(trk, tasks, ST)
    feats = {m.key(): D.outcome_free_features(trk, m, X, OR.records_for(m.key(), recs)) for m in ms}
    return p, ms, recs, feats


@pytest.fixture(scope='module')
def base():
    trk = synth6.match()
    st = synth6.status(trk)
    return trk, st, pipeline(trk, st)


def test_picked_moments_are_eligible_and_features_are_complete(base):
    trk, _, (p, ms, recs, feats) = base
    assert [m.idx for m in ms] == list(PICK)
    for m in ms:
        f = feats[m.key()]
        assert set(F.B_FEATURES + F.D_FEATURES + F.R_FEATURES) <= set(f)
        assert all(np.isfinite(f[k]) for k in F.B_FEATURES + F.D_FEATURES + F.R_FEATURES)


@pytest.mark.parametrize('seed', [0, 1])
def test_all_features_and_eligibility_identical_after_mutating_every_row_after_t(base, seed):
    trk, st, (p, ms, recs, feats) = base
    for m in ms:
        mt, mst = synth6.mutate_after(trk, st, m.idx, seed)
        p2 = D.prepare(mt, mst, CFG, X, 0, 400)
        assert np.array_equal(p2['states'][:m.idx + 1], p['states'][:m.idx + 1])
        m2, reason = Mo.classify(mt, m.idx, p2['states'], Mo.team_directions(mt), X)
        assert reason == 'ok' and m2 == m
        tasks = D.option_tasks(mt, [m], p2['states'])
        assert tasks == D.option_tasks(trk, [m], p['states'])
        r2 = OR.label_in_process(mt, tasks, ST)
        assert {k: v['options'] for k, v in r2.items()} == {k: v['options'] for k, v in recs.items() if k[0] == m.key()}
        f2 = D.outcome_free_features(mt, m, X, OR.records_for(m.key(), r2))
        assert f2 == feats[m.key()]     # float ==: bitwise for finite values


@pytest.mark.parametrize('seed', [0, 1, 2])
def test_outcome_free_stage_identical_after_mutating_every_event_field(base, seed):
    """The outcome-free stage takes no events at all; run it next to two different event streams."""
    trk, st, (p, ms, recs, feats) = base
    evs, mutated = synth6.events(seed), synth6.mutate_events(synth6.events(seed), seed)
    assert evs != mutated
    p2, ms2, recs2, feats2 = pipeline(trk, st)
    assert [m.key() for m in p2['sampled']] == [m.key() for m in p['sampled']] and feats2 == feats
    assert {k: v['options'] for k, v in recs2.items()} == {k: v['options'] for k, v in recs.items()}


def test_outcome_free_modules_never_import_outcome_or_event_code():
    for name in OUTCOME_FREE_MODULES:
        tree = ast.parse((PKG / f'{name}.py').read_text(encoding='utf-8'))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                names.add(node.module or '')
                names.update(a.name for a in node.names)
            elif isinstance(node, ast.Import):
                names.update(a.name for a in node.names)
            elif isinstance(node, ast.Attribute):
                names.add(node.attr)
        bad = {n for n in names if 'outcome' in n.lower() or n in ('load_events', 'load_passes', 'events')}
        assert not bad, (name, bad)


def test_no_outcome_column_reachable_before_the_join(base):
    trk, _, (p, ms, recs, feats) = base
    moment_fields = {f.name for f in fields(Mo.Moment)}
    for m in p['sampled']:
        row = D.moment_row(m)
        assert not set(OUTCOME_NAMES) & (moment_fields | set(row))
    for f in feats.values():
        assert not set(OUTCOME_NAMES) & set(f)


def test_sample_is_stratified_proportional_deterministic_and_in_stream_order():
    ms = [Mo.Moment('x', i, 0, 0, 1, float(i), 0, 'h', 'home', 'away', 'left_to_right', Mo.THIRDS[i % 3 if i < 60 else 1])
          for i in range(100)]
    s1, s2 = Mo.sample(ms, 2, 30), Mo.sample(ms, 2, 30)
    assert s1 == s2 and [m.idx for m in s1] == sorted(m.idx for m in s1) and len(s1) == 30
    sizes = {th: sum(m.third == th for m in ms) for th in Mo.THIRDS}
    assert Mo.allocation(sizes, 30) == {'defensive': 6, 'middle': 18, 'attacking': 6}
    assert {th: sum(m.third == th for m in s1) for th in Mo.THIRDS} == Mo.allocation(sizes, 30)
    assert Mo.sample(ms, 3, 30) != s1
    assert Mo.sample(ms[:20], 0, 30) == ms[:20]


def test_r_is_anchored_on_the_holder_at_each_lag(base):
    trk, _, (p, ms, recs, feats) = base
    m = next(m for m in ms if m.idx == 350)
    assert m.holder_id == 'home:1'
    h = F.lag_holders(trk, m, p['states'])
    assert h == {'t': 'home:1', 'm1': None, 'm2': 'home:0'}    # ball in flight at t - 1 s; home:0 had it at t - 2 s
    f = feats[m.key()]
    assert f['r_avail_1s'] == 0.0 and f['r_avail_2s'] == 1.0
    assert all(f[f'{c}_d1s'] == 0.0 for c in F.R_STATIC)
    c2 = F.counts(trk, m.m2, 'home:0', m.direction, recs[(m.key(), 'm2')]['options'])
    assert all(f[f'{c}_d2s'] == f[c] - c2[c] for c in F.R_STATIC)


def test_d_deltas_are_differences_of_the_lagged_structure(base):
    trk, _, (p, ms, recs, feats) = base
    for m in ms:
        f = feats[m.key()]
        s1 = St.structure_at(trk, m.m1, m.defending, m.direction, X)
        s2 = St.structure_at(trk, m.m2, m.defending, m.direction, X)
        for k in St.STATIC:
            assert f[f'{k}_d1s'] == f[k] - s1[k] and f[f'{k}_d2s'] == f[k] - s2[k]


@pytest.mark.parametrize('seed', [0, 1])
def test_rolling_displacement_values_identical_after_mutating_every_row_after_t(base, seed):
    """The displaced count is coarse, so check the underlying distances bitwise at t, t - 1 s and t - 2 s."""
    trk, st, (p, ms, recs, feats) = base
    for m in ms:
        mt, _ = synth6.mutate_after(trk, st, m.idx, seed)
        for row in (m.idx, m.m1, m.m2):
            cols = St.outfield(trk, row, m.defending, m.direction)
            assert St.outfield(mt, row, m.defending, m.direction) == cols
            a, b = St.displacement(trk, row, cols), St.displacement(mt, row, cols)
            assert np.array_equal(a, b, equal_nan=True)
