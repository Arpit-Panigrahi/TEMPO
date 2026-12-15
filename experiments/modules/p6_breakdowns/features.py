"""P6 moments and features (B, D, R) composed from core blocks (results/p6_plan.md, unchanged).

* Moments: ``core.moments`` with P6's spec: 1 s grid, lags 1 s and 2 s, ball-in-box excluded, the
  extra eligibility check ``structure_unavailable`` (core D), strata = ball third, seed 20261215.
* Features: core B (12), core D at lags 1 s / 2 s (18), core R anchored on each lag's holder (14),
  plus the descriptive ``holder_ball_m``.

Outcome-free and event-free: nothing here imports outcome code or reads a row after t.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from experiments.core import moments as Mo
from experiments.core import possession as Po
from experiments.core.features import compose
from experiments.core.features import baseline as Bb
from experiments.core.features import rton as Rb
from experiments.core.features import structure as Db

LAGS_S = (1.0, 2.0)
B_FEATURES = Bb.B_FEATURES
D_STATIC = Db.STATIC
D_FEATURES = Db.d_features(LAGS_S)
R_STATIC = Rb.R_STATIC
R_FEATURES = Rb.r_features(LAGS_S)
R_DELTA = tuple(f for f in R_FEATURES if f not in R_STATIC)
ELIGIBILITY_ORDER = Mo.BUILTIN_ORDER + ('structure_unavailable',)
THIRDS = Mo.THIRDS
Task = Tuple[str, str, int, str]     # (moment key, lag name, row, holder id)


def moment_spec(displaced_m: float) -> Mo.MomentSpec:
    return Mo.MomentSpec(grid_s=1.0, grid_tol_s=0.1, lags_s=LAGS_S, exclude_ball_in_box=True,
                         require_teammates=True,
                         extra_checks=(('structure_unavailable', Db.structure_check(displaced_m)),),
                         strata=Mo.THIRD_STRATA)


def prepare(trk, status: np.ndarray, cfg: Po.PossessionConfig, displaced_m: float, match_index: int,
            sample_size: int) -> Dict[str, object]:
    return Mo.prepare(trk, status, cfg, moment_spec(displaced_m), match_index, sample_size, Mo.SEED)


def option_tasks(trk, moments: Sequence[Mo.Moment], states: np.ndarray) -> List[Task]:
    return [(m.key(), lag, row, h) for m in moments for lag, row, h in Rb.demand(trk, m, states)]


def records_for(key: str, recs: Mapping[Tuple[str, str], Mapping[str, object]]) -> Dict[str, Dict[str, object]]:
    return {lag: {'row': r['row'], 'holder': r['holder'], 'options': r['options']}
            for (k, lag), r in recs.items() if k == key}


def outcome_free_features(trk, m: Mo.Moment, displaced_m: float,
                          records: Optional[Mapping[str, Mapping[str, object]]]) -> Optional[Dict[str, float]]:
    """B + D (+ R when ``records`` is given) for one moment, or None if pitch control is unavailable."""
    b = Bb.baseline(trk, m)
    if b is None:
        return None
    parts = [b, Db.defensive(trk, m, displaced_m), {'holder_ball_m': Bb.holder_ball_m(trk, m)}]
    if records is not None:
        parts.append(Rb.rton(trk, m, records))
    return compose(*parts)


def moment_row(m: Mo.Moment) -> Dict[str, object]:
    """Identification fields carried into the analysis table (no outcome)."""
    return {'match_id': m.match_id, 'key': m.key(), 'idx': m.idx, 'period': m.period, 't': m.t,
            'team': m.team, 'third': m.third}
