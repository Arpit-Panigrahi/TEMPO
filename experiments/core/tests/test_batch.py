"""Batch runner: queue validation, a full registered run, resume after a simulated kill, status file."""
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from experiments.core.batch import queue as Q
from experiments.core.batch.state import State
from experiments.core.config import DEV_MATCH, EVAL_MATCHES, REPO_ROOT

MATCHES = list(EVAL_MATCHES[:3])


def _git(repo, *args):
    subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def setup(tmp_path: Path):
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    _git(repo, 'config', 'user.email', 't@t')
    _git(repo, 'config', 'user.name', 't')
    pkg = repo / 'toypkg'
    pkg.mkdir()
    (pkg / '__init__.py').write_text('from experiments.core.tests.toy_module import ToyModule, build  # noqa: F401\n',
                                     encoding='utf-8')
    (pkg / 'plan.md').write_text('plan', encoding='utf-8')
    (pkg / 'config.json').write_text('{}', encoding='utf-8')
    params = {'repo': str(repo), 'freeze': ['toypkg/plan.md', 'toypkg/config.json'],
              'report_path': str(tmp_path / 'report.json')}
    (pkg / 'registration.json').write_text(json.dumps({'name': 'toy', 'freeze': params['freeze'],
                                                       'approved_params': params,
                                                       'matches': MATCHES}), encoding='utf-8')
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-q', '-m', 'freeze')
    q = {'name': 'toyq', 'mode': 'registered', 'workers': 1, 'matches': MATCHES,
         'modules': [{'module': 'toypkg', 'params': params}]}
    qpath = tmp_path / 'queue.yaml'
    qpath.write_text(json.dumps(q), encoding='utf-8')
    env = dict(os.environ, TEMPO_CORE_CACHE_DIR=str(tmp_path / 'core'), TOY_CALL_LOG=str(tmp_path / 'calls.log'),
               TEMPO_RTON_LOCK=str(tmp_path / 'host.lock'),
               PYTHONPATH=os.pathsep.join([str(repo), str(REPO_ROOT), os.environ.get('PYTHONPATH', '')]))
    return tmp_path, qpath, env, repo


def run(tmp_path, qpath, env, *extra, **env_extra):
    e = dict(env, **env_extra)
    cmd = [sys.executable, '-B', '-X', 'utf8', '-m', 'experiments.core.batch', '--queue', str(qpath),
           '--state-dir', str(tmp_path / 'state'), '--status', str(tmp_path / 'batch_status.md'), *extra]
    return subprocess.run(cmd, cwd=str(REPO_ROOT), env=e, capture_output=True, text=True, timeout=600)


def calls(tmp_path) -> Counter:
    p = tmp_path / 'calls.log'
    return Counter(p.read_text(encoding='utf-8').splitlines()) if p.exists() else Counter()


def test_full_registered_run_and_status(setup):
    tmp_path, qpath, env, _ = setup
    r = run(tmp_path, qpath, env)
    assert r.returncode == 0, r.stdout + r.stderr
    rep = json.loads((tmp_path / 'report.json').read_text(encoding='utf-8'))
    assert sorted(rep) == sorted(MATCHES) and all(v['rows'] > 0 for v in rep.values())
    c = calls(tmp_path)
    assert c and max(c.values()) == 1                    # every option set computed exactly once
    status = (tmp_path / 'batch_status.md').read_text(encoding='utf-8')
    assert '**State:** finished' in status and '| `toy` | done | 3/3' not in status
    assert '| `toy` | done | done | done | done | done | done | done |' in status
    assert 'ETA' in status and 'Completed matches' in status
    # rerun: nothing recomputed, same report
    before = (tmp_path / 'report.json').read_text(encoding='utf-8')
    r2 = run(tmp_path, qpath, env)
    assert r2.returncode == 0 and calls(tmp_path) == c
    assert (tmp_path / 'report.json').read_text(encoding='utf-8') == before


def test_resume_after_kill_in_options_stage(setup, tmp_path_factory):
    tmp_path, qpath, env, _ = setup
    r = run(tmp_path, qpath, env, TOY_KILL_OPTIONS_AFTER='5')
    assert r.returncode != 0
    killed_calls = calls(tmp_path)
    assert sum(killed_calls.values()) == 5               # 5 sets computed and logged before the kill
    st = State(tmp_path / 'state')
    assert not st.done('toy', 'options') and st.count('toy', 'prepare') == 3
    r2 = run(tmp_path, qpath, env)
    assert r2.returncode == 0, r2.stdout + r2.stderr
    total = calls(tmp_path)
    # chunk size 2: the 5th set was computed but its chunk was not persisted -> at most one recomputation
    assert sum(1 for v in total.values() if v > 1) <= 1
    # identical to an uninterrupted run
    other = tmp_path_factory.mktemp('fresh')
    resumed = (tmp_path / 'report.json').read_text(encoding='utf-8')
    (tmp_path / 'report.json').unlink()               # same approved params (report path); fresh state and cache
    env2 = dict(env, TEMPO_CORE_CACHE_DIR=str(other / 'core'), TOY_CALL_LOG=str(other / 'calls.log'))
    assert run(other, qpath, env2).returncode == 0
    assert (tmp_path / 'report.json').read_text(encoding='utf-8') == resumed
    assert set(calls(other)) == set(total)


def test_resume_after_kill_in_features_stage(setup):
    tmp_path, qpath, env, _ = setup
    r = run(tmp_path, qpath, env, TOY_KILL_FEATURES_MATCH=MATCHES[1])
    assert r.returncode != 0
    st = State(tmp_path / 'state')
    assert st.done('toy', 'options') and st.done('toy', 'features', MATCHES[0])
    assert not st.done('toy', 'features', MATCHES[1])
    n_calls = sum(calls(tmp_path).values())
    log = (tmp_path / 'state' / 'logs' / 'toy.log').read_text(encoding='utf-8')
    assert log.count(f'features {MATCHES[0]}') == 1
    r2 = run(tmp_path, qpath, env)
    assert r2.returncode == 0, r2.stdout + r2.stderr
    log = (tmp_path / 'state' / 'logs' / 'toy.log').read_text(encoding='utf-8')
    assert log.count(f'features {MATCHES[0]}') == 1      # completed match not redone
    assert sum(calls(tmp_path).values()) == n_calls      # no option set recomputed


def test_plan_only_computes_nothing(setup):
    tmp_path, qpath, env, _ = setup
    r = run(tmp_path, qpath, env, '--plan-only')
    assert r.returncode == 0, r.stdout + r.stderr
    assert not calls(tmp_path)
    status = (tmp_path / 'batch_status.md').read_text(encoding='utf-8')
    assert 'planned' in status and '| **all** |' in status


def test_registered_run_refuses_unfrozen_module(setup):
    tmp_path, qpath, env, repo = setup
    (repo / 'toypkg' / 'plan.md').write_text('edited after freeze', encoding='utf-8')
    r = run(tmp_path, qpath, env)
    assert r.returncode != 0 and 'NotFrozen' in (r.stdout + r.stderr)
    assert not calls(tmp_path)


def test_freeze_change_between_runs_is_refused(setup):
    tmp_path, qpath, env, repo = setup
    assert run(tmp_path, qpath, env, '--plan-only').returncode == 0
    (repo / 'toypkg' / 'plan.md').write_text('amended', encoding='utf-8')
    _git(repo, 'commit', '-qam', 'amend')
    r = run(tmp_path, qpath, env)
    assert r.returncode != 0 and 'FreezeChanged' in (r.stdout + r.stderr)
    assert run(tmp_path, qpath, env, '--restart-module', 'toy').returncode == 0


def test_queue_validation():
    ok = Q.parse({'name': 'q1', 'modules': ['experiments.modules.p6_breakdowns']})
    assert ok.mode == 'registered' and ok.matches == EVAL_MATCHES and ok.workers >= 1
    assert Q.parse({'name': 'd', 'mode': 'dev', 'modules': ['m']}).matches == (DEV_MATCH,)
    for bad in ({'name': '../x', 'modules': ['m']}, {'name': 'q', 'modules': []},
                {'name': 'q', 'mode': 'live', 'modules': ['m']},
                {'name': 'q', 'matches': [DEV_MATCH], 'modules': ['m']},
                {'name': 'q', 'mode': 'dev', 'matches': [EVAL_MATCHES[0]], 'modules': ['m']},
                {'name': 'q', 'modules': ['m', 'm']}, {'name': 'q', 'modules': ['os; rm']},
                {'name': 'q', 'workers': 0, 'modules': ['m']}):
        with pytest.raises(Q.QueueError):
            Q.parse(bad)


def test_default_workers_is_physical_minus_two():
    from experiments.core import config as C
    assert C.default_workers() == max(1, C.physical_cores() - 2)
