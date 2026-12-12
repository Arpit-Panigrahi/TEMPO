"""Dormant raw frozen comparison; explicitly enable after writers freeze.

All rows retain raw outcomes; no policy remapping. Never overwrites reports.
"""
import argparse
import inspect
import json
from pathlib import Path
from v3.rton.acceptance.harness_v1_1 import compare_primitive, strict_json
from v3.rton.acceptance.harness import adapt_network_output, compare_network_semantics
from v3.rton.acceptance.analytic_cases import build_adversarial_network_cases, generate_seeded_exact_cases
from v3.rton.oracle import integration_spec as spec, reference


def outcome(fn,*args,**kwargs):
    try: return fn(*args,**kwargs)
    except Exception as exc: return {'exception':type(exc).__name__}


def collect(candidate):
    rows=[]
    def primitive(flight):
        oracle=reference.oracle_check_flight if flight else reference.oracle_check_control
        actual_fn=candidate.check_flight if flight else candidate.check_control
        def call(**args):
            expected=outcome(oracle,**args); actual=outcome(actual_fn,**args)
            try:
                if 'exception' in expected: assert actual==expected
                else: compare_primitive(actual,expected,args,flight)
                error=None
            except Exception as exc: error=type(exc).__name__+': '+str(exc)
            rows.append(dict(kind='primitive',expected=expected,actual=actual,error=error))
            if 'exception' in expected: raise ValueError('frozen primitive enumeration')
            return expected
        return call
    spec.verify_primitives_against_oracle(primitive(True),primitive(False))
    def check(network,args,kwargs,label):
        fn=reference.oracle_evaluate_network if network else reference.oracle_evaluate_execution
        actual_fn=candidate.evaluate_network if network else candidate.evaluate_execution
        expected=outcome(fn,*args); actual=outcome(actual_fn,*args,**kwargs)
        try:
            strict_json(actual)
            if 'exception' in expected or 'exception' in actual: assert expected==actual
            elif network:
                compare_network_semantics(adapt_network_output(expected,*args),adapt_network_output(actual,*args))
                for p in args[0]:
                    assert expected['per_plan'][p['id']]['first_action_key_id']==actual['per_plan'][p['id']]['first_action_key_id']
            else: assert expected['status']==actual['status']
            error=None
        except Exception as exc: error=type(exc).__name__+': '+str(exc)
        rows.append(dict(kind='network' if network else 'execution',case=label,expected=expected,actual=actual,error=error))
        return expected
    def engine(network):
        def call(*args,**kwargs):
            local=inspect.currentframe().f_back.f_locals
            expected=check(network,args,kwargs,local.get('name',f"malformed_plan_{local.get('idx')}"))
            if 'exception' in expected: raise ValueError('frozen enumeration')
            return expected
        return call
    spec.verify_engine_against_oracle(engine(False),engine(True),flight_check=candidate.check_flight,control_check=candidate.check_control)
    frozen_count=len(rows)
    extras=list(build_adversarial_network_cases().items())+[(c['name'],c) for c in generate_seeded_exact_cases(seed=20261208,count=32)]
    for name,c in extras: check(True,(c['plans'],c['worlds'],c['config']),{},name)
    return {'rows':rows,'frozen_count':frozen_count,'additional_count':len(extras),
            'quality_gate':'DORMANT: R05-F interface pending',
            'baseline_gate':'DORMANT: R05-H trusted block adapter pending',
            'final_acceptance':False}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--enable-candidate',action='store_true')
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    if not args.enable_candidate: parser.error('candidate gate dormant; enable only after freeze')
    from v3.rton.integration import certified_v1_1
    report=collect(certified_v1_1)
    with Path(args.output).open('x',encoding='utf-8') as stream: json.dump(report,stream,indent=2)
    return int(any(row['error'] for row in report['rows']))

if __name__=='__main__': raise SystemExit(main())
