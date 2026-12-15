"""TEMPLATE features: moments and feature rows composed from core blocks.

Copy the template, then edit ``moment_spec`` (eligibility, lags, strata) and ``feature_row`` (which
blocks). Rules (enforced by ``tests/test_template.py`` and ``experiments/core/tests/test_isolation.py``):

* read tracking rows at or before the moment's t only (core blocks already do);
* never import outcome code, events or passes (no name containing "outcome", no ``load_events``);
* every value used for selection or sampling is decided before any outcome exists.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from experiments.core import moments as Mo
from experiments.core import possession as Po
from experiments.core.features import compose
from experiments.core.features import baseline as Bb
from experiments.core.features import pressure as Pb
from experiments.core.features import rton as Rb

LAGS_S = (1.0, 2.0)
SEED = 20261231                                   # TODO: your registered seed
FEATURES = Bb.B_FEATURES + Pb.p_features('p_') + Rb.r_features(LAGS_S)
Task = Tuple[str, str, int, str]


def moment_spec() -> Mo.MomentSpec:
    """TODO: your registered moment definition (here: P6's grid without the structure check)."""
    return Mo.MomentSpec(grid_s=1.0, lags_s=LAGS_S, exclude_ball_in_box=True, strata=Mo.THIRD_STRATA)


def prepare(trk, status: np.ndarray, cfg: Po.PossessionConfig, match_index: int, sample_size: int):
    return Mo.prepare(trk, status, cfg, moment_spec(), match_index, sample_size, SEED)


def option_tasks(trk, moments: Sequence[Mo.Moment], states: np.ndarray) -> List[Task]:
    return [(m.key(), lag, row, h) for m in moments for lag, row, h in Rb.demand(trk, m, states)]


def feature_row(trk, m: Mo.Moment, records) -> Optional[Dict[str, float]]:
    """One moment's features; None if a block is unavailable (the moment is then dropped)."""
    return compose(Bb.baseline(trk, m), Pb.pressure(trk, m, prefix='p_'), Rb.rton(trk, m, records))
