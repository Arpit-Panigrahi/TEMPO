"""Block B1+: teammate pitch-control summaries and openness counts (P3b post-hoc ``plus_features``).

The P3b review's stronger baseline, anchored on the **holder committed at t**, from the one-row
snapshot of t only. Returns None if the holder has no tracked teammate or pitch control is unavailable.

| feature | definition |
| --- | --- |
| ``pc_mean``, ``pc_median``, ``pc_min`` | attacking-team pitch control at the teammates' positions |
| ``pc_n_above_<70..99>`` | teammates with control above 0.70 / 0.80 / 0.90 / 0.95 / 0.99 |
| ``n_forward_teammates`` | teammates strictly ahead of the holder |
| ``n_mates_open_3m``, ``n_mates_open_5m`` | teammates with no defender within 3 / 5 m |
| ``opp_ring_10_15m`` | defenders between 10 and 15 m of the holder |
| ``carrier_ball_m`` | holder-ball distance (NaN if the ball is untracked); descriptive |
"""
from __future__ import annotations

from typing import Dict, Optional

import numpy as np

from experiments.p3b_moments.features import pitch_control_at
from experiments.p3b_moments.posthoc import PLUS_FEATURES, plus_features

from ..tracking import snapshot, teammates

OPENNESS_FEATURES = PLUS_FEATURES


def openness(trk, m) -> Optional[Dict[str, float]]:
    snap = snapshot(trk, m.idx)
    mates = teammates(snap, m.holder_id)
    if not mates:
        return None
    pts = np.array([snap.xy[0, snap.column(p)] for p in mates], dtype=float)
    if pitch_control_at(snap, m.team, pts) is None:
        return None
    return plus_features(snap, m.holder_id, m.direction)
