"""LOMO split integrity, bootstrap, decision, model sets, mechanism OLS, freeze check (plan tests 5-7)."""
from pathlib import Path
import subprocess

import numpy as np
import pytest

from experiments.p3_pass_robustness.extract import DEV_MATCH
from experiments.p3b_moments import posthoc as PH
from experiments.p3b_moments.features import RTON_FEATURES
from experiments.p5_pressing import evaluate as V
from experiments.p5_pressing import freeze as F
from experiments.p5_pressing import mechanism as Mx
from experiments.p5_pressing.pressure import P_FEATURES, defensive_hull, hull_area, pressure_at
from experiments.p5_pressing.run import EVAL_MATCHES
from experiments.p5_pressing.trajectory import D_FEATURES


def test_lomo_each_eval_match_held_out_once_and_dev_match_never_used():
    mids = np.array([DEV_MATCH] * 5 + [m for m in EVAL_MATCHES for _ in range(3)])
    splits = V.lomo_splits(mids, EVAL_MATCHES)
    assert [h for h, _, _ in splits] == list(EVAL_MATCHES)
    test_total = np.zeros(len(mids), dtype=int)
    for held, tr, te in splits:
        assert not (tr & te).any()
        assert set(mids[te]) == {held} and held not in set(mids[tr])
        assert not (tr | te)[mids == DEV_MATCH].any()
        test_total += te
    assert (test_total[mids != DEV_MATCH] == 1).all()
    assert DEV_MATCH not in EVAL_MATCHES and len(EVAL_MATCHES) == 9


def test_bootstrap_deterministic_weighted_and_degenerate():
    d, n = [-0.01, 0.002, -0.004], [100, 300, 200]
    a, b = V.bootstrap_ci(d, n), V.bootstrap_ci(d, n)
    assert a == b and a['n_boot'] == 2000 and a['seed'] == 20261213
    assert a['estimate'] == pytest.approx((-1 + 0.6 - 0.8) / 600)
    flat = V.bootstrap_ci([-0.003] * 4, [10, 20, 30, 40])
    assert flat['lo'] == pytest.approx(-0.003) and flat['hi'] == pytest.approx(-0.003)


def test_decision_requires_whole_interval_below_zero():
    assert V.decision({'lo': -0.02, 'hi': -1e-9}) == 'shrinkage adds value'
    assert V.decision({'lo': -0.02, 'hi': 0.0}) == 'no evidence that shrinkage adds value'
    assert V.decision({'lo': -0.02, 'hi': 0.01}) == 'no evidence that shrinkage adds value'


def test_model_sets_are_nested_as_registered():
    m = V.MODELS
    assert set(PH.MODELS['B1p']) | set(RTON_FEATURES) == set(m['S'])
    assert set(m['SP']) == set(m['S']) | set(P_FEATURES)
    assert set(m['SPD']) - set(m['SP']) == set(D_FEATURES) and len(D_FEATURES) == 3
    assert set(m['PD']) == set(P_FEATURES) | set(D_FEATURES)
    assert not set(D_FEATURES) & set(m['SP'])
    for feats in m.values():
        assert len(feats) == len(set(feats))


def test_ols_recovers_slopes_and_clustered_bootstrap_is_deterministic():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(600, 2))
    y = 0.5 - 1.5 * X[:, 0] + 0.25 * X[:, 1] + rng.normal(0, 0.1, 600)
    c = np.repeat(np.arange(6), 100).astype(str)
    coef = Mx.ols(X, y)
    assert coef == pytest.approx([0.5, -1.5, 0.25], abs=0.03)
    b1, b2 = Mx.clustered_bootstrap(X, y, c, n_boot=50), Mx.clustered_bootstrap(X, y, c, n_boot=50)
    assert np.array_equal(b1, b2) and b1.shape == (50, 3)
    assert (b1[:, 1] < 0).all()


def test_mechanism_reading():
    assert Mx.reading({'ci': {'a': [-0.3, -0.01]}}, 'a').startswith('pressure is associated with a subsequent drop')
    assert Mx.reading({'ci': {'a': [-0.3, 0.01]}}, 'a') == 'no clear association'


def test_hull_area_and_goalkeeper_rule():
    assert hull_area(np.array([[0, 0], [2, 0], [2, 2], [0, 2], [1, 1]])) == pytest.approx(4.0)
    assert hull_area(np.array([[0, 0], [1, 1]])) == 0.0
    from experiments.p3b_moments.tests import synth
    snap = __import__('experiments.p3b_moments.features', fromlist=['snapshot']).snapshot(synth.match(), 0)
    # away players at t=0: (60,34), (38,36), (50,45), (95,34); goalkeeper (largest attacking x) = (95,34)
    expected = hull_area(np.array([[60, 34], [38, 36], [50, 45]]))
    assert defensive_hull(snap, 'home:0', 'left_to_right') == pytest.approx(expected, rel=1e-5)


def test_closing_speed_sign():
    from experiments.p3b_moments.tests import synth
    from experiments.p3_pass_robustness.extract import Tracking
    trk = synth.match(n=10)
    vel = np.zeros_like(trk.vel)
    xy = trk.xy.copy()
    xy[0, trk.column('away:1')] = xy[0, trk.column('home:0')] + [3.0, 0.0]
    vel[0, trk.column('away:1')] = [-2.0, 0.0]                  # running at the carrier
    snap = Tracking(**{**{k: getattr(trk, k) for k in trk.__dataclass_fields__},
                       'xy': xy[:1], 'valid': trk.valid[:1], 'vel': vel[:1], 'vel_valid': trk.vel_valid[:1],
                       't': trk.t[:1], 'period': trk.period[:1]})
    p = pressure_at(snap, 'home:0')
    assert p['nearest_def_m'] == pytest.approx(3.0, abs=1e-4)
    assert p['nearest_def_closing_mps'] == pytest.approx(2.0, abs=1e-5)
    assert p['closing_5m_mean_mps'] == pytest.approx(2.0, abs=1e-5) and p['opp_within_5m'] == 1.0


def _git(repo, *args):
    subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)


def test_freeze_check_refuses_untracked_and_modified(tmp_path: Path):
    repo = tmp_path
    _git(repo, 'init', '-q')
    _git(repo, 'config', 'user.email', 't@example.invalid')
    _git(repo, 'config', 'user.name', 't')
    plan = repo / 'plan.md'
    plan.write_text('plan\n', encoding='utf-8')
    with pytest.raises(F.NotFrozen):
        F.check([plan], repo)
    _git(repo, 'add', 'plan.md')
    _git(repo, 'commit', '-q', '-m', 'plan')
    sha = F.check([plan], repo)['plan.md']
    assert len(sha) == 40
    plan.write_text('plan, edited after the fact\n', encoding='utf-8')
    with pytest.raises(F.NotFrozen):
        F.check([plan], repo)


def test_freeze_check_passes_on_this_repository():
    shas = F.check()
    assert set(shas) == {'p5_plan.md', 'p3b_frozen_config.json'}
