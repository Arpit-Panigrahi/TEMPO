"""P6 models, leave-one-match-out CV and contrasts (results/p6_plan.md, "Models" and "Decision").

Model, folds, metrics and bootstrap are P3b's / P3's (``experiments.p3b_moments.evaluate``,
``experiments.p3_pass_robustness.cv``): logistic L2 C = 1, standardised on training folds only,
match-level percentile bootstrap, 2,000 resamples, seed 20261213, moment-weighted.
"""
from __future__ import annotations

from typing import Dict, Mapping, Sequence

import numpy as np

from experiments.p3b_moments import evaluate as V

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
NOT_ESTABLISHED = 'an increment was not established'

lomo_splits = V.lomo_splits
bootstrap_ci = V.bootstrap_ci


def decision(ci: Mapping[str, float], supported: str = SUPPORTED) -> str:
    return supported if ci['hi'] < 0 else NOT_ESTABLISHED


def table(rows: Sequence[Mapping[str, object]], y_cols: Sequence[str]) -> Dict[str, np.ndarray]:
    t = {k: np.array([r[k] for r in rows], dtype=float) for k in ALL_FEATURES + ('holder_ball_m',)}
    t['match_id'] = np.array([r['match_id'] for r in rows])
    for y in y_cols:
        t[y] = np.array([np.nan if r[y] is None else r[y] for r in rows], dtype=float)
    return t


def subset(t: Mapping[str, np.ndarray], mask: np.ndarray) -> Dict[str, np.ndarray]:
    return {k: v[mask] for k, v in t.items()}


def fit_all(t, y, matches, names) -> Dict[str, np.ndarray]:
    return {n: V.lomo_predict(t, MODELS[n], y, matches) for n in names}


def contrast(t, preds, a, b, y, matches, supported: str = 'adds value under this design') -> Dict[str, object]:
    out = V.contrast(t, preds, a, b, y, matches)
    out['decision'] = decision(out['ci'], supported)
    return out


def labelled(t_all, y, eval_matches):
    keep = np.isin(t_all['match_id'], eval_matches) & np.isfinite(t_all[y])
    t = subset(t_all, keep)
    t[y] = t[y].astype(int)
    return t, [m for m in eval_matches if (t['match_id'] == m).any()]


def evaluate(t_all: Mapping[str, np.ndarray], y: str, eval_matches: Sequence[str], idsse: Sequence[str],
             metrica: Sequence[str], primary: bool = False) -> Dict[str, object]:
    t, matches = labelled(t_all, y, eval_matches)
    preds = fit_all(t, y, matches, MODELS)
    near = np.isfinite(t['holder_ball_m']) & (t['holder_ball_m'] <= HOLDER_NEAR_M)
    tn = subset(t, near)
    pn = fit_all(tn, y, matches, ('B', 'BD'))
    clf = V.make_model().fit(np.column_stack([t[f] for f in MODELS['BD']]).astype(float), t[y])
    main = contrast(t, preds, 'BD', 'B', y, matches, SUPPORTED if primary else 'adds value under this design')
    if not primary:
        main['decision'] = 'descriptive (not a decision): ' + main['decision']
    return {
        'n': int(len(t[y])), 'positives': int(t[y].sum()),
        'rates': {m: float(t[y][t['match_id'] == m].mean()) for m in matches},
        'pooled': {n: V.metrics(t[y], p) for n, p in preds.items()},
        'per_match': {n: {m: V.metrics(t[y][t['match_id'] == m], p[t['match_id'] == m]) for m in matches}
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
        'reliability': {n: V.P3CV.reliability(t[y], p) for n, p in preds.items()},
    }
