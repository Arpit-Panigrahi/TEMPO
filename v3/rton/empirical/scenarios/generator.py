"""Synthetic proposal boundary. No certification or frozen-adapter invocation."""
import re
from fractions import Fraction


def rational(value):
    """Accept only bounded ASCII canonical reduced n/d encodings."""
    if type(value) is not str or len(value) > 80:
        raise ValueError('STRICT_RATIONAL_REQUIRED')
    if not re.fullmatch(r'-?(0|[1-9][0-9]*)/[1-9][0-9]*', value, re.ASCII):
        raise ValueError('STRICT_RATIONAL_REQUIRED')
    result = Fraction(value)
    if value != f'{result.numerator}/{result.denominator}':
        raise ValueError('NONCANONICAL_RATIONAL')
    return result


def quantize(value):
    """Signed exact ties-even centimetre lattice; never promote floats."""
    if type(value) is not Fraction:
        raise ValueError('FRACTION_REQUIRED')
    return Fraction(round(value * 100), 100)


def generate(prefix, horizon_s='1/1', *, max_candidates=64):
    """Fail-closed placeholder; implementation is not integration-ready."""
    return {'status': 'BLOCKED_EVALUATION',
            'reason_codes': ['SCENARIO_IMPLEMENTATION_INCOMPLETE'],
            'proposal_origin': 'prefix_measurement_derived',
            'measurement_exact': False, 'plans': [], 'worlds': []}
