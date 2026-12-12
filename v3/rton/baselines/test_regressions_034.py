from copy import deepcopy
from fractions import Fraction as Q
from decimal import Decimal
import json
import pytest
from v3.rton.baselines import production_adapter as adapter
from v3.rton.baselines.fixtures_034 import partition_fixture, one_pass_fixture
from v3.rton.integration import certified_v1_1 as candidate
from v3.rton.oracle import reference


def matrix(plan, worlds, config):
    return adapter.compare_production([plan],worlds,config)['plans'][plan['id']]


def test_partition_actual_geometry():
    p,ws,c=partition_fixture(); row=matrix(p,ws,c)
    assert [[b['status'] for b in row['worlds'][('id',w['id'])]['blocks']] for w in ws]==[['INVALID','VALID'],['INVALID','VALID']]
    assert row['joint_E']==row['relaxed_E']=='INVALID'
    assert row['block_witnesses']==((),(('id','A'),('id','B')))
    for w,time,index in zip(ws,('3','3/2'),(2,1)):
        pair=row['worlds'][('id',w['id'])]
        contact=pair['blocks'][0]['evidence']['checks'][index]['evidence']['opponents']['d']
        assert contact==dict(time=time,distance_squared='0',contact=True)
        assert pair['joint']==candidate.evaluate_execution(p,w,c)['status']=='INVALID'
    other=reference.oracle_evaluate_independent_edges([p],ws,c)['per_plan'][p['id']]
    assert other['edge0_world_statuses']==['VALID','INVALID']
    assert other['edge1_world_statuses']==['INVALID','VALID']
    assert other['E_independent_edge']=='VALID'
    assert reference.oracle_evaluate_network([p],ws,c)['per_plan'][p['id']]['E_status']=='INVALID'


def test_one_pass_identity_and_transport():
    p,w,c=one_pass_fixture(); worlds=[w,{**w,'id':'other'}, {'id':'missing'}]
    out=adapter.compare_production([p],worlds,c); row=out['plans'][p['id']]
    assert row['joint_E']==row['relaxed_E']=='VALID'
    assert row['joint_witnesses']==row['block_witnesses'][0]==(('id','clear'),('id','other'))
    for world in worlds:
        assert row['worlds'][('id',world['id'])]['joint']==candidate.evaluate_execution(p,world,c)['status']
    safe=json.loads(json.dumps(adapter.to_json_safe(out),allow_nan=False))
    assert safe['plans']['one']['joint_witnesses']==[['id','clear'],['id','other']]
    assert {tuple(r['world_key']):{k:v for k,v in r.items() if k!='world_key'} for r in safe['plans']['one']['worlds']}==json_roundtrip_rows(row)


def json_roundtrip_rows(row):
    return {k:json.loads(json.dumps(v)) for k,v in row['worlds'].items()}


@pytest.mark.parametrize('name,x,y,expected',[('release',0,'1/10','INVALID'),('tangent',1,'1/10','INVALID'),('inside',1,'999/10000','INVALID'),('outside',1,'1001/10000','VALID'),('final',2,'1/10','INVALID')])
def test_closed_contact_and_near_boundary(name,x,y,expected):
    p,w,c=one_pass_fixture(); w['player_paths']['d']=[(0,x,y),(6,x,y)]
    row=matrix(p,[w],c)
    assert row['joint_E']==row['relaxed_E']==candidate.evaluate_execution(p,w,c)['status']==expected
    flight=row['worlds'][('id',w['id'])]['blocks'][0]['evidence']['checks'][1]
    hit=flight['evidence']['opponents']['d']
    assert Q(hit['distance_squared'])==Q(y)**2
    assert Q(hit['time'])==1+Q(x,2)
    assert hit['contact']==(Q(y)<=Q(1,10))


def test_shared_release_boundary_and_interior_hold_contact():
    p,ws,c=partition_fixture(); w=deepcopy(ws[0]); w['player_paths']['d']=[(0,2,-4),(6,2,2)]
    row=matrix(p,[w],c); blocks=row['worlds'][('id','A')]['blocks']
    assert [b['status'] for b in blocks]==['INVALID','INVALID']
    for block,index in [(0,2),(1,3)]:
        assert blocks[block]['evidence']['checks'][index]['evidence']['opponents']['d']==dict(time='4',distance_squared='0',contact=True)


def test_held_ball_drift_between_equal_endpoints():
    p,w,c=one_pass_fixture(); p['ball_path']=[(0,0,0),('1/2','1/100',0),(1,0,0),(2,2,0),(6,2,0)]
    row=matrix(p,[w],c)
    assert row['joint_E']==candidate.evaluate_execution(p,w,c)['status']=='INVALID'
    assert row['worlds'][('id','clear')]['blocks'][0]['evidence']['checks'][0]['evidence']['mismatch_time']=='1/2'


@pytest.mark.parametrize('bad',['1_0','1 /2','1\t0','NaN','inf','1/0','\u0661',True,1.0,Decimal('1')])
def test_strict_ascii_rationals(bad):
    # Direct adapter grammar check isolates concurrent candidate parser edits.
    with pytest.raises(ValueError): adapter._rational(bad)
    p,w,c=one_pass_fixture(); p['passes'][0]['release']=bad
    with pytest.raises(ValueError): matrix(p,[w],c)


@pytest.mark.parametrize('text',[' 1 ','1.0','1e0','1/1','+1'])
def test_valid_exact_strings(text):
    p,w,c=one_pass_fixture(); p['passes'][0]['release']=text
    assert matrix(p,[w],c)['joint_E']=='VALID'


@pytest.mark.parametrize('kind',['missing','incomplete','quality','roster','coverage','noncv','float','unicode'])
def test_bad_world_unknown(kind):
    p,w,c=one_pass_fixture()
    if kind=='missing': w={}
    if kind=='incomplete': w['complete']=False
    if kind=='quality': w['quality_ok']=False
    if kind=='roster': del w['player_paths']['d']
    if kind=='coverage': w['player_paths']['d']=[(0,100,100),(5,100,100)]
    if kind=='noncv': w['player_paths']['d']=[(0,100,100),(3,101,100),(6,100,100)]
    if kind=='float': w['player_paths']['d']=[(0,100.0,100),(6,100,100)]
    if kind=='unicode': w['player_paths']['d']=[(0,'\u0661\u0660\u0660',100),(6,100,100)]
    assert matrix(p,[w],c)['joint_E']=='UNKNOWN'


def test_caps_and_tagged_missing_identity():
    p,w,c=one_pass_fixture(); worlds=[{}, {**w,'id':'unknown-world-0'},w]
    out=adapter.compare_production([p],worlds,c,max_pair_checks=2)
    row=out['plans']['one']; assert list(row['worlds'])==[('missing',0),('id','unknown-world-0'),('id','clear')]
    assert row['joint_witnesses']==(('id','unknown-world-0'),)
    actual=candidate.evaluate_network([p],worlds,{**c,'max_pair_checks':2})
    assert [r['joint'] for r in row['worlds'].values()]==[r['status'] for r in actual['plans'][0]['pairs']]
    assert out['pairs_attempted']==actual['pair_checks_used']==2
    capped=adapter.compare_production([p],worlds,c,max_block_checks=0)
    assert capped['pairs_attempted']==3 and capped['blocks_attempted']==0
    assert capped['plans']['one']['joint_E']=='UNKNOWN'
    json.dumps(adapter.to_json_safe(out),allow_nan=False)


@pytest.mark.parametrize('response',[None,{}, {'status':'VALID'}, {'status':'INVALID','reason':'bad','evidence':[]}, {'status':'VALID','reason':'bad','evidence':{'x':1.0}}, {'status':'VALID','reason':'bad','evidence':{('x',):1}}, {'status':'UNKNOWN','reason':'injected','evidence':{}}])
def test_malformed_callbacks_and_unknown(monkeypatch,response):
    p,w,c=one_pass_fixture(); monkeypatch.setattr(adapter,'check_flight',lambda *args:response)
    row=matrix(p,[w],c)
    assert row['joint_E']==row['relaxed_E']=='UNKNOWN'
    json.dumps(adapter.to_json_safe(adapter.compare_production([p],[w],c)),allow_nan=False)


@pytest.mark.parametrize('error',[RuntimeError,ValueError,MemoryError,TimeoutError])
def test_callback_exception(monkeypatch,error):
    def fail(*args): raise error('synthetic')
    p,w,c=one_pass_fixture(); monkeypatch.setattr(adapter,'check_flight',fail)
    assert matrix(p,[w],c)['joint_E']=='UNKNOWN'


def test_invalid_overrides_unknown_and_frozen_injection_policy(monkeypatch):
    p,ws,c=partition_fixture()
    unknown=lambda *args:dict(status='UNKNOWN',reason='injected',evidence={})
    monkeypatch.setattr(adapter,'check_flight',unknown)
    row=matrix(p,ws,c)
    assert [[b['status'] for b in row['worlds'][('id',w['id'])]['blocks']] for w in ws]==[['INVALID','UNKNOWN'],['UNKNOWN','UNKNOWN']]
    assert row['joint_E']=='UNKNOWN'
    for w in ws:
        assert row['worlds'][('id',w['id'])]['joint']==candidate.evaluate_execution(p,w,c,flight_check=unknown)['status']
    p,w,c=one_pass_fixture()
    assert candidate.evaluate_execution(p,w,c,flight_check=unknown)['status']=='UNKNOWN'
    assert reference.oracle_evaluate_execution(p,w,c,flight_check=unknown)['status']=='INVALID'

def test_later_invalid_overrides_earlier_unknown(monkeypatch):
    p,ws,c=partition_fixture()
    unknown=lambda *args:dict(status='UNKNOWN',reason='injected control',evidence={})
    monkeypatch.setattr(adapter,'check_control',unknown)
    row=matrix(p,ws,c)
    assert [[b['status'] for b in row['worlds'][('id',w['id'])]['blocks']] for w in ws]==[['UNKNOWN','UNKNOWN'],['INVALID','UNKNOWN']]
    for w in ws:
        assert row['worlds'][('id',w['id'])]['joint']==candidate.evaluate_execution(p,w,c,control_check=unknown)['status']


def test_inputs_and_export_preserve_all_evidence():
    p,ws,c=partition_fixture(); before=deepcopy((p,ws,c))
    raw=adapter.compare_production([p],ws,c); saved=deepcopy(raw)
    safe=adapter.to_json_safe(raw)
    assert (p,ws,c)==before and raw==saved
    exported=safe['plans']['partition']
    assert {tuple(r['world_key']):{k:v for k,v in r.items() if k!='world_key'} for r in exported['worlds']}==json_roundtrip_rows(raw['plans']['partition'])
    assert exported['block_witnesses']==[[],[['id','A'],['id','B']]]
    assert exported['joint_witnesses']==[]
