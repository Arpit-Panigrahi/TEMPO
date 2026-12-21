"""Leakage harness (catches injected leaks), dev-mode outcome guard, freeze check."""
from pathlib import Path
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from experiments.core import moments as Mo
from experiments.core import possession as Po
from experiments.core.config import DEV_MATCH, EVAL_MATCHES
from experiments.core.features import baseline as Bb
from experiments.core.guards import devmode as Dm
from experiments.core.guards import freeze as Fz
from experiments.core.guards import leakage as Lk
from experiments.core.outcomes import events as Ev
from experiments.core.outcomes.labels import OutcomeSpec, join
from experiments.p6_breakdowns.tests import synth6

CFG = Po.PossessionConfig(dwell_s=0.32, tie_margin_m=0.5)


@pytest.fixture(scope='module')
def base():
    trk = synth6.match()
    st = synth6.status(trk)
    p = Mo.prepare(trk, st, CFG, Mo.MomentSpec(), 0, 400)
    return trk, st, [m for m in p['sampled'] if m.idx in (100, 350, 725)]


def clean(trk, st, m):
    return Bb.baseline(trk, m)


def leaky(trk, st, m):            # reads row t + 5
    return {'ball_x_next': float(trk.xy[m.idx + 5, -1, 0])}


def leaky_possession(trk, st, m):  # commits possession with a look-ahead
    from experiments.core import tracking as Tr
    raw = Po.raw_states(trk, Tr.in_play(trk, st), CFG)
    return {'state': int(Po.commit(np.roll(raw, -1), trk.t, trk.period, 0.32)[m.idx])}


def test_harness_passes_clean_blocks_and_catches_injected_leaks(base):
    trk, st, ms = base
    assert Lk.check_future_mutation(trk, st, ms, clean)['mutations'] == 6
    for fn in (leaky, leaky_possession):
        with pytest.raises(Lk.LeakageError):
            Lk.check_future_mutation(trk, st, ms, fn)


def test_event_mutation_harness(base):
    trk, st, ms = base
    evs = synth6.events(0)
    assert Lk.check_event_mutation(trk, st, ms, clean, evs) == {'moments': 3, 'takes_events': False}

    def ignores(trk, st, m, events=()):
        return Bb.baseline(trk, m)

    def uses(trk, st, m, events=()):
        return {'n_shots': float(sum('SHOT' in str(e['kind']).upper() for e in events))}
    assert Lk.check_event_mutation(trk, st, ms, ignores, evs)['takes_events'] is True
    with pytest.raises(Lk.LeakageError):
        Lk.check_event_mutation(trk, st, ms, uses, evs)


def test_bitwise_equal_semantics():
    assert Lk.bitwise_equal({'a': 1.0, 'b': [np.nan, 2]}, {'a': 1.0, 'b': [float('nan'), 2]})
    assert not Lk.bitwise_equal(0.0, -0.0) and not Lk.bitwise_equal(1.0, 1.0 + 1e-16 * 3)
    assert not Lk.bitwise_equal({'a': 1.0}, {'a': 1}) and not Lk.bitwise_equal(True, 1)
    assert not Lk.bitwise_equal(np.zeros(3, np.float32), np.zeros(3, np.float64))
    assert Lk.first_difference({'x': {'y': 1.0}}, {'x': {'y': 2.0}}).startswith('.x.y')


def test_dev_mode_allows_outcomes_only_on_the_development_match(base):
    trk, st, ms = base
    from experiments.core import tracking as Tr
    ip, states = Tr.in_play(trk, st), Po.possession(trk, Tr.in_play(trk, st), CFG)
    spec = OutcomeSpec(shot_h=None)
    dev = Dm.dev_access('test')
    t_dev = synth6.with_arrays(trk, match_id=DEV_MATCH)
    lab, info = join(t_dev, [], ip, states, dev, spec)
    assert lab == {} and 'accounting' in info
    for mid in EVAL_MATCHES:
        with pytest.raises(Dm.OutcomeAccessError, match='dev mode allows only'):
            join(synth6.with_arrays(trk, match_id=mid), [], ip, states, dev, spec)
    with pytest.raises(Dm.OutcomeAccessError):
        join(t_dev, [], ip, states, None, spec)
    forged = Dm.OutcomeAccess(mode='registered', module='x', token='0' * 32)
    with pytest.raises(Dm.OutcomeAccessError, match='not issued'):
        Dm.require(forged, EVAL_MATCHES[0])
    with pytest.raises(Dm.OutcomeAccessError):
        Ev.load_events(EVAL_MATCHES[0], dev)
    with pytest.raises(Dm.OutcomeAccessError):
        Ev.load_passes(EVAL_MATCHES[0], dev)
    with pytest.raises(Dm.OutcomeAccessError):
        Dm.require(dev, 'some_other_match')


def _git(repo, *args):
    subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path):
    _git(tmp_path, 'init', '-q')
    _git(tmp_path, 'config', 'user.email', 't@t')
    _git(tmp_path, 'config', 'user.name', 't')
    (tmp_path / 'mod').mkdir()
    for f in ('plan.md', 'config.json', 'mod/plan.md', 'mod/config.json', 'mod/features.py'):
        (tmp_path / f).write_text('x', encoding='utf-8')
    return tmp_path


def test_freeze_check_and_registered_access(repo):
    paths = [repo / 'plan.md', repo / 'config.json', repo / 'mod/plan.md', repo / 'mod/config.json']
    module = SimpleNamespace(name='m', freeze_paths=paths, repo=repo, code_dir=repo / 'mod')
    from .regfix import injected
    reg = injected('m', repo, paths, repo / 'mod', EVAL_MATCHES[:1])
    fake = SimpleNamespace(name='m', freeze_paths=paths, repo=repo, matches=tuple(sorted(EVAL_MATCHES[:1])),
                           recheck=lambda: Fz.check_module(paths, repo / 'mod', repo))
    with pytest.raises(Fz.NotFrozen):
        Fz.check(paths, repo)
    with pytest.raises(Fz.NotFrozen):
        Dm._registered_access(module, EVAL_MATCHES)                  # no preflight registration
    with pytest.raises(Fz.NotFrozen):
        Dm._registered_access(module, EVAL_MATCHES, reg)             # not committed
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-q', '-m', 'freeze')
    got = Fz.check_module(paths, repo / 'mod', repo)
    assert set(got) == {'plan.md', 'config.json', 'mod/plan.md', 'mod/config.json', '<code> mod'}
    with pytest.raises(Fz.NotFrozen):
        Dm._registered_access(module, EVAL_MATCHES[:1], fake)        # caller-built object: refused
    with pytest.raises(Fz.NotFrozen):
        Dm._registered_access(module, EVAL_MATCHES[:1], reg)         # preflight record predates the commit
    reg = injected('m', repo, paths, repo / 'mod', EVAL_MATCHES[:1], got)
    with pytest.raises(Fz.NotFrozen):
        Dm._registered_access(module, EVAL_MATCHES[:2], reg)         # not the registered cohort
    acc = Dm._registered_access(module, EVAL_MATCHES[:1], reg)
    with pytest.raises(Dm.OutcomeAccessError):
        Dm.require(acc, EVAL_MATCHES[1])
    for mid in EVAL_MATCHES[:1]:
        Dm.require(acc, mid)
    (repo / 'config.json').write_text('changed', encoding='utf-8')
    with pytest.raises(Fz.NotFrozen):
        Fz.check(paths, repo)
    _git(repo, 'checkout', '--', 'config.json')
    (repo / 'mod' / 'extra.py').write_text('x', encoding='utf-8')
    with pytest.raises(Fz.NotFrozen, match='added'):
        Fz.code_clean(repo / 'mod', repo)
    (repo / 'mod' / 'extra.py').unlink()
    (repo / 'mod' / 'features.py').write_text('edited', encoding='utf-8')
    with pytest.raises(Fz.NotFrozen, match='modified'):
        Fz.code_clean(repo / 'mod', repo)
