from copy import deepcopy
import json
import pytest
from v3.rton.baselines.production_adapter import compare_production, to_json_safe
from v3.rton.oracle import fixtures as fx
from v3.rton.integration.certified_v1_1 import evaluate_execution

@pytest.mark.parametrize('builder',[fx.build_latent_incompatibility_fixture,fx.build_hidden_info_two_plans_fixture])
def test_production(builder):
 f=builder(); plans=f.get('plans',[f.get('plan')]); worlds=f['worlds']; cfg=f['config']
 out=compare_production(plans,worlds,cfg)
 for p in plans:
  row=out['plans'][p['id']]
  for w in worlds:
   assert row['worlds'][('id',w['id'])]['joint']==evaluate_execution(p,w,cfg)['status']
  assert row['joint_E']!='VALID' or row['relaxed_E']=='VALID'
 json.dumps(to_json_safe(out),allow_nan=False)

def test_world_precedence():
 f=fx.build_latent_incompatibility_fixture(); p=deepcopy(f['plan']); p['passes'][1]['passer']=p['passes'][0]['passer']
 out=compare_production([p],[{'id':'bad'}],f['config'])
 assert out['plans'][p['id']]['joint_E']=='UNKNOWN'

def test_empty():
 f=fx.build_latent_incompatibility_fixture()
 assert compare_production([],f['worlds'],f['config'])['plans']=={}

@pytest.mark.parametrize('bad',['1_0','1 /2',True,1.0,'NaN'])
def test_strict(bad):
 f=fx.build_latent_incompatibility_fixture(); f['config']['horizon']=bad
 with pytest.raises(ValueError): compare_production([f['plan']],f['worlds'],f['config'])

@pytest.mark.parametrize('seed',range(24))
def test_seeded_exact_and_caps(seed):
 import random
 from fractions import Fraction
 rng=random.Random(seed); f=fx.build_latent_incompatibility_fixture()
 p=f['plan']; worlds=deepcopy(f['worlds']); cfg=f['config']
 for w in worlds:
  for actor,path in w['player_paths'].items():
   if cfg['roster'][actor]!=cfg['roster'][p['initial_holder']]:
    shift=Fraction(rng.randrange(-4,5),100)
    w['player_paths'][actor]=[(t,Fraction(x)+shift,y) for t,x,y in path]
 out=compare_production([p],worlds,cfg)
 for w in worlds:
  assert out['plans'][p['id']]['worlds'][('id',w['id'])]['joint']==evaluate_execution(p,w,cfg)['status']
 from v3.rton.integration.certified_v1_1 import evaluate_network
 cap=1; actual=evaluate_network([p],worlds,{**cfg,'max_pair_checks':cap})
 capped=compare_production([p],worlds,cfg,max_pair_checks=cap)
 assert capped['pairs_attempted']==actual['pair_checks_used']==cap
 for index,w in enumerate(worlds):
  assert capped['plans'][p['id']]['worlds'][('id',w['id'])]['joint']==actual['plans'][0]['pairs'][index]['status']

@pytest.mark.parametrize('kind',['zero','reverse','beyond','overlap','chain'])
def test_impossible_policy(kind):
 f=fx.build_latent_incompatibility_fixture(); p=deepcopy(f['plan']); first,second=p['passes']
 if kind=='zero': first['receive']=first['release']
 if kind=='reverse': first['release']=first['receive']+1
 if kind=='beyond': second['receive']=f['config']['horizon']+1
 if kind=='overlap': second['release']=first['release']
 if kind=='chain': second['passer']=first['passer']
 out=compare_production([p],f['worlds'],f['config'])
 assert out['plans'][p['id']]['joint_E']=='INVALID'
 from v3.rton.oracle.reference import oracle_evaluate_network
 with pytest.raises(ValueError): oracle_evaluate_network([p],f['worlds'],f['config'])

@pytest.mark.parametrize('which',['plans','worlds'])
def test_duplicates(which):
 f=fx.build_latent_incompatibility_fixture(); ps=[f['plan']]; ws=f['worlds']
 if which=='plans': ps=ps+ps
 else: ws=ws+ws
 with pytest.raises(ValueError): compare_production(ps,ws,f['config'])

def test_latent_witnesses_and_block_cap():
 f=fx.build_latent_incompatibility_fixture(); p=f['plan']
 row=compare_production([p],f['worlds'],f['config'])['plans'][p['id']]
 assert (row['joint_E'],row['relaxed_E'])==('INVALID','VALID')
 assert row['block_witnesses']==((('id','World_L'),),(('id','World_R'),))
 out=compare_production([p],f['worlds'],f['config'],max_block_checks=1)
 assert out['blocks_attempted']==1
 assert out['pairs_attempted']==len(f['worlds'])
