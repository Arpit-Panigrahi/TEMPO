"""Stage 2: snap IDSSE release frames to the moment the ball leaves the passer.

IDSSE event clocks run about 0.5 s early with a wide spread (results/p2_data.md),
so the frame mapped from ``EventTime`` is not the release. The rule below is
pre-registered in results/p3_plan.md (section "Release-frame snapping").

A frame k in the same period and within +-WINDOW_S of the mapped frame is a
*departure frame* when all of these hold (j = frames spanning LOOKAHEAD_S):

1. ball and passer are tracked at k and k+j, and the ball is tracked at k-j..k+j endpoints;
2. ``|ball(k) - passer(k)| <= NEAR_M``                      (ball at the passer's feet);
3. ``|ball(k+j) - ball(k)| / (t[k+j]-t[k]) >= SPEED_MPS``   (ball speed above threshold);
4. ``|ball(k+j) - passer(k+j)| >= |ball(k) - passer(k)| + SEPARATION_M``
   (the ball moves away from the passer, not with him);

and a *release candidate* is a departure frame whose previous frame is not a
departure frame (the onset: speed rising through the threshold while near the
passer). The snapped release is the candidate nearest in time to the mapped
frame (earlier wins a tie). No candidate means the pass is unsnappable and is
excluded.

The snap looks up to WINDOW_S + LOOKAHEAD_S past the mapped frame to *locate*
the release. Everything downstream (labels, features) reads only frames at or
before the snapped release.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

WINDOW_S = 3.0
LOOKAHEAD_S = 0.2
NEAR_M = 2.0
SPEED_MPS = 5.0
SEPARATION_M = 0.6


@dataclass(frozen=True)
class SnapResult:
    index: Optional[int]
    shift_s: Optional[float]
    passer_ball_m: Optional[float]
    reason: str


def _frames_for(t: np.ndarray, seconds: float) -> int:
    dt = float(np.median(np.diff(t[: min(len(t), 500)])))
    return max(1, int(round(seconds / dt)))


def departure_mask(ball: np.ndarray, ball_ok: np.ndarray, passer: np.ndarray, passer_ok: np.ndarray,
                   t: np.ndarray, j: int) -> np.ndarray:
    """Boolean mask of departure frames for aligned arrays (conditions 1-4)."""
    n = len(t)
    out = np.zeros(n, dtype=bool)
    if n <= j:
        return out
    k = np.arange(n - j)
    ok = ball_ok[k] & ball_ok[k + j] & passer_ok[k] & passer_ok[k + j]
    d_now = np.linalg.norm(ball[k] - passer[k], axis=1)
    d_next = np.linalg.norm(ball[k + j] - passer[k + j], axis=1)
    dt = t[k + j] - t[k]
    with np.errstate(divide='ignore', invalid='ignore'):
        speed = np.where(dt > 0, np.linalg.norm(ball[k + j] - ball[k], axis=1) / dt, 0.0)
    out[k] = ok & (d_now <= NEAR_M) & (speed >= SPEED_MPS) & (d_next >= d_now + SEPARATION_M)
    return out


def snap_release(ball: np.ndarray, ball_ok: np.ndarray, passer: np.ndarray, passer_ok: np.ndarray,
                 t: np.ndarray, period: np.ndarray, mapped: int) -> SnapResult:
    """Return the snapped release index for one pass (indices are rows of the match arrays)."""
    if mapped is None or not 0 <= mapped < len(t):
        return SnapResult(None, None, None, 'no_mapped_frame')
    j = _frames_for(t, LOOKAHEAD_S)
    same = np.flatnonzero(period == period[mapped])
    lo_t, hi_t = t[mapped] - WINDOW_S, t[mapped] + WINDOW_S
    win = same[(t[same] >= lo_t - 1e-9) & (t[same] <= hi_t + 1e-9)]
    if len(win) == 0:
        return SnapResult(None, None, None, 'empty_window')
    a, b = int(win[0]), int(win[-1])
    # Extend by j on the right for the look-ahead, and by 1 on the left for the onset test,
    # without leaving the period.
    lo = max(int(same[0]), a - 1)
    hi = min(int(same[-1]), b + j)
    sl = slice(lo, hi + 1)
    dep = departure_mask(ball[sl], ball_ok[sl], passer[sl], passer_ok[sl], t[sl], j)
    onset = dep.copy()
    onset[1:] &= ~dep[:-1]
    if lo == a:  # no previous frame inside the period to test the onset against
        onset[0] = dep[0]
    idx = np.flatnonzero(onset) + lo
    idx = idx[(idx >= a) & (idx <= b)]
    if len(idx) == 0:
        return SnapResult(None, None, None, 'no_release_candidate')
    gap = np.abs(t[idx] - t[mapped])
    best = int(idx[np.lexsort((idx, gap))[0]])
    d = float(np.linalg.norm(ball[best] - passer[best]))
    return SnapResult(best, float(t[best] - t[mapped]), d, 'snapped')


def snap_pass(trk, row) -> SnapResult:
    """Snap one P2 pass row against cached tracking (see extract.Tracking)."""
    col = trk.column(row['passer_id']) if row.get('passer_id') else None
    if col is None:
        return SnapResult(None, None, None, 'passer_not_tracked')
    if row.get('release_index') is None:
        return SnapResult(None, None, None, 'no_mapped_frame')
    return snap_release(trk.xy[:, -1], trk.valid[:, -1], trk.xy[:, col], trk.valid[:, col],
                        trk.t, trk.period, int(row['release_index']))
