"""Option cache keys, the shared cache, the demand planner, P6 migration, and the RTON lock."""
import json
import os
from pathlib import Path

import pytest

from experiments.core import lock as Lk
from experiments.core.options import migrate as Mg
from experiments.core.options.cache import CacheConflict, OptionCache, canonical
from experiments.core.options.demand import plan, summary_lines
from experiments.core.options.keys import DEFAULT_BACKEND, OptionConfig, OptionKey, config_hash, legacy_settings_id
from experiments.p3b_moments import calibrate as C3
from experiments.p3b_moments import optionrun as O3

FAKE = 'experiments.core.tests.toy_module:fake_options'


@pytest.fixture
def core(tmp_path, monkeypatch):
    monkeypatch.setenv('TEMPO_CORE_CACHE_DIR', str(tmp_path / 'core'))
    monkeypatch.setenv('TEMPO_RTON_LOCK', str(tmp_path / 'host.lock'))
    return tmp_path


def test_config_hash_is_deterministic_and_equals_p3b_settings_id():
    st = C3.load_frozen()
    assert len(config_hash(st.as_dict())) == 64
    assert legacy_settings_id(OptionConfig.frozen_p3b()) == O3.settings_id(st) == '73dece0878'
    assert OptionConfig.frozen_p3b().hash == config_hash(st.as_dict())
    shuffled = dict(reversed(list(st.as_dict().items())))
    assert config_hash(shuffled) == config_hash(st.as_dict())
    assert config_hash({**st.as_dict(), 'shift_pos_m': '1/2'}) != config_hash(st.as_dict())
    assert config_hash(st.as_dict(), FAKE) != config_hash(st.as_dict(), DEFAULT_BACKEND)


def test_option_key_identity():
    a, b = OptionKey('m', 10, 'home:1', 'h', 'a'*64), OptionKey('m', 10, 'home:1', 'h', 'a'*64)
    assert a == b and hash(a) == hash(b) and len({a, b, OptionKey('m', 10, 'home:2', 'h', 'a'*64)}) == 2
    cfg = OptionConfig({'toy': 1}, FAKE, input_checksum=lambda mid: 'a'*64)
    assert cfg.key('m', 10, 'home:1') == OptionKey('m', 10, 'home:1', cfg.hash, 'a'*64)


def test_cache_put_get_reload_torn_line_and_conflict(core):
    cfg = OptionConfig({'toy': 1}, FAKE, input_checksum=lambda mid: 'a'*64)
    c = OptionCache(cfg)
    assert c.put('m', [{'frame': 5, 'holder_id': 'home:0', 'options': {'home:1': {'label': 'robust'}}}], 'test') == 1
    assert c.put('m', [{'frame': 5, 'holder_id': 'home:0', 'options': {'home:1': {'label': 'robust'}}}], 'test') == 0
    with pytest.raises(CacheConflict):
        c.put('m', [{'frame': 5, 'holder_id': 'home:0', 'options': {'home:1': {'label': 'closed'}}}], 'test')
    with open(c.path('m'), 'a', encoding='utf-8') as fh:
        fh.write('{"match_id": "m", "frame": 6, "hold')          # a torn last line (killed mid-write)
    c2 = OptionCache(cfg)
    assert c2.get(cfg.key('m', 5, 'home:0')) == {'home:1': {'label': 'robust'}}
    assert c2.get(cfg.key('m', 6, 'home:0')) is None
    c2.put('m', [{'frame': 6, 'holder_id':'home:0', 'options':{}}], 'next')
    assert OptionCache(cfg).get(cfg.key('m', 6, 'home:0')) == {}
    with pytest.raises(ValueError):
        c2.get(OptionKey('m', 5, 'home:0', 'otherhash', 'a'*64))


def test_ensure_computes_only_missing_and_is_resumable(core, monkeypatch):
    log = core / 'calls.log'
    monkeypatch.setenv('TOY_CALL_LOG', str(log))
    cfg = OptionConfig({'toy': 1}, FAKE, input_checksum=lambda mid: 'a'*64)
    keys = [cfg.key('metrica_game_2', f, 'home:0') for f in (100, 125, 150, 175)]
    c = OptionCache(cfg)
    assert c.ensure(keys[:2], workers=1)['computed'] == 2
    res = c.ensure(keys + keys, workers=1)          # duplicates requested: computed once
    assert res == {'requested': 4, 'to_compute': 2, 'computed': 2}
    assert len(log.read_text().splitlines()) == 4
    fresh = OptionCache(cfg)
    assert all(fresh.has(k) for k in keys) and fresh.missing(keys) == []


def test_demand_planner_dedups_within_and_across_modules(core):
    cfg = OptionConfig({'toy': 1}, FAKE, input_checksum=lambda mid: 'a'*64)
    k = [cfg.key('m', f, 'home:0') for f in range(6)]
    c = OptionCache(cfg)
    c.put('m', [{'frame': 0, 'holder_id': 'home:0', 'options': {}}], 'test')
    p = plan({'a': [k[0], k[1], k[1], k[2]], 'b': [k[1], k[2], k[3]], 'c': [k[3], k[4], k[5], k[5]]}, c)
    assert p['requested'] == 11 and p['unique'] == 6 and p['cached'] == 1 and p['to_compute'] == 5
    assert p['per_module']['a'] == {'requested': 4, 'unique': 3, 'shared_with_earlier': 0, 'new': 3,
                                    'new_cached': 1, 'new_to_compute': 2}
    assert p['per_module']['b']['shared_with_earlier'] == 2 and p['per_module']['b']['new'] == 1
    assert p['per_module']['c']['new_to_compute'] == 2
    assert p['saved_by_dedup'] == 5 and p['schedule'] == sorted(p['schedule'][:2]) + p['schedule'][2:]
    assert plan({'a': list(reversed(k))}, None)['schedule'] == plan({'a': k}, None)['schedule']
    assert any('**all**' in line for line in summary_lines(p, 2.0))


def test_migrate_p6_files_after_verification(core, monkeypatch):
    src = core / 'p6'
    src.mkdir()
    frozen = OptionConfig.frozen_p3b()                             # same identity, deterministic test checksum:
    cfg = OptionConfig(frozen.settings, input_checksum=lambda mid: 'b' * 64)   # no real tracking needed
    assert cfg.hash == frozen.hash
    opts = {'home:1': {'label': 'robust', 'reason': None, 'n_plans': 3}}
    lines = [{'key': 'metrica_game_2|100', 'lag': 't', 'row': 100, 'holder': 'home:0', 'options': opts, 'seconds': 40.0},
             {'key': 'metrica_game_2|125', 'lag': 'm1', 'row': 100, 'holder': 'home:0', 'options': opts, 'seconds': 41.0},
             {'key': 'metrica_game_2|125', 'lag': 't', 'row': 125, 'holder': 'home:1', 'options': {}, 'seconds': 1.0}]
    (src / f'p6_options_eval_{legacy_settings_id(cfg)}_metrica_game_2.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in lines) + '\n{"torn', encoding='utf-8')
    (src / 'p6_options_eval_0000000000_metrica_game_2.jsonl').write_text(json.dumps(lines[2]), encoding='utf-8')
    c = OptionCache(cfg)
    monkeypatch.setattr(Mg, '_recompute', lambda task: (task[1], {'bad':1}, 0))
    with pytest.raises(CacheConflict):
        Mg.migrate(c, src)
    assert not list(c.root.glob('*.jsonl'))
    monkeypatch.setattr(Mg, '_recompute', lambda task: (task[1], opts if task[1][1]==100 else {}, 0))
    res = Mg.migrate(c, src)
    assert res['lines'] == 3 and res['unique_keys'] == 2           # other settings id ignored; dup stored once
    assert canonical(c.get(cfg.key('metrica_game_2', 100, 'home:0'))) == canonical(opts)
    assert c.records('metrica_game_2')[(100, 'home:0')]['origin'].startswith('p6:p6_options_eval_')
    assert Mg.migrate(OptionCache(cfg), src)['files'][f'p6_options_eval_{legacy_settings_id(cfg)}_metrica_game_2.jsonl']['new_keys'] == 0
    lines[1]['options'] = {'home:1': {'label': 'closed', 'reason': None, 'n_plans': 0}}
    (src / f'p6_options_smoke3_{legacy_settings_id(cfg)}_metrica_game_2.jsonl').write_text(json.dumps(lines[1]), encoding='utf-8')
    with pytest.raises(CacheConflict):
        Mg.migrate(OptionCache(cfg), src)


def test_rton_lock_is_exclusive_and_stale_locks_are_taken_over(core):
    with Lk.rton_lock('first'):
        with pytest.raises(Lk.LockBusy):
            with Lk.rton_lock('second'):
                pass
    path = Lk.rton_lock_path()
    assert path.exists()
    path.write_text(json.dumps({'pid': 999999991, 'purpose': 'killed run'}), encoding='utf-8')
    with Lk.rton_lock('after a kill'):
        assert Lk.owner(path)['pid'] == os.getpid()


def test_cache_identity_binds_revision_settings_and_data(core):
    settings = {'nested': [1]}
    cfg = OptionConfig(settings, FAKE, implementation='one', input_checksum=lambda mid: 'a'*64)
    settings['nested'].append(2)
    cfg.settings['nested'].append(3)
    assert cfg.settings['nested'] == [1]
    assert cfg.hash != config_hash(cfg.settings, FAKE, implementation='two')
    other = OptionConfig(cfg.settings, FAKE, implementation='one', input_checksum=lambda mid: 'b'*64)
    a, b = OptionCache(cfg), OptionCache(other)
    a.put('m', [{'frame':0, 'holder_id':'h', 'options':{}}], 'test')
    assert b.get(other.key('m',0,'h')) is None
    with pytest.raises(ValueError):
        b.get(cfg.key('m',0,'h'))
    (a.root/'manifest.json').write_text('{}')
    with pytest.raises(CacheConflict):
        OptionCache(cfg)
