"""P6 moments: a fixed 1 s grid of in-play tracking, causal possession at t, outcome-blind sample.

Nothing here reads an event field. Eligibility at grid row i reads rows <= i only (possession is
committed causally, the structure windows look back at most 12 s). The stratified sample is drawn
from the eligible moments of a whole match before any outcome exists (results/p6_plan.md).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from experiments.p3b_moments import features as Fe

from . import possession as Po
from . import structure as St

SEED = 20261215
GRID_S = 1.0
GRID_TOL_S = 0.1
LAGS_S = (1.0, 2.0)
MIN_PLAYERS_FOR_DIRECTION = 7
DIRECTION_ROWS = 250
BOX_DEPTH_M, BOX_HALF_WIDTH_M = 16.5, 20.16
THIRDS = ('defensive', 'middle', 'attacking')
ELIGIBILITY_ORDER = ('contested', 'loose', 'unknown', 'ball_in_box', 'direction_unknown', 'lag_row_missing',
                     'no_teammates', 'structure_unavailable')


@dataclass(frozen=True)
class Moment:
    match_id: str
    idx: int              # tracking row of t
    m1: int               # row of t - 1 s
    m2: int               # row of t - 2 s
    period: int
    t: float
    holder_col: int
    holder_id: str
    team: str             # attacking team (the holder's)
    defending: str
    direction: str        # attacking direction of the attacking team in this period
    third: str            # pitch third of the ball at t, attacking coordinates

    def key(self) -> str:
        return f'{self.match_id}|{self.idx}'


def other(team: str) -> str:
    return 'away' if team == 'home' else 'home'


def team_directions(trk) -> Dict[Tuple[int, str], str]:
    """(period, team) -> attacking direction from the team centroids on the first period rows.

    Uses the first row among the first DIRECTION_ROWS rows of the period with at least 7 tracked
    players per team (the P2 centroid rule, ``v2.data.passes``), i.e. rows at the period start only.
    """
    teams = np.asarray(trk.player_team)
    home, away = teams == 'home', teams == 'away'
    out = {}
    for p in sorted(set(int(x) for x in trk.period)):
        for i in np.flatnonzero(trk.period == p)[:DIRECTION_ROWS]:
            v = trk.valid[i, :-1]
            if (v & home).sum() >= MIN_PLAYERS_FOR_DIRECTION and (v & away).sum() >= MIN_PLAYERS_FOR_DIRECTION:
                hx = float(trk.xy[i, :-1][v & home, 0].mean())
                ax = float(trk.xy[i, :-1][v & away, 0].mean())
                if hx != ax:
                    d = 'left_to_right' if hx < ax else 'right_to_left'
                    out[(p, 'home')] = d
                    out[(p, 'away')] = 'right_to_left' if d == 'left_to_right' else 'left_to_right'
                break
    return out


def grid_rows(trk, in_play: np.ndarray) -> List[int]:
    """Rows of the 1 s grid (per period, from its first row) that are in play.

    Grid time g maps to the last row with t <= g; it is used only if that row is within 0.1 s of g.
    """
    out = []
    for p in sorted(set(int(x) for x in trk.period)):
        rows = np.flatnonzero(trk.period == p)
        tt = trk.t[rows]
        for g in np.arange(tt[0], tt[-1] + 1e-9, GRID_S):
            k = int(np.searchsorted(tt, g + 1e-9, side='right')) - 1
            if k >= 0 and g - tt[k] <= GRID_TOL_S and in_play[rows[k]]:
                out.append(int(rows[k]))
    return sorted(set(out))


def earlier_row(trk, idx: int, lag_s: float) -> Optional[int]:
    """Row of idx's period, at or before idx, nearest to t(idx) - lag_s; None if > 0.1 s away."""
    per = trk.period[idx]
    lo = max(0, idx - int(lag_s * 60) - 10)
    cand = np.arange(lo, idx + 1)
    cand = cand[trk.period[cand] == per]
    target = float(trk.t[idx]) - lag_s
    j = int(cand[np.argmin(np.abs(trk.t[cand] - target))])
    return j if abs(float(trk.t[j]) - target) <= GRID_TOL_S else None


def ball_att(trk, idx: int, direction: str) -> Tuple[float, float]:
    return Fe.to_attacking(trk.xy[idx, -1], direction, trk.pitch)


def in_opp_box(x_att: float, y_att: float, pitch) -> bool:
    L, W = pitch
    return x_att >= L - BOX_DEPTH_M and abs(y_att - W / 2) <= BOX_HALF_WIDTH_M


def third_of(x_att: float, pitch) -> str:
    L = pitch[0]
    return THIRDS[0] if x_att < L / 3 else (THIRDS[1] if x_att < 2 * L / 3 else THIRDS[2])


def classify(trk, idx: int, states: np.ndarray, dirs: Mapping, displaced_m: float) -> Tuple[Optional[Moment], str]:
    """(Moment, 'ok') or (None, first failing check in ELIGIBILITY_ORDER). Reads rows <= idx."""
    s = int(states[idx])
    if s < 0:
        return None, {Po.CONTESTED: 'contested', Po.LOOSE: 'loose'}.get(s, 'unknown')
    team = trk.player_team[s]
    per = int(trk.period[idx])
    direction = dirs.get((per, team))
    bx, by = (np.nan, np.nan) if direction is None else ball_att(trk, idx, direction)
    if direction is not None and in_opp_box(bx, by, trk.pitch):
        return None, 'ball_in_box'
    if direction is None:
        return None, 'direction_unknown'
    lags = [earlier_row(trk, idx, lag) for lag in LAGS_S]
    if any(k is None for k in lags):
        return None, 'lag_row_missing'
    snap = Fe.snapshot(trk, idx)
    if not Fe.teammates(snap, trk.player_ids[s]):
        return None, 'no_teammates'
    for k in (idx, *lags):
        if St.structure_at(trk, k, other(team), direction, displaced_m) is None:
            return None, 'structure_unavailable'
    return Moment(match_id=trk.match_id, idx=int(idx), m1=int(lags[0]), m2=int(lags[1]), period=per,
                  t=float(trk.t[idx]), holder_col=s, holder_id=trk.player_ids[s], team=team,
                  defending=other(team), direction=direction, third=third_of(bx, trk.pitch)), 'ok'


def eligible(trk, in_play: np.ndarray, states: np.ndarray, displaced_m: float) -> Dict[str, object]:
    """Grid moments, eligibility counts and the eligible moments of one match (outcome-blind)."""
    dirs = team_directions(trk)
    grid = grid_rows(trk, in_play)
    keep, excl = [], {}
    for i in grid:
        m, reason = classify(trk, i, states, dirs, displaced_m)
        if m is None:
            excl[reason] = excl.get(reason, 0) + 1
        else:
            keep.append(m)
    return {'grid': len(grid), 'eligible': keep, 'exclusions': excl, 'directions': {f'{p}|{t}': d for (p, t), d in dirs.items()}}


def allocation(sizes: Mapping[str, int], total: int) -> Dict[str, int]:
    """Proportional allocation of ``total`` over strata (largest remainder; ties in THIRDS order)."""
    n = sum(sizes.values())
    if n <= total:
        return dict(sizes)
    raw = {k: total * v / n for k, v in sizes.items()}
    out = {k: int(np.floor(x)) for k, x in raw.items()}
    rest = total - sum(out.values())
    order = sorted(sizes, key=lambda k: (-(raw[k] - out[k]), THIRDS.index(k)))
    for k in order[:rest]:
        out[k] += 1
    return out


def sample(moments: Sequence[Moment], match_index: int, total: int, seed: int = SEED) -> List[Moment]:
    """Stratified (by ball third) simple random sample, back in stream order. Outcome-blind."""
    by = {th: [m for m in moments if m.third == th] for th in THIRDS}
    alloc = allocation({th: len(v) for th, v in by.items()}, total)
    out = []
    for s, th in enumerate(THIRDS):
        ms = by[th]
        if alloc[th] >= len(ms):
            out.extend(ms)
            continue
        rng = np.random.default_rng((seed, match_index, s))
        out.extend(ms[i] for i in sorted(rng.choice(len(ms), alloc[th], replace=False).tolist()))
    return sorted(out, key=lambda m: m.idx)
