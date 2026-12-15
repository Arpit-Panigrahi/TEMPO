"""TEMPLATE outcomes: always through the core library, so bounds, censoring and the guard are shared.

``join`` raises ``OutcomeAccessError`` unless ``access`` is a dev access on Game 1 or a registered
access issued by the batch runner after the freeze check.
"""
from __future__ import annotations

from experiments.core.outcomes.labels import OutcomeSpec, join

SPEC = OutcomeSpec(box_entry_h=None, regain_h=5.0, shot_h=None)     # TODO: your registered outcomes
PRIMARY = 'regain_5s'


def label(trk, moments, in_play, states, access):
    return join(trk, moments, in_play, states, access, SPEC)
