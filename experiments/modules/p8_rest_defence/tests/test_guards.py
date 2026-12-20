"""Freeze paths, registered access, decision wording, the minimum-events rule and an end-to-end evaluate."""
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pytest

from experiments.core import evaluation as Ev
from experiments.core.config import DEV_MATCH, EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES, RESULTS_DIR
from experiments.core.guards import devmode as Dm
from experiments.core.guards import freeze as Fz

from .. import evaluate as V
from .. import paths as P
from ..module import P8Module

RULE = P.frozen()['min_events']


def test_freeze_paths_cover_the_registered_plan_configs_and_code():
    names = [p.relative_to(RESULTS_DIR.parent).as_posix() for p in P8Module.freeze_paths]
    assert names == ['results/p8_plan.md', 'results/p8_frozen_config.json', 'results/p3b_frozen_config.json',
                     'experiments/modules/p8_rest_defence/plan.md', 'experiments/modules/p8_rest_defence/config.json']
    assert P8Module.code_dir == P.MODULE_DIR
    assert Fz.check(P8Module.freeze_paths)                                   # committed and unchanged at HEAD


def _git(repo, *args):
    subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)


def test_registered_access_is_refused_unless_frozen(tmp_path: Path):
    """The core runner-only issuance (as the core's own tests call it) on a copy of P8's manifest."""
    from types import SimpleNamespace
    repo = tmp_path
    _git(repo, 'init', '-q')
    _git(repo, 'config', 'user.email', 't@t')
    _git(repo, 'config', 'user.name', 't')
    rels = [p.relative_to(RESULTS_DIR.parent) for p in P8Module.freeze_paths]
    for r in rels:
        (repo / r).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(RESULTS_DIR.parent / r, repo / r)
    code = repo / 'experiments/modules/p8_rest_defence'
    (code / 'features.py').write_text('x', encoding='utf-8')
    paths = [repo / r for r in rels]
    mod = SimpleNamespace(name='p8_rest_defence', freeze_paths=paths, repo=repo, code_dir=code)
    with pytest.raises(Fz.NotFrozen):
        Dm._registered_access(mod, EVAL_MATCHES)
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-q', '-m', 'freeze')
    got = Fz.check_module(paths, code, repo)
    assert {'results/p8_plan.md', 'results/p8_frozen_config.json'} <= set(got)
    acc = Dm._registered_access(mod, EVAL_MATCHES)
    for mid in EVAL_MATCHES:
        Dm.require(acc, mid)
    with pytest.raises(Dm.OutcomeAccessError):
        Dm.require(acc, DEV_MATCH + '_x')
    (repo / 'results/p8_frozen_config.json').write_text('{}', encoding='utf-8')
    with pytest.raises(Fz.NotFrozen):
        Dm._registered_access(mod, EVAL_MATCHES)
    _git(repo, 'checkout', '--', 'results/p8_frozen_config.json')
    (code / 'outcomes.py').write_text('x', encoding='utf-8')
    with pytest.raises(Fz.NotFrozen):
        Dm._registered_access(mod, EVAL_MATCHES)
    no_plan = SimpleNamespace(name='p8_rest_defence', freeze_paths=paths[:3], repo=repo, code_dir=code)
    with pytest.raises(Fz.NotFrozen):
        Dm._registered_access(no_plan, EVAL_MATCHES)                     # module plan and config are required


def test_dev_access_never_reaches_an_evaluation_match():
    dev = Dm.dev_access('p8')
    Dm.require(dev, DEV_MATCH)
    for mid in EVAL_MATCHES:
        with pytest.raises(Dm.OutcomeAccessError, match='dev mode allows only'):
            Dm.require(dev, mid)
    with pytest.raises(Dm.OutcomeAccessError):
        P8Module.evaluate(P8Module.__new__(P8Module), {EVAL_MATCHES[0]: {'rows': [], 'labels': {}}}, dev)


def test_decision_wording_and_the_minimum_events_rule():
    assert V.SUPPORTED == P.frozen()['supported_wording']
    below, cross = {'lo': -0.02, 'hi': -1e-9, 'estimate': -0.01}, {'lo': -0.02, 'hi': 0.0, 'estimate': -0.01}
    assert Ev.decision(below, V.SUPPORTED) == 'the rest-defence features add value under this design'
    assert Ev.decision(cross, V.SUPPORTED) == 'an increment was not established'
    ok = {'verdict': 'adequately powered'}
    weak = {'verdict': 'underpowered'}
    c = {'ci': below, 'decision': Ev.decision(below, V.SUPPORTED)}
    assert V.primary_decision(c, ok)['decision'] == V.SUPPORTED
    got = V.primary_decision(c, weak)
    assert got['decision'] == 'an increment was not established' and got['power_verdict'] == 'underpowered'


def _power_table(eps_per_match, pos_per_ep=2):
    mids, ep, y = [], [], []
    for i, (m, n) in enumerate(zip(EVAL_MATCHES, eps_per_match)):
        for e in range(n):
            for _ in range(pos_per_ep):
                mids.append(m)
                ep.append(f'{m}|{e}')
                y.append(1)
        mids += [m] * 5
        ep += [f'{m}|neg{j}' for j in range(5)]
        y += [0] * 5
    return {'match_id': np.array(mids), 'episode': np.array(ep, dtype=object), 'y': np.array(y)}


def test_power_rule_counts_distinct_episodes_and_matches():
    assert RULE == {'distinct_danger_episodes': 100, 'matches_with_min_positives': 6, 'min_positive_moments_per_match': 5}
    t = _power_table([12] * 9)                                     # 108 episodes, 24 positives per match
    assert V.power(t, 'y', EVAL_MATCHES, RULE)['verdict'] == 'adequately powered'
    t = _power_table([11] * 9, pos_per_ep=5)                       # 99 episodes, many moments: still underpowered
    assert V.power(t, 'y', EVAL_MATCHES, RULE)['verdict'] == 'underpowered'
    t = _power_table([50, 50, 2, 2, 2, 2, 0, 0, 0])                # 108 episodes but only 2 matches with >= 5 positives
    p = V.power(t, 'y', EVAL_MATCHES, RULE)
    assert p['danger_episodes'] == 108 and p['matches_with_min_positives'] == 2 and p['verdict'] == 'underpowered'


def _synthetic_rows(seed=0, n=300):
    """Random feature rows on the nine evaluation match ids (no real data); danger rises with rd_n_behind < 3."""
    rng = np.random.default_rng(seed)
    rows = []
    for m in EVAL_MATCHES:
        for i in range(n):
            f = {k: float(rng.normal()) for k in V.ALL_FEATURES}
            f['rd_n_behind'] = float(rng.integers(0, 8))
            to = int(rng.random() < 0.3)
            d = int(to and rng.random() < (0.5 if f['rd_n_behind'] < 3 else 0.05))
            ep = f'{m}|{i // 3}' if to else None
            rows.append({'match_id': m, 'key': f'{m}|{i}', 'third': 'middle', **f,
                         'turnover_5s': to, 'danger_after_turnover': d if to else None, 'turnover_then_danger': d,
                         'episode': ep, 'post_opp_n_safe': float(rng.integers(0, 6)) if to else None,
                         'post_opp_n_safe_fwd': float(rng.integers(0, 3)) if to else None})
    return rows


def test_evaluate_end_to_end_on_synthetic_rows(tmp_path, monkeypatch):
    rows = _synthetic_rows()
    res = V.evaluate(rows, EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES, RULE)
    assert res['primary']['a'] == 'B+RD' and res['primary']['b'] == 'B'
    assert res['primary']['decision'] in (V.SUPPORTED, V.NOT_ESTABLISHED)
    assert res['secondary']['decision'].startswith('descriptive (not a decision)')
    assert res['turnover_then_danger:B+RD_vs_B']['decision'].startswith('descriptive')
    assert len(res['primary']['per_match']) == 9 and res['counts']['danger_after_turnover']['n'] < res['counts']['turnover_then_danger']['n']
    assert res['primary']['ci']['hi'] < 0                     # the planted RD signal is found
    ex = V.exploratory(rows, EVAL_MATCHES, P.frozen()['exploratory']['bins'])
    assert ex['label'].startswith('EXPLORATORY') and [b['bin'] for b in ex['by_bin']] == ['0', '1', '2', '3', '>=4']
    assert ex['spearman_ci'] is not None
    from .. import report
    monkeypatch.setattr(P, 'REPORT_PATH', tmp_path / 'p8_experiment.md')
    payload = {'matches': list(EVAL_MATCHES), 'result': {**res, 'exploratory': ex}, 'counts': {}}
    text = Path(report.write(payload)).read_text(encoding='utf-8')
    assert 'Decision:' in text and 'EXPLORATORY' in text


def test_evaluation_refuses_the_development_match():
    rows = _synthetic_rows(n=30)
    with pytest.raises(Ev.DevMatchInEvaluation):
        V.evaluate(rows, (DEV_MATCH,) + EVAL_MATCHES[1:], IDSSE_MATCHES, METRICA_MATCHES, RULE)


def test_report_only_for_a_registered_nine_match_run():
    mod = P8Module.__new__(P8Module)
    assert mod.report({'matches': [DEV_MATCH]}) is None
    assert mod.report({'matches': list(EVAL_MATCHES[:8])}) is None
    assert mod.option_demand(DEV_MATCH, {}) == []
