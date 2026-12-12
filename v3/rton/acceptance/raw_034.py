"""Dormant raw frozen comparison; explicitly enable after writers freeze.

All rows retain raw outcomes; no policy remapping. Never overwrites reports.
"""
import argparse
import inspect
import json
import math
from pathlib import Path
from v3.rton.acceptance.harness_v1_1 import compare_primitive, strict_json
from v3.rton.acceptance.primitive_034 import validate_primitive_evidence
from v3.rton.acceptance.gates_034 import check_network
from v3.rton.acceptance.analytic_cases import build_adversarial_network_cases, generate_seeded_exact_cases
from v3.rton.oracle import integration_spec as spec, reference


def _loggable(value):
    if value is None or type(value) in (str, int, bool):
        return value
    if type(value) is float:
        return value if math.isfinite(value) else repr(value)
    if type(value) is list:
        return [_loggable(v) for v in value]
    if type(value) is dict:
        return {str(k): _loggable(v) for k, v in value.items()}
    return repr(value)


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
                else:
                    validate_primitive_evidence(actual)
                    compare_primitive(actual,expected,args,flight)
                error=None
            except Exception as exc: error=type(exc).__name__+': '+str(exc)
            rows.append(dict(kind='primitive',case=inspect.currentframe().f_back.f_locals.get('name',inspect.currentframe().f_back.f_locals.get('label')),expected=_loggable(expected),actual=_loggable(actual),error=error))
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
                plans,worlds,config=args
                matrix={(p['id'],w['id']):expected['per_plan'][p['id']]['world_statuses'][w['id']] for p in plans for w in worlds}
                check_network(actual,plans,worlds,config,matrix)
            else: assert expected['status']==actual['status']
            error=None
        except Exception as exc: error=type(exc).__name__+': '+str(exc)
        rows.append(dict(kind='network' if network else 'execution',case=label,expected=_loggable(expected),actual=_loggable(actual),error=error,policy_case=known_chain_case(label,args,expected,actual)))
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
    assert frozen_count==52 and len(extras)==34 and len(rows)==86
    return {'rows':rows,'frozen_count':frozen_count,'additional_count':len(extras),'raw_exit':int(any(r['error'] for r in rows))}



def known_chain_case(label,args,expected,actual):
    from v3.rton.oracle.fixtures import build_malformed_vs_unknown_fixtures
    frozen=build_malformed_vs_unknown_fixtures()
    exact=(frozen['malformed_plans'][5],frozen['valid_world'],frozen['config'])
    return (label=='malformed_plan_5' and args==exact and expected=={'exception':'ValueError'}
            and actual.get('status')=='INVALID')
