"""Strict production evidence scalars; historical adapter remains untouched."""
import re
from fractions import Fraction
from v3.rton.acceptance.harness_v1_1 import strict_json

PATTERN=re.compile(r'[+-]?(?:\d+/\d+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)',re.ASCII)


def validate_primitive_evidence(raw):
    strict_json(raw)
    for row in raw['evidence']['opponents'].values():
        assert type(row['contact']) is bool
        for key in ('distance_squared','time'):
            value=row[key]
            assert type(value) in (int,str)
            if isinstance(value,str): assert PATTERN.fullmatch(value.strip())
            Fraction(value)
