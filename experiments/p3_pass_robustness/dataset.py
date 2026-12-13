"""Assemble the per-pass analysis table: exclusions, snapped release, end point, features.

Labels are attached later (stage 3); this module never looks at RTON output and
never uses the outcome except to choose the pre-registered option target and as y.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import extract as E
from . import features as Fe
from . import snap as S

EXCLUSION_ORDER = ('outcome_unknown', 'no_mapped_frame', 'unsnappable', 'passer_not_tracked',
                   'target_unavailable', 'target_too_close', 'rton_unknown', 'ppcf_unavailable')
MIN_TARGET_M = 1.0


@dataclass
class PassRecord:
    match_id: str
    provider: str
    event_id: str
    period: int
    outcome: str
    y: int
    release_idx: int
    snap_shift_s: Optional[float]
    passer_ball_m: Optional[float]
    passer_id: str
    team: str
    receiver_id: Optional[str]
    end_xy: Tuple[float, float]
    end_source: str
    direction: str
    distance_m: float
    abs_angle_rad: float
    progress_m: float
    ppcf: Optional[float]

    def key(self) -> str:
        return f'{self.match_id}|{self.event_id}'

    def target(self, variant: str = 'primary'):
        """Option target. primary: receiver if complete, end point if incomplete. uniform: end point."""
        if variant == 'primary' and self.outcome == 'complete':
            return ('player', self.receiver_id)
        return ('point', self.end_xy)


def period_offsets(trk, rows, snaps) -> Dict[int, float]:
    """Per-period median of (snapped - mapped) seconds, over snapped passes."""
    per: Dict[int, List[float]] = {}
    for r, s in zip(rows, snaps):
        if s.index is not None:
            per.setdefault(int(r['period']), []).append(s.shift_s)
    return {p: float(np.median(v)) for p, v in per.items()}


def corrected_end(trk, row, release_idx: int, offset: Optional[float]):
    """IDSSE: tracked ball at the end frame shifted by the period's clock offset."""
    e = row.get('end_index')
    if offset is None or e is None:
        return None
    same = np.flatnonzero(trk.period == trk.period[e])
    target_t = trk.t[e] + offset
    k = int(same[np.argmin(np.abs(trk.t[same] - target_t))])
    if k <= release_idx or not trk.valid[k, -1]:
        return None
    return tuple(float(v) for v in trk.xy[k, -1])


def build_match(match_id: str) -> Tuple[List[PassRecord], Counter, Dict[str, object]]:
    """Eligible records for one match, exclusion counts (steps 1-6) and snap diagnostics."""
    trk = E.load_tracking(match_id)
    rows = E.load_passes(match_id)
    excl: Counter = Counter()
    kept = []
    for r in rows:
        if r['outcome'] not in ('complete', 'incomplete'):
            excl['outcome_unknown'] += 1
        elif r.get('release_index') is None:
            excl['no_mapped_frame'] += 1
        else:
            kept.append(r)
    idsse = trk.provider == 'idsse'
    snaps = [S.snap_pass(trk, r) if idsse else None for r in kept]
    offsets = period_offsets(trk, kept, snaps) if idsse else {}
    out: List[PassRecord] = []
    diag = {'snapped': 0, 'end_corrected': 0, 'end_fallback': 0,
            'shift_s': [], 'passer_ball_m': [], 'event_loc_ball_m': []}
    for r, s in zip(kept, snaps):
        if idsse:
            if s.index is None:
                excl['unsnappable'] += 1
                continue
            idx = s.index
            diag['snapped'] += 1
            diag['shift_s'].append(s.shift_s)
        else:
            idx = int(r['release_index'])
        col = trk.column(r['passer_id']) if r.get('passer_id') else None
        if col is None or not trk.valid[idx, col]:
            excl['passer_not_tracked'] += 1
            continue
        if trk.valid[idx, -1]:
            pb = float(np.linalg.norm(trk.xy[idx, -1] - trk.xy[idx, col]))
            diag['passer_ball_m'].append(pb)
            if r.get('start_xy'):
                diag['event_loc_ball_m'].append(float(np.hypot(*(trk.xy[idx, -1] - np.asarray(r['start_xy'])))))
        else:
            pb = None
        end_xy, end_source = r.get('end_xy'), r.get('end_source')
        if idsse:
            c = corrected_end(trk, r, idx, offsets.get(int(r['period'])))
            if c is not None:
                end_xy, end_source = c, 'next_event+offset_corrected_tracked_ball'
                diag['end_corrected'] += 1
            else:
                diag['end_fallback'] += 1
        if r['outcome'] == 'complete':
            rc = trk.column(r['receiver_id']) if r.get('receiver_id') else None
            ok = (rc is not None and trk.valid[idx, rc] and trk.player_team[rc] == trk.player_team[col]
                  and rc != col and end_xy is not None)
        else:
            ok = end_xy is not None and np.all(np.isfinite(end_xy))
        if not ok:
            excl['target_unavailable'] += 1
            continue
        passer_xy = trk.xy[idx, col].astype(float)
        if r['outcome'] == 'complete':
            tgt0 = trk.xy[idx, trk.column(r['receiver_id'])].astype(float)
        else:
            tgt0 = np.asarray(end_xy, dtype=float)
        if float(np.linalg.norm(tgt0 - passer_xy)) < MIN_TARGET_M:
            excl['target_too_close'] += 1
            continue
        direction = r['attack_direction']
        start = Fe.start_point(trk, idx, col)
        d, ang, prog = Fe.geometry(Fe.to_attacking(start, direction, trk.pitch),
                                   Fe.to_attacking(end_xy, direction, trk.pitch))
        team = trk.player_team[col]
        out.append(PassRecord(
            match_id=match_id, provider=trk.provider, event_id=str(r['event_id']), period=int(r['period']),
            outcome=r['outcome'], y=int(r['outcome'] == 'complete'), release_idx=int(idx),
            snap_shift_s=s.shift_s if idsse else None, passer_ball_m=pb, passer_id=r['passer_id'],
            team=team, receiver_id=r.get('receiver_id'), end_xy=tuple(float(v) for v in end_xy),
            end_source=str(end_source), direction=direction, distance_m=d, abs_angle_rad=ang,
            progress_m=prog, ppcf=Fe.ppcf_attack(trk, idx, team, end_xy)))
    diag['offsets_s'] = offsets
    diag['n_rows'] = len(rows)
    return out, excl, diag


def records_as_dicts(records: List[PassRecord]) -> List[Dict[str, object]]:
    return [asdict(r) for r in records]
