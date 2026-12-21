"""Sparse outcomes (pre-evaluation amendments A1, A2, results/p8_plan.md): the minimum-events rule runs
before any fit, unfittable folds are 'not estimable', and the report renders unavailable values."""
from pathlib import Path

import numpy as np
import pytest

from experiments.core import evaluation as Ev
from experiments.core.config import EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES

from .. import evaluate as V
from .. import paths as P
from .. import report

RULE = P.frozen()['min_events']


def _rows(turnover, danger, n=60, seed=1):
    """``turnover(m, i)`` / ``danger(m, i)`` -> 0/1 on synthetic feature rows of the nine evaluation ids."""
    rng = np.random.default_rng(seed)
    rows = []
    for m in EVAL_MATCHES:
        for i in range(n):
            to = int(turnover(m, i))
            d = int(to and danger(m, i))
            rows.append({'match_id': m, 'key': f'{m}|{i}', 'third': ('defensive', 'middle')[i % 2],
                         **{k: float(rng.normal()) for k in V.ALL_FEATURES},
                         'turnover_5s': to, 'danger_after_turnover': d if to else None, 'turnover_then_danger': d,
                         'episode': f'{m}|{i}' if to else None})
    return rows


@pytest.fixture
def fits(monkeypatch):
    """Records (outcome, models) of every fit the evaluator makes."""
    seen = []
    real = V.fit
    def spy(t, y, matches, names, estimable=None):
        seen.append((y, tuple(names)))
        return real(t, y, matches, names, estimable)
    monkeypatch.setattr(V, 'fit', spy)
    return seen


def _primary_models_fitted(seen):
    return any(y == V.PRIMARY and set(n) & {'B', 'B+RD'} for y, n in seen)


def _underpowered(res, seen):
    assert res['primary_fitted'] is False and res['power']['verdict'] == Ev.UNDERPOWERED
    assert res['primary']['decision'] == V.NOT_ESTABLISHED == 'an increment was not established'
    assert res['primary']['power_verdict'] == 'underpowered' and 'not fitted' in res['primary']['note']
    assert res['primary']['ci'] is None and res['rd_coefficients'] is None
    assert res['idsse_only']['ci'] is None and res['metrica_only']['ci'] is None
    assert not _primary_models_fitted(seen)                     # B and B+RD never fitted on the conditional set


def _reported(c, n_matches):
    return c['ci'] is not None and c['decision'].startswith('descriptive') and len(c['per_match']) == n_matches


def _not_estimable(c):
    return c['ci'] is None and c['decision'].startswith('not estimable (')


def test_underpowered_primary_with_joint_and_turnover_still_reported(fits):
    # 9 danger episodes in all (one per match): the gate fails; every joint/turnover fold has both classes
    rows = _rows(lambda m, i: i % 3 == 0, lambda m, i: i == 0, n=120)
    res = V.evaluate(rows, EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES, RULE)
    _underpowered(res, fits)
    assert res['power']['danger_episodes'] == 9
    for k in ('turnover_then_danger:B+RD_vs_B', 'turnover_then_danger:B+RD+D_vs_B+D',
              'turnover_5s:B+RD_vs_B', 'turnover_5s:B+RD+D_vs_B+D', 'secondary'):
        assert _reported(res[k], 9), k
    assert set(res['scores'][V.PRIMARY]) == {'B+D', 'B+RD+D'} and set(res['scores'][V.JOINT]) == set(V.MODELS)
    assert res['errors'] == {}


@pytest.mark.parametrize('case,turnover,danger', [
    ('no turnover', lambda m, i: 0, lambda m, i: 0),
    ('no danger', lambda m, i: i % 3 == 0, lambda m, i: 0),
    ('positives in one match', lambda m, i: i % 2 == 0, lambda m, i: m == EVAL_MATCHES[0]),
])
def test_rule_failure_keeps_the_decision_and_reports_only_what_is_estimable(fits, case, turnover, danger):
    rows = _rows(turnover, danger, n=240)
    res = V.evaluate(rows, EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES, RULE)
    _underpowered(res, fits)
    c = res['counts']
    assert c['turnover_then_danger']['n'] == 9 * 240 and c['danger_after_turnover']['n'] == c['turnover_5s']['positives']
    joint, turn, sec = res['turnover_then_danger:B+RD_vs_B'], res['turnover_5s:B+RD_vs_B'], res['secondary']
    if case == 'no turnover':                                   # nothing is estimable: nothing is fitted
        assert fits == [] and all(_not_estimable(x) for x in (joint, turn, sec))
        assert sec['unavailable'] == 'no labelled moments'
    elif case == 'no danger':                                   # one descriptive outcome not estimable, the other reported
        assert _not_estimable(joint) and 'no positives in the training fold' in joint['unavailable']
        assert _not_estimable(sec) and _reported(turn, 9)
    else:                                                       # 120 episodes in 1 of 9 matches
        assert res['power']['danger_episodes'] == 120 and res['power']['matches_with_min_positives'] == 1
        assert res['power']['danger_episodes_per_match'][EVAL_MATCHES[0]] == 120
        assert res['not_estimable'][V.JOINT] == {EVAL_MATCHES[0]: 'no positives in the training fold'}
        assert _reported(joint, 8) and _reported(sec, 8) and _reported(turn, 9)


def test_a_failing_descriptive_fit_is_recorded_and_the_others_and_primary_survive(monkeypatch):
    first = EVAL_MATCHES[0]
    rows = _rows(lambda m, i: i % 2 == 0, lambda m, i: i % 4 == 0, n=120)
    real = V.Outcome.contrast
    def boom(self, a, b, within=None, supported=Ev.ADDS_VALUE):
        if self.y == V.JOINT and a == 'B+RD+D':
            raise ValueError('injected')
        return real(self, a, b, within, supported)
    monkeypatch.setattr(V.Outcome, 'contrast', boom)
    res = V.evaluate(rows, EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES, RULE)
    assert res['primary_fitted'] and res['primary']['ci'] is not None
    assert res['primary']['decision'] in (V.SUPPORTED, V.NOT_ESTABLISHED)
    assert _not_estimable(res['turnover_then_danger:B+RD+D_vs_B+D'])
    assert res['errors'] == {'turnover_then_danger:B+RD+D_vs_B+D': 'ValueError: injected'}
    assert _reported(res['turnover_then_danger:B+RD_vs_B'], 9) and _reported(res['secondary'], 9)
    assert res['idsse_only']['ci'] is not None and res['rd_coefficients']


def test_a_fold_with_one_class_is_not_estimable_and_the_primary_falls_back():
    # every turnover is dangerous except in match 0: holding match 0 out leaves no negative to train on
    first = EVAL_MATCHES[0]
    rows = _rows(lambda m, i: i % 2 == 0, lambda m, i: m != first or i % 4 == 0)
    res = V.evaluate(rows, EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES, RULE)
    assert res['primary_fitted'] is True and res['power']['verdict'] == 'adequately powered'
    assert res['not_estimable']['danger_after_turnover'] == {first: 'no negatives in the training fold'}
    assert res['not_estimable']['turnover_then_danger'] == {}
    pr = res['primary']
    assert pr['decision'] == V.NOT_ESTABLISHED and 'not estimable' in pr['note']
    assert [r['match_id'] for r in pr['per_match']] == list(EVAL_MATCHES[1:])
    assert first not in res['scores']['danger_after_turnover']['B']['per_match']
    assert res['secondary']['decision'].startswith('descriptive')


def test_fold_support_reasons_and_the_local_lomo_matches_the_core():
    t = {'match_id': np.array(['a', 'a', 'b', 'b', 'c']), 'y': np.array([1, 0, 1, 1, 1])}
    assert V.fold_support(t, 'y', ['a', 'b', 'c']) == {'a': 'no negatives in the training fold', 'b': None, 'c': None}
    assert V.fold_support(t, 'y', ['c']) == {'c': 'empty training fold'}
    rows = _rows(lambda m, i: i % 2 == 0, lambda m, i: i % 4 == 0)
    tt, present = Ev.labelled(V.table(rows), V.PRIMARY, EVAL_MATCHES)
    feats = V.MODELS['B+RD']
    core = Ev.lomo_predict(tt, feats, V.PRIMARY, present)
    local = V.lomo(tt, feats, V.PRIMARY, present, present[1:])          # same splits, first fold skipped
    held = tt['match_id'] == present[0]
    assert np.all(np.isnan(local[held])) and np.array_equal(local[~held], core[~held])


def test_report_renders_the_underpowered_and_not_estimable_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(P, 'REPORT_PATH', tmp_path / 'p8_experiment.md')
    weak = V.evaluate(_rows(lambda m, i: i % 3 == 0, lambda m, i: 0), EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES, RULE)
    text = Path(report.write({'matches': list(EVAL_MATCHES), 'result': weak, 'counts': {}})).read_text(encoding='utf-8')
    assert 'Decision: an increment was not established' in text and '**underpowered**' in text
    assert 'not estimable (underpowered: primary models not fitted)' in text
    assert 'not estimable (no estimable fold: no positives in the training fold)' in text   # joint
    assert '| turnover_5s:B+RD_vs_B | +' in text or '| turnover_5s:B+RD_vs_B | -' in text      # reported
    first = EVAL_MATCHES[0]
    part = V.evaluate(_rows(lambda m, i: i % 2 == 0, lambda m, i: m != first or i % 4 == 0),
                      EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES, RULE)
    text = Path(report.write({'matches': list(EVAL_MATCHES), 'result': part, 'counts': {}})).read_text(encoding='utf-8')
    assert 'no negatives in the training fold' in text and f'| danger_after_turnover | B | {EVAL_MATCHES[1]} |' in text


def test_by_third_counts_moments_and_distinct_episodes():
    rows = [{'match_id': EVAL_MATCHES[0], 'third': th, **{k: 0.0 for k in V.ALL_FEATURES},
             'turnover_5s': to, 'danger_after_turnover': d if to else None, 'turnover_then_danger': d, 'episode': ep}
            for th, to, d, ep in [('defensive', 1, 1, 'e1'), ('defensive', 1, 1, 'e1'), ('middle', 1, 1, 'e1'),
                                  ('middle', 1, 0, 'e2'), ('middle', 0, 0, None)]]
    got = V.by_third(V.table(rows), EVAL_MATCHES)
    assert got['defensive'] == {'moments': 2, 'turnover_moments': 2, 'danger_moments': 2,
                                'turnover_episodes': 1, 'danger_episodes': 1}
    assert got['middle'] == {'moments': 3, 'turnover_moments': 2, 'danger_moments': 1,
                             'turnover_episodes': 2, 'danger_episodes': 1}     # e1 counts in both thirds


def test_module_and_core_constants_match_the_frozen_json():
    from .. import features as F
    from .. import outcomes as O
    from .. import rd as RD
    fz = P.frozen()
    assert (O.TURNOVER_H, O.DANGER_H, O.CENSOR_SPAN) == (5.0, 10.0, fz['moments']['censor_span_s'])
    assert O.TURNOVER_H == fz['outcomes']['turnover_h_s'] and O.DANGER_H == fz['outcomes']['danger_h_s']
    assert (O.PRIMARY, O.JOINT) == (fz['outcomes']['primary'], fz['outcomes']['unconditional'])
    assert [O.TURNOVER] == fz['outcomes']['descriptive']
    assert list(O.POST_COLUMNS) == fz['exploratory']['columns'] and O.POST_PREFIX == fz['exploratory']['prefix']
    assert list(RD.STATIC) == fz['rd']['static'] and list(RD.DELTA_OF) == fz['rd']['delta_of']
    assert len(F.RD_FEATURES) == fz['rd']['n_features'] and list(F.LAGS_S) == fz['moments']['lags_s']
    assert list(V.MODELS) == list(fz['models'])
    assert list(V.PRIMARY_CONTRAST) == fz['primary_contrast'] and list(V.SECONDARY_CONTRAST) == fz['secondary_contrast']
    assert V.SUPPORTED == fz['supported_wording']
    assert (Ev.N_BOOT, Ev.SEED) == (fz['bootstrap']['n'], fz['bootstrap']['seed'])
