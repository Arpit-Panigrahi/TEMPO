"""Versioned synthetic contract regression tests; legacy sources stay frozen."""
import pytest
from v3.rton.engine.test_sequence import fixture, good
from v3.rton.integration import certified_v1_1 as api

@pytest.mark.parametrize('change', [{'receiver':'a'}, {'receiver':'ghost'}, {'release':-1}, {'receive':-1}, {'release':True}])
def test_malformed(change):
    p,w,c=fixture()
    p={**p,'passes':[{**p['passes'][0],**change}]}
    with pytest.raises(ValueError): api.evaluate_execution(p,w,c)

@pytest.mark.parametrize('bad',[None,[],{}, {'status':'VALID','reason':'x','evidence':{'x':0.1}}])
def test_bad_callback_never_proves(bad):
    p,w,c=fixture()
    out=api.evaluate_execution(p,w,c,flight_check=lambda *a:bad,control_check=good)
    assert out['status']=='UNKNOWN'

def test_exception_unknown():
    p,w,c=fixture()
    def broken(*a): raise RuntimeError('private detail')
    out=api.evaluate_execution(p,w,c,flight_check=broken,control_check=good)
    assert out['status']=='UNKNOWN'
    assert 'private detail' not in str(out)

@pytest.mark.parametrize('last',['VALID','INVALID'])
def test_unknown_conjunction(last):
    p,w,c=fixture()
    def control(*a): return dict(status='UNKNOWN' if a[3]==0 else last,reason='test',evidence={})
    out=api.evaluate_execution(p,w,c,flight_check=good,control_check=control)
    assert out['status']==('INVALID' if last=='INVALID' else 'UNKNOWN')

@pytest.mark.parametrize('which',['plan','world'])
def test_duplicate_ids(which):
    p,w,c=fixture()
    with pytest.raises(ValueError): api.evaluate_network([p,p] if which=='plan' else [p],[w,w] if which=='world' else [w],c)

def test_empty_plans_invalid_config():
    _,w,c=fixture()
    with pytest.raises(ValueError): api.evaluate_network([],[w],{**c,'min_dwell':0})

def test_declared_impossible_order_invalid():
    p,w,c=fixture()
    p={**p,'passes':[{**p['passes'][0],'release':2,'receive':1}]}
    assert api.evaluate_execution(p,w,c)['status']=='INVALID'

def test_production_and_provenance():
    p,w,c=fixture()
    out=api.evaluate_network([p],[w],c)
    row=out['plans'][0]
    assert row['E']==row['R']=='VALID'
    assert row['witness']=='w'
    assert row['pairs'][0]['plan_id']=='p'
    assert row['pairs'][0]['world_id']=='w'

def test_bad_world_id_unknown():
    p,w,c=fixture()
    assert api.evaluate_execution(p,{**w,'id':''},c)['status']=='UNKNOWN'

def test_canonical_redundant_knots_and_endpoint_sets():
    from v3.rton.oracle.fixtures import build_dwell_and_hold_failure_fixtures
    f=build_dwell_and_hold_failure_fixtures()
    p,w,c=f['plan_valid_2pass'],f['world_clean'],f['config']
    from fractions import Fraction as Q
    a,b=p['ball_path'][1:3]
    mid=[str((Q(x)+Q(y))/2) for x,y in zip(a,b)]
    p2={**p,'id':'equivalent','ball_path':p['ball_path'][:2]+[mid]+p['ball_path'][2:]}
    out=api.evaluate_network([p,p2],[w],c)
    assert len(out['first_action_bounds'])==1
    b=next(iter(out['first_action_bounds'].values()))
    assert b['E_certified_in_count']==b['R_certified_in_count']==1

@pytest.mark.parametrize('change',[{'complete':False},{'quality_ok':False},{'player_paths':{}},{'id':0.1}])
def test_world_corruption_unknown_exact(change):
    import json
    p,w,c=fixture()
    out=api.evaluate_network([p],[{**w,**change}],c)
    assert out['plans'][0]['E']=='UNKNOWN'
    assert '0.1' not in json.dumps(out)

@pytest.mark.parametrize('cap',[1,2,3])
def test_order_caps_and_provenance(cap):
    p,w,c=fixture()
    plans=[p,{**p,'id':'p2'}]; worlds=[w,{**w,'id':'w2'}]
    out=api.evaluate_network(plans,worlds,{**c,'max_pair_checks':cap})
    assert out['pairs_checked']==cap
    flat=[pair for row in out['plans'] for pair in row['pairs']]
    assert [r['status'] for r in flat]==['VALID']*cap+['UNKNOWN']*(4-cap)
    assert [(r['plan_id'],r['world_id']) for r in flat]==[('p','w'),('p','w2'),('p2','w'),('p2','w2')]

def test_all_opponents_closed_contact():
    p,w,c=fixture()
    c={**c,'roster':{**c['roster'],'d':'away'}}
    w={**w,'player_paths':{**w['player_paths'],'d':[(0,0,0),(5,0,0)]}}
    out=api.evaluate_execution(p,w,c)
    assert out['status']=='INVALID'
    assert set(out['evidence']['checks'][0]['evidence']['opponents'])=={'c','d'}

def test_primitive_minima_exact_independent():
    from v3.rton.oracle import fixtures,reference
    cases=[fixtures.build_c1_fixture()['primitive_flight'],fixtures.build_c2_fixture()['primitive_flight'],*fixtures.build_tangent_endpoint_zero_rel_vel_fixtures().values()]
    for case in cases:
        actual=api.check_flight(**case)['evidence']['opponents']
        expected=reference.oracle_check_flight(**case)['evidence']['opponents']['per_opponent']
        assert set(actual)==set(expected)
        for oid,row in actual.items():
            assert row['distance_squared']==expected[oid]['min_dist_sq']
            assert row['time']==expected[oid]['argmin_t']
            assert row['contact']==(not expected[oid]['cleared'])
