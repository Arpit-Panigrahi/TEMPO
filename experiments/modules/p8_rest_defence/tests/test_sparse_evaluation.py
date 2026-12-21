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
def no_fit(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError('a model was fitted on the underpowered path')
    monkeypatch.setattr(Ev, 'make_model', refuse)
    monkeypatch.setattr(Ev, 'lomo_predict', refuse)
    monkeypatch.setattr(Ev, 'contrast', refuse)


def _underpowered(res):
    assert res['fitted'] is False and res['power']['verdict'] == Ev.UNDERPOWERED
    assert res['primary']['decision'] == V.NOT_ESTABLISHED == 'an increment was not established'
    assert res['primary']['power_verdict'] == 'underpowered' and 'no model was fitted' in res['primary']['note']
    assert not {'secondary', 'scores', 'rd_coefficients'} & set(res)


@pytest.mark.parametrize('case,turnover,danger', [
    ('no turnover', lambda m, i: 0, lambda m, i: 0),
    ('no danger', lambda m, i: i % 3 == 0, lambda m, i: 0),
    ('positives in one match', lambda m, i: i % 2 == 0, lambda m, i: m == EVAL_MATCHES[0]),
])
def test_rule_failure_returns_the_verdict_and_counts_with_no_fit(no_fit, case, turnover, danger):
    rows = _rows(turnover, danger, n=240)
    res = V.evaluate(rows, EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES, RULE)
    _underpowered(res)
    c = res['counts']
    assert c['turnover_then_danger']['n'] == 9 * 240
    assert c['danger_after_turnover']['n'] == c['turnover_5s']['positives']
    if case == 'positives in one match':                     # 120 episodes, but only 1 of 9 matches
        assert res['power']['danger_episodes'] == 120 and res['power']['matches_with_min_positives'] == 1
        assert res['power']['danger_episodes_per_match'][EVAL_MATCHES[0]] == 120


def test_a_fold_with_one_class_is_not_estimable_and_the_primary_falls_back():
    # every turnover is dangerous except in match 0: holding match 0 out leaves no negative to train on
    first = EVAL_MATCHES[0]
    rows = _rows(lambda m, i: i % 2 == 0, lambda m, i: m != first or i % 4 == 0)
    res = V.evaluate(rows, EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES, RULE)
    assert res['fitted'] is True and res['power']['verdict'] == 'adequately powered'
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
    assert 'Decision: an increment was not established' in text and 'No model was fitted' in text
    assert 'not estimable' in text and '**underpowered**' in text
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
