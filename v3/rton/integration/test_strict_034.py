from decimal import Decimal
from fractions import Fraction
import pytest
from v3.rton.integration import certified_v1_1 as api
from v3.rton.engine.test_sequence import fixture, good

BAD=['1_0','1 / 2','1\t0','\uff11\uff12','\u0661','nan','inf','NaN','1/0',1.0,True,Decimal('1'),float('nan'),float('inf')]
@pytest.mark.parametrize('bad',BAD)
@pytest.mark.parametrize('boundary',['config','plan','ball','world','primitive','evidence'])
def test_strict_boundaries(bad,boundary):
    p,w,c=fixture()
    if boundary=='world':
        w={**w,'player_paths':{**w['player_paths'],'c':[(0,bad,0),(5,2,0)]}}
        assert api.evaluate_execution(p,w,c)['status']=='UNKNOWN'
        assert api.evaluate_network([p],[w],c)['plans'][0]['E']=='UNKNOWN'
    elif boundary=='evidence':
        def callback(*a): return dict(status='VALID',reason='opaque reason 1_0',evidence={'relative_speed_squared':bad})
        assert api.evaluate_execution(p,w,c,flight_check=callback,control_check=good)['status']=='UNKNOWN'
    else:
        with pytest.raises(ValueError):
            if boundary=='config': api.evaluate_network([], [w], {**c,'horizon':bad})
            elif boundary=='plan': api.evaluate_execution({**p,'passes':[{**p['passes'][0],'release':bad}]},w,c)
            elif boundary=='ball': api.evaluate_execution({**p,'ball_path':[(0,bad,0),(5,1,0)]},w,c)
            else: api.check_control([(0,0,0),(5,0,0)],[(0,0,0),(5,0,0)],{},0,5,bad)

@pytest.mark.parametrize('one',[1,Fraction(1),'1','+1','2/2','1.0','1.',' .1e1 ','1E+0','\t1\n'])
def test_equivalent_forms(one):
    p,w,c=fixture()
    p={**p,'passes':[{**p['passes'][0],'receive':one}]}
    out=api.evaluate_network([p],[w],c)
    assert out['plans'][0]['E']=='VALID'
    assert out['per_plan']['p']['first_action_key_id']==api.evaluate_network([fixture()[0]],[w],c)['per_plan']['p']['first_action_key_id']

def test_world_precedence_and_metadata():
    p,w,c=fixture()
    p={**p,'passes':[{**p['passes'][0],'release':2,'receive':1}]}
    w={**w,'player_paths':{**w['player_paths'],'c':[(0,'1_0',0),(5,2,0)]}}
    assert api.evaluate_execution(p,w,c)['status']=='UNKNOWN'
    p,w,c=fixture()
    def cb(*a):return dict(status='VALID',reason='1_0 opaque',evidence={'label':'1_0 opaque','time':' 2/2 '})
    out=api.evaluate_execution(p,w,c,flight_check=cb,control_check=good)
    assert out['status']=='VALID'
    assert out['evidence']['checks'][1]['evidence']['time']=='1'

def test_numeric_evidence_missing_and_opponent_id_namespace():
    p,w,c=fixture()
    def missing(*a):return dict(status='VALID',reason='test',evidence={'time':None})
    assert api.evaluate_execution(p,w,c,flight_check=missing,control_check=good)['status']=='UNKNOWN'
    c={**c,'roster':{'a':'home','b':'home','time':'away'}}
    w={**w,'player_paths':{'a':w['player_paths']['a'],'b':w['player_paths']['b'],'time':w['player_paths']['c']}}
    assert api.evaluate_execution(p,w,c)['status']=='VALID'
