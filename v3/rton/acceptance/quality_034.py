"""Stable quality admission checks; candidate execution explicitly injected."""
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction
import json
from v3.rton.acceptance.gates_034 import assert_typed_equal, fixture
from v3.rton.acceptance.harness_v1_1 import strict_json


def run_quality(adapter,execution):
    p,w,c=fixture(one_pass=True)
    prefix={pid:[{'timestamp_sec':i*.04,'x':float(path[0][1]),'y':float(path[0][2]),'period':1} for i in range(8)] for pid,path in w['player_paths'].items()}
    base=dict(observed_prefix=prefix,scenario_world=w,roster=c['roster'],horizon=c['horizon'],prefix_cutoff_sec=.28,evaluation_frame_index=7)
    variants=[('clean',base,True)]
    for name,t in [('decimal_future',Decimal('0.32')),('tiny_decimal_future',Decimal('0.28000000000000000001')),('tiny_fraction_future',Fraction(7,25)+Fraction(1,10**20))]:
        obs={pid:samples+[{'timestamp_sec':t,'x':samples[-1]['x'],'y':samples[-1]['y'],'period':1}] for pid,samples in prefix.items()}
        variants.append((name,{**base,'observed_prefix':obs,'prefix_cutoff_sec':Decimal('0.28'),'evaluation_frame_index':8},False))
    spike=deepcopy(prefix); spike['b'][-1]['x']=500.0
    variants.append(('gross_spike',{**base,'observed_prefix':spike},False))
    variants.append(('missing_defender',{**base,'observed_prefix':{k:v for k,v in prefix.items() if k!='b'}},False))
    for value in [1.0,True,'1_0','1 / 2','nan','\u0661',Decimal('1')]:
        bad=deepcopy(w); bad['player_paths']['b'][0][1]=value
        variants.append(('invalid_path_'+repr(value),{**base,'scenario_world':bad},False))
    for flag in ('complete','quality_ok'):
        variants.append(('false_'+flag,{**base,'scenario_world':{**w,flag:False}},False))
    variants.append(('predictor_path',{**base,'path_origin':'inferred_from_measurements'},False))
    variants.append(('stale_flags',{**base,'precomputed_quality_flags':{'complete':True,'quality_ok':True}},False))
    rows=[]
    for name,kwargs,want in variants:
        before=deepcopy(kwargs)
        try:
            result=adapter.admit_toy_world(**kwargs)
            assert result['admitted'] is want
            assert kwargs==before, 'input mutated'
            if hasattr(adapter,'to_json_safe_admission'):
                json.dumps(adapter.to_json_safe_admission(result),allow_nan=False)
            assert_typed_equal(result['world']['player_paths'],kwargs['scenario_world']['player_paths'])
            if want:
                strict_json(result['world'])
                assert result['world']['id']==kwargs['scenario_world']['id']
                assert result['complete'] is True and result['quality_ok'] is True
                assert execution(p,result['world'],c)['status']=='VALID', 'clean production control not VALID'
            else:
                assert not (result['complete'] and result['quality_ok'])
                assert execution(p,result['world'],c)['status']=='UNKNOWN'
            rows.append({'case':name,'pass':True})
        except Exception as exc: rows.append({'case':name,'pass':False,'error':type(exc).__name__+': '+str(exc)})
    try:
        batch=adapter.admit_toy_worlds(observed_prefixes=[prefix,prefix],scenario_worlds=[w,w],roster=c['roster'],horizon=6,prefix_cutoff_sec=.28,evaluation_frame_index=7)
        assert batch['all_admitted'] is False and batch['rejected_count']==2
        assert all(a['admitted'] is False for a in batch['admissions'])
        clean=adapter.admit_toy_world(**base)
        future={pid:samples+[{'timestamp_sec':.32,'x':99999.,'y':99999.,'period':1}] for pid,samples in prefix.items()}
        rejected=adapter.admit_toy_world(**{**base,'observed_prefix':future})
        assert rejected['admitted'] is False, 'unsliced future input must fail closed'
        sliced=adapter.slice_observed_prefix(future,max_timestamp_sec=.28,max_frames=8)
        bounded=adapter.admit_toy_world(**{**base,'observed_prefix':sliced})
        assert bounded['admitted']==clean['admitted'] and bounded['world']==clean['world'], 'future frame beyond selected prefix leaked'
        assert bounded['diagnostics']==clean['diagnostics'], 'future diagnostics leak'
        rows.append({'case':'batch_duplicates_and_future_isolation','pass':True})
    except Exception as exc: rows.append({'case':'batch_duplicates_and_future_isolation','pass':False,'error':type(exc).__name__+': '+str(exc)})
    return rows
