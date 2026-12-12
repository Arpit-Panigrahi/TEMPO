"""Exact rational arithmetic and piecewise-affine trajectory helpers for RTON-toy.1."""

from __future__ import annotations

from fractions import Fraction
import re
from typing import Iterable, Sequence

Knot = tuple[Fraction, Fraction, Fraction]
Point2D = tuple[Fraction, Fraction]

_STRICT_RATIONAL_RE = re.compile(
    r"^[+-]?(?:\d+/\d+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)$"
)


def parse_rational(value: object, *, name: str = "value") -> Fraction:
    """Parse an exact rational input; reject bool, float, nonfinite, or malformed values."""
    if isinstance(value, bool):
        raise ValueError(f"{name}: bool is not a valid rational value")
    if isinstance(value, float):
        raise ValueError(f"{name}: float is not permitted in certified rational geometry")
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped or not _STRICT_RATIONAL_RE.fullmatch(stripped):
            raise ValueError(f"{name}: malformed rational string {value!r}")
        try:
            return Fraction(stripped)
        except ZeroDivisionError as exc:
            raise ValueError(f"{name}: zero denominator in {value!r}") from exc
    raise ValueError(f"{name}: unsupported rational type {type(value).__name__}")


def parse_positive_int(value: object, *, name: str = "value") -> int:
    """Parse a strictly positive int, rejecting bool and non-int types."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name}: expected int (excluding bool), got {type(value).__name__}")
    if value <= 0:
        raise ValueError(f"{name}: expected positive integer, got {value}")
    return value


def format_rational(value: Fraction) -> str:
    """Format a Fraction as a canonical JSON-friendly string."""
    return str(value)


def format_point(point: Point2D) -> tuple[str, str]:
    """Format a 2D rational point as a pair of canonical strings."""
    return (format_rational(point[0]), format_rational(point[1]))


def parse_path(
    raw_path: object,
    *,
    name: str = "path",
    require_horizon: Fraction | None = None,
) -> tuple[Knot, ...]:
    """Parse a strictly increasing piecewise-affine sequence of (t, x, y) rational knots."""
    if not isinstance(raw_path, (list, tuple)):
        raise ValueError(f"{name}: path must be a list or tuple of (t, x, y) knots")
    if len(raw_path) < 2:
        raise ValueError(f"{name}: path must contain at least 2 knots")

    knots: list[Knot] = []
    prev_t: Fraction | None = None
    for idx, raw_knot in enumerate(raw_path):
        if not isinstance(raw_knot, (list, tuple)) or len(raw_knot) != 3:
            raise ValueError(f"{name}[{idx}]: knot must be a 3-tuple/list (t, x, y)")
        t = parse_rational(raw_knot[0], name=f"{name}[{idx}].t")
        x = parse_rational(raw_knot[1], name=f"{name}[{idx}].x")
        y = parse_rational(raw_knot[2], name=f"{name}[{idx}].y")
        if prev_t is not None and t <= prev_t:
            raise ValueError(
                f"{name}[{idx}]: knot times must be strictly increasing ({t} <= {prev_t})"
            )
        prev_t = t
        knots.append((t, x, y))

    if require_horizon is not None:
        if knots[0][0] != 0 or knots[-1][0] != require_horizon:
            raise ValueError(
                f"{name}: path must cover [0, {require_horizon}], got [{knots[0][0]}, {knots[-1][0]}]"
            )
    return tuple(knots)


def covers_interval(knots: Sequence[Knot], start: Fraction, end: Fraction) -> bool:
    """Return True iff knots cover [start, end]."""
    return bool(knots) and knots[0][0] <= start and end <= knots[-1][0]


def eval_path(knots: Sequence[Knot], t: Fraction) -> Point2D:
    """Evaluate a piecewise-affine trajectory at exact rational time t."""
    if not covers_interval(knots, t, t):
        raise ValueError(f"time {t} outside path domain [{knots[0][0]}, {knots[-1][0]}]")
    for idx in range(len(knots) - 1):
        t0, x0, y0 = knots[idx]
        t1, x1, y1 = knots[idx + 1]
        if t == t0:
            return (x0, y0)
        if t == t1:
            return (x1, y1)
        if t0 < t < t1:
            alpha = (t - t0) / (t1 - t0)
            return (x0 + alpha * (x1 - x0), y0 + alpha * (y1 - y0))
    raise ValueError(f"time {t} could not be located on path")


def incoming_velocity(knots: Sequence[Knot], t: Fraction) -> Point2D:
    """Return the left-hand velocity (dx/dt, dy/dt) as time approaches t from below."""
    if not knots or t <= knots[0][0] or t > knots[-1][0]:
        raise ValueError(
            f"incoming velocity undefined at t={t} for domain [{knots[0][0]}, {knots[-1][0]}]"
        )
    for idx in range(len(knots) - 1):
        t0, x0, y0 = knots[idx]
        t1, x1, y1 = knots[idx + 1]
        if t0 < t <= t1:
            dt = t1 - t0
            return ((x1 - x0) / dt, (y1 - y0) / dt)
    raise ValueError(f"incoming velocity segment not found at t={t}")


def is_constant_velocity_path(knots: Sequence[Knot]) -> bool:
    """Return True iff all segments of the piecewise-affine path share one constant velocity."""
    if len(knots) < 2:
        return False
    t0, x0, y0 = knots[0]
    t1, x1, y1 = knots[1]
    dt0 = t1 - t0
    vx = (x1 - x0) / dt0
    vy = (y1 - y0) / dt0
    for idx in range(1, len(knots) - 1):
        ta, xa, ya = knots[idx]
        tb, xb, yb = knots[idx + 1]
        dt = tb - ta
        if (xb - xa) / dt != vx or (yb - ya) / dt != vy:
            return False
    return True


def merged_breakpoints(
    paths: Iterable[Sequence[Knot]],
    start: Fraction,
    end: Fraction,
) -> tuple[Fraction, ...]:
    """Return sorted unique time breakpoints in [start, end] across all given paths."""
    times: set[Fraction] = {start, end}
    for path in paths:
        for t, _, _ in path:
            if start < t < end:
                times.add(t)
    return tuple(sorted(times))


def paths_equal_on_interval(
    path_a: Sequence[Knot],
    path_b: Sequence[Knot],
    start: Fraction,
    end: Fraction,
) -> tuple[bool, Fraction | None]:
    """Check whether two piecewise-affine paths are identically equal throughout [start, end]."""
    for t in merged_breakpoints((path_a, path_b), start, end):
        if eval_path(path_a, t) != eval_path(path_b, t):
            return (False, t)
    return (True, None)


def canonical_affine_segment_knots(
    knots: Sequence[Knot],
    start: Fraction,
    end: Fraction,
) -> tuple[Knot, ...]:
    """Extract canonical knots on [start, end], removing redundant collinear interior knots."""
    raw: list[Knot] = [(start, *eval_path(knots, start))]
    for t, x, y in knots:
        if start < t < end:
            raw.append((t, x, y))
    raw.append((end, *eval_path(knots, end)))

    if len(raw) <= 2:
        return tuple(raw)

    cleaned: list[Knot] = [raw[0]]
    for idx in range(1, len(raw) - 1):
        ta, xa, ya = cleaned[-1]
        tb, xb, yb = raw[idx]
        tc, xc, yc = raw[idx + 1]
        dt1 = tb - ta
        dt2 = tc - tb
        # Keep interior knot only if slope changes.
        if (xb - xa) * dt2 != (xc - xb) * dt1 or (yb - ya) * dt2 != (yc - yb) * dt1:
            cleaned.append(raw[idx])
    cleaned.append(raw[-1])
    return tuple(cleaned)
