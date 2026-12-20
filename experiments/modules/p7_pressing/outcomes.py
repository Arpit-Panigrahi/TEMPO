"""P7 outcomes through the core outcome library (results/p7_plan.md "Outcomes").

``loss_5s`` (primary) and ``loss_3s`` are the core regain rule (a defending-team holder row in the
strict window ``(tau, tau + h]``), named from the attacking team's side, with per-outcome period-end
censoring. ``experiments.core.outcomes.labels.join`` is the only core outcome function used; it calls
the guard first and fails closed: outside a registered run only ``metrica_game_1`` is allowed.
"""
from __future__ import annotations

from typing import Dict, Sequence, Tuple

import numpy as np

from experiments.core.outcomes.labels import OutcomeSpec, join

HORIZONS_S = {'loss_5s': 5.0, 'loss_3s': 3.0}
PRIMARY = 'loss_5s'
Y_COLS = tuple(HORIZONS_S)


def spec(h: float) -> OutcomeSpec:
    return OutcomeSpec(box_entry_h=None, regain_h=h, shot_h=None)


def _rename(lab: Dict[str, object], name: str, h: float) -> Dict[str, object]:
    core = f'regain_{h:g}s'
    return {name: lab[core], f'{name}_reason': lab['regain_reason'], f'{name}_after_s': lab.get('regain_after_s')}


def label(trk, moments: Sequence, in_play: np.ndarray, states: np.ndarray,
          access) -> Tuple[Dict[str, Dict[str, object]], Dict[str, object]]:
    """{moment key: {loss_5s, loss_5s_reason, loss_5s_after_s, loss_3s, ...}} and per-outcome accounting."""
    out: Dict[str, Dict[str, object]] = {m.key(): {} for m in moments}
    info: Dict[str, object] = {'accounting': {}}
    for name, h in HORIZONS_S.items():
        lab, inf = join(trk, moments, in_play, states, access, spec(h))
        for k, v in lab.items():
            out[k].update(_rename(v, name, h))
        info['accounting'][name] = inf['accounting'][f'regain_{h:g}s']
    return out, info
