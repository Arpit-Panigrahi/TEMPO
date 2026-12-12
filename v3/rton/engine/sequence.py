"""Exact declarations and finite fixed-plan composition for RTON-toy.1."""
from fractions import Fraction
import json


def rational(value):
    if isinstance(value, bool) or not isinstance(value, (int, str, Fraction)):
        raise ValueError('expected exact rational')
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError('malformed rational') from exc


def path(value, horizon):
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        raise ValueError('path requires knots')
    try:
        result = tuple(tuple(rational(x) for x in knot) for knot in value)
    except TypeError as exc:
        raise ValueError('malformed knot') from exc
    if any(len(k) != 3 for k in result):
        raise ValueError('knots require t,x,y')
    if result[0][0] != 0 or result[-1][0] != horizon:
        raise ValueError('path must cover exactly [0,H]')
    if any(a[0] >= b[0] for a,b in zip(result,result[1:])):
        raise ValueError('times must increase')
    return result


def velocity(a,b):
    return tuple((b[i]-a[i])/(b[0]-a[0]) for i in (1,2))


def position(p,t):
    for a,b in zip(p,p[1:]):
        if a[0] <= t <= b[0]:
            return tuple(a[i]+(t-a[0])*velocity(a,b)[i-1] for i in (1,2))
    raise ValueError('time outside path')


def declaration(plan,config):
    try:
        h,r,s,d = (rational(config[k]) for k in ('horizon','contact_radius','capture_speed_limit','min_dwell'))
        roster=config['roster']; cap=config['max_pair_checks']
        if h<=0 or r<0 or s<0 or d<=0 or type(cap) is not int or cap<=0:
            raise ValueError('invalid configuration range')
        if not isinstance(roster,dict) or not all(isinstance(k,str) and k and isinstance(v,str) and v for k,v in roster.items()) or len(set(roster.values()))!=2:
            raise ValueError('explicit two-team roster required')
        if not isinstance(plan['id'],str) or not plan['id'] or not isinstance(plan['initial_holder'],str):
            raise ValueError('invalid plan identity')
        ball=path(plan['ball_path'],h)
        passes=plan['passes']
        if not isinstance(passes,(list,tuple)) or len(passes) not in (1,2):
            raise ValueError('one or two passes required')
        normalized=[]
        for item in passes:
            if not all(isinstance(item[k],str) and item[k] for k in ('passer','receiver')):
                raise ValueError('player IDs required')
            normalized.append((item['passer'],item['receiver'],rational(item['release']),rational(item['receive'])))
        return h,r,s,d,roster,cap,ball,tuple(normalized)
    except (KeyError,TypeError,AttributeError) as exc:
        raise ValueError('malformed declaration') from exc


def result(status,reason,evidence=None):
    return dict(status=status,reason=reason,evidence=evidence or {})


def json_safe(value):
    if isinstance(value,Fraction): return str(value)
    if isinstance(value,dict): return {str(k):json_safe(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)): return [json_safe(v) for v in value]
    return value


def evaluate_execution(plan,world,config,*,flight_check,control_check):
    h,r,s,d,roster,cap,ball,passes=declaration(plan,config)
    try:
        if not isinstance(world['id'],str) or world['complete'] is not True or world['quality_ok'] is not True or set(world['player_paths'])!=set(roster):
            return result('UNKNOWN','incomplete or corrupt world')
        players={k:path(v,h) for k,v in world['player_paths'].items()}
        if any(len({velocity(a,b) for a,b in zip(p,p[1:])})!=1 for p in players.values()):
            return result('UNKNOWN','unsupported changing player velocity')
    except (ValueError,KeyError,TypeError,AttributeError):
        return result('UNKNOWN','missing or corrupt world paths')
    holder=plan['initial_holder']
    if holder not in roster or any(a not in roster or b not in roster for a,b,_,_ in passes):
        return result('UNKNOWN','required player absent from roster')
    previous=Fraction(0)
    for index,(a,b,release,receive) in enumerate(passes):
        if a!=holder or a==b or roster[a]!=roster[b] or not previous<=release<receive<=h or (index and release-previous<d):
            return result('INVALID','chain, team, timing or dwell violation')
        previous=receive; holder=b
    if h-previous<d:
        return result('INVALID','final dwell too short')
    opponents={k:v for k,v in players.items() if roster[k]!=roster[plan['initial_holder']]}
    checks=[]; previous=Fraction(0); holder=plan['initial_holder']
    def invoke(callback,args,kind):
        try:
            answer=callback(*args)
            if not isinstance(answer,dict) or answer.get('status') not in ('VALID','INVALID','UNKNOWN') or not isinstance(answer.get('reason'),str) or not isinstance(answer.get('evidence'),dict):
                return result('UNKNOWN','malformed callback result',{'kind':kind})
            safe=json_safe(answer)
            json.dumps(safe,allow_nan=False)
            return dict(safe,kind=kind)
        except (ValueError,TypeError,KeyError,MemoryError,TimeoutError):
            return result('UNKNOWN','callback input/resource failure',{'kind':kind})
    for a,b,release,receive in passes:
        checks.append(invoke(control_check,(ball,players[holder],opponents,previous,release,r),'control'))
        checks.append(invoke(flight_check,(ball,players[b],opponents,release,receive,r,s),'flight'))
        previous=receive; holder=b
    checks.append(invoke(control_check,(ball,players[holder],opponents,previous,h,r),'control'))
    states=[c['status'] for c in checks]
    status='INVALID' if 'INVALID' in states else 'UNKNOWN' if 'UNKNOWN' in states else 'VALID'
    return result(status,'conjunction of closed-interval checks',{'checks':checks})


def quantify(states):
    if not states: raise ValueError('nonempty worlds required')
    e='VALID' if 'VALID' in states else 'INVALID' if all(s=='INVALID' for s in states) else 'UNKNOWN'
    r='INVALID' if 'INVALID' in states else 'VALID' if all(s=='VALID' for s in states) else 'UNKNOWN'
    return e,r


def option(plan,config):
    *_,ball,passes=declaration(plan,config)
    a,b,t,u=passes[0]
    if not 0<=t<u<=rational(config['horizon']): return None,None
    start,end=position(ball,t),position(ball,u)
    # Include every interior knot: differing flight laws cannot merge.
    knots=tuple(k for k in ball if t<k[0]<u)
    slope=tuple((y-x)/(u-t) for x,y in zip(start,end))
    bends=tuple(k for k in knots if position(((t,*start),(u,*end)),k[0])!=k[1:])
    key=(a,b,t,u,start,end,slope,bends)
    terminal=position(ball,passes[-1][3]) if len(passes)==2 and 0<=passes[-1][3]<=rational(config['horizon']) else None
    return key,terminal


def evaluate_network(plans,worlds,config,*,flight_check,control_check):
    if not isinstance(worlds,(list,tuple)) or not worlds: raise ValueError('nonempty finite worlds required')
    if not isinstance(plans,(list,tuple)): raise ValueError('finite plans required')
    for p in plans: declaration(p,config)
    records=[]; used=0; groups={}
    for p in plans:
        pairs=[]
        for w in worlds:
            if used>=config['max_pair_checks']:
                answer=result('UNKNOWN','pair cap reached')
            else:
                answer=evaluate_execution(p,w,config,flight_check=flight_check,control_check=control_check); used+=1
            pairs.append(answer)
        states=[x['status'] for x in pairs]; e,r=quantify(states)
        records.append(dict(id=p['id'],E=e,R=r,pairs=pairs,witness=next((i for i,s in enumerate(states) if s=='VALID'),None),counterexample=next((i for i,s in enumerate(states) if s=='INVALID'),None)))
        key,end=option(p,config)
        if key is not None and end is not None:
            groups.setdefault(key,[]).append((end,e,r,states))
    bounds=[]
    def count(rows,index):
        return dict(lower=len({x[0] for x in rows if x[index]=='VALID'}),upper=len({x[0] for x in rows if x[index]!='INVALID'}))
    for key,rows in groups.items():
        worldwise=[count([(x[0],x[3][i]) for x in rows],1) for i in range(len(worlds))]
        bounds.append(dict(first_action=json_safe(key),E=count(rows,1),R=count(rows,2),worldwise=worldwise))
    return dict(plans=records,endpoint_bounds=bounds,pairs_checked=used,world_order=[w.get('id') if isinstance(w,dict) else None for w in worlds])
