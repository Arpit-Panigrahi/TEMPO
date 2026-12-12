"""RTON-toy.1.1 input and callback boundary over frozen sequence mechanics.

sequence.py remains the historical API. New callers use integration.certified_v1_1.
Malformed declarations raise ValueError before geometry is evaluated. Impossible
nonnegative timing/chain/team declarations remain INVALID, including where the
frozen oracle's earlier input contract instead raises ValueError.
"""
from fractions import Fraction
from . import sequence as legacy
from v3.rton.physics import exact_v1_1 as strict


def validate_config(config):
    strict.config(config)
    # Reuse the original exact parser even for an empty network.
    try:
        h = legacy.rational(config['horizon'])
        actors = list(config['roster'])
        sample = dict(id='validation', initial_holder=actors[0],
                      ball_path=[(0,0,0),(h,0,0)],
                      passes=[dict(passer=actors[0],receiver=actors[-1],release=0,receive=h)])
        legacy.declaration(sample, config)
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError('malformed configuration') from exc


def validate_plan(plan, config):
    strict.config(config)
    strict.plan(plan)
    parsed = legacy.declaration(plan, config)
    roster = parsed[4]
    if plan['initial_holder'] not in roster:
        raise ValueError('unknown initial holder')
    for passer, receiver, release, receive in parsed[-1]:
        if passer not in roster or receiver not in roster:
            raise ValueError('unknown declared actor')
        if passer == receiver or release < 0 or receive < 0:
            raise ValueError('self pass or negative declared time')
    return parsed


def exact_json(value):
    if value is None or type(value) in (str, int, bool):
        return value
    if isinstance(value, Fraction):
        return str(value)
    if isinstance(value, (tuple, list)):
        return [exact_json(x) for x in value]
    if isinstance(value, dict) and all(isinstance(k,str) for k in value):
        return {k:exact_json(v) for k,v in value.items()}
    raise ValueError('nonexact or non-JSON callback evidence')


def guarded(callback):
    def check(*args):
        try:
            answer = callback(*args)
            if (not isinstance(answer,dict) or answer.get('status') not in ('VALID','INVALID','UNKNOWN')
                    or not isinstance(answer.get('reason'),str) or not isinstance(answer.get('evidence'),dict)):
                raise ValueError('malformed callback response')
            return exact_json({**answer,'evidence':strict.evidence(answer['evidence'])})
        except Exception:
            # Includes callback bugs/resource failures; never promotes them to proof.
            # KeyboardInterrupt/SystemExit intentionally propagate.
            return legacy.result('UNKNOWN','callback failed or returned malformed evidence')
    return check


def evaluate_execution(plan, world, config, *, flight_check, control_check):
    validate_config(config)
    validate_plan(plan, config)
    if not isinstance(world,dict) or not isinstance(world.get('id'),str) or not world['id']:
        return legacy.result('UNKNOWN','missing or corrupt world identity')
    return legacy.evaluate_execution(plan, strict.world(world), config,
                                     flight_check=guarded(flight_check), control_check=guarded(control_check))


def evaluate_network(plans, worlds, config, *, flight_check, control_check):
    validate_config(config)
    if not isinstance(plans,(list,tuple)) or not isinstance(worlds,(list,tuple)) or not worlds:
        raise ValueError('finite plans and nonempty worlds required')
    for plan in plans:
        validate_plan(plan,config)
    pids = [p['id'] for p in plans]
    if len(set(pids)) != len(pids):
        raise ValueError('duplicate plan ID')
    # Missing/bad world IDs denote corrupt worlds, not malformed plan declarations.
    wids = [w.get('id') if isinstance(w,dict) else None for w in worlds]
    valid_ids = [i for i in wids if isinstance(i,str) and i]
    if len(set(valid_ids)) != len(valid_ids):
        raise ValueError('duplicate world ID')
    labels = list(wids)
    for i, wid in enumerate(wids):
        if not isinstance(wid,str) or not wid:
            label = f'unknown-world-{i}'
            while label in valid_ids:
                label += '-'
            labels[i] = label
    wids = labels
    safe_worlds = [w if isinstance(w,dict) and isinstance(w.get('id'),str) and w['id'] else {'id':wids[i],'complete':False} for i,w in enumerate(worlds)]
    safe_worlds = [strict.world(w) for w in safe_worlds]
    output = legacy.evaluate_network(plans,safe_worlds,config,
                                    flight_check=guarded(flight_check),control_check=guarded(control_check))
    records = []
    for row in output['plans']:
        pairs = [{**p,'plan_id':row['id'],'world_id':wids[i], 'world_index':i}
                 for i,p in enumerate(row['pairs'])]
        records.append({**row,'pairs':pairs,
                        'witness':None if row['witness'] is None else wids[row['witness']],
                        'counterexample':None if row['counterexample'] is None else wids[row['counterexample']]})
    # Alias only: status values are not translated to satisfy an oracle.
    per_plan = {p['id']:dict(E_status=p['E'],R_status=p['R']) for p in records}
    from .network_v1_1 import enrich
    return enrich({**output,'contract':'RTON-toy.1.1','plans':records,'per_plan':per_plan},plans,config)
