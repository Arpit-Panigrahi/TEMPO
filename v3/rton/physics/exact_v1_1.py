"""Strict exact admission for versioned certification; no legacy parser changes."""
from fractions import Fraction
import re

_PATTERN = re.compile(r'[+-]?(?:[0-9]+/[0-9]+|(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)', re.ASCII)


def rational(value):
    if isinstance(value,bool) or not isinstance(value,(int,str,Fraction)):
        raise ValueError('exact rational required')
    if isinstance(value,str):
        value=value.strip()
        if not _PATTERN.fullmatch(value):
            raise ValueError('malformed ASCII rational')
    try:
        return Fraction(value)
    except (ValueError,ZeroDivisionError) as exc:
        raise ValueError('malformed rational') from exc


def path(value):
    if not isinstance(value,(list,tuple)) or len(value)<2:
        raise ValueError('path requires knots')
    if any(not isinstance(k,(list,tuple)) or len(k)!=3 for k in value):
        raise ValueError('knots require t,x,y')
    return tuple(tuple(rational(x) for x in k) for k in value)


def config(value):
    try:
        for key in ('horizon','contact_radius','capture_speed_limit','min_dwell'):
            rational(value[key])
    except (KeyError,TypeError) as exc:
        raise ValueError('malformed configuration') from exc


def plan(value):
    try:
        path(value['ball_path'])
        for item in value['passes']:
            rational(item['release']); rational(item['receive'])
    except (KeyError,TypeError) as exc:
        raise ValueError('malformed declaration') from exc


def world(value):
    try:
        for p in value['player_paths'].values():
            path(p)
        return value
    except (KeyError,TypeError,AttributeError,ValueError):
        return {**value,'complete':False} if isinstance(value,dict) else value


# Numeric evidence fields emitted by production primitives. IDs/reasons/labels
# are opaque text, not rational declarations. Booleans such as contact stay bool.
_NUMERIC = frozenset(('time','distance_squared','relative_speed_squared','mismatch_time',
                      'min_dist_sq','argmin_t','contact_t'))


def evidence(value):
    if isinstance(value,dict):
        def field(k,v):
            if k == 'opponents' and isinstance(v,dict):
                return {oid:evidence(row) for oid,row in v.items()}
            if k in _NUMERIC:
                return None if k == 'contact_t' and v is None else str(rational(v))
            return evidence(v)
        return {k:field(k,v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):
        return [evidence(v) for v in value]
    return value
