"""Matched partition/cap baseline acceptance. No production imports at module load."""
from copy import deepcopy
from v3.rton.acceptance.gates_034 import fixture, conjunction, existential
from v3.rton.acceptance.analytic_cases import independent_check_control, independent_check_flight
from v3.rton.oracle.fixtures import build_hidden_info_two_plans_fixture


def independent_blocks(plan,world,config):
    paths=world['player_paths']; ball=plan['ball_path']; passes=plan['passes']
    opponents={k:v for k,v in paths.items() if config['roster'][k]!=config['roster'][plan['initial_holder']]}
    radius=config['contact_radius']; speed=config['capture_speed_limit']
    def control(holder,a,b): return independent_check_control(ball,paths[holder],opponents,a,b,radius)['status']
    def flight(p): return independent_check_flight(ball,paths[p['receiver']],opponents,p['release'],p['receive'],radius,speed)['status']
    first=passes[0]
    end=passes[1]['release'] if len(passes)==2 else config['horizon']
    b0=conjunction([control(plan['initial_holder'],0,first['release']),flight(first),control(first['receiver'],first['receive'],end)])
    if len(passes)==1: return [b0]
    second=passes[1]
    return [b0,conjunction([flight(second),control(second['receiver'],second['receive'],config['horizon'])])]


def baseline_cases():
    p,w,c=fixture()
    mid={**w,'id':'mid','player_paths':{**w['player_paths'],'b':[[0,10,-25],[6,10,35]]}}
    first={**w,'id':'first','player_paths':{**w['player_paths'],'b':[[0,5,-15],[6,5,45]]}}
    final={**w,'id':'final','player_paths':{**w['player_paths'],'b':[[0,20,-50],[6,20,10]]}}
    # At t=3 defender touches held ball at x=10 exactly: both closed blocks fail.
    boundary={**w,'id':'boundary','player_paths':{**w['player_paths'],'b':[[0,10,-30],[6,10,30]]}}
    p1,w1,c1=fixture(True)
    hidden=build_hidden_info_two_plans_fixture()
    cases={'partition':dict(args=([p],[mid,first],c),blocks={('p','mid'):['INVALID','VALID'],('p','first'):['INVALID','VALID']}),
           'latent':dict(args=([p],[mid,final],c),blocks={('p','mid'):['INVALID','VALID'],('p','final'):['VALID','INVALID']}),
           'one_pass':dict(args=([p1],[w1],c1),blocks={('p','clean'):['VALID']}),
           'boundary':dict(args=([p],[boundary],c),blocks={('p','boundary'):['INVALID','INVALID']})}
    plans=hidden['plans']; worlds=hidden['worlds']; config=hidden['config']
    cases['hidden']=dict(args=(plans,worlds,config),blocks={(p['id'],w['id']):independent_blocks(p,w,config) for p in plans for w in worlds})
    return cases


def expected_baseline(plans,worlds,config,blocks,*,max_pair_checks=None,max_block_checks=None):
    pair_cap=config['max_pair_checks'] if max_pair_checks is None else max_pair_checks
    used=0; block_used=0; out={}
    for p in plans:
        rows={}
        for w in worlds:
            allow=used<pair_cap
            if allow: used+=1
            values=[]
            for i in range(len(p['passes'])):
                if allow and (max_block_checks is None or block_used<max_block_checks):
                    status=blocks[p['id'],w['id']][i]; block_used+=1
                else: status='UNKNOWN'
                values.append({'status':status})
            rows[('id',w['id'])]={'blocks':values,'joint':conjunction([v['status'] for v in values])}
        be=[existential([r['blocks'][i]['status'] for r in rows.values()]) for i in range(len(p['passes']))]
        out[p['id']]={'worlds':rows,'joint_E':existential([r['joint'] for r in rows.values()]),'relaxed_E':conjunction(be),'block_E':be,
                      'joint_witnesses':[k for k,v in rows.items() if v['joint']=='VALID'],
                      'block_witnesses':[[k for k,v in rows.items() if v['blocks'][i]['status']=='VALID'] for i in range(len(be))]}
    return {'plans':out,'pairs_attempted':used,'blocks_attempted':block_used}


def check_baseline(actual,plans,worlds,config,blocks,**caps):
    expected=expected_baseline(plans,worlds,config,blocks,**caps)
    for field in ('pairs_attempted','blocks_attempted'): assert type(actual[field]) is int and actual[field]==expected[field], field
    assert set(actual['plans'])==set(expected['plans'])
    for pid,ep in expected['plans'].items():
        ap=actual['plans'][pid]
        for field in ('joint_E','relaxed_E'): assert ap[field]==ep[field], (pid,field)
        assert list(ap['block_E'])==ep['block_E']
        assert list(ap['joint_witnesses'])==ep['joint_witnesses']
        assert [list(x) for x in ap['block_witnesses']]==ep['block_witnesses']
        assert set(ap['worlds'])==set(ep['worlds'])
        for wid,ew in ep['worlds'].items():
            aw=ap['worlds'][wid]
            assert aw['joint']==ew['joint']
            assert [b['status'] for b in aw['blocks']]==[b['status'] for b in ew['blocks']]


def run_baseline(compare_production,candidate):
    rows=[]
    for name,case in baseline_cases().items():
        plans,worlds,config=case['args']
        for caps in ({},{'max_pair_checks':1},{'max_pair_checks':0},{'max_block_checks':1},{'max_block_checks':0}):
            label=name+':'+str(caps)
            try:
                before=deepcopy((plans,worlds,config))
                actual=compare_production(plans,worlds,config,**caps)
                check_baseline(actual,plans,worlds,config,case['blocks'],**caps)
                assert (plans,worlds,config)==before
                # A partial block matrix cannot be compared with completed candidate pairs.
                if 'max_block_checks' not in caps and caps.get('max_pair_checks',1)>0:
                    cc={**config,'max_pair_checks':caps.get('max_pair_checks',config['max_pair_checks'])}
                    net=candidate.evaluate_network(plans,worlds,cc)
                    for pid,row in actual['plans'].items():
                        assert row['joint_E']==net['per_plan'][pid]['E_status']
                        for (_,wid),wr in row['worlds'].items(): assert wr['joint']==net['per_plan'][pid]['world_statuses'][wid]
                if name=='latent' and not caps:
                    row=actual['plans']['p']; assert row['joint_E']=='INVALID' and row['relaxed_E']=='VALID'
                if name=='partition' and not caps:
                    row=actual['plans']['p']; assert row['joint_E']=='INVALID' and row['relaxed_E']=='INVALID'
                if name=='one_pass' and not caps:
                    row=actual['plans']['p']; assert row['joint_E']=='VALID' and row['relaxed_E']=='VALID' and len(row['block_witnesses'][0])==1
                rows.append(dict(case=label,passed=True))
            except Exception as exc: rows.append(dict(case=label,passed=False,error=type(exc).__name__+': '+str(exc)))
    return rows
