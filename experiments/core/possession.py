"""Causal, tracking-only ball possession (P6's registered rule, results/p6_plan.md "Possession at t").

Raw state of row i (reads row i only):

* ``DEAD`` (-3): the ball is not in play at row i;
* otherwise, with p the tracked player nearest the ball at distance d_p:
  * ``LOOSE`` (-1) if d_p > control radius (1.5 m);
  * ``CONTESTED`` (-2) if the nearest opponent q of p is also within the radius and d_q - d_p <= tie margin;
  * otherwise the column index of p (>= 0): p is the raw holder.

Committed state (hysteresis; row i reads rows <= i only; reset to ``UNKNOWN`` (-4) at each period
start): a raw value different from the committed one is adopted only after it has been the raw value
on every row for at least ``dwell_s``. ``DEAD`` is adopted at once.

The arithmetic is P6's (``experiments/p6_breakdowns/possession.py``) line for line, so committed
states are identical; the P6 regression test checks it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

CONTROL_RADIUS_M = 1.5
LOOSE, CONTESTED, DEAD, UNKNOWN = -1, -2, -3, -4
NAMES = {LOOSE: 'loose', CONTESTED: 'contested', DEAD: 'dead', UNKNOWN: 'unknown'}


@dataclass(frozen=True)
class PossessionConfig:
    dwell_s: float
    tie_margin_m: float
    control_radius_m: float = CONTROL_RADIUS_M

    @classmethod
    def from_frozen(cls, frozen) -> 'PossessionConfig':
        """From a frozen config with a ``possession`` block (P6's ``p6_frozen_config.json`` layout)."""
        p = frozen['possession']
        return cls(dwell_s=float(p['dwell_s']), tie_margin_m=float(p['tie_margin_m']),
                   control_radius_m=float(p['control_radius_m']))


def raw_states(trk, in_play: np.ndarray, cfg: PossessionConfig) -> np.ndarray:
    """int32 per row; row i depends only on row i of the tracking arrays and ``in_play[i]``."""
    n, P = len(trk.t), len(trk.player_ids)
    xy = trk.xy[:, :P].astype(np.float64)
    ball = trk.xy[:, -1].astype(np.float64)
    ok = trk.valid[:, :P] & np.all(np.isfinite(xy), axis=2)
    d = np.linalg.norm(xy - ball[:, None, :], axis=2)
    d = np.where(ok, d, np.inf)
    team = np.array([t == 'home' for t in trk.player_team])
    out = np.full(n, LOOSE, dtype=np.int32)
    nearest = np.argmin(d, axis=1)
    dn = d[np.arange(n), nearest]
    d_home = np.where(team[None], d, np.inf).min(axis=1)
    d_away = np.where(~team[None], d, np.inf).min(axis=1)
    near_team_home = team[nearest]
    d_opp = np.where(near_team_home, d_away, d_home)
    held = dn <= cfg.control_radius_m
    contested = held & (d_opp <= cfg.control_radius_m) & ((d_opp - dn) <= cfg.tie_margin_m)
    out[held] = nearest[held]
    out[contested] = CONTESTED
    out[~in_play] = DEAD
    return out


def commit(raw: np.ndarray, t: np.ndarray, period: np.ndarray, dwell_s: float) -> np.ndarray:
    """Committed state per row from raw states with hysteresis. Row i reads rows <= i only."""
    n = len(raw)
    out = np.empty(n, dtype=np.int32)
    cur, pend, pend_t, per = UNKNOWN, None, 0.0, None
    eps = 1e-9
    for i in range(n):
        r, ti = int(raw[i]), float(t[i])
        if period[i] != per:
            per, cur, pend = period[i], UNKNOWN, None
        if r == DEAD:
            cur, pend = DEAD, None
        elif r == cur:
            pend = None
        else:
            if pend != r:
                pend, pend_t = r, ti
            if ti - pend_t >= dwell_s - eps:
                cur, pend = r, None
        out[i] = cur
    return out


def possession(trk, in_play: np.ndarray, cfg: PossessionConfig) -> np.ndarray:
    """Committed state per row (player column >= 0, or LOOSE / CONTESTED / DEAD / UNKNOWN)."""
    return commit(raw_states(trk, in_play, cfg), trk.t, trk.period, cfg.dwell_s)


def holder_at(states: np.ndarray, idx: int) -> Optional[int]:
    s = int(states[idx])
    return s if s >= 0 else None


def holder_team(states: np.ndarray, player_team) -> np.ndarray:
    """'home' / 'away' where the committed state is a player, '' otherwise."""
    teams = np.asarray(player_team)
    out = np.full(len(states), '', dtype=object)
    sel = states >= 0
    out[sel] = teams[states[sel]]
    return out


def state_name(s: int) -> str:
    return 'held' if s >= 0 else NAMES[int(s)]
