import inspect
from dataclasses import replace
from types import SimpleNamespace

import pytest

from experiments.core.config import DEV_MATCH, EVAL_MATCHES
from experiments.core.guards import devmode as guard, freeze
from experiments.core.outcomes import events, labels, windows
from experiments.core.tests.test_guards import repo, _git
from experiments.core.tests.test_outcomes_evaluation import track, moment, OUT_BOX


def test_each_public_outcome_function_denies_before_computation():
    public = {name for module in (events, labels, windows)
              for name, fn in inspect.getmembers(module, inspect.isfunction)
              if fn.__module__ == module.__name__ and not name.startswith('_')}
    access = guard.dev_access()
    mid = EVAL_MATCHES[0]
    calls = {'load_events': lambda: events.load_events(mid, access),
             'load_passes': lambda: events.load_passes(mid, access),
             'join': lambda: labels.join(SimpleNamespace(match_id=mid), [], None, None, access),
             'join_at': lambda: labels.join_at(SimpleNamespace(match_id=mid), [], None, None, access)}
    assert public == set(calls)
    for call in calls.values():
        with pytest.raises(guard.OutcomeAccessError):
            call()


def test_join_rejects_foreign_moment():
    trk = replace(track([0., 1.], [OUT_BOX, OUT_BOX]), match_id=DEV_MATCH)
    with pytest.raises(guard.OutcomeAccessError, match='other matches'):
        labels.join(trk, [moment(trk)], None, None, guard.dev_access())


@pytest.mark.parametrize('paths', [None, [], ['plan.md', 'config.json'], ['plan.md'], ['config.json'], ['../plan.md'], ['missing.md'],
                                  ['plan.md', 'config.json', 'config.json']])
def test_registration_fails_closed(repo, paths):
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-qm', 'freeze')
    with pytest.raises(freeze.NotFrozen):
        guard._registered_access(SimpleNamespace(name='test', freeze_paths=paths, repo=repo, code_dir=repo / 'mod'),
                                 EVAL_MATCHES)


def test_direct_blob_comparison_and_tree_membership(repo):
    (repo / '.gitignore').write_text('ignored.py\n')
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-qm', 'freeze')
    _git(repo, 'update-index', '--skip-worktree', 'plan.md')
    (repo / 'plan.md').write_text('edited')
    with pytest.raises(freeze.NotFrozen, match='modified'):
        freeze.check([repo / 'plan.md'], repo)
    ignored = repo / 'mod/ignored.py'
    ignored.touch()
    with pytest.raises(freeze.NotFrozen, match='added'):
        freeze.code_clean(repo / 'mod', repo)
    ignored.unlink()
    (repo / 'mod/features.py').unlink()
    with pytest.raises(freeze.NotFrozen, match='removed'):
        freeze.code_clean(repo / 'mod', repo)
