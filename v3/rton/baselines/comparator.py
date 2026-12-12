"""Finite-domain existential relaxation; geometry supplied by a trusted pure callback.

block_check(plan, world, config, block_index) -> status/reason/evidence mapping.
Block 0: initial hold + first flight + entire midhold (or final hold for one pass).
Block 1: second flight + final hold. Closed boundary at second release is shared.
Full original paths and absolute times are passed unchanged; never truncated/reset.
"""
from collections.abc import Mapping
from copy import deepcopy
from fractions import Fraction

STATES = ('VALID', 'INVALID', 'UNKNOWN')


def conjunction(values):
    values = tuple(values)
    if not values or any(v not in STATES for v in values):
        raise ValueError('nonempty statuses required')
    return 'INVALID' if 'INVALID' in values else ('VALID' if all(v == 'VALID' for v in values) else 'UNKNOWN')


def existential(values):
    values = tuple(values)
    if not values or any(v not in STATES for v in values):
        raise ValueError('nonempty statuses required')
    return 'VALID' if 'VALID' in values else ('INVALID' if all(v == 'INVALID' for v in values) else 'UNKNOWN')


def rational(value):
    if isinstance(value, bool) or not isinstance(value, (int, str, Fraction)):
        raise ValueError('exact rational required')
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError('invalid rational') from exc


def validate(plan, config):
    """Declaration errors raise; impossible timing/team/chain returns INVALID."""
    try:
        h, radius, speed, dwell = (rational(config[k]) for k in ('horizon','contact_radius','capture_speed_limit','min_dwell'))
        roster = config['roster']
        if 'max_pair_checks' in config and (type(config['max_pair_checks']) is not int or config['max_pair_checks'] <= 0):
            raise ValueError('invalid config max_pair_checks')
        if h <= 0 or radius < 0 or speed < 0 or dwell <= 0:
            raise ValueError('invalid config ranges')
        if not isinstance(roster, Mapping) or not roster or any(not isinstance(k, str) or not k or not isinstance(v, str) or not v for k,v in roster.items()) or len(set(roster.values())) != 2:
            raise ValueError('invalid roster')
        if not isinstance(plan['id'], str) or not plan['id'] or plan['initial_holder'] not in roster:
            raise ValueError('invalid plan identity')
        passes = plan['passes']
        if not isinstance(passes, (tuple, list)) or len(passes) not in (1, 2):
            raise ValueError('one or two passes required')
        path = plan['ball_path']
        if not isinstance(path, (tuple, list)) or len(path) < 2 or any(len(k) != 3 for k in path):
            raise ValueError('invalid ball path')
        knots = tuple(tuple(rational(x) for x in k) for k in path)
        if knots[0][0] != 0 or knots[-1][0] != h or any(a[0] >= b[0] for a,b in zip(knots,knots[1:])):
            raise ValueError('invalid ball path horizon/order')
        times = tuple((rational(p['release']), rational(p['receive'])) for p in passes)
        for p, (a,b) in zip(passes,times):
            if p['passer'] not in roster or p['receiver'] not in roster or p['passer'] == p['receiver'] or a < 0 or b < 0:
                raise ValueError('invalid pass declaration')
        invalid = any(b <= a or b > h or a > h for a,b in times)
        invalid |= passes[0]['passer'] != plan['initial_holder']
        invalid |= any(roster[p['passer']] != roster[plan['initial_holder']] or roster[p['receiver']] != roster[plan['initial_holder']] for p in passes)
        invalid |= h-times[-1][1] < dwell
        if len(passes) == 2:
            invalid |= passes[1]['passer'] != passes[0]['receiver'] or times[1][0]-times[0][1] < dwell
        return 'INVALID' if invalid else 'VALID'
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError('malformed plan/config') from exc


def _check(callback, plan, world, config, block):
    try:
        result = callback(deepcopy(plan), deepcopy(world), deepcopy(config), block)
        if not isinstance(result, Mapping) or result.get('status') not in STATES:
            return {'status':'UNKNOWN', 'reason':'malformed_callback'}
        return deepcopy(dict(result))
    except Exception as exc:
        return {'status':'UNKNOWN', 'reason':'callback_exception', 'exception_type':type(exc).__name__}


def compare(plans, worlds, config, *, block_check, max_pair_checks=None, max_block_checks=None,
            declaration_check=validate, allow_empty=False):
    """Compare the SAME certificates. Caps count attempts, never exclusions.

    Order: supplied plans, supplied worlds, blocks 0 then 1. No universal claim.
    Invalid world IDs get tagged positional keys; duplicate supplied IDs raise.
    No endpoint counts are reported (duplicate endpoints remain separate plan IDs).
    """
    if not isinstance(plans, (tuple,list)) or (not plans and not allow_empty) or not isinstance(worlds, (tuple,list)) or not worlds:
        raise ValueError('nonempty finite plan/world lists required')
    if not callable(block_check):
        raise ValueError('block_check required')
    for cap in (max_pair_checks, max_block_checks):
        if cap is not None and (type(cap) is not int or cap < 0):
            raise ValueError('caps must be nonnegative integers or None')
    declarations = tuple(declaration_check(p,config) for p in plans)
    pids = tuple(p['id'] for p in plans)
    wids = tuple(('id', w['id']) if isinstance(w, Mapping) and isinstance(w.get('id'),str) and w['id'] else ('missing', i) for i,w in enumerate(worlds))
    if len(set(pids)) != len(pids) or len(set(wids)) != len(wids):
        raise ValueError('duplicate plan/world ID')
    pairs_used = blocks_used = 0
    output = {}
    for plan, declaration in zip(plans, declarations):
        rows = {}
        for wid, world in zip(wids,worlds):
            allowed = max_pair_checks is None or pairs_used < max_pair_checks
            if allowed:
                pairs_used += 1
            results = []
            for block in range(len(plan['passes'])):
                if not allowed or (max_block_checks is not None and blocks_used >= max_block_checks):
                    result = {'status':'UNKNOWN','reason':'cap'}
                else:
                    blocks_used += 1
                    result = {'status':'INVALID','reason':'declaration_contradiction'} if declaration == 'INVALID' else _check(block_check,plan,world,config,block)
                results.append(result)
            rows[wid] = {'blocks':tuple(results), 'joint':conjunction(r['status'] for r in results)}
        block_e = tuple(existential(row['blocks'][i]['status'] for row in rows.values()) for i in range(len(plan['passes'])))
        output[plan['id']] = {'worlds':rows, 'joint_E':existential(row['joint'] for row in rows.values()), 'relaxed_E':conjunction(block_e), 'block_E':block_e,
            'joint_witnesses':tuple(w for w,r in rows.items() if r['joint']=='VALID'),
            'block_witnesses':tuple(tuple(w for w,r in rows.items() if r['blocks'][i]['status']=='VALID') for i in range(len(plan['passes'])))}
    return {'plans':output, 'pairs_attempted':pairs_used, 'blocks_attempted':blocks_used}
