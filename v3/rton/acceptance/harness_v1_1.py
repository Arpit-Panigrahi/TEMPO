"""Additive RTON-toy.1.1 acceptance checks; no eager candidate imports."""
from fractions import Fraction
from v3.rton.acceptance.analytic_cases import parse_exact_path, eval_piecewise


def strict_json(value):
    if value is None or type(value) in (str, int, bool):
        return
    if type(value) is list:
        for item in value: strict_json(item)
        return
    if type(value) is dict:
        assert all(type(k) is str for k in value), 'non-string JSON key'
        for item in value.values(): strict_json(item)
        return
    raise AssertionError('non-JSON or float certified value')


def check_minimum(ball, opponent, start, end, radius, evidence):
    """Recompute piecewise quadratic minima; a minimizing witness suffices."""
    strict_json(evidence)
    a,b,r=map(Fraction,(start,end,radius))
    assert 0 <= a <= b and r >= 0
    bp=parse_exact_path(ball,label='ball'); op=parse_exact_path(opponent,label='opponent')
    times=sorted({a,b}|{k[0] for p in (bp,op) for k in p if a<k[0]<b})
    def delta(t):
        x,y=eval_piecewise(bp,t),eval_piecewise(op,t)
        return tuple(u-v for u,v in zip(x,y))
    def square(t): return sum(x*x for x in delta(t))
    candidates=list(times)
    for lo,hi in zip(times,times[1:]):
        d,e=delta(lo),delta(hi)
        v=tuple((y-x)/(hi-lo) for x,y in zip(d,e))
        vv=sum(x*x for x in v)
        if vv:
            vertex=lo-sum(x*y for x,y in zip(d,v))/vv
            if lo<=vertex<=hi: candidates.append(vertex)
    t=Fraction(evidence['time']); distance=Fraction(evidence['distance_squared'])
    assert a<=t<=b
    assert square(t)==distance==min(square(x) for x in candidates)
    assert type(evidence['contact']) is bool
    assert evidence['contact']==(distance<=r*r)


def compare_primitive(actual, expected, args, flight):
    strict_json(actual)
    assert actual['status']==expected['status']
    opponents=args['opponent_paths']
    entries=actual['evidence']['opponents']
    assert set(entries)==set(opponents)
    for oid,path in opponents.items():
        check_minimum(args['ball_path'],path,args['release' if flight else 'start'],
                      args['receive' if flight else 'end'],args['contact_radius'],entries[oid])
