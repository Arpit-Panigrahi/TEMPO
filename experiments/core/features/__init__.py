"""Feature blocks, each a pure function of tracking rows at or before the moment's t.

| block | module | function | outputs |
| --- | --- | --- | --- |
| B | ``baseline`` | ``baseline(trk, m)`` | ``B_FEATURES`` (12): ball / holder geometry, speeds, pitch control, line, pressure |
| D | ``structure`` | ``defensive(trk, m, displaced_m)`` | ``d_features(lags)`` (6 static + 6 per lag) |
| P | ``pressure`` | ``pressure(trk, m, lag_s, prefix)`` | ``p_features(prefix)`` (9, P5's) |
| R | ``rton`` | ``rton(trk, m, records)`` | ``r_features(lags)`` (4 static + 4 deltas per lag + 1 flag per lag) |
| B1+ | ``openness`` | ``openness(trk, m)`` | ``OPENNESS_FEATURES`` (14) |

None of these modules reads an event field or a row after t, and none imports outcome code
(``experiments/core/tests/test_isolation.py`` enforces it). ``compose`` merges block outputs and
refuses a name collision.
"""
from __future__ import annotations

from typing import Dict, Mapping, Optional


class FeatureCollision(ValueError):
    pass


def compose(*parts: Optional[Mapping[str, float]]) -> Optional[Dict[str, float]]:
    """Merge block outputs; None if any block is unavailable; FeatureCollision on a duplicate name."""
    out: Dict[str, float] = {}
    for p in parts:
        if p is None:
            return None
        dup = set(out) & set(p)
        if dup:
            raise FeatureCollision(f'feature names collide: {sorted(dup)}')
        out.update(p)
    return out
