"""Regressions for the Codex core review findings not covered elsewhere: strict outcome bounds for
both data sources, malformed cache records, the kernel lock across processes, and ``ensure``
re-checking misses under the lock."""
import json
import subprocess
import sys
import time

import numpy as np
import pytest

from experiments.core import lock as Lk
from experiments.core.config import REPO_ROOT
from experiments.core.options.cache import CacheConflict, OptionCache
from experiments.core.options.keys import OptionConfig
from experiments.core.outcomes import labels as Lb
from experiments.core.outcomes.windows import _period_ends, _window_rows
from experiments.core.tests.test_outcomes_evaluation import IN_BOX, OUT_BOX, TAU, moment, track

FAKE = 'experiments.core.tests.toy_module:fake_options'
H = 10.0


@pytest.fixture
def core(tmp_path, monkeypatch):
    monkeypatch.setenv('TEMPO_CORE_CACHE_DIR', str(tmp_path / 'core'))
    monkeypatch.setenv('TEMPO_RTON_LOCK', str(tmp_path / 'host.lock'))
    return tmp_path


def test_tracking_and_event_windows_share_the_strict_upper_bound():
    edge = TAU + H
    after = edge + 1e-6                                      # one microsecond tick after tau + H
    trk = track([TAU, edge, after, TAU + 12.0], [OUT_BOX, IN_BOX, IN_BOX, OUT_BOX])
    rows = _window_rows(trk, 0, H)
    assert rows.tolist() == [1]                              # exactly tau + H is in, one tick later is out
    # Game 2 row 1400: 56.04 + 10 = 66.03999999999999 in floats; the deadline frame is stored as 66.04
    g2 = track([56.04, 66.0, 66.04, 66.08, 70.0], [OUT_BOX] * 5)
    assert 56.04 + 10.0 < 66.04 and _window_rows(g2, 0, 10.0).tolist() == [1, 2]
    m2 = moment(g2)
    assert Lb._shot(m2, [(1, 66.04, 'home')], 10.0, _period_ends(g2))['shot_10s'] == 1
    m, ends = moment(trk), _period_ends(trk)
    assert Lb._shot(m, [(1, edge, 'home')], H, ends)['shot_10s'] == 1
    assert Lb._shot(m, [(1, after, 'home')], H, ends)['shot_10s'] == 0
    assert Lb._shot(m, [(1, TAU, 'home')], H, ends)['shot_10s'] == 0      # strict lower bound
    late = track([TAU, after, TAU + 12.0], [OUT_BOX, IN_BOX, OUT_BOX])
    ip, st = np.ones(3, bool), np.zeros(3, np.int32)
    assert Lb._box_entry(late, moment(late), ip, st, H, _period_ends(late))['box_entry_10s'] == 0


def test_malformed_interior_cache_line_is_rejected(core):
    cfg = OptionConfig({'toy': 1}, FAKE, input_checksum=lambda mid: 'a' * 64)
    c = OptionCache(cfg)
    c.put('m', [{'frame': 5, 'holder_id': 'home:0', 'options': {}}], 'test')
    good = c.path('m').read_bytes()
    c.path('m').write_bytes(b'{not json}\n' + good)                     # corrupt line followed by a good one
    with pytest.raises((CacheConflict, ValueError)):
        OptionCache(cfg).get(cfg.key('m', 5, 'home:0'))
    rec = json.loads(good)
    c.path('m').write_bytes(good + (json.dumps({**rec, 'options': {'x': 1}}) + '\n').encode())
    with pytest.raises(CacheConflict):                                   # duplicate key, different value
        OptionCache(cfg).get(cfg.key('m', 5, 'home:0'))


_HOLD = ('import sys, time\nsys.path[:0] = [sys.argv[1], sys.argv[1] + "/src"]\n'
         'from experiments.core import lock as L\n'
         'with L.exclusive(sys.argv[2], "child"):\n'
         '    print("held", flush=True)\n'
         '    time.sleep(float(sys.argv[3]))\n'
         '    import os; os._exit(9)\n')


def test_kernel_lock_blocks_live_holder_and_is_released_when_it_dies(tmp_path):
    path = tmp_path / 'x.lock'
    p = subprocess.Popen([sys.executable, '-B', '-c', _HOLD, str(REPO_ROOT), str(path), '3'],
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == 'held'
    with pytest.raises(Lk.LockBusy):                                     # owner alive: never taken over
        with Lk.exclusive(path, 'parent', wait_s=0.5):
            pass
    p.wait(timeout=30)
    assert p.returncode == 9                                            # killed while holding the lock
    t0 = time.time()
    with Lk.exclusive(path, 'parent', wait_s=5):                         # the kernel released it
        assert time.time() - t0 < 5
    assert path.exists()                                                 # never deleted


def test_ensure_rechecks_misses_under_the_lock(core, monkeypatch):
    cfg = OptionConfig({'toy': 1}, FAKE, input_checksum=lambda mid: 'a' * 64)
    keys = [cfg.key('metrica_game_2', f, 'home:0') for f in (100, 125)]
    stale = OptionCache(cfg)
    assert stale.missing(keys) == sorted(keys)                           # snapshot taken before another writer
    OptionCache(cfg).ensure(keys, workers=1)                             # another writer fills the cache
    log = core / 'calls.log'
    monkeypatch.setenv('TOY_CALL_LOG', str(log))
    assert stale.ensure(keys, workers=1)['computed'] == 0                # re-read under the lock: nothing to do
    assert not log.exists()
