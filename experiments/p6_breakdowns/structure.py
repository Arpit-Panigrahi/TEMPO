"""Defending-team structure at one tracking row (feature set D and parts of B).

Every function reads one row, except ``displacement`` which reads the rows in
[t(row) - ROLLING_S, t(row)] of the same period. No later row and no event field is read.

Coordinates are the attacking team's: the defending team defends the goal at x = L.
Outfield defenders exclude the goalkeeper, taken at each row as the tracked defender with the
largest attacking-coordinate x (P5's rule, ``experiments.p5_pressing.pressure``). The back line
is the BACKLINE_K outfield defenders with the largest attacking x.
"""
from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np

from experiments.p5_pressing.pressure import hull_area

BACKLINE_K = 4
MIN_OUTFIELD = 6
ROLLING_S = 10.0
ROLLING_MIN_COVER = 0.5
STATIC = ('backline_max_gap_m', 'backline_depth_m', 'def_hull_m2', 'def_length_m', 'def_width_m',
          'n_def_displaced')


def to_att(xy: np.ndarray, direction: str, pitch) -> np.ndarray:
    """(k, 2) positions in the attacking team's coordinates."""
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    if direction == 'left_to_right':
        return xy.copy()
    if direction == 'right_to_left':
        return np.column_stack([pitch[0] - xy[:, 0], pitch[1] - xy[:, 1]])
    raise ValueError(f'unknown attacking direction {direction!r}')


def defenders(trk, idx: int, defending_team: str) -> List[int]:
    """Columns of the defending team tracked (finite) at row idx, roster order."""
    return [j for j, tm in enumerate(trk.player_team) if tm == defending_team and trk.valid[idx, j]
            and np.all(np.isfinite(trk.xy[idx, j]))]


def outfield(trk, idx: int, defending_team: str, direction: str) -> List[int]:
    """Tracked defending outfield players at row idx (goalkeeper rule above); [] if < 2 tracked."""
    cols = defenders(trk, idx, defending_team)
    if len(cols) < 2:
        return []
    xa = to_att(trk.xy[idx, cols], direction, trk.pitch)[:, 0]
    gk = cols[int(np.argmax(xa))]
    return [j for j in cols if j != gk]


def displacement(trk, idx: int, cols: List[int]) -> np.ndarray:
    """Distance of each column at row idx from its mean position over [t - 10 s, t] (same period).

    NaN for a player tracked on fewer than half of the rows in that window.
    """
    per = trk.period[idx]
    lo = int(np.searchsorted(trk.t[:idx + 1], trk.t[idx] - ROLLING_S - 1e-9, side='left'))
    rows = np.arange(lo, idx + 1)
    rows = rows[trk.period[rows] == per]
    out = np.full(len(cols), np.nan)
    for k, j in enumerate(cols):
        ok = trk.valid[rows, j] & np.all(np.isfinite(trk.xy[rows, j]), axis=1)
        if ok.sum() < ROLLING_MIN_COVER * len(rows):
            continue
        mean = trk.xy[rows[ok], j].astype(float).mean(axis=0)
        out[k] = float(np.linalg.norm(trk.xy[idx, j].astype(float) - mean))
    return out


def structure_at(trk, idx: int, defending_team: str, direction: str,
                 displaced_m: float) -> Optional[Dict[str, float]]:
    """The six static D features at row idx, or None if fewer than MIN_OUTFIELD outfield defenders."""
    cols = outfield(trk, idx, defending_team, direction)
    if len(cols) < MIN_OUTFIELD:
        return None
    p = to_att(trk.xy[idx, cols], direction, trk.pitch)
    back = p[np.argsort(-p[:, 0], kind='stable')[:BACKLINE_K]]
    ys = np.sort(back[:, 1])
    disp = displacement(trk, idx, cols)
    return {'backline_max_gap_m': float(np.diff(ys).max()),
            'backline_depth_m': float(back[:, 0].max() - back[:, 0].min()),
            'def_hull_m2': hull_area(p),
            'def_length_m': float(p[:, 0].max() - p[:, 0].min()),
            'def_width_m': float(p[:, 1].max() - p[:, 1].min()),
            'n_def_displaced': float(np.nansum(disp > displaced_m))}


def line_and_goalside(trk, idx: int, defending_team: str, direction: str, ball_x_att: float) -> Dict[str, float]:
    """B: defensive-line height (distance of the deepest outfield defender from its goal line) and
    the number of outfield defenders goal-side of the ball (attacking x greater than the ball's)."""
    cols = outfield(trk, idx, defending_team, direction)
    p = to_att(trk.xy[idx, cols], direction, trk.pitch)
    return {'def_line_height_m': float(trk.pitch[0] - p[:, 0].max()),
            'n_def_goalside': float((p[:, 0] > ball_x_att).sum())}
