"""RTON-toy.1 exact geometry, not real possession or pass-success evidence.

No pitch boundaries or teammate obstruction. Callers supply the complete opponent
mapping and validate roster/world completeness. Only requested intervals are checked.
"""
from fractions import Fraction
from collections.abc import Mapping


def _q(value):
    if isinstance(value, bool) or not isinstance(value, (int, str, Fraction)):
        raise ValueError('Expected exact rational (no floats or bools)')
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError, TypeError) as exc:
        raise ValueError('Malformed rational') from exc


def _path(value):
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        raise ValueError('Path requires at least two knots')
    if any(not isinstance(k, (list, tuple)) or len(k) != 3 for k in value):
        raise ValueError('Knots must be (time,x,y)')
    p = tuple(tuple(_q(v) for v in k) for k in value)
    if p[0][0] < 0 or any(a[0] >= b[0] for a,b in zip(p,p[1:])):
        raise ValueError('Nonnegative strictly increasing times required')
    return p


def _position(p,t):
    for a,b in zip(p,p[1:]):
        if a[0] <= t <= b[0]:
            return tuple(a[i]+(b[i]-a[i])*(t-a[0])/(b[0]-a[0]) for i in (1,2))
    raise ValueError('Uncovered time')


def _sub(a,b):
    return tuple(x-y for x,y in zip(a,b))


def _dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def _times(a,b,start,end):
    return sorted({start,end} | {k[0] for p in (a,b) for k in p if start < k[0] < end})


def _minimum(a,b,start,end):
    times = _times(a,b,start,end)
    candidates = [(t,_dot(_sub(_position(a,t),_position(b,t)),_sub(_position(a,t),_position(b,t)))) for t in times]
    for lo,hi in zip(times,times[1:]):
        delta = _sub(_position(a,lo),_position(b,lo))
        last = _sub(_position(a,hi),_position(b,hi))
        velocity = tuple(v/(hi-lo) for v in _sub(last,delta))
        speed2 = _dot(velocity,velocity)
        if speed2:
            dt = max(Fraction(0),min(hi-lo,-_dot(delta,velocity)/speed2))
            distance = tuple(d+dt*v for d,v in zip(delta,velocity))
            candidates.append((lo+dt,_dot(distance,distance)))
    return min(candidates,key=lambda item:(item[1],item[0]))


def _result(status,reason,evidence=None):
    return {'status':status,'reason':reason,'evidence':evidence or {}}


def _prepare(ball,other,opponents,start,end,radius):
    start,end,radius = map(_q,(start,end,radius))
    if start < 0 or end < start or radius < 0:
        raise ValueError('Invalid interval or radius')
    if not isinstance(opponents,Mapping) or any(not isinstance(k,str) or not k for k in opponents):
        raise ValueError('Opponent paths require string IDs')
    ball,other = _path(ball),_path(other)
    opponents = {k:_path(v) for k,v in opponents.items()}
    covered = all(p[0][0] <= start and p[-1][0] >= end for p in (ball,other,*opponents.values()))
    return ball,other,opponents,start,end,radius,covered


def _contacts(ball,opponents,start,end,radius):
    minima = {k:_minimum(ball,p,start,end) for k,p in opponents.items()}
    return {k:{'time':str(t),'distance_squared':str(d),'contact':d <= radius*radius} for k,(t,d) in minima.items()}


def check_control(ball_path, holder_path, opponent_paths, start, end, contact_radius):
    """Check equality and closed contact over every merged affine interval."""
    ball,holder,opponents,start,end,radius,covered = _prepare(ball_path,holder_path,opponent_paths,start,end,contact_radius)
    if not covered:
        return _result('UNKNOWN','Incomplete path coverage')
    contacts = _contacts(ball,opponents,start,end,radius)
    evidence = {'opponents':contacts}
    mismatch = next((t for t in _times(ball,holder,start,end) if _position(ball,t) != _position(holder,t)),None)
    if mismatch is not None:
        return _result('INVALID','Ball does not equal holder throughout control',{**evidence,'mismatch_time':str(mismatch)})
    if any(c['contact'] for c in contacts.values()):
        return _result('INVALID','Opponent contact blocks uncontested control',evidence)
    return _result('VALID','Exact control interval clear within toy model',evidence)


def check_flight(ball_path, receiver_path, opponent_paths, release, receive, contact_radius, capture_speed_limit):
    """Check fixed affine flight and incoming (left-limit) relative velocity."""
    limit = _q(capture_speed_limit)
    if limit < 0:
        raise ValueError('Negative capture speed limit')
    ball,receiver,opponents,start,end,radius,covered = _prepare(ball_path,receiver_path,opponent_paths,release,receive,contact_radius)
    if not covered:
        return _result('UNKNOWN','Incomplete path coverage')
    evidence = {'opponents':_contacts(ball,opponents,start,end,radius)}
    displacement = _sub(_position(ball,end),_position(ball,start))
    if start == end or displacement == (0,0):
        return _result('INVALID','Flight requires positive duration and nonzero displacement',evidence)
    velocity = tuple(v/(end-start) for v in displacement)
    origin = _position(ball,start)
    if any(_position(ball,t) != tuple(x+v*(t-start) for x,v in zip(origin,velocity)) for t in _times(ball,ball,start,end)):
        return _result('INVALID','Flight is not single affine motion',evidence)
    left = max(t for t in _times(receiver,receiver,start,end) if t < end)
    incoming = tuple(v/(end-left) for v in _sub(_position(receiver,end),_position(receiver,left)))
    relative = _sub(velocity,incoming)
    evidence = {**evidence,'relative_speed_squared':str(_dot(relative,relative))}
    if _position(ball,end) != _position(receiver,end):
        return _result('INVALID','Reception centres differ',evidence)
    if _dot(relative,relative) > limit*limit:
        return _result('INVALID','Incoming relative speed exceeds capture limit',evidence)
    if any(c['contact'] for c in evidence['opponents'].values()):
        return _result('INVALID','Opponent contact during closed flight interval',evidence)
    return _result('VALID','Exact flight interval clear within toy model',evidence)
