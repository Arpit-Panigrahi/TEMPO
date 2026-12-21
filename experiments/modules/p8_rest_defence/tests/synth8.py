"""Synthetic frames for P8 tests: hand-placed players with known rest-defence geometry."""
from __future__ import annotations

from typing import Optional, Sequence, Tuple

import numpy as np

from experiments.core import moments as Mo
from experiments.core.config import DEV_MATCH
from experiments.p3_pass_robustness.extract import Tracking

HZ = 25.0
L, W = 105.0, 68.0
Pt = Tuple[float, float]

# Team A (home) in possession, attacking left to right. Column 0 is A's goalkeeper, column 1 the carrier.
A0: Sequence[Pt] = [(5, 34), (60, 34), (20, 20), (20, 48), (30, 20), (30, 48), (45, 34), (70, 30)]
# Team B (away): column 0 is B's goalkeeper (largest x); opp1 at x = 25, opp2 at x = 35.
B0: Sequence[Pt] = [(100, 34), (25, 34), (35, 40), (50, 30), (55, 20), (65, 50), (80, 34), (85, 20)]
BALL0: Pt = (60.3, 34)
CARRIER = 1


def mirror(pts: Sequence[Pt]) -> list:
    return [(L - x, W - y) for x, y in pts]


def tracking(frames: Sequence[Tuple[Sequence[Pt], Sequence[Pt], Optional[Pt]]], match_id: str = DEV_MATCH,
             period: Optional[np.ndarray] = None) -> Tracking:
    """One row per (A positions, B positions, ball or None) entry."""
    n, na, nb = len(frames), len(frames[0][0]), len(frames[0][1])
    P = na + nb
    xy = np.full((n, P + 1, 2), np.nan)
    valid = np.ones((n, P + 1), dtype=bool)
    for i, (a, b, ball) in enumerate(frames):
        xy[i, :na] = a
        xy[i, na:P] = b
        if ball is None:
            valid[i, P] = False
        else:
            xy[i, P] = ball
    return Tracking(match_id=match_id, provider='synthetic', xy=xy.astype(np.float32), valid=valid,
                    vel=np.zeros_like(xy, dtype=np.float32), vel_valid=valid.copy(), t=np.arange(n) / HZ,
                    period=np.ones(n, dtype=np.int16) if period is None else period,
                    player_ids=tuple([f'home:{i}' for i in range(na)] + [f'away:{i}' for i in range(nb)]),
                    player_team=tuple(['home'] * na + ['away'] * nb), pitch=(L, W))


def moment(trk, idx: int, holder_col: int = CARRIER, team: str = 'home', direction: str = 'left_to_right',
           lags: Tuple[Tuple[float, int], ...] = ()) -> Mo.Moment:
    return Mo.Moment(match_id=trk.match_id, idx=idx, period=int(trk.period[idx]), t=float(trk.t[idx]),
                     holder_col=holder_col, holder_id=trk.player_ids[holder_col], team=team,
                     defending=Mo.other(team), direction=direction, lags=lags, strata=(('third', 'middle'),))


def with_valid(trk, valid: np.ndarray) -> Tracking:
    fields = {k: getattr(trk, k) for k in trk.__dataclass_fields__}
    fields['valid'] = valid
    return Tracking(**fields)
