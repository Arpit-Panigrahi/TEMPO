"""Regressions for the Codex core re-review (2026-12-20)."""
import copy
import dataclasses
import json
import os
import pickle
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from experiments.core import lock as Lk
from experiments.core.config import DEV_MATCH, EVAL_MATCHES, REPO_ROOT
from experiments.core.guards import devmode as Dm
from experiments.core.guards import isolation as Iso
from experiments.core.options.cache import OptionCache
from experiments.core.options.keys import InputChanged, OptionConfig, pin

STATE = {'sha': 'a' * 64, 'flip_after': None, 'calls': 0}


def flipping_backend(match_id, frame, holder_id, settings):
    """A backend during which the input changes (simulates tracking replaced mid-compute)."""
    STATE['calls'] += 1
    if STATE['flip_after'] is not None and STATE['calls'] > STATE['flip_after']:
        STATE['sha'] = 'b' * 64
    return {'home:1': {'label': 'robust'}}


@pytest.fixture
def core(tmp_path, monkeypatch):
    monkeypatch.setenv('TEMPO_CORE_CACHE_DIR', str(tmp_path / 'core'))
    monkeypatch.setenv('TEMPO_RTON_LOCK', str(tmp_path / 'host.lock'))
    return tmp_path


# ---------------------------------------------------------------- 1. unforgeable access ---
def test_forged_copied_subclassed_or_revoked_access_is_refused():
    real = Dm.dev_access('t')
    Dm.require(real, DEV_MATCH)

    class Wide(Dm.OutcomeAccess):
        def allows(self, match_id):
            return True
    forged = [Dm.OutcomeAccess(mode='dev', module='t', token=real.token, matches=real.matches),   # copied token
              Dm.OutcomeAccess(mode='registered', module='t', token=real.token, matches=EVAL_MATCHES),
              Wide(mode='registered', module='t', token=real.token, matches=EVAL_MATCHES),       # subclass
              dataclasses.replace(real, matches=EVAL_MATCHES), dataclasses.replace(real)]
    for f in forged:
        for mid in (DEV_MATCH, EVAL_MATCHES[0]):
            with pytest.raises(Dm.OutcomeAccessError, match='not issued'):
                Dm.require(f, mid)
    for clone in (copy.copy, copy.deepcopy, pickle.dumps):
        with pytest.raises(TypeError):
            clone(real)
    object.__setattr__(real, 'matches', EVAL_MATCHES)           # editing the object does not widen it
    with pytest.raises(Dm.OutcomeAccessError):
        Dm.require(real, EVAL_MATCHES[0])
    Dm.revoke(real)
    with pytest.raises(Dm.OutcomeAccessError, match='not issued'):
        Dm.require(real, DEV_MATCH)


# ---------------------------------------------------------------- 2. planning is tracking-only ---
def test_runner_planning_opens_no_pass_or_event_file_and_resumes(tmp_path):
    env = dict(os.environ, REREVIEW_STATE=str(tmp_path / 'state'), TEMPO_RTON_LOCK=str(tmp_path / 'host.lock'))
    report = Iso.runtime_report([], 'experiments.core.tests.rereview_probe:plan_game_one_twice', env=env)
    assert report['error'] is None, report
    assert not report['hits'], report                     # no forbidden import, no pass/event file opened
    assert Iso.forbidden_file('C:/x/cache/p3/metrica_game_1_passes.json')
    assert Iso.forbidden_file('C:/x/cache/p3/p3b_events_metrica_game_1.json')


# ---------------------------------------------------------------- 3. stale checksum ---
def test_input_change_mid_compute_publishes_nothing(core):
    STATE.update(sha='a' * 64, flip_after=1, calls=0)
    cfg = OptionConfig({'x': 1}, __name__ + ':flipping_backend', input_checksum=lambda mid: STATE['sha'])
    keys = [cfg.key('m', f, 'home:0') for f in (1, 2, 3, 4)]
    c = OptionCache(cfg)
    with pytest.raises(InputChanged):
        c.ensure(keys, workers=1, chunk=2)
    assert not c.path('m', 'a' * 64).exists() or c.path('m', 'a' * 64).read_bytes().count(b'\n') <= 2
    assert not c.path('m', 'b' * 64).exists()             # never published under the new checksum
    STATE.update(flip_after=None)


def test_pin_rejects_same_size_same_mtime_edit(core):
    from experiments.core import tracking as Tr
    from experiments.core.options.keys import tracking_checksum, verified_checksum
    path = Tr.tracking_path('metrica_game_9')
    path.write_bytes(b'A' * 4096)
    st = path.stat()
    memo = tracking_checksum('metrica_game_9')
    with open(path, 'r+b') as fh:                             # same size, mtime restored
        fh.write(b'B')
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert verified_checksum(path) != memo
    with pytest.raises(InputChanged):
        pin('metrica_game_9', memo)


# ---------------------------------------------------------------- 4. machine-wide lock ---
_HOLD = ('import sys, time\nsys.path[:0] = [sys.argv[1], sys.argv[1] + "/src"]\n'
         'from experiments.core import lock as L\n'
         'with L.rton_lock("root A"):\n'
         '    print("held", flush=True)\n'
         '    time.sleep(4)\n')


def test_rton_lock_is_one_per_machine_across_data_roots(tmp_path, monkeypatch):
    monkeypatch.delenv('TEMPO_RTON_LOCK', raising=False)
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'appdata'))   # isolated namespace, not the live lock
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    paths = set()
    for root in ('a', 'b'):
        monkeypatch.setenv('TEMPO_DATA_DIR', str(tmp_path / root))
        monkeypatch.setenv('TEMPO_CORE_CACHE_DIR', str(tmp_path / root / 'core'))
        paths.add(Lk.rton_lock_path())
    assert len(paths) == 1 and str(tmp_path) in str(next(iter(paths)))
    env = {k: v for k, v in os.environ.items() if k != 'TEMPO_RTON_LOCK'}
    env.update(TEMPO_DATA_DIR=str(tmp_path / 'a'), TEMPO_CORE_CACHE_DIR=str(tmp_path / 'a' / 'core'))
    p = subprocess.Popen([sys.executable, '-B', '-c', _HOLD, str(REPO_ROOT)], stdout=subprocess.PIPE, text=True, env=env)
    try:
        assert p.stdout.readline().strip() == 'held'
        with pytest.raises(Lk.LockBusy):                     # root B in this process: same lock
            with Lk.rton_lock('root B', wait_s=0.5):
                pass
    finally:
        p.wait(timeout=30)
    with Lk.rton_lock('root B after A', wait_s=5):
        pass


def test_successor_waits_for_predecessor_workers(tmp_path, monkeypatch):
    monkeypatch.setenv('TEMPO_RTON_LOCK', str(tmp_path / 'host.lock'))
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(3)'])
    Lk.record_worker(child.pid)                                # a worker left by a killed holder
    t0 = time.time()
    with Lk.rton_lock('successor', quiesce_s=20):
        assert child.poll() is not None                        # entered only after the worker exited
    assert time.time() - t0 >= 1.0
    blocker = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'])
    try:
        Lk.record_worker(blocker.pid)
        with pytest.raises(Lk.LockBusy, match='still running'):
            with Lk.rton_lock('successor', quiesce_s=1):
                pass
    finally:
        blocker.kill()
        blocker.wait()
    from experiments.core.options import cache as Ca
    assert not hasattr(Ca.OptionCache.ensure, '__wrapped__')
    assert 'lock' not in Ca.OptionCache.ensure.__code__.co_varnames[:Ca.OptionCache.ensure.__code__.co_argcount]


# ---------------------------------------------------------------- 5. other findings ---
def test_static_scan_follows_package_initialisers(tmp_path):
    pkg = tmp_path / 'pkgx'
    pkg.mkdir()
    (pkg / '__init__.py').write_text('from experiments.core.outcomes import labels\n', encoding='utf-8')
    (pkg / 'helper.py').write_text('X = 1\n', encoding='utf-8')
    f = tmp_path / 'features.py'
    f.write_text('from pkgx.helper import X\n', encoding='utf-8')
    v = Iso.static_violations([f], root=tmp_path)
    assert any('experiments.core.outcomes' in x for x in v[str(f)])


def test_preflight_refuses_unapproved_params_before_import_and_covers_closure():
    from experiments.core.batch import registration as Rg
    marker = 'experiments.modules.p6_breakdowns.module'
    sys.modules.pop(marker, None)
    with pytest.raises(Rg.RegistrationError, match='not the approved params'):
        Rg.preflight('experiments.modules.p6_breakdowns', {'sample': 4})
    assert marker not in sys.modules                           # refused before the module code ran
    closure = {p.relative_to(REPO_ROOT).as_posix() for p in Rg.import_closure(
        REPO_ROOT / 'experiments' / 'modules' / 'p6_breakdowns', REPO_ROOT)}
    assert any(p.startswith('v2/contracts/') for p in closure)
    assert 'experiments/core/outcomes/labels.py' in closure and 'v3/rton/physics/primitives.py' in closure


def test_ballstatus_is_bound_to_match_and_timeline(core):
    from experiments.core import tracking as Tr
    from experiments.p6_breakdowns.tests import synth6
    trk = synth6.with_arrays(synth6.match(), match_id='DFL-MAT-TEST', provider='idsse')
    Tr.write_status('DFL-MAT-TEST', np.ones(len(trk.t), np.int8), Tr.timeline_sha(trk.t, trk.period), 'provider')
    assert Tr.feed_status(trk).sum() == len(trk.t)
    Tr.write_status('DFL-MAT-TEST', np.ones(len(trk.t), np.int8), Tr.timeline_sha(trk.t + 1.0, trk.period), 'provider')
    with pytest.raises(RuntimeError, match='timeline'):
        Tr.feed_status(trk)


def test_existing_reader_sees_keys_committed_later(core):
    cfg = OptionConfig({'toy': 1}, 'experiments.core.tests.toy_module:fake_options', input_checksum=lambda m: 'a' * 64)
    reader, writer = OptionCache(cfg), OptionCache(cfg)
    k = cfg.key('m', 7, 'home:0')
    assert reader.get(k) is None
    writer.put('m', [{'frame': 7, 'holder_id': 'home:0', 'options': {'x': {}}}], 'w')
    assert reader.get(k) == {'x': {}}


def test_liveness_without_psutil(monkeypatch):
    from experiments.core.batch import heartbeat
    monkeypatch.setitem(sys.modules, 'psutil', None)
    assert heartbeat.pid_alive(os.getpid()) is True
    p = subprocess.Popen([sys.executable, '-c', 'pass'])
    p.wait()
    assert heartbeat.pid_alive(p.pid) is False
    assert 'psutil' in (REPO_ROOT / 'requirements.txt').read_text(encoding='utf-8')


def test_status_files_differ_per_state_root_and_eta_skips_suspended(tmp_path, monkeypatch):
    from experiments.core.batch import runner as Rn
    default = tmp_path / 'default'
    monkeypatch.delenv('TEMPO_DATA_DIR', raising=False)
    monkeypatch.delenv('TEMPO_CORE_CACHE_DIR', raising=False)
    assert Rn.status_filename('overnight', default, default) == 'batch_status.md'
    monkeypatch.setenv('TEMPO_CORE_CACHE_DIR', str(tmp_path / 'other_root'))   # default state of another root
    assert Rn.status_filename('overnight', default, default) != 'batch_status.md'
    a = Rn.status_filename('q', tmp_path / 'a', default)
    b = Rn.status_filename('q', tmp_path / 'b', default)
    assert a != b and a.startswith('batch_status.q.')
    assert Rn.SUSPENDED_S == 600.0


def test_report_labels_blob_ids_and_approved_commit():
    from experiments.modules.p6_breakdowns.report import provenance_line
    line = provenance_line({'plan_and_frozen_blobs': {'p6_plan.md': 'a' * 40, 'p6_frozen_config.json': 'b' * 40,
                                                      'p3b_frozen_config.json': 'c' * 40},
                            'approved_commit': 'd' * 40})
    assert 'commit `aaaa' not in line and 'blob `aaaaaaaaaa`' in line and 'Approved commit `dddddddddd`' in line
