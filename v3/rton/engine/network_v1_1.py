"""Exact canonical network evidence, independent of oracle implementation."""
import json
from . import sequence as math
from v3.rton.physics import exact_v1_1 as strict


def action(plan, config):
    strict.config(config)
    strict.plan(plan)
    *_, ball, passes = math.declaration(plan, config)
    a,b,t,u = passes[0]
    if not 0 <= t < u <= math.rational(config['horizon']):
        return None, None
    knots = [(t,*math.position(ball,t)), *(k for k in ball if t<k[0]<u), (u,*math.position(ball,u))]
    reduced = []
    for knot in knots:
        while len(reduced)>1 and math.velocity(reduced[-2],reduced[-1])==math.velocity(reduced[-1],knot):
            reduced = reduced[:-1]
        reduced = [*reduced,knot]
    affine = len(reduced)==2
    key=math.json_safe(dict(passer=a,receiver=b,release=t,receive=u,
        release_point=knots[0][1:],reception_point=knots[-1][1:],
        flight_law=dict(single_affine=affine,velocity=math.velocity(knots[0],knots[-1]) if affine else None,knots=reduced)))
    return json.dumps(key,sort_keys=True,separators=(',',':')),key


def enrich(output, plans, config):
    records=output['plans']; worlds=output['world_order']; groups={}; per_plan={}
    for plan,row in zip(plans,records):
        key_id,key=action(plan,config)
        _,terminal=math.option(plan,config)
        coordinate=None if terminal is None else tuple(str(x) for x in terminal)
        per_plan[row['id']]={**output['per_plan'][row['id']], 'first_action_key_id':key_id,
            'second_terminal_coordinate':coordinate, 'world_statuses':{w:p['status'] for w,p in zip(worlds,row['pairs'])},
            'witness':row['witness'],'counterexample':row['counterexample']}
        if key_id is not None:
            groups.setdefault(key_id,[]).append((plan,row,coordinate,key))
    bounds={}
    def coords(rows, status):
        return sorted({coordinate for _,row,coordinate,_ in rows if coordinate is not None and status(row)})
    for key_id,rows in groups.items():
        bound=dict(key=rows[0][3],key_id=key_id,plan_ids=[p['id'] for p,_,_,_ in rows],worldwise={})
        for quant in ('E','R'):
            for label,predicate in [('certified_in',lambda s:s=='VALID'),('non_excluded',lambda s:s!='INVALID')]:
                values=coords(rows,lambda row:predicate(row[quant]))
                bound[f'{quant}_{label}_coords']=values
                bound[f'{quant}_{label}_count']=len(values)
        for i,w in enumerate(worlds):
            lo=coords(rows,lambda row:row['pairs'][i]['status']=='VALID')
            hi=coords(rows,lambda row:row['pairs'][i]['status']!='INVALID')
            bound['worldwise'][w]=dict(certified_in_coords=lo,non_excluded_coords=hi,certified_in_count=len(lo),non_excluded_count=len(hi))
        bounds[key_id]=bound
    return math.json_safe({**output,'per_plan':per_plan,'first_action_bounds':bounds,
        'world_ids':worlds,'pair_checks_used':output['pairs_checked'],
        'capped_pairs':len(plans)*len(worlds)-output['pairs_checked']})
