"""P6 models, LOMO and contrasts on the core evaluation library (results/p6_plan.md "Models", "Decision").

Same models, folds, metrics, bootstrap and wording as ``experiments/p6_breakdowns/evaluate.py``:
logistic L2 C = 1 standardised on training folds, match-level percentile bootstrap (2,000, seed
20261213), moment-weighted; the primary BD - B uses P6's exact supported sentence.
"""
from __future__ import annotations

from typing import Dict, Mapping, Sequence

import numpy as np

from experiments.core import evaluation as Ev

from .features import B_FEATURES, D_FEATURES, D_STATIC, R_FEATURES, R_STATIC

MODELS: Dict[str, tuple] = {
    'B': B_FEATURES,
    'BD': B_FEATURES + D_FEATURES,
    'BDR': B_FEATURES + D_FEATURES + R_FEATURES,
    'BDs': B_FEATURES + D_STATIC,
    'BRs': B_FEATURES + R_STATIC,
    'BR': B_FEATURES + R_FEATURES,
}
ALL_FEATURES = tuple(dict.fromkeys(f for v in MODELS.values() for f in v))
HOLDER_NEAR_M = 1.0
SUPPORTED = 'the defensive-structure features add value under this design'
NOT_ESTABLISHED = Ev.NOT_ESTABLISHED


def decision(ci: Mapping[str, float], supported: str = SUPPORTED) -> str:
    return Ev.decision(ci, supported)


def table(rows, y_cols):
    return Ev.table(rows, ALL_FEATURES, y_cols, extra=('holder_ball_m',))


def subset(t, mask):
    return {k: v[mask] for k, v in t.items()}


def fit_all(t, y, matches, names) -> Dict[str, np.ndarray]:
    return {n: Ev.lomo_predict(t, MODELS[n], y, matches) for n in names}


def contrast(t, preds, a, b, y, matches, supported: str = Ev.ADDS_VALUE):
    return Ev.contrast(t, preds, a, b, y, matches, supported)


def evaluate(t_all, y: str, eval_matches: Sequence[str], idsse: Sequence[str], metrica: Sequence[str],
             primary: bool = False) -> Dict[str, object]:
    t, matches = Ev.labelled(t_all, y, eval_matches)
    preds = fit_all(t, y, matches, MODELS)
    near = np.isfinite(t['holder_ball_m']) & (t['holder_ball_m'] <= HOLDER_NEAR_M)
    tn = subset(t, near)
    pn = fit_all(tn, y, matches, ('B', 'BD'))
    clf = Ev.make_model().fit(np.column_stack([t[f] for f in MODELS['BD']]).astype(float), t[y])
    main = contrast(t, preds, 'BD', 'B', y, matches, SUPPORTED if primary else Ev.ADDS_VALUE)
    if not primary:
        main['decision'] = 'descriptive (not a decision): ' + main['decision']
    return {
        'n': int(len(t[y])), 'positives': int(t[y].sum()),
        'rates': {m: float(t[y][t['match_id'] == m].mean()) for m in matches},
        'pooled': {n: Ev.metrics(t[y], p) for n, p in preds.items()},
        'per_match': {n: {m: Ev.metrics(t[y][t['match_id'] == m], p[t['match_id'] == m]) for m in matches}
                      for n, p in preds.items()},
        'BD_vs_B': main,
        'BDR_vs_BD': contrast(t, preds, 'BDR', 'BD', y, matches),
        'BD_vs_BDs': contrast(t, preds, 'BD', 'BDs', y, matches),
        'BR_vs_B': contrast(t, preds, 'BR', 'B', y, matches),
        'BR_vs_BRs': contrast(t, preds, 'BR', 'BRs', y, matches),
        'idsse_only': contrast(t, preds, 'BD', 'B', y, [m for m in matches if m in idsse]),
        'metrica_only': contrast(t, preds, 'BD', 'B', y, [m for m in matches if m in metrica]),
        'holder_near': {**contrast(tn, pn, 'BD', 'B', y, matches), 'n': int(near.sum()),
                        'excluded_far': int((t['holder_ball_m'] > HOLDER_NEAR_M).sum()),
                        'excluded_ball_untracked': int(np.isnan(t['holder_ball_m']).sum())},
        'bd_coefficients': dict(zip(MODELS['BD'], clf.named_steps['lr'].coef_[0].tolist())),
        'reliability': {n: Ev.reliability(t[y], p) for n, p in preds.items()},
    }
