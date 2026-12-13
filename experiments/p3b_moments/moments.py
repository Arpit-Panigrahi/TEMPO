"""Outcome-blind possession moments: causal release detection and the decision time t*.

Input per pass is a *locator* only (``LOCATOR_FIELDS``): which event, which period,
who has the ball, and the frame the event clock maps to. Outcome, receiver, end
location and next-event fields are never read here (tests/test_leakage.py strips them
and mutates them).

Detection (results/p3b_plan.md, "Moments"):

1. Stage A, per pass: P3's departure-onset detector (``experiments.p3_pass_robustness.snap``),
   candidate nearest the mapped frame within +-3 s. Every pass with a mapped frame and a
   tracked passer is detected, whatever its outcome.
2. Period clock offset: the median of (detected - mapped) seconds over all stage-A detections
   of that period. Outcome-blind by construction.
3. Stage B, per pass: the same detector, candidate nearest ``mapped time + period offset``.
   This is the detected release r.
4. Decision time t* = r - 0.2 s, i.e. ``r - j`` rows with j = round(0.2 s / dt). The detector
   reads rows r-1 .. r+j to *locate* r; t* lies before all of them, and features read rows
   <= t* only.

Two passes that detect the same release row keep the first in stream order (the later one
is excluded as ``duplicate_release``).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from experiments.p3_pass_robustness import snap as S

LOCATOR_FIELDS = ('match_id', 'event_id', 'period', 'team', 'passer_id', 'release_index', 'attack_direction')
DECISION_LEAD_S = 0.2
EXCLUSION_ORDER = ('no_mapped_frame', 'passer_not_tracked', 'no_release_detected', 'duplicate_release',
                   'tstar_outside_period', 'carrier_not_tracked_at_tstar', 'direction_unknown',
                   'options_unavailable', 'pitch_control_unavailable')


@dataclass(frozen=True)
class Moment:
    match_id: str
    provider: str
    event_id: str
    order: int              # position of the pass in the match's pass stream
    period: int
    team: str
    carrier_id: str
    direction: str
    mapped_idx: int
    release_idx: int        # detected release r (located with frames after t*)
    tstar_idx: int          # decision row; features read rows <= this one
    offset_s: float         # period clock offset used for stage B (outcome-blind)

    def key(self) -> str:
        return f'{self.match_id}|{self.event_id}'

    def as_dict(self) -> Dict[str, object]:
        return asdict(self)


def locator(row: Mapping[str, object]) -> Dict[str, object]:
    """The only pass fields the moment pipeline may read."""
    return {k: row.get(k) for k in LOCATOR_FIELDS}


def frames_for(t: np.ndarray, seconds: float) -> int:
    return S._frames_for(t, seconds)


def _detect(trk, col: int, mapped: int) -> S.SnapResult:
    return S.snap_release(trk.xy[:, -1], trk.valid[:, -1], trk.xy[:, col], trk.valid[:, col],
                          trk.t, trk.period, int(mapped))


def nearest_row(trk, period: int, time_s: float) -> int:
    same = np.flatnonzero(trk.period == period)
    return int(same[np.argmin(np.abs(trk.t[same] - time_s))])


def period_offsets(stage_a: Sequence[Tuple[int, Optional[float]]]) -> Dict[int, float]:
    """Median detected-minus-mapped seconds per period over every stage-A detection."""
    per: Dict[int, List[float]] = {}
    for period, shift in stage_a:
        if shift is not None:
            per.setdefault(int(period), []).append(float(shift))
    return {p: float(np.median(v)) for p, v in per.items()}


def detect_moments(trk, rows: Sequence[Mapping[str, object]]):
    """Moments for one match from locator rows. Returns (moments, exclusions, diagnostics).

    ``rows`` may be full P2 pass rows; only ``LOCATOR_FIELDS`` are read.
    """
    locs = [locator(r) for r in rows]
    excl: Dict[str, int] = {}
    staged = []
    for order, r in enumerate(locs):
        if r['release_index'] is None:
            excl['no_mapped_frame'] = excl.get('no_mapped_frame', 0) + 1
            continue
        col = trk.column(r['passer_id']) if r['passer_id'] else None
        if col is None:
            excl['passer_not_tracked'] = excl.get('passer_not_tracked', 0) + 1
            continue
        staged.append((order, r, col, _detect(trk, col, int(r['release_index']))))
    offsets = period_offsets([(int(r['period']), a.shift_s) for _, r, _, a in staged])
    j = frames_for(trk.t, DECISION_LEAD_S)
    out: List[Moment] = []
    seen = set()
    shifts = []
    for order, r, col, _ in staged:
        mapped = int(r['release_index'])
        per = int(trk.period[mapped])
        off = offsets.get(per, 0.0)
        anchor = nearest_row(trk, per, float(trk.t[mapped]) + off)
        b = _detect(trk, col, anchor)
        if b.index is None:
            excl['no_release_detected'] = excl.get('no_release_detected', 0) + 1
            continue
        if b.index in seen:
            excl['duplicate_release'] = excl.get('duplicate_release', 0) + 1
            continue
        seen.add(b.index)
        ts = b.index - j
        if ts < 0 or trk.period[ts] != trk.period[b.index]:
            excl['tstar_outside_period'] = excl.get('tstar_outside_period', 0) + 1
            continue
        if not trk.valid[ts, col]:
            excl['carrier_not_tracked_at_tstar'] = excl.get('carrier_not_tracked_at_tstar', 0) + 1
            continue
        if r['attack_direction'] not in ('left_to_right', 'right_to_left'):
            excl['direction_unknown'] = excl.get('direction_unknown', 0) + 1
            continue
        shifts.append(float(trk.t[b.index] - trk.t[mapped]))
        out.append(Moment(match_id=trk.match_id, provider=trk.provider, event_id=str(r['event_id']),
                          order=order, period=int(r['period']), team=str(trk.player_team[col]),
                          carrier_id=str(r['passer_id']), direction=str(r['attack_direction']),
                          mapped_idx=mapped, release_idx=int(b.index), tstar_idx=int(ts), offset_s=off))
    diag = {'n_rows': len(rows), 'stage_a_detected': sum(a.index is not None for *_, a in staged),
            'offsets_s': offsets, 'shift_s': shifts, 'decision_lead_frames': j}
    return out, excl, diag
