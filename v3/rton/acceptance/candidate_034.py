"""Additional independent candidate gates; invoked only after writer freeze."""
from copy import deepcopy
from v3.rton.acceptance.gates_034 import fixture, check_network, observed, status_of
from v3.rton.acceptance.analytic_cases import independent_evaluate_execution


def run_callbacks(candidate):
    rows=[]
    p,w,c=fixture()
    def answer(status): return dict(status=status,reason='test',evidence={})
    def raises(*a): raise RuntimeError('private callback detail')
    cases=[('exception',raises,'UNKNOWN'),('missing_evidence',lambda *a:{'status':'VALID'},'UNKNOWN'),
           ('float_evidence',lambda *a:dict(status='VALID',reason='test',evidence={'x':.1}),'UNKNOWN'),
           ('non_string_key_evidence',lambda *a:dict(status='VALID',reason='test',evidence={1:'bad'}),'UNKNOWN'),
           ('malformed_rational_evidence',lambda *a:dict(status='VALID',reason='test',evidence={'opponents':{'b':{'time':'1_0','distance_squared':'0','contact':True}}}),'UNKNOWN'),
           ('wrong_status',lambda *a:answer('MAYBE'),'UNKNOWN'),('unknown',lambda *a:answer('UNKNOWN'),'UNKNOWN')]
    for name,callback,want in cases:
        raw=observed(candidate.evaluate_execution,p,w,c,flight_check=callback)
        actual=status_of(raw)
        rows.append(dict(case=name,passed=actual==want and 'private callback detail' not in str(raw),actual=actual,expected=want))
    # Earlier uncertainty must not hide later certified invalidity, and vice versa.
    raw=observed(candidate.evaluate_execution,p,w,c,flight_check=lambda *a:answer('UNKNOWN'),control_check=lambda *a:answer('INVALID'))
    rows.append(dict(case='invalid_overrides_unknown',passed=status_of(raw)=='INVALID',actual=status_of(raw),expected='INVALID'))
    raw2=observed(candidate.evaluate_execution,p,w,c,flight_check=lambda *a:answer('INVALID'),control_check=lambda *a:answer('UNKNOWN'))
    rows.append(dict(case='unknown_after_invalid',passed=status_of(raw2)=='INVALID',actual=status_of(raw2),expected='INVALID'))
    return rows


def network_cases():
    p,w,c=fixture(); one,_,_=fixture(True); one={**one,'id':'one'}
    knots=deepcopy(p['ball_path']); knots.insert(2,['3/2','5.0',0])
    redundant={**p,'id':'redundant','ball_path':knots}
    unknown={**w,'id':'unknown','complete':False}
    blocked={**w,'id':'blocked','player_paths':{**w['player_paths'],'b':[[0,0,0],[6,0,0]]}}
    plans=[p,one,redundant]; worlds=[w,blocked,unknown]
    matrix={(plan['id'],world['id']):independent_evaluate_execution(plan,world,c)['status'] for plan in plans for world in worlds}
    out=[(f'canonical_one_pass_cap_{cap}',plans,worlds,{**c,'max_pair_checks':cap},matrix) for cap in (1,2,4,9)]
    # Multi-group case: redundant hold+flight knots with rational equivalents, two distinct terminals in one group, and a 1-pass-only group.
    hold_knots=[[0,0,0],['1/2','0','0'],['1.0','0.0',0],['3/2','5.0',0],['2/1','1e1',0],[3,10,0],[4,20,0],[6,20,0]]
    red_eq={**p,'id':'red_eq','passes':[{'passer':'a','receiver':'r','release':' 1 ','receive':'2/1'},p['passes'][1]],'ball_path':hold_knots}
    alt_term={**p,'id':'alt_term','passes':[p['passes'][0],{'passer':'r','receiver':'s','release':3,'receive':4}],'ball_path':[[0,0,0],[1,0,0],[2,10,0],[3,10,0],[4,20,5],[6,20,5]]}
    one_solo=dict(id='one_solo',initial_holder='a',passes=[{'passer':'a','receiver':'s','release':1,'receive':2}],ball_path=[[0,0,0],[1,0,0],[2,20,0],[6,20,0]])
    w_s={**w,'id':'block_alt','player_paths':{**w['player_paths'],'b':[[0,20,-15],[6,20,15]]}}
    m_plans=[p,red_eq,alt_term,one_solo]; m_worlds=[w,w_s,blocked,unknown]
    m_matrix={(pl['id'],wo['id']):independent_evaluate_execution(pl,wo,c)['status'] for pl in m_plans for wo in m_worlds}
    out.extend([(f'multi_group_dedup_cap_{cap}',m_plans,m_worlds,{**c,'max_pair_checks':cap},m_matrix) for cap in (1,4,8,16)])
    return out


def run_networks(candidate):
    rows=[]
    for name,plans,worlds,config,matrix in network_cases():
        try:
            actual=candidate.evaluate_network(plans,worlds,config)
            check_network(actual,plans,worlds,config,matrix)
            rows.append(dict(case=name,passed=True))
        except Exception as exc: rows.append(dict(case=name,passed=False,error=type(exc).__name__+': '+str(exc)))
    return rows
