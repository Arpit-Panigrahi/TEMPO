"""Exact reduced rational parsing, formatting, and strict numeric guards.

Used for R08-B bounded-window synthetic fixture encodings and the shared
``rton.empirical.prefix.v1`` handoff interface. Rejects Python ``bool``, raw
``float``, nonfinite values, malformed strings, and zero denominators.
"""

from __future__ import annotations

import math
import re
from fractions import Fraction
from typing import Any

# Canonical reduced rational string: optional '-', digits, '/', positive digits.
CANONICAL_RATIONAL_RE = re.compile(r"^-?(?:0|[1-9]\d*)/[1-9]\d*$", re.ASCII)

# Permissive exact input string: optional sign, integer, decimal, scientific, or n/d.
# Underscores and embedded whitespace are rejected.
_STRICT_INPUT_RATIONAL_RE = re.compile(
    r"^[+-]?(?:\d+/\d+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$",
    re.ASCII,
)


class ExactRationalError(ValueError):
    """Base error for invalid exact rational encodings."""


class FloatInExactInputError(ExactRationalError):
    """Raised when a raw Python float appears in an exact rational field."""


class BoolInExactInputError(ExactRationalError):
    """Raised when a Python bool appears in an exact rational or numeric field."""


def is_canonical_rational_str(value: Any) -> bool:
    """Return True iff ``value`` is a canonical reduced rational string ``n/d``."""
    if not isinstance(value, str) or not CANONICAL_RATIONAL_RE.fullmatch(value):
        return False
    num_str, den_str = value.split("/", 1)
    num = int(num_str)
    den = int(den_str)
    if den <= 0:
        return False
    if num == 0:
        return den == 1
    return math.gcd(abs(num), den) == 1


def format_canonical_rational(value: Fraction) -> str:
    """Format a ``Fraction`` as a canonical reduced ``n/d`` string with ``d > 0``."""
    if not isinstance(value, Fraction):
        raise ExactRationalError(f"Expected Fraction, got {type(value).__name__}")
    return f"{value.numerator}/{value.denominator}"


def parse_exact_rational(value: Any, *, name: str = "value") -> Fraction:
    """Parse an exact rational from ``int``, strict ``str``, or ``Fraction``.

    Explicitly rejects ``bool``, ``float``, ``None``, underscores, embedded
    whitespace, nonfinite tokens, and zero denominators.
    """
    if isinstance(value, bool):
        raise BoolInExactInputError(f"{name} must be an exact rational, got bool")
    if isinstance(value, float):
        raise FloatInExactInputError(f"{name} contains unsupported float {value!r}")
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value, 1)
    if isinstance(value, str):
        if not value or value != value.strip() or "_" in value:
            raise ExactRationalError(f"{name} has invalid formatting or whitespace: {value!r}")
        if not _STRICT_INPUT_RATIONAL_RE.fullmatch(value):
            raise ExactRationalError(f"{name} is malformed rational string: {value!r}")
        try:
            return Fraction(value)
        except (ValueError, ZeroDivisionError) as exc:
            raise ExactRationalError(f"{name} failed rational conversion: {value!r}") from exc
    raise ExactRationalError(
        f"{name} must be an exact rational (int|str|Fraction), got {type(value).__name__}"
    )


def parse_canonical_rational_str(value: Any, *, name: str = "value") -> Fraction:
    """Parse strictly a canonical reduced ``n/d`` rational string."""
    if not isinstance(value, str):
        if isinstance(value, bool):
            raise BoolInExactInputError(f"{name} must be canonical rational str, got bool")
        if isinstance(value, float):
            raise FloatInExactInputError(f"{name} must be canonical rational str, got float")
        raise ExactRationalError(f"{name} must be canonical rational str, got {type(value).__name__}")
    if not is_canonical_rational_str(value):
        raise ExactRationalError(f"{name} is not canonical reduced 'n/d' string: {value!r}")
    return Fraction(value)


def require_strict_int(value: Any, *, name: str, minimum: int | None = None) -> int:
    """Validate a strict non-bool integer."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ExactRationalError(f"{name} must be an int (not bool), got {type(value).__name__}")
    if minimum is not None and value < minimum:
        raise ExactRationalError(f"{name} must be >= {minimum}, got {value}")
    return value


def require_strict_bool(value: Any, *, name: str) -> bool:
    """Validate a strict Python bool."""
    if type(value) is not bool:
        raise ExactRationalError(f"{name} must be a strict bool, got {type(value).__name__}")
    return value


def require_finite_number_for_diagnostic(value: Any, *, name: str) -> float:
    """Validate a finite numeric diagnostic value (rejecting bool and NaN/Inf)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Fraction)):
        raise ExactRationalError(f"{name} must be finite numeric, got {type(value).__name__}")
    f = float(value)
    if not math.isfinite(f):
        raise ExactRationalError(f"{name} must be finite, got {value!r}")
    return f
