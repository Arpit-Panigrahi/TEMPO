"""P7 models, LOMO and contrasts on the core evaluation library (results/p7_plan.md "Models", "Decision").

Logistic L2 C = 1 standardised on the training folds (core ``lomo_predict``), paired match-level
percentile bootstrap (2,000, seed 20261213, moment-weighted; core ``contrast``). The single primary
contrast BPR - BP on ``loss_5s`` carries the registered sentence; every other contrast is labelled
descriptive and can never change the decision.
"""
from __future__ import annotations

from typing import Dict, Mapping, Sequence

import numpy as np

from experiments.core import evaluation as Ev

from .features import B_FEATURES, DESCRIPTIVE, P_FEATURES, R_FEATURES, R_STATIC

MODELS: Dict[str, tuple] = {
    'B': B_FEATURES,
    'BP': B_FEATURES + P_FEATURES,
    'BPR': B_FEATURES + P_FEATURES + R_FEATURES,
    'BPRs': B_FEATURES + P_FEATURES + R_STATIC,
}
ALL_FEATURES = MODELS['BPR']
PRIMARY = ('BPR', 'BP')
PRIMARY_OUTCOME = 'loss_5s'
SUPPORTED = "the ball-holder's option features add value under this design"
NOT_ESTABLISHED = Ev.NOT_ESTABLISHED
DESCRIPTIVE_PREFIX = 'descriptive (not a decision): '
D1_BINS = (('<= -2', -np.inf, -2), ('-1', -1, -1), ('0', 0, 0), ('+1', 1, 1), ('>= +2', 2, np.inf))


def decision(ci: Mapping[str, float]) -> str:
    return Ev.decision(ci, SUPPORTED)


def table(rows, y_cols):
    return Ev.table(rows, ALL_FEATURES, y_cols, extra=DESCRIPTIVE)


def subset(t, mask):
    return {k: v[mask] for k, v in t.items()}


def fit_all(t, y, matches, names=tuple(MODELS)) -> Dict[str, np.ndarray]:
    return {n: Ev.lomo_predict(t, MODELS[n], y, matches) for n in names}


def descriptive_contrast(t, preds, a, b, y, matches) -> Dict[str, object]:
    c = Ev.contrast(t, preds, a, b, y, matches)
    c['decision'] = DESCRIPTIVE_PREFIX + c['decision']
    return c


def rate_by_d1(t, y) -> list:
    sel = t['r_avail_1s'] == 1.0
    out = []
    for name, lo, hi in D1_BINS:
        m = sel & (t['n_safe_d1s'] >= lo) & (t['n_safe_d1s'] <= hi)
        out.append({'bin': name, 'n': int(m.sum()), 'rate': float(t[y][m].mean()) if m.any() else None})
    return out


def evaluate(t_all, y: str, eval_matches: Sequence[str], idsse: Sequence[str], metrica: Sequence[str]) -> Dict[str, object]:
    """Every registered model and contrast for outcome ``y``; the decision only for the primary pair."""
    t, matches = Ev.labelled(t_all, y, eval_matches)
    preds = fit_all(t, y, matches)
    primary = y == PRIMARY_OUTCOME
    main = (Ev.contrast(t, preds, *PRIMARY, y, matches, SUPPORTED) if primary
            else descriptive_contrast(t, preds, *PRIMARY, y, matches))
    both = (t['r_avail_1s'] == 1.0) & (t['r_avail_2s'] == 1.0)
    tb = subset(t, both)
    clf = Ev.make_model().fit(np.column_stack([t[f] for f in MODELS['BPR']]).astype(float), t[y])
    out = {
        'n': int(len(t[y])), 'positives': int(t[y].sum()),
        'rates': {m: float(t[y][t['match_id'] == m].mean()) for m in matches},
        'scores': {n: Ev.scores(t[y], p, t['match_id'], matches) for n, p in preds.items()},
        'BPR_vs_BP': main,
        'BP_vs_B': descriptive_contrast(t, preds, 'BP', 'B', y, matches),
        'BPR_vs_BPRs': descriptive_contrast(t, preds, 'BPR', 'BPRs', y, matches),
        'idsse_only': descriptive_contrast(t, preds, *PRIMARY, y, [m for m in matches if m in idsse]),
        'metrica_only': descriptive_contrast(t, preds, *PRIMARY, y, [m for m in matches if m in metrica]),
        'both_lags_available': {**descriptive_contrast(tb, fit_all(tb, y, matches, PRIMARY), *PRIMARY, y, matches),
                                'n': int(both.sum())},
        'bpr_coefficients': dict(zip(MODELS['BPR'], clf.named_steps['lr'].coef_[0].tolist())),
        'reliability': {n: Ev.reliability(t[y], p) for n, p in preds.items()},
        'rate_by_n_safe_d1s': rate_by_d1(t, y),
    }
    return out
