"""Option cache keys, the shared cache, the demand planner, P6 migration, and the RTON lock."""
import json
import os
from pathlib import Path

import pytest

from experiments.core import lock as Lk
from experiments.core.options import migrate as Mg
from experiments.core.options.cache import CacheConflict, OptionCache, canonical
from experiments.core.options.demand import plan, summary_lines
from experiments.core.options.keys import DEFAULT_BACKEND, OptionConfig, OptionKey, config_hash
from experiments.p3b_moments import calibrate as C3
from experiments.p3b_moments import optionrun as O3

FAKE = 'experiments.core.tests.toy_module:fake_options'


@pytest.fixture
def core(tmp_path, monkeypatch):
    monkeypatch.setenv('TEMPO_CORE_CACHE_DIR', str(tmp_path / 'core'))
    return tmp_path


def test_config_hash_is_deterministic_and_equals_p3b_settings_id():
    st = C3.load_frozen()
    assert config_hash(st.as_dict()) == O3.settings_id(st) == '73dece0878'
    assert OptionConfig.frozen_p3b().hash == '73dece0878'
    shuffled = dict(reversed(list(st.as_dict().items())))
    assert config_hash(shuffled) == config_hash(st.as_dict())
    assert config_hash({**st.as_dict(), 'shift_pos_m': '1/2'}) != config_hash(st.as_dict())
    assert config_hash(st.as_dict(), FAKE) != config_hash(st.as_dict(), DEFAULT_BACKEND)


def test_option_key_identity():
    a, b = OptionKey('m', 10, 'home:1', 'h'), OptionKey('m', 10, 'home:1', 'h')
    assert a == b and hash(a) == hash(b) and len({a, b, OptionKey('m', 10, 'home:2', 'h')}) == 2
    cfg = OptionConfig({'toy': 1}, FAKE)
    assert cfg.key('m', 10, 'home:1') == OptionKey('m', 10, 'home:1', cfg.hash)


def test_cache_put_get_reload_torn_line_and_conflict(core):
    cfg = OptionConfig({'toy': 1}, FAKE)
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
    with pytest.raises(ValueError):
        c2.get(OptionKey('m', 5, 'home:0', 'otherhash'))


def test_ensure_computes_only_missing_and_is_resumable(core, monkeypatch):
    log = core / 'calls.log'
    monkeypatch.setenv('TOY_CALL_LOG', str(log))
    cfg = OptionConfig({'toy': 1}, FAKE)
    keys = [cfg.key('metrica_game_2', f, 'home:0') for f in (100, 125, 150, 175)]
    c = OptionCache(cfg)
    assert c.ensure(keys[:2], workers=1)['computed'] == 2
    res = c.ensure(keys + keys, workers=1)          # duplicates requested: computed once
    assert res == {'requested': 4, 'to_compute': 2, 'computed': 2}
    assert len(log.read_text().splitlines()) == 4
    fresh = OptionCache(cfg)
    assert all(fresh.has(k) for k in keys) and fresh.missing(keys) == []


def test_demand_planner_dedups_within_and_across_modules(core):
    cfg = OptionConfig({'toy': 1}, FAKE)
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


def test_migrate_p6_files_without_recomputation(core):
    src = core / 'p6'
    src.mkdir()
    cfg = OptionConfig.frozen_p3b()
    opts = {'home:1': {'label': 'robust', 'reason': None, 'n_plans': 3}}
    lines = [{'key': 'metrica_game_2|100', 'lag': 't', 'row': 100, 'holder': 'home:0', 'options': opts, 'seconds': 40.0},
             {'key': 'metrica_game_2|125', 'lag': 'm1', 'row': 100, 'holder': 'home:0', 'options': opts, 'seconds': 41.0},
             {'key': 'metrica_game_2|125', 'lag': 't', 'row': 125, 'holder': 'home:1', 'options': {}, 'seconds': 1.0}]
    (src / f'p6_options_eval_{cfg.hash}_metrica_game_2.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in lines) + '\n{"torn', encoding='utf-8')
    (src / 'p6_options_eval_0000000000_metrica_game_2.jsonl').write_text(json.dumps(lines[2]), encoding='utf-8')
    c = OptionCache(cfg)
    res = Mg.migrate(c, src)
    assert res['lines'] == 3 and res['unique_keys'] == 2           # other settings id ignored; dup stored once
    assert canonical(c.get(cfg.key('metrica_game_2', 100, 'home:0'))) == canonical(opts)
    assert c.records('metrica_game_2')[(100, 'home:0')]['origin'].startswith('p6:p6_options_eval_')
    assert Mg.migrate(OptionCache(cfg), src)['files'][f'p6_options_eval_{cfg.hash}_metrica_game_2.jsonl']['new_keys'] == 0
    lines[1]['options'] = {'home:1': {'label': 'closed', 'reason': None, 'n_plans': 0}}
    (src / f'p6_options_smoke3_{cfg.hash}_metrica_game_2.jsonl').write_text(json.dumps(lines[1]), encoding='utf-8')
    with pytest.raises(CacheConflict):
        Mg.migrate(OptionCache(cfg), src)


def test_rton_lock_is_exclusive_and_stale_locks_are_taken_over(core):
    with Lk.rton_lock('first'):
        with pytest.raises(Lk.LockBusy):
            with Lk.rton_lock('second'):
                pass
    path = Path(os.environ['TEMPO_CORE_CACHE_DIR']) / 'rton.lock'
    assert not path.exists()
    path.write_text(json.dumps({'pid': 999999991, 'purpose': 'killed run'}), encoding='utf-8')
    with Lk.rton_lock('after a kill'):
        assert Lk.owner(path)['pid'] == os.getpid()
