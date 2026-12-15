"""P6 feature sets B, D and R, all from tracking rows at or before t (results/p6_plan.md, "Features").

* B (baseline) and the static D features read row t (and, for velocities and the rolling mean,
  earlier rows of the same period).
* The D deltas read rows t - 1 s and t - 2 s.
* R option sets are P3b's ``optionrun.option_set`` on the one-row snapshot of row t, t - 1 s and
  t - 2 s, each anchored on the ball holder committed at THAT row (``possession``), frozen P3b
  RTON settings. A lag without an attacking-team holder has no option set: its counts are not
  defined, its deltas are 0 and its availability flag is 0.

No function here reads an event field or a row after t.
"""
from __future__ import annotations

import math
from typing import Dict, Mapping, Optional

import numpy as np

from experiments.p3b_moments import features as Fe
from experiments.p3b_moments import optionrun as O3
from experiments.p5_pressing import pressure as Pr

from . import structure as St
from .moments import BOX_DEPTH_M, BOX_HALF_WIDTH_M, Moment

GOAL_HALF_WIDTH_M = 3.66
GRID_STEP_M = 2.0
B_FEATURES = ('ball_x_att_m', 'ball_y_dev_m', 'ball_goal_dist_m', 'ball_goal_angle_rad', 'ball_speed_mps',
              'holder_speed_mps', 'pc_box_share', 'pc_z14_share', 'n_def_goalside', 'def_line_height_m',
              'nearest_def_m', 'nearest_def_closing_mps')
D_STATIC = St.STATIC
D_DELTA = tuple(f'{f}_d{k}s' for f in St.STATIC for k in (1, 2))
D_FEATURES = D_STATIC + D_DELTA
R_STATIC = ('n_safe', 'n_risky', 'n_closed', 'n_safe_fwd')
R_DELTA = tuple(f'{f}_d{k}s' for f in R_STATIC for k in (1, 2)) + ('r_avail_1s', 'r_avail_2s')
R_FEATURES = R_STATIC + R_DELTA
LAG_ROWS = (('t', 'idx'), ('m1', 'm1'), ('m2', 'm2'))


# ------------------------------------------------------------------------------------- B ---

def zone_points(x0: float, x1: float, y0: float, y1: float) -> np.ndarray:
    """Cell centres of a GRID_STEP_M grid covering [x0, x1] x [y0, y1] (attacking coordinates)."""
    nx = max(1, int(round((x1 - x0) / GRID_STEP_M)))
    ny = max(1, int(round((y1 - y0) / GRID_STEP_M)))
    xs = x0 + (np.arange(nx) + 0.5) * (x1 - x0) / nx
    ys = y0 + (np.arange(ny) + 0.5) * (y1 - y0) / ny
    return np.array([(x, y) for x in xs for y in ys], dtype=float)


def zones(pitch) -> Dict[str, np.ndarray]:
    """Opponent penalty box and zone 14 (central 6x3 cell in front of the box), attacking coords."""
    L, W = pitch
    return {'box': zone_points(L - BOX_DEPTH_M, L, W / 2 - BOX_HALF_WIDTH_M, W / 2 + BOX_HALF_WIDTH_M),
            'z14': zone_points(2 * L / 3, 5 * L / 6, W / 3, 2 * W / 3)}


def from_att(points: np.ndarray, direction: str, pitch) -> np.ndarray:
    return St.to_att(points, direction, pitch)   # the flip is its own inverse


def baseline(trk, m: Moment) -> Optional[Dict[str, float]]:
    snap = Fe.snapshot(trk, m.idx)
    L, W = trk.pitch
    bx, by = Fe.to_attacking(snap.xy[0, -1], m.direction, trk.pitch)
    dx, dy = L - bx, W / 2 - by
    out = {'ball_x_att_m': bx, 'ball_y_dev_m': abs(by - W / 2), 'ball_goal_dist_m': math.hypot(dx, dy),
           'ball_goal_angle_rad': abs(math.atan2(dy, dx)),
           'ball_speed_mps': float(np.hypot(*snap.vel[0, -1])) if snap.vel_valid[0, -1] else 0.0,
           'holder_speed_mps': (float(np.hypot(*snap.vel[0, m.holder_col]))
                                if snap.vel_valid[0, m.holder_col] else 0.0)}
    for name, pts in zones(trk.pitch).items():
        p = Fe.pitch_control_at(snap, m.team, from_att(pts, m.direction, trk.pitch))
        if p is None:
            return None
        out[f'pc_{name}_share'] = float(np.mean(p))
    out.update(St.line_and_goalside(trk, m.idx, m.defending, m.direction, bx))
    p = Pr.pressure_at(snap, m.holder_id)
    out['nearest_def_m'] = p['nearest_def_m']
    out['nearest_def_closing_mps'] = p['nearest_def_closing_mps']
    return out


# ------------------------------------------------------------------------------------- D ---

def defensive(trk, m: Moment, displaced_m: float) -> Dict[str, float]:
    s = {lag: St.structure_at(trk, getattr(m, attr), m.defending, m.direction, displaced_m)
         for lag, attr in LAG_ROWS}
    out = dict(s['t'])
    for f in St.STATIC:
        out[f'{f}_d1s'] = s['t'][f] - s['m1'][f]
        out[f'{f}_d2s'] = s['t'][f] - s['m2'][f]
    return out


# ------------------------------------------------------------------------------------- R ---

def lag_holders(trk, m: Moment, states: np.ndarray) -> Dict[str, Optional[str]]:
    """Holder id committed at t, t - 1 s and t - 2 s if it is an attacking-team player, else None."""
    out = {}
    for lag, attr in LAG_ROWS:
        s = int(states[getattr(m, attr)])
        out[lag] = trk.player_ids[s] if s >= 0 and trk.player_team[s] == m.team else None
    return out


def option_task(trk, m: Moment, states: np.ndarray):
    """[(lag, row, holder_id)] option-set evaluations needed for this moment."""
    h = lag_holders(trk, m, states)
    return [(lag, int(getattr(m, attr)), h[lag]) for lag, attr in LAG_ROWS if h[lag] is not None]


def option_set_at(trk, row: int, holder_id: str, st) -> Dict[str, Dict[str, object]]:
    return O3.option_set(Fe.snapshot(trk, row), holder_id, st)


def counts(trk, row: int, holder_id: str, direction: str, options: Mapping[str, Mapping[str, object]]) -> Dict[str, float]:
    """safe / risky / closed / forward-safe counts with P3b's rule (unknown, too-close not counted)."""
    snap = Fe.snapshot(trk, row)
    c = Fe.option_counts({k: o['label'] for k, o in options.items()}, Fe.forward_mates(snap, holder_id, direction))
    return {'n_safe': c['n_robust'], 'n_risky': c['n_fragile'], 'n_closed': c['n_closed'],
            'n_safe_fwd': c['n_robust_fwd']}


def rton(trk, m: Moment, records: Mapping[str, Mapping[str, object]]) -> Dict[str, float]:
    """R from option-set records {lag: {'row', 'holder', 'options'}}; t must be present."""
    c = {lag: counts(trk, r['row'], r['holder'], m.direction, r['options']) for lag, r in records.items()}
    out = dict(c['t'])
    for k, lag in ((1, 'm1'), (2, 'm2')):
        avail = lag in c
        out[f'r_avail_{k}s'] = float(avail)
        for f in R_STATIC:
            out[f'{f}_d{k}s'] = c['t'][f] - c[lag][f] if avail else 0.0
    return out


def holder_ball_m(trk, m: Moment) -> float:
    if not trk.valid[m.idx, -1]:
        return float('nan')
    return float(np.linalg.norm(trk.xy[m.idx, -1].astype(float) - trk.xy[m.idx, m.holder_col].astype(float)))
