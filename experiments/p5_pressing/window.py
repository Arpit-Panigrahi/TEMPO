"""Earlier rows (t* - 1 s, t* - 2 s), outcome-blind window eligibility and the stratified sample.

Only the time and period arrays up to t* are read to find an earlier row; eligibility reads
tracking validity at rows <= t*. Nothing here reads an event field (results/p5_plan.md,
"P5 window eligibility" and "Compute plan and sample").
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from experiments.p3b_moments import features as Fe

from . import pressure as Pr

SEED = 20261213
LAGS_S = (1.0, 2.0)
ROW_TOL_S = 0.1
SAMPLE_PER_MATCH = 600
ELIGIBILITY_ORDER = ('window_outside_period', 'carrier_not_tracked_in_window', 'no_teammates_in_window',
                     'hull_unavailable')


def earlier_row(trk, idx: int, lag_s: float) -> Optional[int]:
    """Row of t*'s period, at or before idx, nearest to t(idx) - lag_s; None if > ROW_TOL_S away."""
    per = trk.period[idx]
    same = np.flatnonzero(trk.period[:idx + 1] == per)
    target = float(trk.t[idx]) - lag_s
    j = int(same[np.argmin(np.abs(trk.t[same] - target))])
    return j if abs(float(trk.t[j]) - target) <= ROW_TOL_S else None


def window(trk, m) -> Tuple[Optional[Dict[str, int]], str]:
    """({'m1': row, 'm2': row}, 'ok') or (None, exclusion reason), checked in ELIGIBILITY_ORDER."""
    rows = {}
    for lag, name in zip(LAGS_S, ('m1', 'm2')):
        k = earlier_row(trk, m.tstar_idx, lag)
        if k is None:
            return None, 'window_outside_period'
        rows[name] = k
    col = trk.column(m.carrier_id)
    if col is None or not all(trk.valid[k, col] for k in rows.values()):
        return None, 'carrier_not_tracked_in_window'
    for k in rows.values():
        if not Fe.teammates(Fe.snapshot(trk, k), m.carrier_id):
            return None, 'no_teammates_in_window'
    for k in (m.tstar_idx, rows['m1']):
        if Pr.defensive_hull(Fe.snapshot(trk, k), m.carrier_id, m.direction) is None:
            return None, 'hull_unavailable'
    return rows, 'ok'


def eligible(trk, moments: Sequence) -> Tuple[List, Dict[str, Dict[str, int]], Dict[str, int]]:
    """(eligible moments, key -> earlier rows, exclusion counts) for one match."""
    keep, rows, excl = [], {}, {}
    for m in moments:
        r, reason = window(trk, m)
        if r is None:
            excl[reason] = excl.get(reason, 0) + 1
            continue
        keep.append(m)
        rows[m.key()] = r
    return keep, rows, excl


def sample(moments: Sequence, match_index: int, size: int = SAMPLE_PER_MATCH, seed: int = SEED) -> List:
    """Pre-registered per-match simple random sample, back in stream order (all if <= size)."""
    if len(moments) <= size:
        return list(moments)
    rng = np.random.default_rng((seed, match_index))
    pick = sorted(rng.choice(len(moments), size, replace=False).tolist())
    return [moments[i] for i in pick]
