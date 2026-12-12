from itertools import product
import pytest
from v3.rton.baselines.comparator import conjunction, existential, compare

S = ('VALID', 'INVALID', 'UNKNOWN')
@pytest.mark.parametrize('values', list(product(S, repeat=4)))
def test_truth_table(values):
    rows = (values[:2], values[2:])
    joint = existential(tuple(conjunction(r) for r in rows))
    relaxed = conjunction(tuple(existential(tuple(r[i] for r in rows)) for i in range(2)))
    expected_joint = 'VALID' if any(all(x == 'VALID' for x in r) for r in rows) else ('INVALID' if all('INVALID' in r for r in rows) else 'UNKNOWN')
    assert joint == expected_joint
    assert relaxed == ('INVALID' if any(all(r[i] == 'INVALID' for r in rows) for i in range(2)) else ('VALID' if all(any(r[i] == 'VALID' for r in rows) for i in range(2)) else 'UNKNOWN'))
    assert joint != 'VALID' or relaxed == 'VALID'


def test_boolean_exhaustive():
    from v3.rton.oracle.fixtures import boolean_coupling_oracle
    for n in range(1, 5):
        for bits in product((False, True), repeat=2*n):
            rows = tuple(zip(bits[::2], bits[1::2]))
            ref = boolean_coupling_oracle(rows)
            statuses = tuple(tuple('VALID' if b else 'INVALID' for b in row) for row in rows)
            assert (existential(tuple(conjunction(r) for r in statuses)) == 'VALID') == ref['coupled_E']
            assert (conjunction(tuple(existential(tuple(r[i] for r in statuses)) for i in range(2))) == 'VALID') == ref['independent_E']

from copy import deepcopy
from v3.rton.oracle import fixtures as fx, reference as ref
from v3.rton.baselines.oracle_test_adapter import block_check
from v3.rton.baselines.comparator import validate


def scenario():
    f = fx.build_latent_incompatibility_fixture()
    return [f['plan']], f['worlds'], f['config']


def test_latent_and_reference():
    plans, worlds, cfg = scenario()
    result = compare(plans,worlds,cfg,block_check=block_check)['plans']
    oracle = ref.oracle_evaluate_independent_edges(plans,worlds,cfg)['per_plan']
    joint = ref.oracle_evaluate_network(plans,worlds,cfg)['per_plan']
    for pid, row in result.items():
        assert row['joint_E'] == joint[pid]['E_status'] == 'INVALID'
        assert row['relaxed_E'] == oracle[pid]['E_independent_edge'] == 'VALID'
        assert row['block_witnesses'] == ((('id','World_L'),), (('id','World_R'),))


def test_hidden_info_by_ids_and_reordering():
    f = fx.build_hidden_info_two_plans_fixture()
    result = compare(f['plans'],f['worlds'],f['config'],block_check=block_check)['plans']
    reverse = compare(f['plans'][::-1],f['worlds'][::-1],f['config'],block_check=block_check)['plans']
    oracle = ref.oracle_evaluate_network(f['plans'],f['worlds'],f['config'])['per_plan']
    for pid,row in result.items():
        assert row['worlds'] == reverse[pid]['worlds']
        assert row['joint_E'] == oracle[pid]['E_status'] == 'VALID'
        for wid,pair in row['worlds'].items():
            assert pair['joint'] == oracle[pid]['world_statuses'][wid[1]]


@pytest.mark.parametrize('cap', range(5))
def test_caps(cap):
    plans,worlds,cfg = scenario()
    result = compare(plans,worlds,cfg,block_check=block_check,max_block_checks=cap)
    assert result['blocks_attempted'] == min(4,cap)
    row = result['plans'][plans[0]['id']]
    assert row['relaxed_E'] == ('VALID' if cap == 4 else 'UNKNOWN')
    assert row['joint_E'] == ('INVALID' if cap >= 3 else 'UNKNOWN')
    zero = compare(plans,worlds,cfg,block_check=block_check,max_pair_checks=0)
    assert zero['blocks_attempted'] == 0
    assert zero['plans'][plans[0]['id']]['joint_E'] == 'UNKNOWN'


@pytest.mark.parametrize('bad', [None, {}, {'status':'BOGUS'}, {'status':True}])
def test_callback_bad(bad):
    plans,worlds,cfg = scenario()
    assert compare(plans,worlds,cfg,block_check=lambda *a:bad)['plans'][plans[0]['id']]['relaxed_E']=='UNKNOWN'


def test_exception_and_invalid_dominates():
    plans,worlds,cfg = scenario()
    def check(p,w,c,b):
        if b == 0:
            raise RuntimeError('synthetic')
        return {'status':'INVALID'}
    row = compare(plans,worlds,cfg,block_check=check)['plans'][plans[0]['id']]
    assert row['joint_E'] == row['relaxed_E'] == 'INVALID'
    assert row['worlds'][('id','World_L')]['blocks'][0]['reason']=='callback_exception'


def test_one_pass_unknown_and_exact_cases():
    f = fx.build_malformed_vs_unknown_fixtures()
    for w in [f['valid_world'], *f['unknown_worlds'], None]:
        result = compare([f['valid_plan']],[w],f['config'],block_check=block_check)['plans'][f['valid_plan']['id']]
        expected = ref.oracle_evaluate_execution(f['valid_plan'],w,f['config'])['status']
        assert result['joint_E'] == result['relaxed_E'] == expected
    for p in f['malformed_plans']:
        if p['id'] == 'm_chain':
            assert compare([p],[f['valid_world']],f['config'],block_check=block_check)['plans'][p['id']]['joint_E'] == 'INVALID'
            continue  # RTON-toy.1.1 explicitly moves impossible chain out of malformed declarations.
        with pytest.raises(ValueError):
            compare([p],[f['valid_world']],f['config'],block_check=block_check)


def test_impossible_contract_differences():
    plans,worlds,cfg = scenario()
    for change in ({'receive':1}, {'receive':7}, {'release':3,'receive':2}):
        p = deepcopy(plans[0]); p['passes'][0].update(change)
        assert validate(p,cfg) == 'INVALID'
        with pytest.raises(ValueError):
            ref.parse_plan(p,ref.parse_config(cfg))
        assert compare([p],worlds,cfg,block_check=block_check)['plans'][p['id']]['joint_E']=='INVALID'
    p = deepcopy(plans[0]); p['passes'][1]['passer']='a1'
    assert validate(p,cfg)=='INVALID'
    for value in (-1, True, 1.0):
        p = deepcopy(plans[0]); p['passes'][0]['release']=value
        with pytest.raises(ValueError): validate(p,cfg)


def test_duplicate_ids_endpoints_and_missing_domain():
    plans,worlds,cfg = scenario()
    for pp,ww in ((plans*2,worlds),(plans,worlds*2),(plans,[]),([],worlds)):
        with pytest.raises(ValueError): compare(pp,ww,cfg,block_check=block_check)
    duplicate = {**plans[0],'id':'duplicate_endpoint'}
    result = compare([*plans,duplicate],worlds,cfg,block_check=block_check)
    assert len(result['plans'])==2  # API deliberately reports no endpoint counts.
    assert result['plans'][duplicate['id']]['worlds']==result['plans'][plans[0]['id']]['worlds']


def test_hold_fixtures_reference():
    f = fx.build_dwell_and_hold_failure_fixtures()
    for pk in ('plan_valid_2pass','plan_insufficient_mid_dwell','plan_insufficient_final_dwell','plan_ball_drifts_in_hold'):
        for wk in ('world_clean','world_contact_during_dwell','world_contact_during_final_hold'):
            p,w = f[pk],f[wk]
            row = compare([p],[w],f['config'],block_check=block_check)['plans'][p['id']]
            assert row['joint_E']==ref.oracle_evaluate_execution(p,w,f['config'])['status']

@pytest.mark.parametrize('values', list(product(S, repeat=4)))
def test_comparator_three_valued(values):
    plans,worlds,cfg = scenario()
    table = {'World_L':values[:2], 'World_R':values[2:]}
    def check(p,w,c,b):
        return {'status':table[w['id']][b], 'evidence':{'world':w['id'],'block':b}}
    result = compare(plans,worlds,cfg,block_check=check)['plans'][plans[0]['id']]
    assert result['joint_E']==existential(conjunction(r) for r in table.values())
    assert result['relaxed_E']==conjunction(existential(r[i] for r in table.values()) for i in range(2))


@pytest.mark.parametrize('cap', [-1, True, 0.5, '1'])
def test_bad_cap(cap):
    plans,worlds,cfg=scenario()
    with pytest.raises(ValueError): compare(plans,worlds,cfg,block_check=block_check,max_block_checks=cap)


def test_inputs_preserved_and_same_paths():
    plans,worlds,cfg=scenario()
    before=deepcopy((plans,worlds,cfg))
    seen=[]
    def check(p,w,c,b):
        assert (p,w,c)==(plans[0],worlds[0] if w['id']=='World_L' else worlds[1],cfg)
        seen.append((w['id'],b))
        p['ball_path'].clear()  # isolated callback receives a copy
        return {'status':'VALID'}
    compare(plans,worlds,cfg,block_check=check)
    assert (plans,worlds,cfg)==before
    assert seen==[('World_L',0),('World_L',1),('World_R',0),('World_R',1)]

@pytest.mark.parametrize('patch', [{'min_dwell':0},{'horizon':True},{'contact_radius':-1},{'capture_speed_limit':0.5},{'max_pair_checks':False},{'roster':{} }])
def test_invalid_config(patch):
    plans,worlds,cfg=scenario()
    with pytest.raises(ValueError): compare(plans,worlds,{**cfg,**patch},block_check=block_check)
