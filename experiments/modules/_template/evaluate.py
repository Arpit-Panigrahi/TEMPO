"""TEMPLATE evaluation: models, the registered primary contrast and the exact decision wording."""
from __future__ import annotations

from typing import Dict, Sequence

from experiments.core import evaluation as Ev
from experiments.core.features import baseline as Bb

from .features import FEATURES

MODELS = {'B': Bb.B_FEATURES, 'BPR': FEATURES}                          # TODO: your registered models
PRIMARY = ('BPR', 'B')
SUPPORTED = 'the pressure and option features add value under this design'   # TODO: must end with "add(s) value under this design"


def evaluate(rows, y: str, matches: Sequence[str]) -> Dict[str, object]:
    t = Ev.table(rows, FEATURES, (y,))
    t, present = Ev.labelled(t, y, matches)
    preds = {n: Ev.lomo_predict(t, f, y, present) for n, f in MODELS.items()}
    return {'n': int(len(t[y])), 'positives': int(t[y].sum()),
            'scores': {n: Ev.scores(t[y], p, t['match_id'], present) for n, p in preds.items()},
            'primary': Ev.contrast(t, preds, PRIMARY[0], PRIMARY[1], y, present, SUPPORTED)}
