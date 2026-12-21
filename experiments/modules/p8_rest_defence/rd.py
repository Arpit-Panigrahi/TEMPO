"""Block RD: the in-possession team's rest defence (results/p8_plan.md, "RD"), rows <= t only.

Coordinates are the in-possession team A's attacking coordinates (A attacks x = L; its own goal is
at x = 0). At a row r:

* **A outfield:** A players tracked (finite) at r minus A's goalkeeper, the tracked A player with
  the smallest attacking x (the mirror of P5's rule).
* **Rest players:** A outfield minus the ball carrier, the holder committed at r if that is an A
  player (``states[r]``, core causal possession, rows <= r); nobody is removed otherwise.
* **B outfield:** core ``structure.outfield`` for the opponent (goalkeeper = largest attacking x).
* **opp1, opp2:** the B outfield players with the smallest attacking x.
* **Rear block:** the K rest players with the smallest attacking x (K = 4, frozen).
* **Ball:** the ball at r; if the ball is untracked at r (a lag row during a dead ball), the last
  tracked ball position at or before r in the same period (a pre-analysis clarification of the plan,
  causal by construction). If there is none, ``rd_n_behind`` at that row is NaN and its delta is 0.

| feature | definition |
| --- | --- |
| ``rd_n_behind`` | rest players with x < ball x |
| ``rd_line_height_m`` | mean x of the rear block |
| ``rd_width_m`` | max - min y of the rear block |
| ``rd_hull_m2`` | convex-hull area of the rear block |
| ``rd_space_behind_m`` | smallest x of the rest players (space between A's last line and its goal line) |
| ``rd_opp1_gap_m`` | x(opp1) - smallest x of the rest players |
| ``rd_2v1_margin`` | (rest players with x < x(opp1)) - 2 |
| ``rd_3v2_margin`` | (rest players with x < x(opp2)) - 3 |
| ``<f>_d<k>s`` | f(t) - f(t - k s) for f in ``DELTA_OF`` |

Outcome-free and event-free: nothing here imports outcome code or reads a row after the row asked for.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from experiments.core.features import structure as Db
from experiments.core.moments import other
from experiments.p5_pressing.pressure import hull_area

STATIC = ('rd_n_behind', 'rd_line_height_m', 'rd_width_m', 'rd_hull_m2', 'rd_space_behind_m',
          'rd_opp1_gap_m', 'rd_2v1_margin', 'rd_3v2_margin')
DELTA_OF = ('rd_n_behind', 'rd_space_behind_m', 'rd_hull_m2')


def rd_features(lags_s: Sequence[float] = (1.0, 2.0)) -> Tuple[str, ...]:
    return STATIC + tuple(f'{f}_d{k:g}s' for f in DELTA_OF for k in lags_s)


def a_outfield(trk, row: int, team: str, direction: str) -> List[int]:
    """Tracked outfield columns of ``team`` at ``row`` (goalkeeper = smallest attacking x); [] if < 2."""
    cols = Db.defenders(trk, row, team)
    if len(cols) < 2:
        return []
    xa = Db.to_att(trk.xy[row, cols], direction, trk.pitch)[:, 0]
    gk = cols[int(np.argmin(xa))]
    return [j for j in cols if j != gk]


def carrier_at(trk, states: np.ndarray, row: int, team: str) -> Optional[int]:
    s = int(states[row])
    return s if s >= 0 and trk.player_team[s] == team else None


def ball_x_at(trk, row: int, direction: str) -> float:
    """Ball attacking x at ``row``, else the last tracked ball at or before it (same period), else NaN."""
    per = trk.period[row]
    r = row
    while r >= 0 and trk.period[r] == per:
        b = trk.xy[r, -1]
        if trk.valid[r, -1] and np.all(np.isfinite(b)):
            return float(Db.to_att(b, direction, trk.pitch)[0, 0])
        r -= 1
    return float('nan')


def rd_at(trk, row: int, team: str, direction: str, carrier: Optional[int], k: int) -> Optional[Dict[str, float]]:
    """The eight static RD features at ``row`` (None if fewer than k rest players or 2 B outfield)."""
    rest = [j for j in a_outfield(trk, row, team, direction) if j != carrier]
    opp = Db.outfield(trk, row, other(team), direction)
    if len(rest) < k or len(opp) < 2:
        return None
    p = Db.to_att(trk.xy[row, rest], direction, trk.pitch)
    q = Db.to_att(trk.xy[row, opp], direction, trk.pitch)
    block = p[np.argsort(p[:, 0], kind='stable')[:k]]
    ox = np.sort(q[:, 0])
    bx = ball_x_at(trk, row, direction)
    last = float(p[:, 0].min())
    return {'rd_n_behind': float((p[:, 0] < bx).sum()) if np.isfinite(bx) else float('nan'),
            'rd_line_height_m': float(block[:, 0].mean()),
            'rd_width_m': float(block[:, 1].max() - block[:, 1].min()),
            'rd_hull_m2': float(hull_area(block)),
            'rd_space_behind_m': last,
            'rd_opp1_gap_m': float(ox[0]) - last,
            'rd_2v1_margin': float((p[:, 0] < ox[0]).sum()) - 2.0,
            'rd_3v2_margin': float((p[:, 0] < ox[1]).sum()) - 3.0}


def _delta(a: float, b: float) -> float:
    return a - b if np.isfinite(a) and np.isfinite(b) else 0.0


def rest_defence(trk, m, states: np.ndarray, k: int) -> Optional[Dict[str, float]]:
    """Block RD for moment ``m``: static at t and the deltas to each lag row."""
    s = rd_at(trk, m.idx, m.team, m.direction, carrier_at(trk, states, m.idx, m.team), k)
    if s is None:
        return None
    out = dict(s)
    lagged = {}
    for lag_s, row in m.lags:
        r = rd_at(trk, row, m.team, m.direction, carrier_at(trk, states, row, m.team), k)
        if r is None:
            return None
        lagged[lag_s] = r
    for f in DELTA_OF:
        for lag_s, _ in m.lags:
            out[f'{f}_d{lag_s:g}s'] = _delta(s[f], lagged[lag_s][f])
    return out


def rd_check(min_outfield: int):
    """Eligibility check 'rest_defence_unavailable': >= min_outfield tracked A outfield at t and every lag."""
    def check(c) -> bool:
        rows = (c.idx,) + tuple(r for _, r in c.lag_rows)
        return all(len(a_outfield(c.trk, r, c.team, c.direction)) >= min_outfield for r in rows)
    return check
