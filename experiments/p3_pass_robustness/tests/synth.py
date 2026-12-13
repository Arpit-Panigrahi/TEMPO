"""Synthetic tracking scenes for P3 unit tests (no real data needed)."""
from __future__ import annotations

import numpy as np

from experiments.p3_pass_robustness.extract import Tracking

HZ = 25.0


def scene(opponents, *, n=50, home=((30.0, 34.0), (45.0, 34.0), (5.0, 34.0)), period_split=None):
    """Static scene: home players (passer, receiver, keeper) and the given away players.

    Ball sits at the passer's feet. ``period_split`` starts period 2 at that row.
    """
    players = [f'home:{i}' for i in range(len(home))] + [f'away:{i}' for i in range(len(opponents))]
    teams = ['home'] * len(home) + ['away'] * len(opponents)
    pos = np.array(list(home) + list(opponents), dtype=np.float32)
    P = len(players)
    xy = np.zeros((n, P + 1, 2), dtype=np.float32)
    xy[:, :P] = pos
    xy[:, P] = pos[0]
    valid = np.ones((n, P + 1), dtype=bool)
    vel = np.zeros_like(xy)
    t = np.arange(n) / HZ
    period = np.ones(n, dtype=np.int16)
    if period_split is not None:
        period[period_split:] = 2
        t[period_split:] = np.arange(n - period_split) / HZ
    return Tracking(match_id='synthetic', provider='synthetic', xy=xy, valid=valid, vel=vel,
                    vel_valid=valid.copy(), t=t, period=period, player_ids=tuple(players),
                    player_team=tuple(teams), pitch=(105.0, 68.0))


def with_arrays(trk, **arrays):
    fields = {k: getattr(trk, k) for k in trk.__dataclass_fields__}
    fields.update(arrays)
    return Tracking(**fields)
