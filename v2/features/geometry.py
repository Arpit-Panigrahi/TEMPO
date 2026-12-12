"""Direction-neutral 2D spatial geometry primitives for observed frame positions (V2-002A).

Pure NumPy implementations using Andrew's monotonic chain convex hull and shoelace area.
Zero future information, zero outcome conditioning, zero coordinate clamping.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Optional, Tuple

import numpy as np

MIN_SHAPE_POINTS = 3
MIN_PAIRWISE_POINTS = 2
DEGENERATE_AREA_EPS_M2 = 1e-9


def validate_finite_points(points: np.ndarray) -> np.ndarray:
    """Validate and coerce an (N, 2) array of finite XY points in metres."""
    arr = np.asarray(points, dtype=float)
    if arr.size == 0:
        return np.empty((0, 2), dtype=float)
    if arr.ndim != 2 or arr.shape[1] != 2:
        raise ValueError(f'points must have shape (N, 2), got {arr.shape}')
    if not np.isfinite(arr).all():
        raise ValueError('points contain non-finite (NaN or Inf) coordinates')
    return arr


def _cross_2d(o: Tuple[float, float], a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def convex_hull_2d(points: np.ndarray) -> Tuple[Tuple[float, float], ...]:
    """Return counter-clockwise convex hull vertices via Andrew's monotonic chain."""
    pts_arr = validate_finite_points(points)
    if len(pts_arr) == 0:
        return ()
    unique_pts = sorted({(float(x), float(y)) for x, y in pts_arr})
    if len(unique_pts) <= 2:
        return tuple(unique_pts)

    lower: list[Tuple[float, float]] = []
    for p in unique_pts:
        while len(lower) >= 2 and _cross_2d(lower[-2], lower[-1], p) <= 0.0:
            lower.pop()
        lower.append(p)

    upper: list[Tuple[float, float]] = []
    for p in reversed(unique_pts):
        while len(upper) >= 2 and _cross_2d(upper[-2], upper[-1], p) <= 0.0:
            upper.pop()
        upper.append(p)

    hull = lower[:-1] + upper[:-1]
    if len(hull) < 3:
        # Fully collinear distinct points: return extreme endpoints deterministically
        return (unique_pts[0], unique_pts[-1])
    return tuple(hull)


def shoelace_area_m2(vertices: Tuple[Tuple[float, float], ...]) -> float:
    """Compute non-negative polygon area in m^2 via shoelace formula."""
    if len(vertices) < 3:
        return 0.0
    xs = np.array([v[0] for v in vertices], dtype=float)
    ys = np.array([v[1] for v in vertices], dtype=float)
    area = 0.5 * float(np.abs(np.dot(xs, np.roll(ys, -1)) - np.dot(ys, np.roll(xs, -1))))
    return 0.0 if area <= DEGENERATE_AREA_EPS_M2 else area


@dataclass(frozen=True)
class PointCloudSummary:
    observed_count: int
    unique_observed_count: int
    lateral_width_m: Optional[float]
    longitudinal_span_m: Optional[float]
    centroid_xy_m: Optional[Tuple[float, float]]
    convex_hull_area_m2: Optional[float]
    hull_valid: bool
    hull_degenerate: bool
    centroid_dispersion_rms_m: Optional[float]
    nn_min_m: Optional[float]
    nn_median_m: Optional[float]
    nn_mean_m: Optional[float]
    nn_max_m: Optional[float]
    shape_valid: bool
    validity_reason: str


def summarize_point_cloud(points: np.ndarray) -> PointCloudSummary:
    """Compute exact direction-neutral descriptive geometry for one team's observed positions."""
    pts = validate_finite_points(points)
    n = int(pts.shape[0])
    if n >= 2:
        # Canonical lexicographic sort guarantees bit-exact permutation invariance in IEEE-754 sums
        pts = pts[np.lexsort((pts[:, 1], pts[:, 0]))]
    unique_count = len({(float(x), float(y)) for x, y in pts})

    if n == 0:
        return PointCloudSummary(
            observed_count=0,
            unique_observed_count=0,
            lateral_width_m=None,
            longitudinal_span_m=None,
            centroid_xy_m=None,
            convex_hull_area_m2=None,
            hull_valid=False,
            hull_degenerate=False,
            centroid_dispersion_rms_m=None,
            nn_min_m=None,
            nn_median_m=None,
            nn_mean_m=None,
            nn_max_m=None,
            shape_valid=False,
            validity_reason='no_observed_players',
        )

    cx = float(np.mean(pts[:, 0]))
    cy = float(np.mean(pts[:, 1]))
    diffs = pts - np.array([cx, cy], dtype=float)
    rms_disp = float(math.sqrt(float(np.mean(np.sum(diffs * diffs, axis=1)))))

    if n < MIN_PAIRWISE_POINTS:
        return PointCloudSummary(
            observed_count=n,
            unique_observed_count=unique_count,
            lateral_width_m=None,
            longitudinal_span_m=None,
            centroid_xy_m=(cx, cy),
            convex_hull_area_m2=None,
            hull_valid=False,
            hull_degenerate=False,
            centroid_dispersion_rms_m=rms_disp,
            nn_min_m=None,
            nn_median_m=None,
            nn_mean_m=None,
            nn_max_m=None,
            shape_valid=False,
            validity_reason='insufficient_observed_players_lt_3',
        )

    longitudinal_span = float(np.max(pts[:, 0]) - np.min(pts[:, 0]))
    lateral_width = float(np.max(pts[:, 1]) - np.min(pts[:, 1]))

    # Pairwise nearest-neighbor distances across all observed instances (duplicates yield 0.0)
    delta = pts[:, None, :] - pts[None, :, :]
    dist_mat = np.sqrt(np.sum(delta * delta, axis=2))
    np.fill_diagonal(dist_mat, np.inf)
    nn_dists = np.min(dist_mat, axis=1)
    nn_min = float(np.min(nn_dists))
    nn_median = float(np.median(nn_dists))
    nn_mean = float(np.mean(nn_dists))
    nn_max = float(np.max(nn_dists))

    if n < MIN_SHAPE_POINTS:
        return PointCloudSummary(
            observed_count=n,
            unique_observed_count=unique_count,
            lateral_width_m=lateral_width,
            longitudinal_span_m=longitudinal_span,
            centroid_xy_m=(cx, cy),
            convex_hull_area_m2=None,
            hull_valid=False,
            hull_degenerate=False,
            centroid_dispersion_rms_m=rms_disp,
            nn_min_m=nn_min,
            nn_median_m=nn_median,
            nn_mean_m=nn_mean,
            nn_max_m=nn_max,
            shape_valid=False,
            validity_reason='insufficient_observed_players_lt_3',
        )

    hull = convex_hull_2d(pts)
    area = shoelace_area_m2(hull)
    degenerate = len(hull) < 3 or area <= DEGENERATE_AREA_EPS_M2

    return PointCloudSummary(
        observed_count=n,
        unique_observed_count=unique_count,
        lateral_width_m=lateral_width,
        longitudinal_span_m=longitudinal_span,
        centroid_xy_m=(cx, cy),
        convex_hull_area_m2=area,
        hull_valid=True,
        hull_degenerate=degenerate,
        centroid_dispersion_rms_m=rms_disp,
        nn_min_m=nn_min,
        nn_median_m=nn_median,
        nn_mean_m=nn_mean,
        nn_max_m=nn_max,
        shape_valid=True,
        validity_reason='ok_degenerate_hull' if degenerate else 'ok',
    )
