"""CV split integrity, metrics and the match-level bootstrap."""
import numpy as np
import pytest

from experiments.p3_pass_robustness import cv

EVAL = [f'm{i}' for i in range(9)]


def _table(seed=0, per_match=60):
    rng = np.random.default_rng(seed)
    mids = np.repeat(['dev'] + EVAL, per_match)
    n = len(mids)
    d = rng.uniform(2, 40, n)
    lab = rng.integers(0, 3, n)
    logit = 2.5 - 0.06 * d + 0.8 * (lab == 0) - 0.8 * (lab == 2)
    y = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(int)
    return {'match_id': mids, 'y': y, 'distance_m': d, 'abs_angle_rad': rng.uniform(0, 3, n),
            'progress_m': rng.normal(0, 10, n), 'ppcf_logit': rng.normal(0, 1, n),
            'is_robust': (lab == 0).astype(float), 'is_fragile': (lab == 1).astype(float)}


def test_lomo_splits_are_disjoint_and_exclude_dev():
    t = _table()
    splits = cv.lomo_splits(t['match_id'], EVAL)
    assert [s[0] for s in splits] == EVAL
    covered = np.zeros(len(t['y']), dtype=bool)
    for held, tr, te in splits:
        assert not (tr & te).any()
        assert set(t['match_id'][te]) == {held}
        assert held not in set(t['match_id'][tr])
        assert 'dev' not in set(t['match_id'][tr]) | set(t['match_id'][te])
        assert set(t['match_id'][tr]) == set(EVAL) - {held}
        covered |= te
    assert set(t['match_id'][~covered]) == {'dev'}


def test_lomo_predictions_only_on_eval_rows():
    t = _table()
    p = cv.lomo_predict(t, 'R', EVAL)
    dev = t['match_id'] == 'dev'
    assert np.isnan(p[dev]).all() and np.isfinite(p[~dev]).all()
    assert ((p[~dev] > 0) & (p[~dev] < 1)).all()


def test_label_model_beats_baseline_when_label_carries_signal():
    t = _table(per_match=400)
    ev = t['match_id'] != 'dev'
    loss = {m: cv.per_pass_logloss(t['y'][ev], cv.lomo_predict(t, m, EVAL)[ev]).mean() for m in ('B1', 'R')}
    assert loss['R'] < loss['B1']


def test_bootstrap_degenerate_for_constant_deltas():
    ci = cv.bootstrap_ci([-0.01] * 9, [100] * 9)
    assert ci['lo'] == pytest.approx(-0.01) and ci['hi'] == pytest.approx(-0.01)
    assert cv.decision(ci) == 'adds value'


def test_bootstrap_is_seeded_and_weighted():
    d, n = [0.02, -0.03, 0.01, 0.0, -0.01, 0.04, -0.02, 0.0, 0.01], [50, 400, 80, 120, 90, 60, 300, 70, 100]
    a, b = cv.bootstrap_ci(d, n), cv.bootstrap_ci(d, n)
    assert a == b
    assert a['estimate'] == pytest.approx(sum(x * k for x, k in zip(d, n)) / sum(n))
    assert a['lo'] <= a['estimate'] <= a['hi']
    assert cv.bootstrap_ci(d, n, seed=1) != a


def test_decision_requires_whole_ci_below_zero():
    assert cv.decision({'lo': -0.02, 'hi': 0.001}) == 'no evidence of added value'
    assert cv.decision({'lo': -0.02, 'hi': -0.001}) == 'adds value'


def test_metrics_and_ece():
    y = np.array([0, 1, 1, 0, 1])
    p = np.array([0.1, 0.9, 0.8, 0.2, 0.7])
    m = cv.metrics(y, p)
    assert m['auc'] == 1.0 and 0 < m['log_loss'] < 0.4 and 0 <= m['ece'] <= 1
    assert cv.ece(np.array([1, 0]), np.array([0.5, 0.5])) == pytest.approx(0.0)
