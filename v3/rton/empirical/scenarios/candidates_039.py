"""Exact, outcome-blind synthetic candidate proposals; no engine admission."""
import hashlib
import heapq
import json
import re
from fractions import Fraction as F

WORLD_IDS = ['nominal', 'pos_px', 'pos_nx', 'pos_py', 'pos_ny', 'vel_px', 'vel_nx', 'vel_py', 'vel_ny']

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)

def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()

def q(value):
    if not isinstance(value, str) or not re.fullmatch(r'-?(0|[1-9][0-9]*)/[1-9][0-9]*', value):
        raise ValueError('NONCANONICAL_RATIONAL')
    result = F(value)
    if fmt(result) != value:
        raise ValueError('NONCANONICAL_RATIONAL')
    return result

def fmt(value):
    return f'{value.numerator}/{value.denominator}'

def validate(b):
    if b['schema_version'] != 'rton.empirical.world_bundle.v1' or b['status'] != 'PROPOSALS_READY':
        raise ValueError('NONREADY_BUNDLE')
    p = b['provenance']
    if p['source_kind'] != 'synthetic_fixture' or p['origin'] != 'independent_synthetic_fixture':
        raise ValueError('SYNTHETIC_DECLARATION_REQUIRED')
    if not p['context'] or not p['diagnostics'] or not re.fullmatch('[0-9a-f]{64}', p['source_prefix_digest']):
        raise ValueError('MISSING_PROVENANCE')
    if len(b['anchor_key'].split('|')) != 3 or not all(b['anchor_key'].split('|')):
        raise ValueError('AMBIGUOUS_ANCHOR')
    h = q(b['horizon_s']); c = b['config']; roster = c['roster']; a = b['holder_id']
    if h not in (F(2,5), F(1), F(2)) or q(c['horizon']) != h:
        raise ValueError('HORIZON')
    if (c['contact_radius'], c['capture_speed_limit'], c['min_dwell'], c['max_pair_checks']) != ('1/2','12/1','1/5',576):
        raise ValueError('CONFIG')
    if a not in roster or len(set(roster.values())) != 2 or not all(isinstance(k,str) and k and isinstance(v,str) and v for k,v in roster.items()):
        raise ValueError('ROSTER')
    states = {k: tuple(q(b['nominal_states'][k][x]) for x in ('x_m','y_m','vx_mps','vy_mps')) for k in roster}
    if set(b['nominal_states']) != set(roster):
        raise ValueError('ROSTER')
    if any((x*100).denominator != 1 for s in states.values() for x in s):
        raise ValueError('LATTICE')
    if [w['id'] for w in b['worlds']] != WORLD_IDS:
        raise ValueError('WORLD_ORDER')
    for w in b['worlds']:
        if w['complete'] is not True or w['quality_ok'] is not True or set(w['player_paths']) != set(roster):
            raise ValueError('WORLD_QUALITY')
        for k, path in w['player_paths'].items():
            parsed = [[q(x) for x in row] for row in path]
            if len(parsed)!=2 or any(len(row)!=3 for row in parsed) or [row[0] for row in parsed] != [0,h]:
                raise ValueError('PATH')
            if w['id']=='nominal' or roster[k]==roster[a]:
                if parsed != [[F(0),*position(states[k],F(0))],[h,*position(states[k],h)]]:
                    raise ValueError('FOCAL_DRIFT')
    return h, a, roster, states

def position(s,t):
    return (s[0]+s[2]*t,s[1]+s[3]*t)

def flight(states,a,b,t,u):
    start=position(states[a],t); end=position(states[b],u)
    v=tuple((y-x)/(u-t) for x,y in zip(start,end))
    if start==end: return 'ZERO_DISPLACEMENT'
    if sum(x*x for x in v)>225: return 'GENERATOR_SPEED'
    if sum((x-y)**2 for x,y in zip(v,states[b][2:]))>144: return 'CAPTURE_SPEED'
    return None

def make_plan(a, chain, times, states, h):
    knots=[(F(0),*position(states[a],F(0)))]; passes=[]
    for (sender,receiver),(t,u) in zip(zip(chain,chain[1:]),times):
        for time,actor in ((t,sender),(u,receiver)):
            knot=(time,*position(states[actor],time))
            if knot!=knots[-1]: knots.append(knot)
        passes.append(dict(passer=sender,receiver=receiver,release=fmt(t),receive=fmt(u)))
    knots.append((h,*position(states[chain[-1]],h)))
    return dict(initial_holder=a,ball_path=[[fmt(x) for x in row] for row in knots],passes=passes)

def schedules(a, actors, n):
    for b in actors:
        if b==a: continue
        for i in range(1,n):
            yield (a,b), ((F(0),F(i,20)),)
            for c in actors:
                if c==b: continue
                for j in range(i+1,n):
                    for k in range(j+1,n):
                        yield (a,b,c), ((F(0),F(i,20)),(F(j,20),F(k,20)))

def build_candidates(bundle, *, max_candidates=64):
    base=dict(schema_version='rton.empirical.candidate_bundle.v1')
    try:
        if type(max_candidates) is not int or not 0<=max_candidates<=64:
            raise ValueError('CANDIDATE_CAP')
        h,a,roster,states=validate(bundle)
    except (KeyError,TypeError,ValueError,AttributeError) as exc:
        return {**base,'status':'BLOCKED_EVALUATION','reason_codes':[str(exc)],'plans':[]}
    heap=[]; considered=0; eligible=0; exclusions={}
    actors=sorted(k for k in roster if roster[k]==roster[a])
    for chain,times in schedules(a,actors,int(h*20)):
        considered+=1
        reason=None
        if h-times[-1][1]<F(1,5): reason='FINAL_DWELL'
        elif len(times)==2 and times[1][0]-times[0][1]<F(1,5): reason='MID_DWELL'
        else:
            for (sender,receiver),(t,u) in zip(zip(chain,chain[1:]),times):
                reason=flight(states,sender,receiver,t,u)
                if reason: break
        if reason:
            exclusions[reason]=exclusions.get(reason,0)+1
            continue
        eligible+=1
        plan=make_plan(a,chain,times,states,h)
        serial=canonical(plan); ident=digest(serial)
        rank=digest('3504|'+bundle['anchor_key']+'|'+serial)
        entry=(-int(rank,16),serial,ident,plan)
        if len(heap)<max_candidates: heapq.heappush(heap,entry)
        elif heap and entry[0]>heap[0][0]: heapq.heapreplace(heap,entry)
    selected=sorted(heap,key=lambda x:(-x[0],x[1]))
    plans=[dict(id=x[2],**x[3]) for x in selected]
    groups={}
    for plan in plans:
        first=plan['passes'][0]; end=position(states[first['receiver']],q(first['receive']))
        key=canonical(dict(**first,start=[fmt(x) for x in position(states[a],F(0))],end=[fmt(x) for x in end]))
        last=plan['passes'][-1]; terminal=[fmt(x) for x in position(states[last['receiver']],q(last['receive']))]
        row=groups.setdefault(key,dict(plan_ids=[],terminal_coordinates=[]))
        row['plan_ids'].append(plan['id'])
        if terminal not in row['terminal_coordinates']: row['terminal_coordinates'].append(terminal)
    return {**base,'status':'PROPOSALS_READY','reason_codes':[], 'plans':plans,
            'ledger':dict(considered=considered,eligible=eligible,exclusions=exclusions,cap_omissions=eligible-len(plans),duplicates=0,enumeration='exhaustive ordered distinct-adjacent actors and strictly ordered interior grid events',groups=groups),
            'provenance':dict(source_kind='synthetic_fixture',origin='nominal_state_candidate_proposals',evaluation_performed=False,source_prefix_digest=bundle['provenance']['source_prefix_digest'],config_digest=digest(canonical(bundle['config'])),ranking_seed='3504',plan_digest=digest(canonical(plans)))}
