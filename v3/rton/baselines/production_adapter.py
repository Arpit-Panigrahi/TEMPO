"""Production-only block certificates for RTON-toy.1.1; no oracle dependency."""
import re
from fractions import Fraction
from . import comparator
from v3.rton.engine import contract_v1_1 as contract
from v3.rton.integration import certified_v1_1 as production
from v3.rton.physics.primitives import check_control, check_flight

_PATTERN = re.compile(r'^[+-]?(?:\d+/\d+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$', re.ASCII)


def _rational(value):
    if isinstance(value, bool) or not isinstance(value, (int, str, Fraction)):
        raise ValueError('exact rational required')
    if isinstance(value, str) and not _PATTERN.fullmatch(value.strip()):
        raise ValueError('malformed rational string')
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError('malformed rational') from exc


def _path(path):
    for knot in path:
        for value in knot:
            _rational(value)


def _declaration(plan, config):
    contract.validate_plan(plan, config)
    _path(plan['ball_path'])
    for item in plan['passes']:
        _rational(item['release'])
        _rational(item['receive'])
    # Contradictions are evaluated AFTER world validation by the candidate.
    return 'VALID'


def block_check(plan, world, config, block_index):
    """Select closed intervals without truncating paths or resetting state.

    Candidate validates complete roster/CV/world and declarations first. Skipped
    checks are neutral ONLY for this block; they are evaluated by the other block.
    Uses public candidate callbacks and validation helpers, no private dependency.
    """
    if type(block_index) is not int or not 0 <= block_index < len(plan['passes']):
        raise ValueError('invalid block index')
    try:
        for path in world['player_paths'].values():
            _path(path)
    except (ValueError, TypeError, KeyError, AttributeError):
        return dict(status='UNKNOWN', reason='nonexact or corrupt world', evidence={})
    controls = iter(range(len(plan['passes']) + 1))
    flights = iter(range(len(plan['passes'])))
    def control(*args):
        index = next(controls)
        selected = block_index == (0 if index <= 1 else 1)
        return check_control(*args) if selected else dict(status='VALID',reason='outside this block',evidence={})
    def flight(*args):
        return check_flight(*args) if next(flights) == block_index else dict(status='VALID',reason='outside this block',evidence={})
    return production.evaluate_execution(plan, world, config, flight_check=flight, control_check=control)


def compare_production(plans, worlds, config, *, max_pair_checks=None, max_block_checks=None):
    """Plan-major/world-minor attempts; config cap defaults the pair budget."""
    contract.validate_config(config)
    for key in ('horizon','contact_radius','capture_speed_limit','min_dwell'):
        _rational(config[key])
    return comparator.compare(plans, worlds, config, block_check=block_check,
        max_pair_checks=config['max_pair_checks'] if max_pair_checks is None else max_pair_checks,
        max_block_checks=max_block_checks, declaration_check=_declaration,
        allow_empty=True)


def to_json_safe(output):
    """Lossless tagged-key transport: worlds become records, witnesses stay tagged."""
    plans = {pid:{**row, 'worlds':[dict(world_key=list(key), **value)
             for key,value in row['worlds'].items()]} for pid,row in output['plans'].items()}
    return contract.exact_json({**output,'plans':plans})
