"""Block D: defensive structure at one row and its deterioration (P6's ``structure.py`` + ``defensive``).

Coordinates are the attacking team's (the defending team defends the goal at x = L). Outfield
defenders exclude the goalkeeper, taken at each row as the tracked defender with the largest
attacking x (P5's rule). The back line is the 4 outfield defenders with the largest attacking x.

Outputs (``d_features(lags_s)``; P6: lags 1 s and 2 s -> 18 features):

| feature | definition |
| --- | --- |
| ``backline_max_gap_m`` | largest lateral gap between y-adjacent back-line players |
| ``backline_depth_m`` | max - min attacking x within the back line |
| ``def_hull_m2`` | convex-hull area of the outfield defenders |
| ``def_length_m`` / ``def_width_m`` | max - min attacking x / y of the outfield defenders |
| ``n_def_displaced`` | outfield defenders > X m from their own mean position over [t - 10 s, t] |
| ``<f>_d<k>s`` | f(t) - f(t - k s), each computed for the defending team at that row |

Every function reads one row, except ``displacement`` (rows in [t - 10 s, t], same period).
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from experiments.p5_pressing.pressure import hull_area

BACKLINE_K = 4
MIN_OUTFIELD = 6
ROLLING_S = 10.0
ROLLING_MIN_COVER = 0.5
STATIC = ('backline_max_gap_m', 'backline_depth_m', 'def_hull_m2', 'def_length_m', 'def_width_m',
          'n_def_displaced')


def d_features(lags_s: Sequence[float] = (1.0, 2.0)) -> Tuple[str, ...]:
    return STATIC + tuple(f'{f}_d{k:g}s' for f in STATIC for k in lags_s)


def to_att(xy: np.ndarray, direction: str, pitch) -> np.ndarray:
    """(k, 2) positions in the attacking team's coordinates (the flip is its own inverse)."""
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
    """(Used by B) line height (L - deepest outfield defender x) and outfield defenders goal-side of the ball."""
    cols = outfield(trk, idx, defending_team, direction)
    p = to_att(trk.xy[idx, cols], direction, trk.pitch)
    return {'def_line_height_m': float(trk.pitch[0] - p[:, 0].max()),
            'n_def_goalside': float((p[:, 0] > ball_x_att).sum())}


def defensive(trk, m, displaced_m: float) -> Dict[str, float]:
    """Block D for moment ``m``: static at t, and the deltas to each of the moment's lag rows."""
    s = {'t': structure_at(trk, m.idx, m.defending, m.direction, displaced_m)}
    for lag_s, row in m.lags:
        s[lag_s] = structure_at(trk, row, m.defending, m.direction, displaced_m)
    out = dict(s['t'])
    for f in STATIC:
        for lag_s, _ in m.lags:
            out[f'{f}_d{lag_s:g}s'] = s['t'][f] - s[lag_s][f]
    return out


def structure_check(displaced_m: float):
    """Eligibility check 'structure_unavailable': >= 6 tracked defending outfield players at t and every lag."""
    def check(c) -> bool:
        rows = (c.idx,) + tuple(r for _, r in c.lag_rows)
        return all(structure_at(c.trk, k, c.defending, c.direction, displaced_m) is not None for k in rows)
    return check
