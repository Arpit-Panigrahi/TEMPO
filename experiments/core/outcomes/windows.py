"""Outcome windows (private helpers; only ``labels.join`` calls them, after the access check).

One timestamp convention for both data sources: a time ``x`` is in the window of a moment at
``tau`` iff ``tau < x <= tau + h``, compared exactly on the stored float64 seconds (tracking
``t``, and the event clock for shots). No tolerance on either bound: a row even a nanosecond after
``tau + h`` is outside.
"""
from __future__ import annotations

from typing import Dict, Optional

import numpy as np


def _in_window(x: float, tau: float, h: float) -> bool:
    """The single bound rule: tau < x <= tau + h."""
    return tau < x <= tau + h


def _period_ends(trk) -> Dict[int, float]:
    return {int(p): float(trk.t[np.flatnonzero(trk.period == p)[-1]]) for p in np.unique(trk.period)}


def _window_rows(trk, idx: int, h: float) -> np.ndarray:
    """Rows j > idx of idx's period with tau < t_j <= tau + h."""
    tau, per = float(trk.t[idx]), trk.period[idx]
    hi_t = tau + h
    hi = idx + 1
    n = len(trk.t)
    while hi < n and trk.period[hi] == per and float(trk.t[hi]) <= hi_t:
        hi += 1
    rows = np.arange(idx + 1, hi)
    return rows[trk.t[rows] > tau]


def _first(mask: np.ndarray, rows: np.ndarray) -> Optional[int]:
    k = np.flatnonzero(mask)
    return int(rows[k[0]]) if len(k) else None


def _censored(tau: float, h: float, period: int, ends: Dict[int, float]) -> bool:
    """True if (tau, tau + h] runs past the period's last tracking row (excluded whatever happened)."""
    return tau + h > ends[int(period)]
