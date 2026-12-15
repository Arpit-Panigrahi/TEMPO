"""P6 outcomes through the core outcome library (results/p6_plan.md, "Outcomes"; unchanged).

``box_entry_10s`` (primary, possession-maintained), ``regain_5s`` and ``shot_10s`` with strict
``(tau, tau + h]`` windows and period-end censoring. Guarded: dev mode allows Game 1 only.
"""
from __future__ import annotations

from typing import Dict, Mapping, Optional, Sequence, Tuple

import numpy as np

from experiments.core.outcomes.labels import OutcomeSpec, join

SPEC = OutcomeSpec(box_entry_h=10.0, regain_h=5.0, shot_h=10.0)
Y_COLS = ('box_entry_10s', 'shot_10s', 'regain_5s')


def label(trk, moments: Sequence, in_play: np.ndarray, states: np.ndarray, access,
          events: Optional[Sequence[Mapping[str, object]]] = None,
          offsets: Optional[Mapping[int, float]] = None) -> Tuple[Dict[str, Dict[str, object]], Dict[str, object]]:
    return join(trk, moments, in_play, states, access, SPEC, events, offsets)
