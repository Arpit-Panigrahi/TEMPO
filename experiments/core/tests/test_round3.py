"""Codex round-3 regressions: each reproduces a reviewed exploit or gap and must fail closed."""
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from experiments.core import evaluation as E
from experiments.core.config import DEV_MATCH, EVAL_MATCHES, REPO_ROOT
from experiments.core.guards import devmode as guard
from experiments.core.guards.freeze import NotFrozen
from experiments.core.options import cache as Ca
from experiments.core.options.keys import InputChanged, OptionConfig
from experiments.core.outcomes import labels as L
from experiments.p6_breakdowns.tests import synth6

from .test_batch import _git, run  # noqa: F401
from .test_batch import setup  # noqa: F401  (fixture)


@pytest.fixture
def core(tmp_path, monkeypatch):
    monkeypatch.setenv('TEMPO_CORE_CACHE_DIR', str(tmp_path / 'core'))
    monkeypatch.setenv('TEMPO_RTON_LOCK', str(tmp_path / 'rton.lock'))
    return tmp_path


def _cfg(sha='a' * 64, backend='experiments.core.tests.toy_module:fake_options'):
    return OptionConfig(settings={'toy': 1}, backend=backend, input_checksum=lambda mid: sha)


# ------------------------------------------------------------- CRITICAL: test issuer ---
_EXPLOIT = r'''
import os, sys, types
os.environ["TEMPO_TEST_REGISTERED_ACCESS"] = "1"; os.environ["PYTEST_CURRENT_TEST"] = "x"
import pytest, _pytest.runner  # noqa: F401  (pytest imported outside a running test, env faked)
import numpy as np
from experiments.core.guards import devmode as g
from experiments.core.guards.freeze import NotFrozen
from experiments.core.outcomes import events as Ev, labels as L
from experiments.p6_breakdowns.tests import synth6
mid = sys.argv[1]
out = []
try:
    acc = g.registered_access_for_tests("m", [mid]); out.append("issued")
except g.OutcomeAccessError:
    acc = None; out.append("issuer_refused")
fake = types.SimpleNamespace(name="m", freeze_paths=[], repo=".", matches=(mid,), recheck=lambda: {"x": "y"})
try:
    g._registered_access(types.SimpleNamespace(name="m"), [mid], fake); out.append("forged")
except NotFrozen:
    out.append("forged_refused")
for loader in (Ev.load_passes, Ev.load_events, Ev._input_hashes):
    try:
        loader(mid, acc); out.append("loaded")
    except g.OutcomeAccessError:
        out.append("loader_refused")
real = synth6.with_arrays(synth6.match(), match_id=mid, provider="idsse")
try:
    L.join(real, [], None, None, acc, L.OutcomeSpec(box_entry_h=None, regain_h=5.0, shot_h=None)); out.append("joined")
except g.OutcomeAccessError:
    out.append("real_tracking_refused")
print(" ".join(out))
'''


def test_codex_exploit_cannot_authorise_a_real_evaluation_loader():
    r = subprocess.run([sys.executable, '-B', '-c', _EXPLOIT, EVAL_MATCHES[2]], cwd=str(REPO_ROOT), capture_output=True,
                       text=True, timeout=180, env=dict(os.environ, PYTHONPATH=str(REPO_ROOT)))
    got = r.stdout.split()
    assert got and got[0] in ('issued', 'issuer_refused'), r.stdout + r.stderr
    assert got[1:] == ['forged_refused'] + ['loader_refused'] * 3 + ['real_tracking_refused'], r.stdout + r.stderr


def test_inside_a_running_test_test_access_reaches_synthetic_data_only(monkeypatch):
    from experiments.core.outcomes import events as Ev
    monkeypatch.setenv(guard.TEST_ACCESS_ENV, '1')
    acc = guard.registered_access_for_tests('m', [EVAL_MATCHES[2]])
    for loader in (Ev.load_passes, Ev.load_events, Ev._input_hashes):
        with pytest.raises(guard.OutcomeAccessError, match='test-mode'):
            loader(EVAL_MATCHES[2], acc)
    spec = L.OutcomeSpec(box_entry_h=None, regain_h=5.0, shot_h=None)
    real = synth6.with_arrays(synth6.match(), match_id=EVAL_MATCHES[2], provider='idsse')
    with pytest.raises(guard.OutcomeAccessError, match='synthetic tracking only'):
        L.join(real, [], None, None, acc, spec)
    syn = synth6.with_arrays(synth6.match(), match_id=EVAL_MATCHES[2])
    assert L.join(syn, [], None, None, acc, spec)[0] == {}            # synthetic fixture: allowed


def test_registered_access_needs_this_process_preflight_and_cohort(tmp_path):
    from .regfix import injected
    reg = injected('m', tmp_path, [], tmp_path, EVAL_MATCHES[:1])
    forged = SimpleNamespace(**{f: getattr(reg, f) for f in ('name', 'freeze_paths', 'repo', 'matches')},
                             recheck=lambda: {'x': 'y'})
    with pytest.raises(NotFrozen):
        guard._registered_access(SimpleNamespace(name='m'), EVAL_MATCHES[:1], forged)


def test_preflight_requires_cohort_and_does_not_execute_parents(tmp_path, monkeypatch):
    from experiments.core.batch import registration as Rg
    _git(tmp_path, 'init', '-q')
    parent = tmp_path / 'probepkg'
    (parent / 'mod').mkdir(parents=True)
    (parent / '__init__.py').write_text(f'open({str(tmp_path / "executed")!r}, "w").close()\n', encoding='utf-8')
    for f in ('mod/__init__.py', 'mod/plan.md', 'mod/config.json'):
        (parent / f).write_text('', encoding='utf-8')
    reg = {'name': 'mod', 'freeze': ['probepkg/mod/plan.md', 'probepkg/mod/config.json'], 'approved_params': {}}
    (parent / 'mod' / 'registration.json').write_text(json.dumps(reg), encoding='utf-8')
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(Rg.RegistrationError, match='cohort'):
        Rg.preflight('probepkg.mod', {}, EVAL_MATCHES)
    assert not (tmp_path / 'executed').exists() and 'probepkg' not in sys.modules
    reg['matches'] = list(EVAL_MATCHES[:2])
    (parent / 'mod' / 'registration.json').write_text(json.dumps(reg), encoding='utf-8')
    with pytest.raises(Rg.RegistrationError, match='cohort'):
        Rg.preflight('probepkg.mod', {}, EVAL_MATCHES[:3])
    assert not (tmp_path / 'executed').exists()


def test_template_freezes_the_p3b_settings_it_reads():
    reg = json.loads((REPO_ROOT / 'experiments/modules/_template/registration.json').read_text(encoding='utf-8'))
    assert 'results/p3b_frozen_config.json' in reg['freeze'] and sorted(reg['matches']) == sorted(EVAL_MATCHES)


# ---------------------------------------------- HIGH: cross-module leakage via the cache ---
def test_scoped_feature_view_refuses_unplanned_keys_and_enumeration(core):
    cfg = _cfg()
    c = Ca.OptionCache(cfg)
    k1, k2 = cfg.key(DEV_MATCH, 10, 'home:1'), cfg.key(DEV_MATCH, 11, 'home:1')
    c.put(DEV_MATCH, [{'frame': 10, 'holder_id': 'home:1', 'options': {}},
                      {'frame': 11, 'holder_id': 'home:1', 'options': {'x': {}}}], 't')
    v = Ca.ScopedOptions(c, [k1])
    assert v.get(k1) == {}
    with pytest.raises(PermissionError):
        v.get(k2)                                          # present in the cache, not planned: refused
    assert not any(hasattr(v, a) for a in ('records', 'has', 'missing', 'root', '_view', '__dict__'))


def test_post_outcome_sets_live_in_a_separate_namespace(core):
    from experiments.core.config import core_dir
    cfg = _cfg()
    post = Ca.OptionCache(cfg, root=core_dir('options_post'))
    post.put(DEV_MATCH, [{'frame': 12, 'holder_id': 'home:1', 'options': {}}], 'post')
    assert Ca.OptionCache(cfg).get(cfg.key(DEV_MATCH, 12, 'home:1')) is None


def test_codex_probe_cross_module_features_cannot_see_post_outcome_keys(setup):  # noqa: F811
    tmp_path, qpath, env, repo = setup
    pkg2 = repo / 'toypkg2'
    pkg2.mkdir()
    (pkg2 / '__init__.py').write_text((repo / 'toypkg' / '__init__.py').read_text(encoding='utf-8'), encoding='utf-8')
    base = json.loads(qpath.read_text(encoding='utf-8'))['modules'][0]['params']
    q = {'name': 'probe', 'mode': 'dev', 'workers': 1, 'matches': [DEV_MATCH],
         'modules': [{'module': 'toypkg', 'params': {**base, 'name': 'a'}},
                     {'module': 'toypkg2', 'params': {**base, 'name': 'b'}}]}
    qp = tmp_path / 'probe.yaml'
    qp.write_text(json.dumps(q), encoding='utf-8')
    log = tmp_path / 'probe.log'
    for _ in range(2):                                     # second run: the post sets persist on disk
        r = run(tmp_path, qp, env, TOY_POST_OUTCOME='2', TOY_PROBE_LOG=str(log))
        assert r.returncode == 0, r.stdout + r.stderr
    lines = log.read_text(encoding='utf-8').splitlines()
    first = lines[:lines.index('a outcomes') + 1] if 'a outcomes' in lines else lines
    assert [x.split()[0] for x in first if 'features' in x] == ['a', 'b']   # every feature stage before outcomes
    feats = [x for x in lines if 'features' in x]
    assert feats and all('served' not in x and 'listed' not in x and x.endswith('opaque') for x in feats)
    assert all(x.count('fs_denied') == 2 for x in feats)        # no filesystem path to either namespace
    assert any('refused' in x for x in feats)
    assert list((tmp_path / 'core' / 'options_post').rglob('*.jsonl'))


# ------------------------------------------------- HIGH: option inputs and memory ---
def test_all_hit_ensure_refuses_a_rewrite_that_kept_size_and_mtime(core):
    state = {'sha': 'a' * 64}
    cfg = OptionConfig(settings={'toy': 1}, backend='experiments.core.tests.toy_module:fake_options',
                       input_checksum=lambda mid: 'a' * 64)
    c = Ca.OptionCache(cfg)
    c.put(DEV_MATCH, [{'frame': 10, 'holder_id': 'home:1', 'options': {}}], 't')
    c._live_checksum = lambda mid: state['sha']           # the bytes now (no stat memo)
    k = cfg.key(DEV_MATCH, 10, 'home:1')
    assert c.ensure([k], workers=1)['computed'] == 0
    state['sha'] = 'b' * 64                                # same size / mtime, other bytes
    with pytest.raises(InputChanged):
        c.ensure([k], workers=1)


def test_pinned_tracking_is_not_retained_after_the_task(monkeypatch):
    from experiments.core.options import compute as C
    trk = synth6.match()
    monkeypatch.setattr(C, '_pinned', lambda mid, snap, sha: trk)
    C._TRACKING_OVERRIDE.pop('m_pin', None)
    C.work(('experiments.core.tests.toy_module:fake_options', 'm_pin', [], {}, 'a' * 64, 'snap'))
    assert 'm_pin' not in C._TRACKING_OVERRIDE


def test_migration_publishes_under_the_digest_it_verified(core, monkeypatch):
    from experiments.core.options import migrate as Mg
    from experiments.core.options.keys import legacy_settings_id
    src = core / 'p6'
    src.mkdir()
    frozen = OptionConfig.frozen_p3b()
    seq = iter(['a' * 64] + ['b' * 64] * 10)               # verified 'a', then the source is replaced
    cfg = OptionConfig(frozen.settings, input_checksum=lambda mid: 'a' * 64)
    line = {'key': 'metrica_game_2|100', 'lag': 't', 'row': 100, 'holder': 'home:0', 'options': {}, 'seconds': 1.0}
    (src / f'p6_options_eval_{legacy_settings_id(cfg)}_metrica_game_2.jsonl').write_text(json.dumps(line) + '\n',
                                                                                          encoding='utf-8')
    c = Ca.OptionCache(cfg)
    monkeypatch.setattr(c, '_live_checksum', lambda mid: next(seq))
    monkeypatch.setattr(Mg, '_recompute', lambda task: (task[1], {}, 0))
    with pytest.raises(InputChanged):
        Mg.migrate(c, src)
    assert not list(c.root.glob('*.jsonl'))


def test_cache_refresh_parses_a_match_file_once_per_generation(core, monkeypatch):
    cfg = _cfg()
    c = Ca.OptionCache(cfg)
    c.put(DEV_MATCH, [{'frame': 1, 'holder_id': 'home:1', 'options': {}}], 't')
    c.reload()
    reads = []
    orig = c._read_locked
    monkeypatch.setattr(c, '_read_locked', lambda *a: reads.append(1) or orig(*a))
    for f in range(100, 400):
        assert c.get(cfg.key(DEV_MATCH, f, 'home:1')) is None
    assert len(reads) == 1


# ---------------------------------------------------- HIGH: outcome resume identity ---
def test_resume_refuses_outcomes_computed_from_other_event_bytes(setup, monkeypatch):  # noqa: F811
    from experiments.core.batch import runner as Rn
    from experiments.core.outcomes import events as Ev
    st = SimpleNamespace(done=lambda *a: True,
                         get=lambda *a: {'labels': {}, 'info': {'outcome_inputs': {'p3b_events_x.json': 'old'}}})
    r = SimpleNamespace(q=SimpleNamespace(matches=[DEV_MATCH]), state=st, access={'m': guard.dev_access()})
    monkeypatch.setattr(Ev, '_input_hashes', lambda mid, access: {'p3b_events_x.json': 'new'})
    with pytest.raises(Rn.FreezeChanged):
        Rn.Runner._validate_outcomes(r, SimpleNamespace(name='m'))
    monkeypatch.setattr(Ev, '_input_hashes', lambda mid, access: {'p3b_events_x.json': 'old'})
    Rn.Runner._validate_outcomes(r, SimpleNamespace(name='m'))


def test_join_refuses_inputs_that_change_while_read(monkeypatch):
    from experiments.core.outcomes import events as Ev
    trk = synth6.with_arrays(synth6.match(), match_id=DEV_MATCH)
    seq = iter([{'p': 'h1'}, {'p': 'h2'}])
    monkeypatch.setattr(Ev, '_input_hashes', lambda mid, access: next(seq))
    monkeypatch.setattr(Ev, 'load_events', lambda mid, access: [])
    monkeypatch.setattr(Ev, 'load_passes', lambda mid, access: [])
    monkeypatch.setattr(Ev, '_period_offsets', lambda trk, rows: {})
    with pytest.raises(guard.OutcomeAccessError, match='changed while being read'):
        L.join(trk, [], np.ones(len(trk.t), bool), np.zeros(len(trk.t), int), guard.dev_access(),
               L.OutcomeSpec(box_entry_h=None, regain_h=None, shot_h=10.0))


# -------------------------------------------------------- MEDIUM: status provenance ---
def test_registered_runs_refuse_legacy_bound_ballstatus(core):
    from experiments.core import tracking as Tr
    Tr.write_status('DFL-MAT-J03WMX', np.ones(3, np.int8), 'x', 'p6_legacy_length_checked')
    with pytest.raises(Tr.TrackingMissing, match='provider-derived'):
        Tr.require_provider_status(['metrica_game_2', 'DFL-MAT-J03WMX'])
    Tr.write_status('DFL-MAT-J03WMX', np.ones(3, np.int8), 'x', 'provider')
    Tr.require_provider_status(['metrica_game_2', 'DFL-MAT-J03WMX'])


# --------------------------------------------------- MEDIUM: join_at / min_events ---
def test_join_at_validates_rows_and_returns_explicit_nulls():
    trk = synth6.with_arrays(synth6.match(), match_id=DEV_MATCH)
    ip, st = np.ones(len(trk.t), bool), np.full(len(trk.t), -1)
    spec = L.OutcomeSpec(box_entry_h=10.0, regain_h=5.0, shot_h=None)
    for bad in (-1, 2.5, 10.0, len(trk.t), True, '3'):
        with pytest.raises(ValueError):
            L.join_at(trk, [(bad, 'home')], ip, st, guard.dev_access(), spec)
    valid = trk.valid.copy()
    valid[:5, :-1] = False
    t2 = synth6.with_arrays(trk, valid=valid)
    out, _ = L.join_at(t2, [(2, 'home')], ip, st, guard.dev_access(), spec)
    rec = out[f'{DEV_MATCH}|2|home']
    assert rec['regain_row'] is None and rec['entry_row'] is None and rec['excluded'] == 'direction_unknown'


def test_join_at_checks_provenance_even_if_every_start_is_unknown():
    trk = synth6.with_arrays(synth6.match(), match_id=DEV_MATCH)
    called = []
    orig = L._check_provenance
    try:
        L._check_provenance = lambda t, ms, *a: called.append(len(ms)) or orig(t, ms, *a)
        valid = trk.valid.copy()
        valid[:5, :-1] = False
        L.join_at(synth6.with_arrays(trk, valid=valid), [(2, 'home')], None, None, guard.dev_access())
    finally:
        L._check_provenance = orig
    assert called


def test_min_events_normalises_missing_and_rejects_non_binary():
    v = E.min_events([1, 0, float('nan'), None, 0], 2)
    assert (v['n'], v['n_missing'], v['n_positive'], v['n_negative']) == (3, 2, 1, 2)
    for bad_y in ([1, 0, 2], [1, 0, 0.5], [1, '0']):
        with pytest.raises(ValueError):
            E.min_events(bad_y, 1)
    for bad_min in (1.5, True, 0):
        with pytest.raises(ValueError):
            E.min_events([1, 0], bad_min)
