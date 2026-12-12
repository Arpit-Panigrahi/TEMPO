"""Batch 03.4 gate rejection tests; production writers are never imported."""
from copy import deepcopy
from types import SimpleNamespace
import pytest
from v3.rton.acceptance.gates_034 import fixture, expected_network, check_network, policy_cases, run_policy
from v3.rton.acceptance.quality_034 import run_quality
from v3.rton.acceptance.baseline_034 import baseline_cases, expected_baseline, check_baseline


def test_clean_network():
    p,w,c=fixture(); out=expected_network([p],[w],c,{(p['id'],w['id']):'VALID'})
    check_network(out,[p],[w],c,{(p['id'],w['id']):'VALID'})

@pytest.mark.parametrize('mutation', ['missing_witness','bool_witness','negative_witness','out_of_range','wrong_id','missing_counterexample','pair_index','pair_id','pair_status','duplicate_plan','extra_world','cap_bool','cap_wrong','coords','group','key','float'])
def test_network_rejects(mutation):
    p,w,c=fixture(); w2={**w,'id':'blocked'}; matrix={(p['id'],w['id']):'VALID',(p['id'],'blocked'):'INVALID'}
    out=expected_network([p],[w,w2],c,matrix); row=out['plans'][0]; entry=out['per_plan'][p['id']]; key=next(iter(out['first_action_bounds']))
    if mutation=='missing_witness': entry.pop('witness')
    elif mutation=='bool_witness': entry['witness']=True
    elif mutation=='negative_witness': entry['witness']=-1
    elif mutation=='out_of_range': entry['witness']=2
    elif mutation=='wrong_id': entry['witness']='blocked'
    elif mutation=='missing_counterexample': entry.pop('counterexample')
    elif mutation=='pair_index': row['pairs'][0]['world_index']=False
    elif mutation=='pair_id': row['pairs'][0]['world_id']='blocked'
    elif mutation=='pair_status': row['pairs'][0]['status']='INVALID'
    elif mutation=='duplicate_plan': out['plans'].append(deepcopy(row))
    elif mutation=='extra_world': entry['world_statuses']['extra']='VALID'
    elif mutation=='cap_bool': out['pair_checks_used']=True
    elif mutation=='cap_wrong': out['capped_pairs']=1
    elif mutation=='coords': out['first_action_bounds'][key]['E_certified_in_coords']=[['99','0']]
    elif mutation=='group': out['first_action_bounds'][key]['plan_ids']*=2
    elif mutation=='key': out['first_action_bounds'][key]['key']['receiver']='b'
    elif mutation=='float': out['leak']=0.1
    with pytest.raises((AssertionError,KeyError)): check_network(out,[p],[w,w2],c,matrix)


def test_quality_real_adapter_stub_execution():
    from v3.rton.quality_gate import adapter
    def execution(p,w,c): return {'status':'VALID' if w['complete'] and w['quality_ok'] else 'UNKNOWN'}
    rows=run_quality(adapter,execution)
    assert rows and all(r['pass'] for r in rows), rows


def test_quality_false_clean_rejected():
    from v3.rton.quality_gate import adapter
    def reject_clean(**kwargs): return {**adapter.admit_toy_world(**kwargs),'admitted':False}
    fake=SimpleNamespace(admit_toy_world=reject_clean,admit_toy_worlds=adapter.admit_toy_worlds)
    assert not all(r['pass'] for r in run_quality(fake,lambda *a:{'status':'VALID'}))

@pytest.mark.parametrize('name', ['partition','latent','one_pass','boundary','hidden'])
def test_baseline_mutations(name):
    case=baseline_cases()[name]; p,w,c=case['args']; expected=expected_baseline(p,w,c,case['blocks'])
    check_baseline(expected,p,w,c,case['blocks'])
    bad=deepcopy(expected); first=next(iter(bad['plans'].values())); world=next(iter(first['worlds'].values()))
    world['blocks'][0]['status']='UNKNOWN'
    with pytest.raises(AssertionError): check_baseline(bad,p,w,c,case['blocks'])

def test_policy_oracle_independent_expectations():
    from v3.rton.acceptance.gates_034 import observed,status_of
    from v3.rton.oracle import reference
    for case in policy_cases():
        fn=reference.oracle_evaluate_network if case['network'] else reference.oracle_evaluate_execution
        assert status_of(observed(fn,*case['args'],**case['kwargs']),case['network'])==case['oracle'],case['name']


def test_policy_detects_all_valid_liar():
    fake=SimpleNamespace(evaluate_execution=lambda *a,**k:{'status':'VALID'},evaluate_network=lambda *a,**k:{'per_plan':{}})
    rows=run_policy(fake)
    assert all(not r['passed'] for r in rows if r['expected_candidate'] not in ('VALID','EMPTY'))


def test_raw_enumerates_and_rejects_86():
    from v3.rton.acceptance.raw_034 import collect
    wrong=lambda *a,**k:{'status':'WRONG'}
    result=collect(SimpleNamespace(check_flight=wrong,check_control=wrong,evaluate_execution=wrong,evaluate_network=wrong))
    assert result['frozen_count']==52 and result['additional_count']==34
    assert len(result['rows'])==86 and all(r['error'] for r in result['rows'])


def test_raw_exception_allowance_is_exact():
    from v3.rton.acceptance.raw_034 import known_chain_case
    from v3.rton.oracle.fixtures import build_malformed_vs_unknown_fixtures
    from v3.rton.acceptance.run_acceptance_034 import classify_raw
    f=build_malformed_vs_unknown_fixtures(); args=(f['malformed_plans'][5],f['valid_world'],f['config'])
    assert known_chain_case('malformed_plan_5',args,{'exception':'ValueError'},{'status':'INVALID'})
    assert not known_chain_case('malformed_plan_4',args,{'exception':'ValueError'},{'status':'INVALID'})
    assert not known_chain_case('malformed_plan_5',args,{'exception':'ValueError'},{'status':'UNKNOWN'})
    policy=[dict(case='broken_chain',passed=True,candidate='INVALID',oracle='ValueError')]
    ok_rows=[dict(case=f'ok_{i}',error=None,policy_case=False) for i in range(85)]
    raw={'raw_exit':1,'frozen_count':52,'additional_count':34,'rows':[dict(case='malformed_plan_5',error='mismatch',policy_case=True),*ok_rows]}
    assert classify_raw(raw,policy)['passed']
    assert not classify_raw({'raw_exit':1,'rows':[dict(case='malformed_plan_5',error='mismatch',policy_case=True)]},policy)['passed']
    assert not classify_raw(raw,[])['passed']
    raw['rows'][-1]=dict(case='other',error='mismatch',policy_case=False)
    assert not classify_raw(raw,policy)['passed']


def test_block_partition_expectations_are_mathematical():
    from v3.rton.acceptance.baseline_034 import independent_blocks
    for case in baseline_cases().values():
        plans,worlds,config=case['args']
        for p in plans:
            for w in worlds: assert independent_blocks(p,w,config)==case['blocks'][p['id'],w['id']]

@pytest.mark.parametrize('caps',[{}, {'max_pair_checks':1},{'max_pair_checks':0},{'max_block_checks':1},{'max_block_checks':0}])
def test_baseline_caps_and_witness_mutations(caps):
    case=baseline_cases()['latent']; p,w,c=case['args']; out=expected_baseline(p,w,c,case['blocks'],**caps)
    check_baseline(out,p,w,c,case['blocks'],**caps)
    bad=deepcopy(out); bad['blocks_attempted']=True
    with pytest.raises(AssertionError): check_baseline(bad,p,w,c,case['blocks'],**caps)
    bad=deepcopy(out); bad['plans']['p']['block_witnesses']=[[],[]]
    if bad!=out:
        with pytest.raises(AssertionError): check_baseline(bad,p,w,c,case['blocks'],**caps)


def test_one_pass_and_redundant_keys_caps():
    from v3.rton.acceptance.candidate_034 import network_cases
    for name,p,w,c,m in network_cases():
        out=expected_network(p,w,c,m)
        check_network(out,p,w,c,m)
        if name.startswith('canonical_one_pass_'):
            assert len(out['first_action_bounds'])==1
            assert out['per_plan']['one']['second_terminal_coordinate'] is None
            assert out['per_plan']['p']['first_action_key_id']==out['per_plan']['redundant']['first_action_key_id']
        else:
            assert len(out['first_action_bounds'])==2
            assert out['per_plan']['one_solo']['second_terminal_coordinate'] is None
            assert out['per_plan']['p']['first_action_key_id']==out['per_plan']['red_eq']['first_action_key_id']
            assert out['per_plan']['p']['first_action_key_id']==out['per_plan']['alt_term']['first_action_key_id']
            grp=out['first_action_bounds'][out['per_plan']['p']['first_action_key_id']]
            assert grp['plan_ids']==['p','red_eq','alt_term']
            solo_grp=out['first_action_bounds'][out['per_plan']['one_solo']['first_action_key_id']]
            assert solo_grp['E_certified_in_coords']==[] and solo_grp['E_certified_in_count']==0


def test_clean_quality_wrong_execution_rejected():
    from v3.rton.quality_gate import adapter
    rows=run_quality(adapter,lambda *a:{'status':'UNKNOWN'})
    assert next(r for r in rows if r['case']=='clean')['pass'] is False

def test_raw_correct_schema_mock_retains_one_policy_difference():
    from v3.rton.oracle import reference
    from v3.rton.oracle.fixtures import build_malformed_vs_unknown_fixtures
    from v3.rton.acceptance.raw_034 import collect
    from v3.rton.acceptance.run_acceptance_034 import classify_raw
    f=build_malformed_vs_unknown_fixtures()
    def execution(*args,**kwargs):
        if args==(f['malformed_plans'][5],f['valid_world'],f['config']): return {'status':'INVALID'}
        return reference.oracle_evaluate_execution(*args)
    def network(plans,worlds,config,**kwargs):
        raw=reference.oracle_evaluate_network(plans,worlds,config)
        matrix={(p['id'],w['id']):raw['per_plan'][p['id']]['world_statuses'][w['id']] for p in plans for w in worlds}
        return expected_network(plans,worlds,config,matrix)
    def primitive(fn):
        def call(**kwargs):
            raw=fn(**kwargs)
            entries=raw['evidence']['opponents']['per_opponent']
            return {**raw,'evidence':{'opponents':{k:dict(distance_squared=v['min_dist_sq'],time=v['argmin_t'],contact=not v['cleared']) for k,v in entries.items()}}}
        return call
    fake=SimpleNamespace(evaluate_execution=execution,evaluate_network=network,check_flight=primitive(reference.oracle_check_flight),check_control=primitive(reference.oracle_check_control))
    raw=collect(fake)
    assert len(raw['rows'])==86
    failures=[r for r in raw['rows'] if r['error']]
    assert len(failures)==1,[(r.get('case'),r['error']) for r in failures]
    assert raw['raw_exit']==1 and failures[0]['case']=='malformed_plan_5'
    assert classify_raw(raw,[dict(case='broken_chain',passed=True,candidate='INVALID',oracle='ValueError')])['passed']


def test_baseline_full_lazy_gate_with_independent_mock():
    from v3.rton.acceptance.baseline_034 import run_baseline,independent_blocks
    def compare(plans,worlds,config,**caps):
        matrix={(p['id'],w['id']):independent_blocks(p,w,config) for p in plans for w in worlds}
        return expected_baseline(plans,worlds,config,matrix,**caps)
    def network(plans,worlds,config):
        from v3.rton.acceptance.gates_034 import conjunction
        matrix={(p['id'],w['id']):conjunction(independent_blocks(p,w,config)) for p in plans for w in worlds}
        return expected_network(plans,worlds,config,matrix)
    rows=run_baseline(compare,SimpleNamespace(evaluate_network=network))
    assert len(rows)==25 and all(r['passed'] for r in rows),rows


def test_runner_does_not_skip_failed_gates():
    from v3.rton.acceptance.run_acceptance_034 import run_all
    from v3.rton.quality_gate import adapter
    wrong=lambda *a,**k:{'status':'WRONG'}
    report=run_all(SimpleNamespace(evaluate_execution=wrong,evaluate_network=wrong,check_flight=wrong,check_control=wrong),adapter,wrong)
    assert report['passed'] is False
    assert set(report['gates'])=={'preservation_pre','policy','raw','provenance_networks','callbacks','quality','baseline','preservation_post','raw_policy_classification'}
    assert len(report['gates']['raw']['rows'])==86
    assert len(report['gates']['baseline'])==25

@pytest.mark.parametrize('value',[True,False,'1_0','1 / 1','\u0661','NaN',1.0])
def test_primitive_evidence_rejects_nonexact_scalar(value):
    from v3.rton.acceptance.primitive_034 import validate_primitive_evidence
    with pytest.raises((AssertionError,ValueError)):
        validate_primitive_evidence({'evidence':{'opponents':{'b':{'time':value,'distance_squared':'0','contact':True}}}})


def test_bound_bool_count_is_not_integer():
    p,w,c=fixture(); matrix={('p','clean'):'VALID'}
    out=expected_network([p],[w],c,matrix)
    next(iter(out['first_action_bounds'].values()))['E_certified_in_count']=True
    with pytest.raises(AssertionError): check_network(out,[p],[w],c,matrix)


def test_preservation_passes_real_and_catches_tampering(tmp_path,monkeypatch):
    import json
    from v3.rton.acceptance import run_acceptance_034 as runner
    rows=runner.preservation()
    assert len(rows)==280 and all(r['passed'] for r in rows)
    fake_root=tmp_path/'repo'
    (fake_root/'v3/rton/acceptance').mkdir(parents=True)
    target=fake_root/'v3/rton/oracle/x.py'
    target.parent.mkdir(parents=True)
    target.write_text('x = 1\n',encoding='utf-8')
    baseline={'oracle_hashes':{'v3/rton/oracle/x.py':{'sha256':'0'*64}},'protected_hashes':{}}
    (fake_root/'v3/rton/acceptance/preflight_baseline_hashes.json').write_text(json.dumps(baseline),encoding='utf-8')
    monkeypatch.setattr(runner,'ROOT',fake_root)
    tampered=runner.preservation()
    assert len(tampered)==1 and tampered[0]['passed'] is False


def test_policy_detects_corrupt_world_precedence_and_legacy_unknown_bug():
    def bad_precedence(*a,**k):
        p,w,c=a
        if not w.get('complete',True): return {'status':'INVALID'}
        return {'status':'VALID'}
    rows=run_policy(SimpleNamespace(evaluate_execution=bad_precedence,evaluate_network=lambda *a,**k:{'per_plan':{}}))
    row=next(r for r in rows if r['case']=='broken_chain_corrupt_world')
    assert row['passed'] is False and row['candidate']=='INVALID' and row['expected_candidate']=='UNKNOWN'
    def legacy_bug_mirror(*a,**k):
        if 'flight_check' in k: return {'status':'INVALID'}
        return {'status':'VALID'}
    rows2=run_policy(SimpleNamespace(evaluate_execution=legacy_bug_mirror,evaluate_network=lambda *a,**k:{'per_plan':{}}))
    assert next(r for r in rows2 if r['case']=='callback_unknown_legacy_bug')['passed'] is False


def test_callbacks_gate_passes_and_rejects_leaks_and_swallowing():
    from v3.rton.acceptance.candidate_034 import run_callbacks
    from v3.rton.acceptance.harness_v1_1 import strict_json
    def good_exec(p,w,c,*,flight_check=None,control_check=None):
        statuses=[]
        for cb in (flight_check,control_check):
            if cb is None: continue
            try:
                res=cb()
                strict_json(res)
                st=res.get('status')
                if st not in ('VALID','INVALID','UNKNOWN') or not isinstance(res.get('reason'),str) or not isinstance(res.get('evidence'),dict):
                    st='UNKNOWN'
                if st=='VALID' and any(isinstance(v,dict) and v.get('time')=='1_0' for v in res.get('evidence',{}).get('opponents',{}).values()):
                    st='UNKNOWN'
                statuses.append(st)
            except Exception:
                statuses.append('UNKNOWN')
        return {'status':'INVALID' if 'INVALID' in statuses else 'UNKNOWN' if 'UNKNOWN' in statuses else 'VALID'}
    rows=run_callbacks(SimpleNamespace(evaluate_execution=good_exec))
    assert len(rows)==9 and all(r['passed'] for r in rows), rows
    def leaky_exec(p,w,c,*,flight_check=None,control_check=None):
        try: flight_check()
        except Exception as exc: return {'status':'UNKNOWN','reason':str(exc)}
        return {'status':'VALID'}
    bad_rows=run_callbacks(SimpleNamespace(evaluate_execution=leaky_exec))
    assert next(r for r in bad_rows if r['case']=='exception')['passed'] is False
    assert next(r for r in bad_rows if r['case']=='invalid_overrides_unknown')['passed'] is False


def test_networks_gate_passes_and_rejects_mismapped_group():
    from v3.rton.acceptance.candidate_034 import run_networks
    from v3.rton.acceptance.analytic_cases import independent_evaluate_execution
    def good_net(plans,worlds,config):
        used=min(len(plans)*len(worlds),config['max_pair_checks'])
        matrix={}
        idx=0
        for p in plans:
            for w in worlds:
                matrix[p['id'],w['id']]=independent_evaluate_execution(p,w,config)['status'] if idx<used else 'UNKNOWN'
                idx+=1
        return expected_network(plans,worlds,config,matrix)
    rows=run_networks(SimpleNamespace(evaluate_network=good_net))
    assert len(rows)==8 and all(r['passed'] for r in rows), rows
    def mismapped_net(plans,worlds,config):
        out=good_net(plans,worlds,config)
        k=next(iter(out['first_action_bounds']))
        out['first_action_bounds']['wrong_key']=out['first_action_bounds'].pop(k)
        return out
    bad_rows=run_networks(SimpleNamespace(evaluate_network=mismapped_net))
    assert all(not r['passed'] for r in bad_rows)


def test_quality_rejects_decimal_future_and_float_promotion():
    from v3.rton.quality_gate import adapter
    def admit_future(**kwargs):
        res=adapter.admit_toy_world(**kwargs)
        return {**res,'admitted':True,'complete':True,'quality_ok':True}
    rows=run_quality(SimpleNamespace(admit_toy_world=admit_future,admit_toy_worlds=adapter.admit_toy_worlds,slice_observed_prefix=adapter.slice_observed_prefix),lambda *a:{'status':'VALID'})
    assert next(r for r in rows if r['case']=='decimal_future')['pass'] is False
    def float_promote(**kwargs):
        res=adapter.admit_toy_world(**kwargs)
        w=deepcopy(res['world']); w['player_paths']['a'][0][1]=0.0
        return {**res,'world':w}
    rows2=run_quality(SimpleNamespace(admit_toy_world=float_promote,admit_toy_worlds=adapter.admit_toy_worlds,slice_observed_prefix=adapter.slice_observed_prefix),lambda *a:{'status':'VALID'})
    assert next(r for r in rows2 if r['case']=='clean')['pass'] is False


def test_baseline_rejects_network_mismatch():
    from v3.rton.acceptance.baseline_034 import run_baseline,independent_blocks
    def compare(plans,worlds,config,**caps):
        matrix={(p['id'],w['id']):independent_blocks(p,w,config) for p in plans for w in worlds}
        return expected_baseline(plans,worlds,config,matrix,**caps)
    def wrong_network(plans,worlds,config):
        matrix={(p['id'],w['id']):'UNKNOWN' for p in plans for w in worlds}
        return expected_network(plans,worlds,config,matrix)
    rows=run_baseline(compare,SimpleNamespace(evaluate_network=wrong_network))
    assert any(not r['passed'] for r in rows)


def test_check_minimum_parallel_equal_velocity_no_earliest_root_fiction():
    from v3.rton.acceptance.harness_v1_1 import check_minimum
    ball=[[0,0,0],[2,10,0]]; opp=[[0,0,1],[2,10,1]]
    for witness_t in ('0','1','2'):
        check_minimum(ball,opp,0,2,1,{'distance_squared':'1','time':witness_t,'contact':True})
    with pytest.raises(AssertionError):
        check_minimum(ball,[[0,5,1],[2,5,1]],0,2,1,{'distance_squared':'1','time':'0','contact':True})


def test_runner_empty_list_gate_and_cli_fail_closed(tmp_path,monkeypatch):
    import subprocess, sys
    from v3.rton.acceptance import run_acceptance_034 as runner
    from v3.rton.quality_gate import adapter
    wrong=lambda *a,**k:{'status':'WRONG'}
    report=runner.run_all(SimpleNamespace(evaluate_execution=wrong,evaluate_network=wrong,check_flight=wrong,check_control=wrong),adapter,wrong)
    assert report['passed'] is False
    monkeypatch.setattr(runner,'preservation',lambda:[])
    empty_report=runner.run_all(SimpleNamespace(evaluate_execution=wrong,evaluate_network=wrong,check_flight=wrong,check_control=wrong),adapter,wrong)
    assert empty_report['passed'] is False
    out_file=tmp_path/'existing.json'
    out_file.write_text('{}',encoding='utf-8')
    no_flag=subprocess.run([sys.executable,'-B','-m','v3.rton.acceptance.run_acceptance_034','--output',str(tmp_path/'new.json')],capture_output=True,text=True)
    assert no_flag.returncode!=0
    overwrite=subprocess.run([sys.executable,'-B','-m','v3.rton.acceptance.run_acceptance_034','--enable-candidate','--output',str(out_file)],capture_output=True,text=True)
    assert overwrite.returncode!=0
