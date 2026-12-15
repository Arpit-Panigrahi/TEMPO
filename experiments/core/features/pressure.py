"""Block P: pressure kinematics on the ball holder (P5's ``pressure.pressure_features``), rows <= t only.

P5 computed these on the eventual passer at t*; the core anchors them on the **holder committed at
t** (the P5 review's HIGH finding). The arithmetic is P5's.

| feature | definition |
| --- | --- |
| ``nearest_def_m`` | distance from the holder to the nearest tracked defender |
| ``nearest_def_closing_mps`` | that defender's closing speed (positive = closing) |
| ``opp_within_5m``, ``opp_within_10m`` | defenders within 5 / 10 m of the holder |
| ``closing_5m_mean_mps``, ``closing_10m_mean_mps`` | mean closing speed of those defenders (0 if none) |
| ``def_hull_m2`` | hull area of the defending outfield players (NaN if < 4 tracked defenders) |
| ``def_hull_d1s_m2`` | hull(t) - hull(t - 1 s) (NaN if either is unavailable) |
| ``carrier_speed_mps`` | holder speed |

``def_hull_m2`` has the same name as a D feature (a near-identical definition); when both blocks are
composed, P is given a prefix (``pressure(trk, m, prefix='p_')``) so names never collide.
"""
from __future__ import annotations

from typing import Dict

from experiments.p5_pressing.pressure import P_FEATURES, pressure_features


def p_features(prefix: str = ''):
    return tuple(prefix + f for f in P_FEATURES)


def pressure(trk, m, lag_s: float = 1.0, prefix: str = '') -> Dict[str, float]:
    out = pressure_features(trk, m.idx, m.lag_row(lag_s), m.holder_id, m.direction)
    return {prefix + k: v for k, v in out.items()}
