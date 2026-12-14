"""Models, leave-one-match-out CV and the match-level bootstrap for P3b.

Metric, bootstrap and decision primitives are P3's (``experiments.p3_pass_robustness.cv``),
which the independent review verified. All features are continuous and standardised on the
training folds only; logistic regression L2, C = 1, lbfgs, max_iter 2000.
"""
from __future__ import annotations

from typing import Dict, Mapping, Sequence

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from experiments.p3_pass_robustness import cv as P3CV

from .features import B0_FEATURES, PC_FEATURES, RTON_FEATURES

MODELS: Dict[str, tuple] = {
    'B0': B0_FEATURES,
    'B1': B0_FEATURES + PC_FEATURES,
    'R': B0_FEATURES + PC_FEATURES + RTON_FEATURES,
    'A': B0_FEATURES + RTON_FEATURES,
}
per_pass_logloss = P3CV.per_pass_logloss
bootstrap_ci = P3CV.bootstrap_ci
decision = P3CV.decision
metrics = P3CV.metrics
lomo_splits = P3CV.lomo_splits


def make_model() -> Pipeline:
    return Pipeline([('scale', StandardScaler()),
                     ('lr', LogisticRegression(C=1.0, solver='lbfgs', max_iter=2000))])


def lomo_predict(table: Mapping[str, np.ndarray], features: Sequence[str], y_col: str,
                 eval_matches: Sequence[str]) -> np.ndarray:
    y = table[y_col]
    X = np.column_stack([table[f] for f in features]).astype(float)
    pred = np.full(len(y), np.nan)
    for _, tr, te in lomo_splits(table['match_id'], eval_matches):
        if te.any():
            pred[te] = make_model().fit(X[tr], y[tr]).predict_proba(X[te])[:, 1]
    return pred


def contrast(table, preds, a: str, b: str, y_col: str, matches: Sequence[str]) -> Dict[str, object]:
    y, mids = table[y_col], table['match_id']
    la, lb = per_pass_logloss(y, preds[a]), per_pass_logloss(y, preds[b])
    present = [m for m in matches if (mids == m).any()]
    rows = P3CV.per_match_deltas(mids, la, lb, present)
    ci = bootstrap_ci([r['delta'] for r in rows], [r['n'] for r in rows])
    return {'a': a, 'b': b, 'per_match': rows, 'ci': ci, 'decision': decision(ci)}


def evaluate(table: Mapping[str, np.ndarray], y_col: str, eval_matches: Sequence[str],
             idsse: Sequence[str], metrica: Sequence[str]) -> Dict[str, object]:
    """Pooled and per-match metrics for every model, R - B1 (primary), A - B0, provider splits."""
    keep = np.isin(table['match_id'], eval_matches) & np.isfinite(table[y_col].astype(float))
    t = {k: v[keep] for k, v in table.items()}
    t[y_col] = t[y_col].astype(int)
    matches = [m for m in eval_matches if (t['match_id'] == m).any()]
    preds = {name: lomo_predict(t, feats, y_col, matches) for name, feats in MODELS.items()}
    per_match = {name: {m: metrics(t[y_col][t['match_id'] == m], p[t['match_id'] == m]) for m in matches}
                 for name, p in preds.items()}
    clf = make_model().fit(np.column_stack([t[f] for f in MODELS['R']]).astype(float), t[y_col])
    return {'n': int(len(t[y_col])), 'positives': int(t[y_col].sum()),
            'pooled': {name: metrics(t[y_col], p) for name, p in preds.items()},
            'per_match': per_match,
            'primary': contrast(t, preds, 'R', 'B1', y_col, matches),
            'ablation': contrast(t, preds, 'A', 'B0', y_col, matches),
            'idsse_only': contrast(t, preds, 'R', 'B1', y_col, [m for m in matches if m in idsse]),
            'metrica_only': contrast(t, preds, 'R', 'B1', y_col, [m for m in matches if m in metrica]),
            'reliability': {name: P3CV.reliability(t[y_col], p) for name, p in preds.items()},
            'r_coefficients': dict(zip(MODELS['R'], clf.named_steps['lr'].coef_[0].tolist()))}
