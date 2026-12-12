"""Independent explicit RTON-toy.1.1 expectations and network provenance gate."""
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction
import json
from v3.rton.acceptance.harness_v1_1 import strict_json
from v3.rton.acceptance.analytic_cases import independent_canonical_first_action_key, parse_exact_path, eval_piecewise
from v3.rton.oracle import reference


def fixture(one_pass=False):
    c=dict(horizon=6,roster={'a':'A','r':'A','s':'A','b':'B'},contact_radius=1,capture_speed_limit=15,min_dwell=1,max_pair_checks=100)
    w=dict(id='clean',complete=True,quality_ok=True,player_paths={k:[[0,x,y],[6,x,y]] for k,x,y in [('a',0,0),('r',10,0),('s',20,0),('b',0,30)]})
    passes=[dict(passer='a',receiver='r',release=1,receive=2)]
    ball=[[0,0,0],[1,0,0],[2,10,0],[6,10,0]]
    if not one_pass:
        passes=passes+[dict(passer='r',receiver='s',release=3,receive=4)]
        ball=[[0,0,0],[1,0,0],[2,10,0],[3,10,0],[4,20,0],[6,20,0]]
    return dict(id='p',initial_holder='a',passes=passes,ball_path=ball),w,c


def conjunction(states):
    return 'INVALID' if 'INVALID' in states else 'UNKNOWN' if 'UNKNOWN' in states else 'VALID'


def existential(states):
    return 'VALID' if 'VALID' in states else 'UNKNOWN' if 'UNKNOWN' in states else 'INVALID'


def expected_network(plans,worlds,config,matrix):
    """Matrix is independently supplied; do not derive expected status from output."""
    ids=[w['id'] for w in worlds]; used=min(len(plans)*len(worlds),config['max_pair_checks'])
    records=[]; per={}; groups={}
    for pi,p in enumerate(plans):
        statuses={wid:matrix[p['id'],wid] if pi*len(ids)+wi<used else 'UNKNOWN' for wi,wid in enumerate(ids)}
        e=existential(tuple(statuses.values())); r=conjunction(tuple(statuses.values()))
        witness=next((w for w,s in statuses.items() if s=='VALID'),None)
        counter=next((w for w,s in statuses.items() if s=='INVALID'),None)
        key=independent_canonical_first_action_key(p,config)
        terminal=None if len(p['passes'])==1 else [str(x) for x in eval_piecewise(parse_exact_path(p['ball_path'],label='ball'),Fraction(p['passes'][-1]['receive']))]
        per[p['id']]=dict(E_status=e,R_status=r,world_statuses=statuses,first_action_key_id=key,second_terminal_coordinate=terminal,witness=witness,counterexample=counter)
        records.append(dict(id=p['id'],E=e,R=r,witness=witness,counterexample=counter,pairs=[dict(status=statuses[w],world_id=w,world_index=i,plan_id=p['id']) for i,w in enumerate(ids)]))
        groups.setdefault(key,[]).append(p['id'])
    bounds={}
    for key,pids in groups.items():
        def coords(predicate):
            return [list(x) for x in sorted({tuple(per[pid]['second_terminal_coordinate']) for pid in pids if per[pid]['second_terminal_coordinate'] is not None and predicate(per[pid])})]
        row=dict(key=json.loads(key),key_id=key,plan_ids=pids,worldwise={})
        for q in ('E','R'):
            for label,accepted in [('certified_in',('VALID',)),('non_excluded',('VALID','UNKNOWN'))]:
                value=coords(lambda p:p[q+'_status'] in accepted)
                row[q+'_'+label+'_coords']=value; row[q+'_'+label+'_count']=len(value)
        for w in ids:
            value={}
            for label,accepted in [('certified_in',('VALID',)),('non_excluded',('VALID','UNKNOWN'))]:
                cs=coords(lambda p:p['world_statuses'][w] in accepted)
                value[label+'_coords']=cs; value[label+'_count']=len(cs)
            row['worldwise'][w]=value
        bounds[key]=row
    return dict(plans=records,per_plan=per,world_ids=ids,world_order=ids,pair_checks_used=used,pairs_checked=used,capped_pairs=len(plans)*len(worlds)-used,first_action_bounds=bounds)


def check_network(actual,plans,worlds,config,matrix):
    strict_json(actual)
    expected=expected_network(plans,worlds,config,matrix)
    for field in ('pair_checks_used','pairs_checked','capped_pairs'):
        assert type(actual[field]) is int and actual[field]==expected[field], field
    for field in ('world_ids','world_order'): assert actual[field]==expected[field], field
    assert set(actual['per_plan'])==set(expected['per_plan'])
    assert [r['id'] for r in actual['plans']]==[p['id'] for p in plans]
    for ar,er in zip(actual['plans'],expected['plans']):
        pid=er['id']; ap=actual['per_plan'][pid]; ep=expected['per_plan'][pid]
        # References in this public schema MUST be IDs, never Python indices.
        for field,status,q in [('witness','VALID','E_status'),('counterexample','INVALID','R_status')]:
            ref=ap[field]
            if ep[q]==status:
                assert type(ref) is str and ref in ep['world_statuses'] and ep['world_statuses'][ref]==status, field
            else: assert ref is None, field
            assert ar[field]==ref
        for field in ('E_status','R_status','world_statuses','first_action_key_id','second_terminal_coordinate'): assert ap[field]==ep[field], (pid,field)
        assert (ar['E'],ar['R'])==(ep['E_status'],ep['R_status'])
        assert len(ar['pairs'])==len(er['pairs'])
        for pair,exp in zip(ar['pairs'],er['pairs']):
            assert type(pair['world_index']) is int
            for field in exp: assert pair[field]==exp[field], (pid,field)
    assert_typed_equal(actual['first_action_bounds'],expected['first_action_bounds'])


def observed(fn,*args,**kwargs):
    try:
        value=fn(*deepcopy(args),**kwargs)
        return {'value':value}
    except Exception as exc:
        return {'exception':type(exc).__name__}


def status_of(result,network=False):
    if 'exception' in result: return result['exception']
    return 'EMPTY' if network and result['value'].get('per_plan')=={} else result['value'].get('status','BAD_SCHEMA')


def policy_cases():
    cases=[]
    def add(name,p,w,c,want,old,network=False,kwargs=None):
        cases.append(dict(name=name,args=([p] if not isinstance(p,list) else p,[w] if not isinstance(w,list) else w,c) if network else (p,w,c),candidate=want,oracle=old,network=network,kwargs=kwargs or {}))
    for name,index,field,value in [('broken_chain',1,'passer','a'),('zero_duration',0,'receive',1),('reversed_duration',0,'receive',0),('beyond_horizon',1,'receive',7),('overlap',1,'release',1)]:
        p,w,c=fixture(); p['passes'][index][field]=value
        add(name,p,w,c,'INVALID','ValueError')
        add(name+'_corrupt_world',p,{**w,'complete':False},c,'UNKNOWN','ValueError')
    p,w,c=fixture(); add('empty_plans',[],w,c,'EMPTY','ValueError',True)
    for name,field,value in [('negative','release',-1),('self_pass','receiver','a'),('unknown_actor','receiver','ghost')]:
        p,w,c=fixture(); p['passes'][0][field]=value
        add(name,p,w,c,'ValueError','ValueError')
        add(name+'_corrupt_world',p,{**w,'quality_ok':False},c,'ValueError','ValueError')
    for name,kind in [('duplicate_plans','plan'),('duplicate_worlds','world'),('empty_worlds','empty')]:
        p,w,c=fixture(); add(name,[p,p] if kind=='plan' else [p],[] if kind=='empty' else [w,w] if kind=='world' else [w],c,'ValueError','ValueError',True)
    for value in ['1_0','1 / 1','1\t0','nan','Infinity','-Infinity','','\u0661','1/0',True,False,1.0,Decimal('1')]:
        p,w,c=fixture(); p['passes'][0]['release']=value
        add('strict_reject_'+repr(value),p,w,c,'ValueError','VALID' if value=='\u0661' else 'ValueError')
    for value in [' 1 ','+1','1.0','1/1','1e0','10e-1']:
        p,w,c=fixture(); p['passes'][0]['release']=value
        add('strict_accept_'+repr(value),p,w,c,'VALID','VALID')
    for name in ['bad_config','bad_schema','corrupt_world','unsupported_world','corrupt_world_float_path','corrupt_world_unicode_path']:
        p,w,c=fixture()
        if name=='bad_config': c={**c,'min_dwell':0}
        if name=='bad_schema': p={**p,'passes':[]}
        if name=='corrupt_world': w={**w,'complete':False}
        if name=='unsupported_world': w['player_paths']['b']=[[0,0,30],[3,1,30],[6,0,30]]
        if name=='corrupt_world_float_path': w['player_paths']['b']=[[0,1.0,30],[6,0,30]]
        if name=='corrupt_world_unicode_path': w['player_paths']['b']=[[0,'\u0661',30],[6,0,30]]
        want='ValueError' if name in ('bad_config','bad_schema') else 'UNKNOWN'
        old='VALID' if name=='corrupt_world_unicode_path' else want
        add(name,p,w,c,want,old)
    p,w,c=fixture(); p['passes'][1]['passer']='a'; w['player_paths']['b']=[[0,1.0,30],[6,0,30]]
    add('broken_chain_float_world',p,w,c,'UNKNOWN','ValueError')
    def unknown(*a,**k): return dict(status='UNKNOWN',reason='injected uncertainty',evidence={})
    p,w,c=fixture(); add('callback_unknown_legacy_bug',p,w,c,'UNKNOWN','INVALID',kwargs={'flight_check':unknown,'control_check':unknown})
    return cases


def run_policy(candidate):
    rows=[]
    for case in policy_cases():
        old=observed(reference.oracle_evaluate_network if case['network'] else reference.oracle_evaluate_execution,*case['args'],**case['kwargs'])
        new=observed(candidate.evaluate_network if case['network'] else candidate.evaluate_execution,*case['args'],**case['kwargs'])
        a,b=status_of(new,case['network']),status_of(old,case['network'])
        rows.append(dict(case=case['name'],expected_candidate=case['candidate'],expected_oracle=case['oracle'],candidate=a,oracle=b,expected_difference=case['candidate']!=case['oracle'],passed=a==case['candidate'] and b==case['oracle']))
    return rows

def assert_typed_equal(actual,expected):
    assert type(actual) is type(expected), 'type mismatch (including bool/int)'
    if isinstance(expected,dict):
        assert set(actual)==set(expected)
        for key in expected: assert_typed_equal(actual[key],expected[key])
    elif isinstance(expected,list):
        assert len(actual)==len(expected)
        for a,b in zip(actual,expected): assert_typed_equal(a,b)
    else: assert actual==expected
