"""P6 outcomes, joined only after every feature exists (results/p6_plan.md, "Outcomes").

This is the only P6 module that reads tracking rows after t or any event field.

* ``box_entry_10s``: the ball enters the opponent's penalty area in (tau, tau + 10] while the
  attacking team keeps possession (no defending-team holder row before the entry row).
* ``regain_5s``: a defending-team holder row in (tau, tau + 5].
* ``shot_10s``: an attacking-team shot event with clock time in (tau, tau + 10], same period.

Every window is half-open with a strict lower bound. A window that runs past the period's last
tracking row is censored (excluded, ``period_end``) whatever happened in it.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from experiments.p3b_moments import moments as M3

from . import moments as Mo

ENTRY_H, REGAIN_H, SHOT_H = 10.0, 5.0, 10.0
SHOT_KINDS_IDSSE = ('ShotAtGoal',)


def is_shot(kind: str) -> bool:
    return kind in SHOT_KINDS_IDSSE or kind.upper().startswith('SHOT/')


def period_ends(trk) -> Dict[int, float]:
    return {int(p): float(trk.t[np.flatnonzero(trk.period == p)[-1]]) for p in np.unique(trk.period)}


def window_rows(trk, idx: int, h: float) -> np.ndarray:
    """Rows j > idx of idx's period with tau < t_j <= tau + h."""
    tau, per = float(trk.t[idx]), trk.period[idx]
    hi = idx + 1
    n = len(trk.t)
    while hi < n and trk.period[hi] == per and trk.t[hi] <= tau + h + 1e-9:
        hi += 1
    rows = np.arange(idx + 1, hi)
    return rows[trk.t[rows] > tau]


def first(mask: np.ndarray, rows: np.ndarray) -> Optional[int]:
    k = np.flatnonzero(mask)
    return int(rows[k[0]]) if len(k) else None


def box_entry_label(entry_row: Optional[int], def_hold_row: Optional[int], censored: bool) -> Tuple[Optional[int], str]:
    if censored:
        return None, 'period_end'
    if entry_row is not None and (def_hold_row is None or entry_row < def_hold_row):
        return 1, 'entry_with_possession'
    if entry_row is not None:
        return 0, 'entry_after_defending_holder'
    return 0, 'no_entry'


def labels_for(trk, m: Mo.Moment, in_play: np.ndarray, states: np.ndarray, shots: Sequence[Tuple[int, float, str]],
               ends: Mapping[int, float]) -> Dict[str, object]:
    tau = m.t
    team = np.asarray(trk.player_team)
    out: Dict[str, object] = {}
    rows10 = window_rows(trk, m.idx, ENTRY_H)
    s10 = states[rows10]
    def_hold = (s10 >= 0) & (team[np.clip(s10, 0, None)] == m.defending)
    ball = trk.xy[rows10, -1].astype(float)
    tracked = trk.valid[rows10, -1] & np.all(np.isfinite(ball), axis=1)
    in_box = np.zeros(len(rows10), dtype=bool)
    for k in np.flatnonzero(tracked & in_play[rows10]):
        x, y = Mo.ball_att(trk, int(rows10[k]), m.direction)
        in_box[k] = Mo.in_opp_box(x, y, trk.pitch)
    e, h = first(in_box, rows10), first(def_hold, rows10)
    lab, reason = box_entry_label(e, h, tau + ENTRY_H > ends[m.period])
    out['box_entry_10s'], out['box_entry_reason'] = lab, reason
    out['entry_row'] = e if lab == 1 else None
    out['entry_after_s'] = float(trk.t[e]) - tau if lab == 1 else None
    if tau + REGAIN_H > ends[m.period]:
        out['regain_5s'], out['regain_reason'] = None, 'period_end'
    else:
        h5 = h if h is not None and float(trk.t[h]) <= tau + REGAIN_H else None
        out['regain_5s'], out['regain_reason'] = (1, 'defending_holder') if h5 is not None else (0, 'no_defending_holder')
        out['regain_after_s'] = float(trk.t[h5]) - tau if h5 is not None else None
    if tau + SHOT_H > ends[m.period]:
        out['shot_10s'], out['shot_reason'] = None, 'period_end'
    else:
        hit = any(p == m.period and tm == m.team and tau < ts <= tau + SHOT_H for p, ts, tm in shots)
        out['shot_10s'], out['shot_reason'] = (1, 'attacking_shot') if hit else (0, 'no_shot')
    return out


def shot_times(trk, events: Sequence[Mapping[str, object]], offsets: Mapping[int, float]):
    """[(period, clock time, team)] of shot events with a synced row; and the number dropped (no row)."""
    out, dropped = [], 0
    for e in events:
        if not is_shot(str(e.get('kind', ''))) or e.get('team') not in ('home', 'away'):
            continue
        if e.get('row') is None:
            dropped += 1
            continue
        out.append((int(e['period']), float(trk.t[int(e['row'])]) + float(offsets.get(int(e['period']), 0.0)),
                    str(e['team'])))
    return out, dropped


def period_offsets(trk, pass_rows: Sequence[Mapping[str, object]]) -> Dict[int, float]:
    """P3b's outcome-blind per-period event-clock offset (locator fields only)."""
    _, _, diag = M3.detect_moments(trk, [M3.locator(r) for r in pass_rows])
    return {int(k): float(v) for k, v in diag['offsets_s'].items()}


def join(trk, moments: Sequence[Mo.Moment], in_play: np.ndarray, states: np.ndarray,
         events: Sequence[Mapping[str, object]], offsets: Mapping[int, float]) -> Tuple[Dict[str, Dict[str, object]], Dict[str, int]]:
    ends = period_ends(trk)
    shots, dropped = shot_times(trk, events, offsets)
    lab = {m.key(): labels_for(trk, m, in_play, states, shots, ends) for m in moments}
    return lab, {'shot_events': len(shots), 'shot_events_unsynced': dropped}
