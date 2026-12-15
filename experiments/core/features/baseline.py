"""Block B: ball / holder baseline plus pitch control (P6's ``features.baseline``), rows <= t only.

| feature | definition |
| --- | --- |
| ``ball_x_att_m`` | ball x (attacking coordinates) |
| ``ball_y_dev_m`` | \\|ball y - W/2\\| |
| ``ball_goal_dist_m``, ``ball_goal_angle_rad`` | distance to the goal centre; absolute angle of the ball-goal line to the long axis |
| ``ball_speed_mps``, ``holder_speed_mps`` | 0.2 s backward-difference speeds (0 where invalid) |
| ``pc_box_share``, ``pc_z14_share`` | attacking-team pitch control averaged over a 2 m grid on the opponent's box / zone 14 |
| ``n_def_goalside`` | outfield defenders with attacking x greater than the ball's |
| ``def_line_height_m`` | L - the largest attacking x of the outfield defenders |
| ``nearest_def_m``, ``nearest_def_closing_mps`` | holder's nearest defender and its closing speed (P5 ``pressure_at``) |

Pitch control is the repository's fastest-arrival logistic model (``src/tempo/analytics/pitch_control``)
on the one-row snapshot. ``baseline`` returns None if pitch control is unavailable.
``holder_ball_m`` (holder-ball distance, NaN if the ball is untracked) is a descriptive extra.
"""
from __future__ import annotations

import math
from typing import Dict, Optional

import numpy as np

from experiments.p5_pressing import pressure as Pr

from ..moments import BOX_DEPTH_M, BOX_HALF_WIDTH_M
from ..tracking import snapshot, to_attacking
from experiments.p3b_moments.features import pitch_control_at
from . import structure as St

GRID_STEP_M = 2.0
B_FEATURES = ('ball_x_att_m', 'ball_y_dev_m', 'ball_goal_dist_m', 'ball_goal_angle_rad', 'ball_speed_mps',
              'holder_speed_mps', 'pc_box_share', 'pc_z14_share', 'n_def_goalside', 'def_line_height_m',
              'nearest_def_m', 'nearest_def_closing_mps')


def zone_points(x0: float, x1: float, y0: float, y1: float) -> np.ndarray:
    """Cell centres of a GRID_STEP_M grid covering [x0, x1] x [y0, y1] (attacking coordinates)."""
    nx = max(1, int(round((x1 - x0) / GRID_STEP_M)))
    ny = max(1, int(round((y1 - y0) / GRID_STEP_M)))
    xs = x0 + (np.arange(nx) + 0.5) * (x1 - x0) / nx
    ys = y0 + (np.arange(ny) + 0.5) * (y1 - y0) / ny
    return np.array([(x, y) for x in xs for y in ys], dtype=float)


def zones(pitch) -> Dict[str, np.ndarray]:
    """Opponent penalty box and zone 14 (central cell in front of the box), attacking coordinates."""
    L, W = pitch
    return {'box': zone_points(L - BOX_DEPTH_M, L, W / 2 - BOX_HALF_WIDTH_M, W / 2 + BOX_HALF_WIDTH_M),
            'z14': zone_points(2 * L / 3, 5 * L / 6, W / 3, 2 * W / 3)}


def baseline(trk, m) -> Optional[Dict[str, float]]:
    snap = snapshot(trk, m.idx)
    L, W = trk.pitch
    bx, by = to_attacking(snap.xy[0, -1], m.direction, trk.pitch)
    dx, dy = L - bx, W / 2 - by
    out = {'ball_x_att_m': bx, 'ball_y_dev_m': abs(by - W / 2), 'ball_goal_dist_m': math.hypot(dx, dy),
           'ball_goal_angle_rad': abs(math.atan2(dy, dx)),
           'ball_speed_mps': float(np.hypot(*snap.vel[0, -1])) if snap.vel_valid[0, -1] else 0.0,
           'holder_speed_mps': (float(np.hypot(*snap.vel[0, m.holder_col]))
                                if snap.vel_valid[0, m.holder_col] else 0.0)}
    for name, pts in zones(trk.pitch).items():
        p = pitch_control_at(snap, m.team, St.to_att(pts, m.direction, trk.pitch))
        if p is None:
            return None
        out[f'pc_{name}_share'] = float(np.mean(p))
    out.update(St.line_and_goalside(trk, m.idx, m.defending, m.direction, bx))
    p = Pr.pressure_at(snap, m.holder_id)
    out['nearest_def_m'] = p['nearest_def_m']
    out['nearest_def_closing_mps'] = p['nearest_def_closing_mps']
    return out


def holder_ball_m(trk, m) -> float:
    if not trk.valid[m.idx, -1]:
        return float('nan')
    return float(np.linalg.norm(trk.xy[m.idx, -1].astype(float) - trk.xy[m.idx, m.holder_col].astype(float)))
