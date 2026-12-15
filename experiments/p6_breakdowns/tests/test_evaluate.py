"""LOMO split integrity, bootstrap, decision wording, model sets, mechanism, freeze check (plan tests 5-7)."""
from pathlib import Path
import subprocess

import numpy as np
import pytest

from experiments.p3_pass_robustness.extract import DEV_MATCH
from experiments.p6_breakdowns import evaluate as V
from experiments.p6_breakdowns import features as F
from experiments.p6_breakdowns import freeze as Fz
from experiments.p6_breakdowns import mechanism as Mx
from experiments.p6_breakdowns.run import EVAL_MATCHES


def test_lomo_each_eval_match_held_out_once_and_dev_match_never_used():
    mids = np.array([DEV_MATCH] * 5 + [m for m in EVAL_MATCHES for _ in range(3)])
    splits = V.lomo_splits(mids, EVAL_MATCHES)
    assert [h for h, _, _ in splits] == list(EVAL_MATCHES)
    total = np.zeros(len(mids), dtype=int)
    for held, tr, te in splits:
        assert not (tr & te).any()
        assert set(mids[te]) == {held} and held not in set(mids[tr])
        assert not (tr | te)[mids == DEV_MATCH].any()
        total += te
    assert (total[mids != DEV_MATCH] == 1).all()
    assert DEV_MATCH not in EVAL_MATCHES and len(EVAL_MATCHES) == 9


def test_lomo_predict_never_sees_the_held_out_labels():
    rng = np.random.default_rng(0)
    mids = np.repeat(np.array(EVAL_MATCHES), 40)
    t = {f: rng.normal(size=len(mids)) for f in V.MODELS['B']}
    t['match_id'] = mids
    t['y'] = (rng.random(len(mids)) < 0.3).astype(int)
    p1 = V.V.lomo_predict(t, V.MODELS['B'], 'y', EVAL_MATCHES)
    t2 = dict(t)
    t2['y'] = t['y'].copy()
    t2['y'][mids == EVAL_MATCHES[0]] = 1 - t2['y'][mids == EVAL_MATCHES[0]]
    p2 = V.V.lomo_predict(t2, V.MODELS['B'], 'y', EVAL_MATCHES)
    sel = mids == EVAL_MATCHES[0]
    assert np.array_equal(p1[sel], p2[sel]) and not np.array_equal(p1[~sel], p2[~sel])


def test_bootstrap_deterministic_weighted_and_degenerate():
    d, n = [-0.01, 0.002, -0.004], [100, 300, 200]
    a, b = V.bootstrap_ci(d, n), V.bootstrap_ci(d, n)
    assert a == b and a['n_boot'] == 2000 and a['seed'] == 20261213
    assert a['estimate'] == pytest.approx((-1 + 0.6 - 0.8) / 600)
    flat = V.bootstrap_ci([-0.003] * 4, [10, 20, 30, 40])
    assert flat['lo'] == pytest.approx(-0.003) and flat['hi'] == pytest.approx(-0.003)


def test_decision_wording_is_exact_and_requires_whole_interval_below_zero():
    assert V.decision({'lo': -0.02, 'hi': -1e-9}) == 'the defensive-structure features add value under this design'
    assert V.decision({'lo': -0.02, 'hi': 0.0}) == 'an increment was not established'
    assert V.decision({'lo': -0.02, 'hi': 0.01}) == 'an increment was not established'
    assert V.decision({'lo': -0.02, 'hi': -0.01}, 'adds value under this design') == 'adds value under this design'


def test_model_sets_are_as_registered():
    m = V.MODELS
    assert len(F.B_FEATURES) == 12 and len(F.D_FEATURES) == 18 and len(F.R_FEATURES) == 14
    assert m['BD'] == F.B_FEATURES + F.D_FEATURES and m['BDR'] == m['BD'] + F.R_FEATURES
    assert set(m['BDs']) == set(F.B_FEATURES) | set(F.D_STATIC)
    assert set(m['BR']) - set(m['BRs']) == set(F.R_DELTA) and set(m['BRs']) - set(m['B']) == set(F.R_STATIC)
    for feats in m.values():
        assert len(feats) == len(set(feats))


def test_mechanism_ols_recovers_the_entry_effect_and_bootstrap_is_deterministic():
    rng = np.random.default_rng(0)
    rows = []
    for k, mid in enumerate(EVAL_MATCHES):
        for i in range(120):
            entry = int(rng.random() < 0.3)
            third = ('defensive', 'middle', 'attacking')[i % 3]
            base = {'defensive': 0.0, 'middle': 0.5, 'attacking': 1.0}[third]
            rows.append({'match_id': mid, 'third': third, 'entry': entry,
                         **{f: base + 0.8 * entry + rng.normal(0, 0.3) for f in Mx.RESPONSES}})
    a, b = Mx.fit(rows, EVAL_MATCHES), Mx.fit(rows, EVAL_MATCHES)
    assert a == b
    for f in Mx.RESPONSES:
        assert a['coef'][f] == pytest.approx(0.8, abs=0.06) and a['ci'][f][0] > 0
    assert all(v.startswith('before box entries the') for v in a['reading'].values())


def test_pseudo_lags_per_match_third_with_fallback():
    units = [{'match_id': 'a', 'third': 'middle', 'box_entry_10s': 1, 'entry_after_s': 2.0},
             {'match_id': 'a', 'third': 'middle', 'box_entry_10s': 1, 'entry_after_s': 4.0},
             {'match_id': 'b', 'third': 'middle', 'box_entry_10s': 1, 'entry_after_s': 9.0},
             {'match_id': 'b', 'third': 'attacking', 'box_entry_10s': 0, 'entry_after_s': None}]
    lags = Mx.pseudo_lags(units)
    assert lags[('a', 'middle')] == 3.0 and lags[('b', 'middle')] == 9.0 and lags[('*', 'middle')] == 4.0
    assert ('b', 'attacking') not in lags and ('*', 'attacking') not in lags


def _git(repo, *args):
    subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)


def test_freeze_check_refuses_untracked_or_modified(tmp_path: Path):
    _git(tmp_path, 'init', '-q')
    _git(tmp_path, 'config', 'user.email', 't@t')
    _git(tmp_path, 'config', 'user.name', 't')
    files = [tmp_path / n for n in ('p6_plan.md', 'p6_frozen_config.json', 'p3b_frozen_config.json')]
    for f in files:
        f.write_text('x', encoding='utf-8')
    with pytest.raises(Fz.NotFrozen):
        Fz.check(files, tmp_path)
    _git(tmp_path, 'add', '.')
    _git(tmp_path, 'commit', '-q', '-m', 'freeze')
    assert set(Fz.check(files, tmp_path)) == {f.name for f in files}
    files[1].write_text('changed', encoding='utf-8')
    with pytest.raises(Fz.NotFrozen):
        Fz.check(files, tmp_path)


def test_run_requires_all_three_frozen_files():
    assert [p.name for p in Fz.REQUIRED] == ['p6_plan.md', 'p6_frozen_config.json', 'p3b_frozen_config.json']
