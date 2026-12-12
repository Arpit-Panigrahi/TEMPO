from itertools import product
import pytest
from v3.rton.engine.sequence import evaluate_execution, evaluate_network, quantify


def fixture():
    config = dict(horizon=5, roster={'a':'home','b':'home','c':'away'}, contact_radius=0, capture_speed_limit=10, min_dwell=1, max_pair_checks=100)
    plan = dict(id='p', initial_holder='a', ball_path=[(0,0,0),(1,1,0),(5,1,0)], passes=[dict(passer='a',receiver='b',release=0,receive=1)])
    world = dict(id='w',complete=True,quality_ok=True,player_paths={k:[(0,i,0),(5,i,0)] for i,k in enumerate('abc')})
    return plan, world, config


def good(*args):
    return dict(status='VALID',reason='stub',evidence={})


@pytest.mark.parametrize('n',[1,2,3])
def test_truth_tables(n):
    for states in product(('VALID','INVALID','UNKNOWN'), repeat=n):
        e,r=quantify(states)
        assert e == ('VALID' if 'VALID' in states else 'INVALID' if all(s=='INVALID' for s in states) else 'UNKNOWN')
        assert r == ('INVALID' if 'INVALID' in states else 'VALID' if all(s=='VALID' for s in states) else 'UNKNOWN')


def test_coverage_order():
    p,w,c=fixture(); calls=[]
    def flight(*args):
        calls.append(('f',args)); return good()
    def control(*args):
        calls.append(('c',args)); return good()
    assert evaluate_execution(p,w,c,flight_check=flight,control_check=control)['status']=='VALID'
    assert [(kind,args[3],args[4]) for kind,args in calls]==[('c',0,0),('f',0,1),('c',1,5)]
    assert all(set(args[2])=={'c'} for _,args in calls)
    assert all(args[0]==calls[0][1][0] for _,args in calls)


def test_missing_and_unsupported():
    p,w,c=fixture(); w['player_paths'].pop('c')
    assert evaluate_execution(p,w,c,flight_check=good,control_check=good)['status']=='UNKNOWN'
    p,w,c=fixture(); w['player_paths']['c']=[(0,2,0),(2,3,0),(5,2,0)]
    assert evaluate_execution(p,w,c,flight_check=good,control_check=good)['status']=='UNKNOWN'


def test_errors_cap_duplicates():
    p,w,c=fixture(); c['horizon']=5.0
    with pytest.raises(ValueError): evaluate_execution(p,w,c,flight_check=good,control_check=good)
    p,w,c=fixture(); c['max_pair_checks']=1
    result=evaluate_network([p,dict(p,id='duplicate')],[w,dict(w,id='w2')],c,flight_check=good,control_check=good)
    assert result['pairs_checked']==1
    assert result['plans'][0]['E']=='VALID'
    assert result['plans'][0]['R']=='UNKNOWN'

def test_two_pass_fixed_world_dedup():
    p,w,c=fixture()
    p['passes'].append(dict(passer='b',receiver='a',release=2,receive=3))
    p['ball_path']=[(0,0,0),(1,1,0),(2,1,0),(3,0,0),(5,0,0)]
    calls=[]
    def checker(*args):
        calls.append(args)
        return good()
    out=evaluate_network([p,dict(p,id='duplicate')],[w],c,flight_check=checker,control_check=checker)
    assert [(a[3],a[4]) for a in calls[:5]]==[(0,0),(0,1),(1,2),(2,3),(3,5)]
    assert out['endpoint_bounds'][0]['E']=={'lower':1,'upper':1}
    assert out['endpoint_bounds'][0]['worldwise']==[{'lower':1,'upper':1}]


@pytest.mark.parametrize('state',['INVALID','UNKNOWN'])
def test_callback_propagation(state):
    p,w,c=fixture()
    def check(*args): return dict(status=state,reason='controlled',evidence={})
    assert evaluate_execution(p,w,c,flight_check=check,control_check=good)['status']==state


@pytest.mark.parametrize('change',[{'receive':5},{'release':-1},{'receiver':'a'},{'receiver':'c'}])
def test_invalid_physics(change):
    p,w,c=fixture(); p['passes'][0].update(change)
    assert evaluate_execution(p,w,c,flight_check=good,control_check=good)['status']=='INVALID'


@pytest.mark.parametrize('value',[True,0.5,'nan','1/0'])
def test_inexact_config(value):
    p,w,c=fixture(); c['contact_radius']=value
    with pytest.raises(ValueError): evaluate_execution(p,w,c,flight_check=good,control_check=good)
