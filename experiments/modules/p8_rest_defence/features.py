"""P8 moments and features: core B and D plus the module's RD block (results/p8_plan.md).

* Moments: ``core.moments`` with the frozen spec. That is the 1 s grid with lags of 1 s and 2 s;
  ``ball_in_box`` switched off; the extra checks ``structure_unavailable`` (core D) and then
  ``rest_defence_unavailable`` (RD); and P6's seed and third strata. The sample is a **census**:
  every eligible moment.
* Features: B (12, in-possession team), RD (14, ``rd.py``), D (18, the opponent's structure, X = 13 m).
* No option set is needed for any predictive feature; the module's option demand is empty.

Outcome-free and event-free: nothing here imports outcome code or reads a row after t. The
exploratory post-turnover option count (``post_*``) is computed on the outcome side and is never
part of a feature row (tests/test_isolation.py).
"""
from __future__ import annotations

from typing import Dict, Mapping, Optional

import numpy as np

from experiments.core import moments as Mo
from experiments.core import possession as Po
from experiments.core.features import compose
from experiments.core.features import baseline as Bb
from experiments.core.features import structure as Db

from . import rd as RD

LAGS_S = (1.0, 2.0)
CENSUS = 10 ** 9                                  # sample size larger than any match: every eligible moment
B_FEATURES = Bb.B_FEATURES
RD_FEATURES = RD.rd_features(LAGS_S)
D_FEATURES = Db.d_features(LAGS_S)
FEATURES = B_FEATURES + RD_FEATURES + D_FEATURES
ELIGIBILITY_ORDER = Mo.BUILTIN_ORDER + ('structure_unavailable', 'rest_defence_unavailable')


def moment_spec(fz: Mapping[str, object]) -> Mo.MomentSpec:
    mo = fz['moments']
    return Mo.MomentSpec(grid_s=float(mo['grid_s']), grid_tol_s=float(mo['grid_tol_s']),
                         lags_s=tuple(float(x) for x in mo['lags_s']),
                         exclude_ball_in_box=bool(mo['exclude_ball_in_box']),
                         require_teammates=bool(mo['require_teammates']),
                         extra_checks=(('structure_unavailable', Db.structure_check(float(fz['structure']['displaced_m']))),
                                       ('rest_defence_unavailable', RD.rd_check(int(mo['min_outfield_in_possession'])))),
                         strata=Mo.StrataSpec(keys=('third',), levels={'third': tuple(mo['strata'])}))


def possession_config(fz: Mapping[str, object]) -> Po.PossessionConfig:
    return Po.PossessionConfig.from_frozen(fz)


def prepare(trk, status: np.ndarray, fz: Mapping[str, object], match_index: int) -> Dict[str, object]:
    """In play, possession, grid, eligibility and the census (outcome-blind)."""
    n = fz['moments']['sample_per_match']
    size = CENSUS if n == 'all' else int(n)
    return Mo.prepare(trk, status, possession_config(fz), moment_spec(fz), match_index, size,
                      int(fz['moments']['seed']))


def feature_row(trk, m: Mo.Moment, states: np.ndarray, fz: Mapping[str, object]) -> Optional[Dict[str, float]]:
    """B + RD + D for one moment; None if pitch control (B) or RD is unavailable."""
    return compose(Bb.baseline(trk, m),
                   RD.rest_defence(trk, m, states, int(fz['rd']['rear_block_k'])),
                   Db.defensive(trk, m, float(fz['structure']['displaced_m'])))


def moment_row(m: Mo.Moment) -> Dict[str, object]:
    """Identification fields carried into the analysis table (no outcome)."""
    return {'match_id': m.match_id, 'key': m.key(), 'idx': m.idx, 'period': m.period, 't': m.t,
            'team': m.team, 'third': m.third}
