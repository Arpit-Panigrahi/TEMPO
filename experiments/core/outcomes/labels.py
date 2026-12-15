"""Outcome labels with strict ``(tau, tau + H]`` bounds (P6's definitions, horizons as parameters).

* **Defending-team holder row:** a row whose committed possession is a player of the defending team.
* ``box_entry_<H>s`` (possession-maintained): E is the first in-play row in the window with the ball
  in the opponent's box, D the first defending-team holder row; 1 iff E exists and (no D or E < D).
* ``regain_<H>s`` (tracking possession): 1 iff a defending-team holder row is in the window.
* ``shot_<H>s`` (event clock, see ``events.SHOT_CLOCK_CAVEAT``): 1 iff an attacking-team shot has
  clock time in the window, same period.
* **Censoring:** a window that runs past the period's last tracking row gives None with reason
  ``period_end``, whatever happened in it. Each outcome counts its own exclusions (``accounting``).

``join`` is the only entry point that needs events; it calls ``require(access, match_id)`` first.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Dict, Mapping, Optional, Sequence, Tuple

import numpy as np

from ..guards.devmode import OutcomeAccess, require
from ..moments import in_opp_box
from ..tracking import to_attacking
from . import events as Ev
from .windows import censored, first, period_ends, window_rows


@dataclass(frozen=True)
class OutcomeSpec:
    box_entry_h: Optional[float] = 10.0
    regain_h: Optional[float] = 5.0
    shot_h: Optional[float] = 10.0

    def names(self) -> Tuple[str, ...]:
        out = []
        if self.box_entry_h is not None:
            out.append(f'box_entry_{self.box_entry_h:g}s')
        if self.shot_h is not None:
            out.append(f'shot_{self.shot_h:g}s')
        if self.regain_h is not None:
            out.append(f'regain_{self.regain_h:g}s')
        return tuple(out)


def box_entry_label(entry_row: Optional[int], def_hold_row: Optional[int], is_censored: bool) -> Tuple[Optional[int], str]:
    if is_censored:
        return None, 'period_end'
    if entry_row is not None and (def_hold_row is None or entry_row < def_hold_row):
        return 1, 'entry_with_possession'
    if entry_row is not None:
        return 0, 'entry_after_defending_holder'
    return 0, 'no_entry'


def _defending_holder(trk, rows: np.ndarray, states: np.ndarray, defending: str) -> np.ndarray:
    team = np.asarray(trk.player_team)
    s = states[rows]
    return (s >= 0) & (team[np.clip(s, 0, None)] == defending)


def box_entry(trk, m, in_play: np.ndarray, states: np.ndarray, h: float, ends) -> Dict[str, object]:
    rows = window_rows(trk, m.idx, h)
    def_hold = _defending_holder(trk, rows, states, m.defending)
    ball = trk.xy[rows, -1].astype(float)
    tracked = trk.valid[rows, -1] & np.all(np.isfinite(ball), axis=1)
    in_box = np.zeros(len(rows), dtype=bool)
    for k in np.flatnonzero(tracked & in_play[rows]):
        x, y = to_attacking(trk.xy[int(rows[k]), -1], m.direction, trk.pitch)
        in_box[k] = in_opp_box(x, y, trk.pitch)
    e, d = first(in_box, rows), first(def_hold, rows)
    lab, reason = box_entry_label(e, d, censored(m.t, h, m.period, ends))
    name = f'box_entry_{h:g}s'
    return {name: lab, 'box_entry_reason': reason, 'entry_row': e if lab == 1 else None,
            'entry_after_s': float(trk.t[e]) - m.t if lab == 1 else None}


def regain(trk, m, states: np.ndarray, h: float, ends) -> Dict[str, object]:
    name = f'regain_{h:g}s'
    if censored(m.t, h, m.period, ends):
        return {name: None, 'regain_reason': 'period_end'}
    rows = window_rows(trk, m.idx, h)
    d = first(_defending_holder(trk, rows, states, m.defending), rows)
    if d is None:
        return {name: 0, 'regain_reason': 'no_defending_holder', 'regain_after_s': None}
    return {name: 1, 'regain_reason': 'defending_holder', 'regain_after_s': float(trk.t[d]) - m.t}


def shot(m, shots: Sequence[Tuple[int, float, str]], h: float, ends) -> Dict[str, object]:
    name = f'shot_{h:g}s'
    if censored(m.t, h, m.period, ends):
        return {name: None, 'shot_reason': 'period_end'}
    hit = any(p == m.period and tm == m.team and m.t < ts <= m.t + h for p, ts, tm in shots)
    return {name: 1, 'shot_reason': 'attacking_shot'} if hit else {name: 0, 'shot_reason': 'no_shot'}


def labels_for(trk, m, in_play: np.ndarray, states: np.ndarray, shots, ends, spec: OutcomeSpec) -> Dict[str, object]:
    out: Dict[str, object] = {}
    if spec.box_entry_h is not None:
        out.update(box_entry(trk, m, in_play, states, spec.box_entry_h, ends))
    if spec.regain_h is not None:
        out.update(regain(trk, m, states, spec.regain_h, ends))
    if spec.shot_h is not None:
        out.update(shot(m, shots, spec.shot_h, ends))
    return out


def join(trk, moments: Sequence, in_play: np.ndarray, states: np.ndarray, access: OutcomeAccess,
         spec: OutcomeSpec = OutcomeSpec(), events: Optional[Sequence[Mapping[str, object]]] = None,
         offsets: Optional[Mapping[int, float]] = None) -> Tuple[Dict[str, Dict[str, object]], Dict[str, object]]:
    """{moment key: labels} and accounting. Loads events / offsets itself unless given (tests)."""
    require(access, trk.match_id)
    shots, dropped = [], 0
    if spec.shot_h is not None:
        if events is None:
            events = Ev.load_events(trk.match_id, access)
        if offsets is None:
            offsets = Ev.period_offsets(trk, Ev.load_passes(trk.match_id, access))
        shots, dropped = Ev.shot_times(trk, events, offsets)
    ends = period_ends(trk)
    lab = {m.key(): labels_for(trk, m, in_play, states, shots, ends, spec) for m in moments}
    info = {'shot_events': len(shots), 'shot_events_unsynced': dropped,
            'event_offsets_s': dict(offsets or {}), 'accounting': accounting(lab, spec)}
    if spec.shot_h is not None:
        info['shot_caveat'] = Ev.SHOT_CLOCK_CAVEAT
    return lab, info


def accounting(labels: Mapping[str, Mapping[str, object]], spec: OutcomeSpec) -> Dict[str, Dict[str, int]]:
    """Per outcome: counts of positives, negatives and each exclusion reason (censoring / unknown)."""
    reason_key = {'box_entry': 'box_entry_reason', 'regain': 'regain_reason', 'shot': 'shot_reason'}
    out = {}
    for name in spec.names():
        rk = reason_key[name.rsplit('_', 1)[0]]
        c = Counter()
        for lab in labels.values():
            v = lab.get(name)
            c['positive' if v == 1 else 'negative' if v == 0 else f'excluded:{lab.get(rk, "unknown")}'] += 1
        out[name] = dict(c)
    return out
