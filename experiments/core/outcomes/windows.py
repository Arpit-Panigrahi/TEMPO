"""Outcome windows (private helpers; only ``labels.join`` calls them, after the access check).

One timestamp convention for both data sources: times are compared as **integer microsecond ticks**
(``_tick(x) = round(x * 1e6)``), and ``x`` is in the window of a moment at ``tau`` iff
``tick(tau) < tick(x) <= tick(tau) + tick(h)``. Frame clocks are multiples of 40 ms (25 Hz), so the
float rounding of ``tau + h`` (e.g. ``56.04 + 10 = 66.03999999999999``) can no longer move the
nominal deadline frame (stored as ``66.04``) out of the window. Anything 1 microsecond or more after
the deadline is outside; differences below 0.5 microseconds are clock representation, not time.
"""
from __future__ import annotations

from typing import Dict, Optional

import numpy as np


TICKS_PER_S = 1_000_000


def _tick(x: float) -> int:
    return int(round(float(x) * TICKS_PER_S))


def _in_window(x: float, tau: float, h: float) -> bool:
    """The single bound rule, on ticks: tau < x <= tau + h."""
    t0 = _tick(tau)
    return t0 < _tick(x) <= t0 + _tick(h)


def _period_ends(trk) -> Dict[int, float]:
    return {int(p): float(trk.t[np.flatnonzero(trk.period == p)[-1]]) for p in np.unique(trk.period)}


def _window_rows(trk, idx: int, h: float) -> np.ndarray:
    """Rows j > idx of idx's period with tau < t_j <= tau + h."""
    tau, per = float(trk.t[idx]), trk.period[idx]
    t0 = _tick(tau)
    hi_t = t0 + _tick(h)
    hi = idx + 1
    n = len(trk.t)
    while hi < n and trk.period[hi] == per and _tick(trk.t[hi]) <= hi_t:
        hi += 1
    rows = np.arange(idx + 1, hi)
    return np.asarray([r for r in rows if _tick(trk.t[r]) > t0], dtype=rows.dtype)


def _first(mask: np.ndarray, rows: np.ndarray) -> Optional[int]:
    k = np.flatnonzero(mask)
    return int(rows[k[0]]) if len(k) else None


def _censored(tau: float, h: float, period: int, ends: Dict[int, float]) -> bool:
    """True if (tau, tau + h] runs past the period's last tracking row (excluded whatever happened)."""
    return _tick(tau) + _tick(h) > _tick(ends[int(period)])
