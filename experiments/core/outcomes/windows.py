"""Outcome windows: rows j of t's period with tau < t_j <= tau + h (strict lower bound)."""
from __future__ import annotations

from typing import Dict, Optional

import numpy as np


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


def censored(tau: float, h: float, period: int, ends: Dict[int, float]) -> bool:
    """True if (tau, tau + h] runs past the period's last tracking row (excluded whatever happened)."""
    return tau + h > ends[int(period)]
