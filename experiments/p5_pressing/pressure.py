"""Pressure kinematics (feature set P) from one-row snapshots at or before t*.

Closing speed of defender j on carrier c: (v_j - v_c) . u_j, with u_j the unit vector from j to
c, i.e. the rate at which their distance shrinks (positive = closing). Velocities are the
snapshot's backward differences (zero where invalid, as in P3b). The defensive hull drops the
goalkeeper, taken as the defender with the largest attacking-coordinate x at that row.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np

from experiments.p3b_moments import features as Fe

NEAR_M = (5.0, 10.0)
P_FEATURES = ('nearest_def_m', 'nearest_def_closing_mps', 'opp_within_5m', 'opp_within_10m',
              'closing_5m_mean_mps', 'closing_10m_mean_mps', 'def_hull_m2', 'def_hull_d1s_m2',
              'carrier_speed_mps')


def _defenders(snap, carrier_id: str) -> List[int]:
    team = snap.player_team[snap.column(carrier_id)]
    return [j for j in range(len(snap.player_ids)) if snap.player_team[j] != team and snap.valid[0, j]
            and np.all(np.isfinite(snap.xy[0, j]))]


def distances_and_closing(snap, carrier_id: str) -> Tuple[np.ndarray, np.ndarray]:
    """(distance, closing speed) of every tracked defender to the carrier at the snapshot row."""
    c = snap.column(carrier_id)
    opp = _defenders(snap, carrier_id)
    if not opp:
        return np.zeros(0), np.zeros(0)
    pc = snap.xy[0, c].astype(float)
    vc = snap.vel[0, c].astype(float)
    pd = snap.xy[0, opp].astype(float)
    vd = snap.vel[0, opp].astype(float)
    r = pc[None] - pd
    d = np.linalg.norm(r, axis=1)
    u = np.where(d[:, None] > 0, r / np.where(d[:, None] > 0, d[:, None], 1.0), 0.0)
    closing = ((vd - vc[None]) * u).sum(axis=1)
    return d, closing


def hull_area(points: np.ndarray) -> float:
    """Convex-hull area (Andrew's monotone chain + shoelace); 0 for fewer than 3 points."""
    pts = sorted(set(map(tuple, np.asarray(points, dtype=float).tolist())))
    if len(pts) < 3:
        return 0.0

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    h = lower[:-1] + upper[:-1]
    x = np.array([p[0] for p in h])
    y = np.array([p[1] for p in h])
    return float(0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def defensive_hull(snap, carrier_id: str, direction: str) -> Optional[float]:
    """Hull area of the defending outfield players (goalkeeper rule above); None if < 3 of them."""
    opp = _defenders(snap, carrier_id)
    if len(opp) < 4:
        return None
    xs = [Fe.to_attacking(snap.xy[0, j], direction, snap.pitch)[0] for j in opp]
    gk = opp[int(np.argmax(xs))]
    pts = snap.xy[0, [j for j in opp if j != gk]].astype(float)
    return hull_area(pts)


def pressure_at(snap, carrier_id: str) -> Dict[str, float]:
    """Carrier-centred pressure at the snapshot row (no hull)."""
    d, cl = distances_and_closing(snap, carrier_id)
    out = {'nearest_def_m': float(d.min()) if len(d) else float('nan'),
           'nearest_def_closing_mps': float(cl[np.argmin(d)]) if len(d) else 0.0}
    for r in NEAR_M:
        sel = d <= r
        out[f'opp_within_{int(r)}m'] = float(sel.sum())
        out[f'closing_{int(r)}m_mean_mps'] = float(cl[sel].mean()) if sel.any() else 0.0
    return out


def pressure_features(trk, tstar_idx: int, m1_idx: int, carrier_id: str, direction: str) -> Dict[str, float]:
    """Feature set P at t* (reads rows <= t* only: the t* and t* - 1 s snapshots)."""
    snap = Fe.snapshot(trk, tstar_idx)
    snap1 = Fe.snapshot(trk, m1_idx)
    out = pressure_at(snap, carrier_id)
    h0 = defensive_hull(snap, carrier_id, direction)
    h1 = defensive_hull(snap1, carrier_id, direction)
    out['def_hull_m2'] = float('nan') if h0 is None else h0
    out['def_hull_d1s_m2'] = float('nan') if h0 is None or h1 is None else h0 - h1
    c = snap.column(carrier_id)
    out['carrier_speed_mps'] = float(np.hypot(*snap.vel[0, c])) if snap.vel_valid[0, c] else 0.0
    return out


def mechanism_pressure(trk, m1_idx: int, carrier_id: str) -> Dict[str, float]:
    """Pressure at t* - 1 s for the mechanism analysis."""
    p = pressure_at(Fe.snapshot(trk, m1_idx), carrier_id)
    return {'opp_within_5m_m1': p['opp_within_5m'], 'closing_5m_mean_m1': p['closing_5m_mean_mps']}


def carrier_not_nearest_ball(trk, idx: int, carrier_id: str) -> Optional[bool]:
    """Descriptive: is another tracked teammate nearer the ball than the t* carrier at row idx?"""
    snap = Fe.snapshot(trk, idx)
    if not snap.valid[0, -1] or not np.all(np.isfinite(snap.xy[0, -1])):
        return None
    ball = snap.xy[0, -1].astype(float)
    c = snap.column(carrier_id)
    dc = float(np.linalg.norm(snap.xy[0, c].astype(float) - ball))
    mates = Fe.teammates(snap, carrier_id)
    return any(float(np.linalg.norm(snap.xy[0, snap.column(p)].astype(float) - ball)) < dc for p in mates)
