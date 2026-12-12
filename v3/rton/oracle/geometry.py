"""Independent quadratic polynomial / vertex-sign geometry solver for RTON-toy.1."""

from __future__ import annotations

from fractions import Fraction
from typing import Mapping, Sequence

from v3.rton.oracle.rational import (
    Knot,
    Point2D,
    eval_path,
    format_rational,
    merged_breakpoints,
)


def check_affine_segment_separation(
    p_start: Point2D,
    p_end: Point2D,
    a: Fraction,
    b: Fraction,
    radius_sq: Fraction,
) -> dict[str, object]:
    """Check ||d(t)||^2 > radius_sq on [a, b] via convex quadratic endpoint/vertex reasoning.

    Here d(t) = opp(t) - ball(t) is affine on [a, b] with d(a) = p_start, d(b) = p_end.
    Contact occurs when ||d(t)||^2 <= radius_sq for some t in [a, b] (closed boundary).
    """
    dx0, dy0 = p_start
    dx1, dy1 = p_end
    q_start = dx0 * dx0 + dy0 * dy0

    if a == b:
        cleared = q_start > radius_sq
        return {
            "cleared": cleared,
            "min_dist_sq": q_start,
            "argmin_t": a,
            "contact_t": None if cleared else a,
            "polynomial": {
                "a": a,
                "b": b,
                "A": Fraction(0),
                "B": Fraction(0),
                "C": q_start,
                "P0": q_start - radius_sq,
                "Pdt": q_start - radius_sq,
                "vertex_u": None,
                "vertex_inside": False,
                "P_vertex": None,
            },
        }

    dt = b - a
    vx = (dx1 - dx0) / dt
    vy = (dy1 - dy0) / dt

    # Q(u) = A*u^2 + B*u + C for u = t - a in [0, dt]
    # P(u) = Q(u) - radius_sq; P'(u) = 2*A*u + B
    coeff_a = vx * vx + vy * vy
    coeff_b = 2 * (dx0 * vx + dy0 * vy)
    coeff_c = q_start
    q_end = dx1 * dx1 + dy1 * dy1

    p_0 = coeff_c - radius_sq
    p_dt = q_end - radius_sq

    if coeff_a == 0:
        # Constant relative position on [a, b].
        cleared = p_0 > 0
        return {
            "cleared": cleared,
            "min_dist_sq": q_start,
            "argmin_t": a,
            "contact_t": None if cleared else a,
            "polynomial": {
                "a": a,
                "b": b,
                "A": coeff_a,
                "B": coeff_b,
                "C": coeff_c,
                "P0": p_0,
                "Pdt": p_dt,
                "vertex_u": None,
                "vertex_inside": False,
                "P_vertex": None,
            },
        }

    # Strictly convex quadratic: derivative at 0 is coeff_b, at dt is 2*coeff_a*dt + coeff_b.
    deriv_0 = coeff_b
    deriv_dt = 2 * coeff_a * dt + coeff_b
    vertex_u = -coeff_b / (2 * coeff_a)
    vertex_inside = deriv_0 < 0 and deriv_dt > 0

    if vertex_inside:
        q_vertex = coeff_a * vertex_u * vertex_u + coeff_b * vertex_u + coeff_c
        p_vertex: Fraction | None = q_vertex - radius_sq
        min_dist_sq = q_vertex
        argmin_t = a + vertex_u
    else:
        p_vertex = None
        if q_start <= q_end:
            min_dist_sq = q_start
            argmin_t = a
        else:
            min_dist_sq = q_end
            argmin_t = b

    # Witness contact time in chronological preference: start endpoint, vertex/interior, end endpoint.
    contact_t: Fraction | None = None
    if p_0 <= 0:
        contact_t = a
    elif vertex_inside and p_vertex is not None and p_vertex <= 0:
        contact_t = a + vertex_u
    elif p_dt <= 0:
        contact_t = b

    cleared = contact_t is None
    return {
        "cleared": cleared,
        "min_dist_sq": min_dist_sq,
        "argmin_t": argmin_t,
        "contact_t": contact_t,
        "polynomial": {
            "a": a,
            "b": b,
            "A": coeff_a,
            "B": coeff_b,
            "C": coeff_c,
            "P0": p_0,
            "Pdt": p_dt,
            "vertex_u": vertex_u,
            "vertex_inside": vertex_inside,
            "P_vertex": p_vertex,
        },
    }


def check_interval_opponents(
    ball_knots: Sequence[Knot],
    opponent_paths: Mapping[str, Sequence[Knot]],
    start: Fraction,
    end: Fraction,
    contact_radius: Fraction,
) -> dict[str, object]:
    """Check all opponents against ball_knots over closed [start, end]."""
    radius_sq = contact_radius * contact_radius
    global_min_dist_sq: Fraction | None = None
    global_argmin_t: Fraction | None = None
    global_min_opponent: str | None = None
    first_contact_opponent: str | None = None
    first_contact_t: Fraction | None = None
    per_opponent: dict[str, dict[str, object]] = {}

    for opp_id in sorted(opponent_paths):
        opp_knots = opponent_paths[opp_id]
        bps = merged_breakpoints((ball_knots, opp_knots), start, end)
        intervals: list[tuple[Fraction, Fraction]]
        if len(bps) == 1:
            intervals = [(bps[0], bps[0])]
        else:
            intervals = [(bps[i], bps[i + 1]) for i in range(len(bps) - 1)]

        opp_min_sq: Fraction | None = None
        opp_argmin_t: Fraction | None = None
        opp_contact_t: Fraction | None = None

        for seg_a, seg_b in intervals:
            ba = eval_path(ball_knots, seg_a)
            oa = eval_path(opp_knots, seg_a)
            bb = eval_path(ball_knots, seg_b)
            ob = eval_path(opp_knots, seg_b)
            res = check_affine_segment_separation(
                (oa[0] - ba[0], oa[1] - ba[1]),
                (ob[0] - bb[0], ob[1] - bb[1]),
                seg_a,
                seg_b,
                radius_sq,
            )
            seg_min_sq = res["min_dist_sq"]
            seg_argmin_t = res["argmin_t"]
            seg_contact_t = res["contact_t"]
            assert isinstance(seg_min_sq, Fraction)
            assert isinstance(seg_argmin_t, Fraction)

            if opp_min_sq is None or seg_min_sq < opp_min_sq:
                opp_min_sq = seg_min_sq
                opp_argmin_t = seg_argmin_t
            if seg_contact_t is not None:
                assert isinstance(seg_contact_t, Fraction)
                if opp_contact_t is None or seg_contact_t < opp_contact_t:
                    opp_contact_t = seg_contact_t

        assert opp_min_sq is not None and opp_argmin_t is not None
        if global_min_dist_sq is None or opp_min_sq < global_min_dist_sq:
            global_min_dist_sq = opp_min_sq
            global_argmin_t = opp_argmin_t
            global_min_opponent = opp_id
        if opp_contact_t is not None:
            if (
                first_contact_t is None
                or opp_contact_t < first_contact_t
                or (
                    opp_contact_t == first_contact_t
                    and first_contact_opponent is not None
                    and opp_id < first_contact_opponent
                )
            ):
                first_contact_t = opp_contact_t
                first_contact_opponent = opp_id

        per_opponent[opp_id] = {
            "cleared": opp_contact_t is None,
            "min_dist_sq": format_rational(opp_min_sq),
            "argmin_t": format_rational(opp_argmin_t),
            "contact_t": None if opp_contact_t is None else format_rational(opp_contact_t),
        }

    return {
        "cleared": first_contact_opponent is None,
        "radius_sq": format_rational(radius_sq),
        "global_min_dist_sq": (
            None if global_min_dist_sq is None else format_rational(global_min_dist_sq)
        ),
        "global_argmin_t": (
            None if global_argmin_t is None else format_rational(global_argmin_t)
        ),
        "global_min_opponent": global_min_opponent,
        "contact_opponent": first_contact_opponent,
        "contact_t": None if first_contact_t is None else format_rational(first_contact_t),
        "per_opponent": per_opponent,
    }
