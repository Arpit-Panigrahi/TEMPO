"""TEST ONLY: frozen oracle geometry injection, requested midhold partition."""
from fractions import Fraction
from v3.rton.oracle import reference as ref
from v3.rton.baselines.comparator import conjunction


def block_check(plan, world, config, block):
    cfg = ref.parse_config(config)
    pp = ref.parse_plan(plan, cfg)
    paths, unknown = ref._validate_and_parse_world(world, cfg, require_cv_player_paths=True)
    if unknown is not None:
        return unknown
    opponents = {k:v for k,v in paths.items() if cfg.roster[k] != cfg.roster[pp.initial_holder]}
    def hold(actor, start, end):
        return ref._check_control_parsed(pp.ball_knots, paths[actor], opponents, start, end, cfg.contact_radius)
    def flight(p):
        return ref._check_flight_parsed(pp.ball_knots, paths[p.receiver], opponents, p.release, p.receive, cfg.contact_radius, cfg.capture_speed_limit)
    first = pp.passes[0]
    if block == 0:
        end = cfg.horizon if len(pp.passes) == 1 else pp.passes[1].release
        checks = (hold(pp.initial_holder,Fraction(0),first.release), flight(first), hold(first.receiver,first.receive,end))
    else:
        second = pp.passes[1]
        checks = (flight(second), hold(second.receiver,second.receive,cfg.horizon))
    return {'status':conjunction(c['status'] for c in checks), 'evidence':checks}
