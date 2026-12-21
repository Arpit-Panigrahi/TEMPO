"""Codex round-4 regressions: provider BallStatus upgrade, feature-phase filesystem denial and
aliasing, detached scoped values, single-snapshot event provenance for join_at and resume."""
import glob
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from experiments.core import ingest as Ig
from experiments.core import tracking as Tr
from experiments.core.config import DEV_MATCH, EVAL_MATCHES
from experiments.core.guards import devmode as guard
from experiments.core.guards import fsdeny
from experiments.core.options import cache as Ca
from experiments.core.options.keys import OptionConfig
from experiments.core.outcomes import labels as L
from experiments.p6_breakdowns.tests import synth6

IDSSE = [m for m in EVAL_MATCHES if m.startswith('DFL-')]


@pytest.fixture
def core(tmp_path, monkeypatch):
    monkeypatch.setenv('TEMPO_CORE_CACHE_DIR', str(tmp_path / 'core'))
    monkeypatch.setenv('TEMPO_RTON_LOCK', str(tmp_path / 'rton.lock'))
    return tmp_path


# ------------------------------------------------------------- 1. provider BallStatus ---
def test_ingest_replaces_legacy_status_from_the_provider_and_keeps_the_old_file(core, monkeypatch):
    mid = IDSSE[0]
    Tr.write_status(mid, np.zeros(4, np.int8), 'tl', 'p6_legacy_length_checked')      # the probe's state
    with pytest.raises(Tr.TrackingMissing):
        Tr.require_provider_status([mid])
    monkeypatch.setattr(Tr, 'import_status', lambda *a: pytest.fail('P6 legacy status must not be reused'))
    files = {'idsse/info.xml': 'a' * 64, 'idsse/positions.xml': 'b' * 64}
    monkeypatch.setattr(Ig, 'provider_status', lambda m: (np.ones(4, np.int8), 'tl', files))
    assert Ig.extract_status(mid) == 'extracted (was p6_legacy_length_checked)'
    Tr.require_provider_status([mid])                                                  # preflight passes
    with np.load(Tr.status_path(mid)) as z:
        assert str(z['source']) == 'provider' and json.loads(str(z['provider_files'])) == files
        assert z['ball_in_play'].tolist() == [1] * 4 and len(str(z['payload_sha256'])) == 64
    with np.load(Tr.status_path(mid).with_name(f'{mid}.p6_legacy_length_checked.npz')) as z:
        assert z['ball_in_play'].tolist() == [0] * 4                                    # old file kept
    assert Ig.extract_status(mid) == 'cached'


def test_provider_status_reads_positions_only_never_events(monkeypatch):
    from v2.data import sources as So
    from v2.data.providers import idsse as I
    src = So.get_source(IDSSE[0])
    opened = []
    monkeypatch.setattr(So, 'load_checksums', lambda: {f.relpath: {'sha256': 'x'} for f in src.files})
    monkeypatch.setattr(So, 'sha256_file', lambda p: opened.append(Path(p).name) or 'x')
    monkeypatch.setattr(I, 'parse_match_information', lambda p: opened.append(Path(p).name) or
                        {'players': (), 'pitch_length_m': 105, 'pitch_width_m': 68})
    t = np.arange(3.0)
    monkeypatch.setattr(I, '_stream_positions', lambda p, *a: opened.append(Path(p).name) or
                        (((1, 0), (1, 1), (1, 2)), t, 0, 0, 0, 0, np.ones(3, np.int8), 0, {}))
    monkeypatch.setattr(Tr, 'load', lambda m: SimpleNamespace(t=t, period=np.ones(3, np.int16)))
    bip, tl, files = Ig.provider_status(IDSSE[0])
    assert bip.tolist() == [1, 1, 1] and not any('events' in n for n in opened)
    assert sorted(files) == sorted(f.relpath for f in src.files if 'events' not in f.relpath)


def test_local_idsse_status_is_provider_derived():
    present = [m for m in IDSSE if Tr.status_path(m).exists()]
    if not present:
        pytest.skip('no local IDSSE status cache')
    Tr.require_provider_status(present)


# --------------------------------------------- 2. feature filesystem denial and aliasing ---
def test_deny_blocks_open_listing_scandir_glob_and_iterdir(tmp_path):
    root = tmp_path / 'options_post' / 'h'
    root.mkdir(parents=True)
    (root / 'm.jsonl').write_text('{}', encoding='utf-8')
    with fsdeny.deny([tmp_path / 'options_post']):
        for probe in (lambda: os.listdir(root), lambda: list(os.scandir(root)), lambda: glob.glob(str(root / '*')),
                      lambda: list(root.iterdir()), lambda: list((tmp_path / 'options_post').rglob('*.jsonl')),
                      lambda: open(root / 'm.jsonl').close(), lambda: list(os.walk(tmp_path / 'options_post'))):
            with pytest.raises(PermissionError):
                r = probe()
                if r == []:                      # os.walk swallows scandir errors: treat empty as denied
                    raise PermissionError
        assert (tmp_path / 'other').mkdir() is None                     # elsewhere is untouched
    assert os.listdir(root) == ['m.jsonl']                              # inert outside the block


@pytest.mark.skipif(os.name != 'nt', reason='Windows junction')
def test_junction_aliasing_is_refused_and_denied_through_the_alias(tmp_path):
    (tmp_path / 'options').mkdir()
    (tmp_path / 'options' / 'k.jsonl').write_text('{}', encoding='utf-8')
    subprocess.run(['cmd', '/c', 'mklink', '/J', str(tmp_path / 'options_post'), str(tmp_path / 'options')],
                   check=True, capture_output=True)
    with pytest.raises(PermissionError, match='alias'):
        fsdeny.check_distinct(tmp_path / 'options', tmp_path / 'options_post')
    with fsdeny.deny([tmp_path / 'options']):
        with pytest.raises(PermissionError):
            os.listdir(tmp_path / 'options_post')                       # resolved through the junction


def test_scoped_values_are_detached_deep_copies(core):
    cfg = OptionConfig(settings={'toy': 1}, backend='experiments.core.tests.toy_module:fake_options',
                       input_checksum=lambda mid: 'a' * 64)
    c = Ca.OptionCache(cfg)
    k = cfg.key(DEV_MATCH, 10, 'home:1')
    c.put(DEV_MATCH, [{'frame': 10, 'holder_id': 'home:1', 'options': {'home:2': {'label': 'robust'}}}], 't')
    a, b = Ca.ScopedOptions(c, [k]), Ca.ScopedOptions(c, [k])
    a.get(k)['home:2']['label'] = 'closed'                               # module A mutates its value
    assert b.get(k) == {'home:2': {'label': 'robust'}} == a.get(k)      # nobody observes it
    assert c.get(k) == {'home:2': {'label': 'robust'}}
    assert type(a).__slots__ == ('_values',) and not hasattr(a, '__dict__')
    assert not any(isinstance(v, Ca.OptionCache) or getattr(v, '__self__', None) is c
                   for v in [object.__getattribute__(a, '_values')] + list(object.__getattribute__(a, '_values').values()))
    with pytest.raises(AttributeError):
        a._values = {}


# ------------------------------------------- 3. join_at provenance, one snapshot, resume ---
def _shot_trk(mid):
    return synth6.with_arrays(synth6.match(), match_id=mid)


def test_join_at_reads_one_snapshot_and_records_one_match_level_digest(monkeypatch):
    from experiments.core.outcomes import events as Ev
    calls = {'events': 0, 'hash': 0}
    monkeypatch.setattr(Ev, '_input_hashes', lambda mid, acc: calls.__setitem__('hash', calls['hash'] + 1) or {'e': 'h1'})
    monkeypatch.setattr(Ev, 'load_events', lambda mid, acc: calls.__setitem__('events', calls['events'] + 1) or [])
    monkeypatch.setattr(Ev, 'load_passes', lambda mid, acc: [])
    monkeypatch.setattr(Ev, '_period_offsets', lambda trk, rows: {})
    trk = _shot_trk(DEV_MATCH)
    ip, st = np.ones(len(trk.t), bool), np.full(len(trk.t), -1)
    rows = [int(r) for r in np.linspace(len(trk.t) // 4, len(trk.t) // 2, 4)]
    out, info = L.join_at(trk, [(r, 'home') for r in rows] + [(r, 'away') for r in rows], ip, st, guard.dev_access(),
                          L.OutcomeSpec(box_entry_h=None, regain_h=5.0, shot_h=10.0))
    assert calls == {'events': 1, 'hash': 2}                            # both teams: one guarded snapshot
    assert info['outcome_inputs'] == {'e': 'h1'}
    assert all(v['outcome_inputs'] == {'e': 'h1'} for v in info['per_team'].values())


def test_real_join_with_supplied_events_needs_provenance():
    if not Tr.tracking_path(DEV_MATCH).exists():
        pytest.skip('no cached Game 1 tracking')
    real = Tr.load(DEV_MATCH)                                       # real (dev) tracking, no outcome read
    with pytest.raises(guard.OutcomeAccessError, match='provenance'):
        L.join(real, [], None, None, guard.dev_access(), L.OutcomeSpec(box_entry_h=None, regain_h=None, shot_h=10.0),
               events=[], offsets={})


def test_resume_validates_per_team_digests_and_only_completed_artifacts(monkeypatch):
    from experiments.core.batch import runner as Rn
    from experiments.core.outcomes import events as Ev
    info = {'per_team': {'home': {'outcome_inputs': {'e': 'old'}}, 'away': {'outcome_inputs': {'e': 'old'}}},
            'outcome_inputs': {}}
    done = {DEV_MATCH: True}
    st = SimpleNamespace(done=lambda mod, stage, mid: done.get(mid, False),
                         get=lambda *a: {'labels': {}, 'info': info})
    r = SimpleNamespace(q=SimpleNamespace(matches=[DEV_MATCH, 'other']), state=st, access={'m': guard.dev_access()})
    seen = []
    monkeypatch.setattr(Ev, '_input_hashes', lambda mid, acc: seen.append(mid) or {'e': 'new'})
    with pytest.raises(Rn.FreezeChanged):
        Rn.Runner._validate_outcomes(r, SimpleNamespace(name='m'))     # nested per-team digest is checked
    assert seen == [DEV_MATCH]                                          # not-yet-computed matches skipped
    monkeypatch.setattr(Ev, '_input_hashes', lambda mid, acc: {'e': 'old'})
    Rn.Runner._validate_outcomes(r, SimpleNamespace(name='m'))
