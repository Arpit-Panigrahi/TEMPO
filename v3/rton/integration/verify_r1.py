"""Read-only oracle fixture enumeration with retained candidate outcomes.

The frozen harness is fail-fast. Enumeration callbacks return oracle results ONLY
so it visits every fixture. Those harness return counts are discarded: comparison
counts below derive solely from actual candidate-vs-oracle records. Production
never imports this verifier. Run with python -B -m ...verify_r1.
"""
import inspect
import json
from pathlib import Path
from v3.rton.integration import certified_v1_1 as candidate
from v3.rton.oracle import integration_spec as spec, reference
from v3.rton.acceptance.harness import adapt_network_output, compare_network_semantics
from v3.rton.acceptance.analytic_cases import build_adversarial_network_cases, generate_seeded_exact_cases


def outcome(fn,*args,**kwargs):
    try: return fn(*args,**kwargs)
    except Exception as exc: return {'exception':type(exc).__name__}


def main():
    rows=[]
    primitive=spec.verify_primitives_against_oracle(candidate.check_flight,candidate.check_control)
    def compare(expected,actual,args,network):
        if 'exception' in expected or 'exception' in actual:
            return expected==actual
        if not network: return expected['status']==actual['status']
        try:
            plans,worlds,config=args
            compare_network_semantics(adapt_network_output(expected,*args),adapt_network_output(actual,*args))
            # Compare canonical keys attached to each plan as well as grouped bounds.
            return all(expected['per_plan'][p['id']]['first_action_key_id']==actual['per_plan'][p['id']]['first_action_key_id'] for p in plans)
        except Exception: return False
    def collector(network):
        def call(*args,**kwargs):
            expected=outcome(reference.oracle_evaluate_network if network else reference.oracle_evaluate_execution,*args)
            actual=outcome(candidate.evaluate_network if network else candidate.evaluate_execution,*args,**kwargs)
            caller=inspect.currentframe().f_back.f_locals
            label=caller.get('name',f"malformed_plan_{caller.get('idx')}")
            rows.append(dict(case=label,match=compare(expected,actual,args,network),expected=expected,actual=actual))
            if 'exception' in expected: raise ValueError('enumeration of oracle-rejected declaration')
            return expected
        return call
    spec.verify_engine_against_oracle(collector(False),collector(True),flight_check=candidate.check_flight,control_check=candidate.check_control)
    extras=[]
    cases=list(build_adversarial_network_cases().items())
    cases += [(s['name'],s) for s in generate_seeded_exact_cases(seed=20261208,count=32)]
    for name,case in cases:
        args=(case['plans'],case['worlds'],case['config'])
        expected=outcome(reference.oracle_evaluate_network,*args)
        actual=outcome(candidate.evaluate_network,*args)
        extras.append(dict(case=name,match=compare(expected,actual,args,True),expected=expected,actual=actual))
    report=dict(primitive=primitive,engine=rows,additional_networks=extras,
        summary=dict(primitive_pass=primitive['passed'],engine_cases=len(rows),engine_match=sum(r['match'] for r in rows),
                     network_cases=len(extras),network_match=sum(r['match'] for r in extras)))
    Path('v3/rton/integration/r1_evidence/comparison.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report['summary']))
    print('disagreements',[(r['case'],r['expected'].get('exception'),r['actual'].get('status')) for r in rows+extras if not r['match']])
    return 1 if any(not r['match'] for r in rows+extras) else 0

if __name__=='__main__':
    raise SystemExit(main())
