"""Outcome-blind assembly of P6 moments and features for one match.

``prepare`` decides possession (causal), the grid, eligibility and the stratified sample.
``outcome_free_features`` computes B, D and (given option-set records) R for one moment.
Neither reads an event field or a row after the moment's t; outcomes are joined later by
``outcomes.join``. A moment's record exposes no outcome field.
"""
from __future__ import annotations

from typing import Dict, Mapping, Optional, Sequence

import numpy as np

from . import features as F
from . import inplay as IP
from . import moments as Mo
from . import possession as Po


def prepare(trk, status: np.ndarray, cfg: Po.PossessionConfig, displaced_m: float, match_index: int,
            sample_size: int) -> Dict[str, object]:
    in_play = IP.in_play(trk, status)
    states = Po.possession(trk, in_play, cfg)
    el = Mo.eligible(trk, in_play, states, displaced_m)
    sampled = Mo.sample(el['eligible'], match_index, sample_size)
    return {'in_play': in_play, 'states': states, 'grid': el['grid'], 'exclusions': el['exclusions'],
            'eligible': el['eligible'], 'sampled': sampled, 'directions': el['directions']}


def option_tasks(trk, moments: Sequence[Mo.Moment], states: np.ndarray):
    return [(m.key(), lag, row, h) for m in moments for lag, row, h in F.option_task(trk, m, states)]


def outcome_free_features(trk, m: Mo.Moment, displaced_m: float,
                          records: Optional[Mapping[str, Mapping[str, object]]]) -> Optional[Dict[str, float]]:
    """B + D (+ R when ``records`` is given) for one moment, or None if pitch control is unavailable."""
    b = F.baseline(trk, m)
    if b is None:
        return None
    out = {**b, **F.defensive(trk, m, displaced_m), 'holder_ball_m': F.holder_ball_m(trk, m)}
    if records is not None:
        out.update(F.rton(trk, m, records))
    return out


def moment_row(m: Mo.Moment) -> Dict[str, object]:
    """Identification fields carried into the analysis table (no outcome)."""
    return {'match_id': m.match_id, 'key': m.key(), 'idx': m.idx, 'period': m.period, 't': m.t,
            'team': m.team, 'third': m.third}
