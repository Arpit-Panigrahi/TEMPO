from copy import deepcopy
from fractions import Fraction as F
import pytest
from v3.rton.empirical.scenarios.candidates_039 import build_candidates, WORLD_IDS, flight, fmt


def fixture(h='1/1'):
    states={k:dict(x_m=x,y_m='0/1',vx_mps='0/1',vy_mps='0/1') for k,x in [('A','0/1'),('B','1/1'),('D','100/1')]}
    paths={k:[['0/1',s['x_m'],'0/1'],[h,s['x_m'],'0/1']] for k,s in states.items()}
    return dict(schema_version='rton.empirical.world_bundle.v1',status='PROPOSALS_READY',reason_codes=[],anchor_key='toy|1|0',horizon_s=h,holder_id='A',config=dict(horizon=h,contact_radius='1/2',capture_speed_limit='12/1',min_dwell='1/5',max_pair_checks=576,roster={'A':'home','B':'home','D':'away'}),nominal_states=states,worlds=[dict(id=w,complete=True,quality_ok=True,player_paths=deepcopy(paths)) for w in WORLD_IDS],provenance=dict(source_kind='synthetic_fixture',origin='independent_synthetic_fixture',context={'declared_holder':'A'},diagnostics={'synthetic':True},source_prefix_digest='0'*64))


def test_blocked():
    assert build_candidates({})['status']=='BLOCKED_EVALUATION'


def test_plans_and_return():
    b=fixture(); original=deepcopy(b); r=build_candidates(b)
    assert b==original
    assert r['status']=='PROPOSALS_READY' and len(r['plans'])==64
    assert any(len(p['passes'])==1 for p in r['plans'])
    assert any(len(p['passes'])==2 and p['passes'][-1]['receiver']=='A' for p in r['plans'])
    for p in r['plans']:
        assert F('1')-F(p['passes'][-1]['receive'])>=F(1,5)
        if len(p['passes'])==2:
            assert F(p['passes'][1]['release'])-F(p['passes'][0]['receive'])>=F(1,5)
    assert r['ledger']['considered']==r['ledger']['eligible']+sum(r['ledger']['exclusions'].values())


def test_short_horizon():
    assert all(len(p['passes'])==1 for p in build_candidates(fixture('2/5'))['plans'])


def test_permutation_and_defenders():
    b=fixture(); expected=build_candidates(b)['plans']
    b['nominal_states']=dict(reversed(list(b['nominal_states'].items())))
    for w in b['worlds'][1:]:
        w['player_paths']['D']=[['0/1','200/1','0/1'],['1/1','200/1','0/1']]
    assert build_candidates(b)['plans']==expected


@pytest.mark.parametrize('cap',[0,1,64])
def test_caps(cap):
    r=build_candidates(fixture(),max_candidates=cap)
    assert len(r['plans'])==cap
    assert r['ledger']['cap_omissions']==r['ledger']['eligible']-cap


@pytest.mark.parametrize('change',['real','drift','float','quality','missing'])
def test_rejections(change):
    b=fixture()
    if change=='real': b['provenance']['source_kind']='tracking'
    if change=='drift': b['worlds'][1]['player_paths']['B'][1][1]='101/100'
    if change=='float': b['nominal_states']['B']['x_m']=1.0
    if change=='quality': b['worlds'][0]['quality_ok']=False
    if change=='missing': del b['worlds'][0]['player_paths']['D']
    assert build_candidates(b)['status']=='BLOCKED_EVALUATION'


def test_capture_boundary():
    states={'A':(F(0),)*4,'B':(F(12),F(0),F(0),F(0))}
    assert flight(states,'A','B',F(0),F(1)) is None
    states['B']=(F(12001,1000),F(0),F(0),F(0))
    assert flight(states,'A','B',F(0),F(1))=='CAPTURE_SPEED'


def test_empty_geometry():
    b=fixture()
    b['nominal_states']['B']['x_m']='0/1'
    for w in b['worlds']: w['player_paths']['B']=[['0/1','0/1','0/1'],['1/1','0/1','0/1']]
    assert build_candidates(b)['plans']==[]
