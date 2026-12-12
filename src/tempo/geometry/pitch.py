"""
Canonical Pitch Geometry Primitives (Phase 03).

Standard FIFA pitch default: 105.0m length x 68.0m width, lower-left origin.
All functions support arbitrary positive pitch dimensions, explicit validity masks,
and degenerate/collinear/empty player configurations without raising Qhull exceptions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import numpy as np
from scipy.spatial import ConvexHull, Voronoi


PITCH_LENGTH = 105.0
PITCH_WIDTH = 68.0


@dataclass(frozen=True)
class TeamShapeMetrics:
    valid_count: int
    width_m: Optional[float]             # Lateral Y span (max_y - min_y)
    depth_m: Optional[float]             # Longitudinal X span (max_x - min_x)
    centroid_m: Optional[Tuple[float, float]]
    hull_area_m2: float
    hull_perimeter_m: float
    isoperimetric_compactness: float     # 4*pi*area / perimeter^2 in [0, 1]
    bbox_compactness: Optional[float]    # hull_area / (width * depth), None when bbox area <= eps
    mean_nearest_neighbor_m: Optional[float]
    min_inter_player_dist_m: Optional[float]


@dataclass(frozen=True)
class LineChannelOpening:
    idx_a: int
    idx_b: int
    distance_2d_m: float
    lateral_dy_m: float


@dataclass(frozen=True)
class DefensiveLineGeometry:
    valid_count: int
    indices: List[int]
    median_depth_x_m: Optional[float]
    depth_std_m: Optional[float]
    max_adjacent_2d_gap_m: Optional[float]
    max_adjacent_lateral_gap_m: Optional[float]
    channels: Tuple[LineChannelOpening, ...]


def filter_valid_positions(
    positions: np.ndarray,
    valid_mask: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """Extracts finite (M, 2) coordinates and their original indices."""
    arr = np.asarray(positions, dtype=float)
    if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] < 2:
        return np.empty((0, 2), dtype=float), np.empty((0,), dtype=int)
    xy = arr[:, :2]
    mask = np.isfinite(xy[:, 0]) & np.isfinite(xy[:, 1])
    if valid_mask is not None:
        vm = np.asarray(valid_mask, dtype=bool)
        if vm.shape != (xy.shape[0],):
            raise ValueError(f"valid_mask shape {vm.shape} does not match positions {xy.shape}")
        mask = mask & vm
    indices = np.where(mask)[0]
    return xy[indices], indices


def compute_team_centroid(
    positions: np.ndarray,
    valid_mask: Optional[np.ndarray] = None,
) -> Optional[np.ndarray]:
    """Compute the (x, y) centroid over finite/valid player coordinates, or None if empty."""
    valid_pts, _ = filter_valid_positions(positions, valid_mask)
    if len(valid_pts) == 0:
        return None
    return np.mean(valid_pts, axis=0)


def compute_defensive_hull_metrics(
    positions: np.ndarray,
    valid_mask: Optional[np.ndarray] = None,
) -> Dict[str, float]:
    """
    Computes convex hull area, perimeter, length (x span), width (y span), and
    isoperimetric compactness over finite positions. Degeneracy-safe (0/1/2/collinear).
    """
    valid_pts, _ = filter_valid_positions(positions, valid_mask)
    n = len(valid_pts)
    if n == 0:
        return {"area": 0.0, "perimeter": 0.0, "length": 0.0, "width": 0.0, "compactness": 0.0}

    xs = valid_pts[:, 0]
    ys = valid_pts[:, 1]
    length = float(np.max(xs) - np.min(xs))
    width = float(np.max(ys) - np.min(ys))

    if n < 3 or length < 1e-9 or width < 1e-9:
        return {"area": 0.0, "perimeter": 0.0, "length": length, "width": width, "compactness": 0.0}

    try:
        hull = ConvexHull(valid_pts)
        area = float(hull.volume)       # Polygon area in 2D
        perimeter = float(hull.area)    # Polygon perimeter in 2D
    except Exception:
        return {"area": 0.0, "perimeter": 0.0, "length": length, "width": width, "compactness": 0.0}

    compactness = (4.0 * np.pi * area) / (perimeter ** 2 + 1e-12) if perimeter > 1e-9 else 0.0
    return {
        "area": area,
        "perimeter": perimeter,
        "length": length,
        "width": width,
        "compactness": float(np.clip(compactness, 0.0, 1.0)),
    }


def compute_team_shape_metrics(
    positions: np.ndarray,
    valid_mask: Optional[np.ndarray] = None,
) -> TeamShapeMetrics:
    """Computes unified team shape geometry, bounding spans, compactness, and NN spacing."""
    valid_pts, _ = filter_valid_positions(positions, valid_mask)
    n = len(valid_pts)
    if n == 0:
        return TeamShapeMetrics(
            valid_count=0,
            width_m=None,
            depth_m=None,
            centroid_m=None,
            hull_area_m2=0.0,
            hull_perimeter_m=0.0,
            isoperimetric_compactness=0.0,
            bbox_compactness=None,
            mean_nearest_neighbor_m=None,
            min_inter_player_dist_m=None,
        )

    hull_res = compute_defensive_hull_metrics(valid_pts)
    centroid = (float(np.mean(valid_pts[:, 0])), float(np.mean(valid_pts[:, 1])))
    width = hull_res["width"]
    depth = hull_res["length"]
    bbox_area = width * depth
    bbox_comp = float(hull_res["area"] / bbox_area) if bbox_area > 1e-9 else None

    if n >= 2:
        diff = valid_pts[:, np.newaxis, :] - valid_pts[np.newaxis, :, :]
        dist_mat = np.linalg.norm(diff, axis=-1)
        np.fill_diagonal(dist_mat, np.inf)
        nn = np.min(dist_mat, axis=1)
        mean_nn = float(np.mean(nn))
        min_pair = float(np.min(nn))
    else:
        mean_nn = None
        min_pair = None

    return TeamShapeMetrics(
        valid_count=n,
        width_m=width,
        depth_m=depth,
        centroid_m=centroid,
        hull_area_m2=hull_res["area"],
        hull_perimeter_m=hull_res["perimeter"],
        isoperimetric_compactness=hull_res["compactness"],
        bbox_compactness=bbox_comp,
        mean_nearest_neighbor_m=mean_nn,
        min_inter_player_dist_m=min_pair,
    )


def compute_backline_line_geometry(
    positions: np.ndarray,
    line_indices: List[int],
    valid_mask: Optional[np.ndarray] = None,
) -> DefensiveLineGeometry:
    """
    Computes dispersion and adjacent channel gaps over an explicit subset `line_indices`
    (without inferring tactical roles). Distinguishes max 2D gap vs lateral y-gap.
    """
    arr = np.asarray(positions, dtype=float)
    vm = np.asarray(valid_mask, dtype=bool) if valid_mask is not None else None
    valid_entries: List[Tuple[int, np.ndarray]] = []
    for idx in line_indices:
        if 0 <= idx < len(arr):
            pt = arr[idx, :2]
            is_ok = bool(np.isfinite(pt[0]) and np.isfinite(pt[1]))
            if vm is not None:
                is_ok = is_ok and bool(vm[idx])
            if is_ok:
                valid_entries.append((int(idx), pt))

    n = len(valid_entries)
    if n == 0:
        return DefensiveLineGeometry(0, [], None, None, None, None, ())

    pts_arr = np.asarray([p for _, p in valid_entries], dtype=float)
    median_x = float(np.median(pts_arr[:, 0]))
    depth_std = float(np.std(pts_arr[:, 0]))

    order = np.argsort(pts_arr[:, 1])
    sorted_entries = [valid_entries[int(i)] for i in order]
    sorted_indices = [idx for idx, _ in sorted_entries]

    if n < 2:
        return DefensiveLineGeometry(1, sorted_indices, median_x, depth_std, None, None, ())

    channels: List[LineChannelOpening] = []
    for i in range(n - 1):
        idx_a, pt_a = sorted_entries[i]
        idx_b, pt_b = sorted_entries[i + 1]
        d_2d = float(np.hypot(pt_b[0] - pt_a[0], pt_b[1] - pt_a[1]))
        d_lat = float(abs(pt_b[1] - pt_a[1]))
        channels.append(LineChannelOpening(idx_a, idx_b, d_2d, d_lat))

    max_2d = max(c.distance_2d_m for c in channels)
    max_lat = max(c.lateral_dy_m for c in channels)
    channels_sorted = tuple(sorted(channels, key=lambda c: c.distance_2d_m, reverse=True))
    return DefensiveLineGeometry(
        valid_count=n,
        indices=sorted_indices,
        median_depth_x_m=median_x,
        depth_std_m=depth_std,
        max_adjacent_2d_gap_m=max_2d,
        max_adjacent_lateral_gap_m=max_lat,
        channels=channels_sorted,
    )


def compute_relative_coordinates(
    positions: np.ndarray,
    reference_xy: np.ndarray,
    valid_mask: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """Returns `(rel_xy, out_valid_mask)` relative to `reference_xy` (NaN where invalid)."""
    arr = np.asarray(positions, dtype=float)
    ref = np.asarray(reference_xy, dtype=float)
    T_or_N = arr.shape[0]
    if ref.shape[0] < 2 or not (np.isfinite(ref[0]) and np.isfinite(ref[1])):
        return np.full((T_or_N, 2), np.nan, dtype=float), np.zeros(T_or_N, dtype=bool)
    xy = arr[:, :2]
    ok = np.isfinite(xy[:, 0]) & np.isfinite(xy[:, 1])
    if valid_mask is not None:
        ok = ok & np.asarray(valid_mask, dtype=bool)
    out = np.full((T_or_N, 2), np.nan, dtype=float)
    out[ok] = xy[ok] - ref[:2]
    return out, ok


def compute_spatial_entropy(
    positions: np.ndarray,
    grid_nx: int = 10,
    grid_ny: int = 7,
    pitch_length: float = PITCH_LENGTH,
    pitch_width: float = PITCH_WIDTH,
    valid_mask: Optional[np.ndarray] = None,
) -> float:
    """Computes Shannon spatial entropy over observed players within dynamic pitch dims."""
    valid_pts, _ = filter_valid_positions(positions, valid_mask)
    if len(valid_pts) == 0:
        return 0.0
    x_bins = np.linspace(0.0, float(pitch_length), grid_nx + 1)
    y_bins = np.linspace(0.0, float(pitch_width), grid_ny + 1)
    hist, _, _ = np.histogram2d(valid_pts[:, 0], valid_pts[:, 1], bins=[x_bins, y_bins])
    probs = hist.flatten() / float(len(valid_pts))
    probs = probs[probs > 0]
    return float(-np.sum(probs * np.log2(probs)))


def compute_voronoi_dominance(
    attacking_positions: np.ndarray,
    defending_positions: np.ndarray,
    att_valid: Optional[np.ndarray] = None,
    def_valid: Optional[np.ndarray] = None,
) -> Optional[Voronoi]:
    """Computes 2D Voronoi partition over valid agents (returns None if < 4 total valid points)."""
    att_p, _ = filter_valid_positions(attacking_positions, att_valid)
    def_p, _ = filter_valid_positions(defending_positions, def_valid)
    if len(att_p) + len(def_p) < 4:
        return None
    all_positions = np.vstack([att_p, def_p])
    return Voronoi(all_positions)
