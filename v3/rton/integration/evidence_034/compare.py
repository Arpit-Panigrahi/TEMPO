import json
from pathlib import Path
from v3.rton.oracle import reference as o,integration_spec as spec
from v3.rton.integration import certified_v1_1 as c
rows=[]
def wrap(actual,expected,network=False):
 def call(*a,**kw):
  try: result=actual(*a,**kw); actual_status=result if not network else {k:(v['E_status'],v['R_status']) for k,v in result['per_plan'].items()}
  except ValueError: actual_status={'exception':'ValueError'}
  try: ref=expected(*a); exp_status=ref if not network else {k:(v['E_status'],v['R_status']) for k,v in ref['per_plan'].items()}
  except ValueError: ref=None; exp_status={'exception':'ValueError'}
  if not network:
   actual_status=actual_status.get('status',actual_status)
   exp_status=exp_status.get('status',exp_status)
  rows.append(dict(index=len(rows),actual=actual_status,expected=exp_status,match=actual_status==exp_status))
  if ref is None:raise ValueError('enumeration only')
  return ref
 return call
# Return oracle values solely to continue fail-fast enumeration, never as candidate evidence.
spec.verify_engine_against_oracle(wrap(c.evaluate_execution,o.oracle_evaluate_execution),wrap(c.evaluate_network,o.oracle_evaluate_network,True),flight_check=c.check_flight,control_check=c.check_control)
r=dict(primitives=spec.verify_primitives_against_oracle(c.check_flight,c.check_control),engine=rows)
Path('v3/rton/integration/evidence_034/oracle-comparison.json').write_text(json.dumps(r,indent=2))
print('primitive',r['primitives']['passed'],'engine',sum(x['match'] for x in rows),'of',len(rows))
raise SystemExit(0 if all(x['match'] for x in rows) else 1)
