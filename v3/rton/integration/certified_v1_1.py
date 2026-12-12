"""Production composition entrypoint for synthetic RTON-toy.1.1.

Only physics and engine dependencies. Optional callbacks support contract testing;
normal callers omit them to use exact production geometry. No oracle dependency.
"""
from v3.rton.physics.certified_v1_1 import check_flight, check_control
from v3.rton.engine import contract_v1_1 as engine


def evaluate_execution(plan, world, config, *, flight_check=check_flight, control_check=check_control):
    return engine.evaluate_execution(plan,world,config,flight_check=flight_check,control_check=control_check)


def evaluate_network(plans, worlds, config, *, flight_check=check_flight, control_check=check_control):
    return engine.evaluate_network(plans,worlds,config,flight_check=flight_check,control_check=control_check)
