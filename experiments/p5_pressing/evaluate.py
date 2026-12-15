"""P5 models, leave-one-match-out CV and contrasts (results/p5_plan.md, "Models" and "Decision").

Model, folds, metrics and bootstrap are P3b's / P3's (``experiments.p3b_moments.evaluate``,
``experiments.p3_pass_robustness.cv``): logistic L2 C = 1, standardised on training folds only,
match-level percentile bootstrap, 2,000 resamples, seed 20261213.
"""
from __future__ import annotations

from typing import Dict, Mapping, Sequence

import numpy as np

from experiments.p3b_moments import evaluate as V
from experiments.p3b_moments import posthoc as PH
from experiments.p3b_moments.features import RTON_FEATURES

from .pressure import P_FEATURES
from .trajectory import D_FEATURES, EARLY_COUNTS


def _union(*groups: Sequence[str]) -> tuple:
    out = []
    for g in groups:
        out.extend(f for f in g if f not in out)
    return tuple(out)


B1PLUS = PH.MODELS['B1p']
S_FEATURES = _union(B1PLUS, RTON_FEATURES)
MODELS: Dict[str, tuple] = {
    'S': S_FEATURES,
    'SP': _union(S_FEATURES, P_FEATURES),
    'SPD': _union(S_FEATURES, P_FEATURES, D_FEATURES),
    'P': tuple(P_FEATURES),
    'PD': _union(P_FEATURES, D_FEATURES),
    'SPD_all': _union(S_FEATURES, P_FEATURES, D_FEATURES, EARLY_COUNTS),
}
ALL_FEATURES = _union(*MODELS.values())
BALL_NEAR_M = 2.0

lomo_splits = V.lomo_splits
bootstrap_ci = V.bootstrap_ci
decision_rule = V.decision


def decision(ci: Mapping[str, float]) -> str:
    return 'shrinkage adds value' if V.decision(ci) == 'adds value' else 'no evidence that shrinkage adds value'


def table(rows: Sequence[Mapping[str, object]], y_cols: Sequence[str]) -> Dict[str, np.ndarray]:
    t = {k: np.array([r[k] for r in rows], dtype=float) for k in ALL_FEATURES + ('carrier_ball_m',)}
    t['match_id'] = np.array([r['match_id'] for r in rows])
    for y in y_cols:
        t[y] = np.array([np.nan if r[y] is None else r[y] for r in rows], dtype=float)
    return t


def subset(t: Mapping[str, np.ndarray], mask: np.ndarray) -> Dict[str, np.ndarray]:
    return {k: v[mask] for k, v in t.items()}


def fit_all(t, y, matches, models=MODELS) -> Dict[str, np.ndarray]:
    return {name: V.lomo_predict(t, feats, y, matches) for name, feats in models.items()}


def contrast(t, preds, a, b, y, matches) -> Dict[str, object]:
    out = V.contrast(t, preds, a, b, y, matches)
    out['decision'] = decision(out['ci'])
    return out


def evaluate(t_all: Mapping[str, np.ndarray], y: str, eval_matches: Sequence[str], idsse: Sequence[str],
             metrica: Sequence[str]) -> Dict[str, object]:
    keep = np.isin(t_all['match_id'], eval_matches) & np.isfinite(t_all[y])
    t = subset(t_all, keep)
    t[y] = t[y].astype(int)
    matches = [m for m in eval_matches if (t['match_id'] == m).any()]
    preds = fit_all(t, y, matches)
    near = np.isfinite(t['carrier_ball_m']) & (t['carrier_ball_m'] <= BALL_NEAR_M)
    tn = subset(t, near)
    pn = fit_all(tn, y, matches, {k: MODELS[k] for k in ('SP', 'SPD')})
    clf = V.make_model().fit(np.column_stack([t[f] for f in MODELS['SPD']]).astype(float), t[y])
    return {
        'n': int(len(t[y])), 'positives': int(t[y].sum()),
        'pooled': {name: V.metrics(t[y], p) for name, p in preds.items()},
        'per_match': {name: {m: V.metrics(t[y][t['match_id'] == m], p[t['match_id'] == m]) for m in matches}
                      for name, p in preds.items()},
        'primary': contrast(t, preds, 'SPD', 'SP', y, matches),
        'SP_vs_S': contrast(t, preds, 'SP', 'S', y, matches),
        'PD_vs_P': contrast(t, preds, 'PD', 'P', y, matches),
        'SPDall_vs_SP': contrast(t, preds, 'SPD_all', 'SP', y, matches),
        'idsse_only': contrast(t, preds, 'SPD', 'SP', y, [m for m in matches if m in idsse]),
        'metrica_only': contrast(t, preds, 'SPD', 'SP', y, [m for m in matches if m in metrica]),
        'ball_near': {**contrast(tn, pn, 'SPD', 'SP', y, matches), 'n': int(near.sum()),
                      'excluded_far': int((t['carrier_ball_m'] > BALL_NEAR_M).sum()),
                      'excluded_ball_untracked': int(np.isnan(t['carrier_ball_m']).sum())},
        'spd_coefficients': dict(zip(MODELS['SPD'], clf.named_steps['lr'].coef_[0].tolist())),
        'reliability': {name: V.P3CV.reliability(t[y], p) for name, p in preds.items()},
    }


def primary_only(t_all, y, eval_matches) -> Dict[str, object]:
    """SPD - SP alone (used for the pre-registered regain_5s sensitivity)."""
    keep = np.isin(t_all['match_id'], eval_matches) & np.isfinite(t_all[y])
    t = subset(t_all, keep)
    t[y] = t[y].astype(int)
    matches = [m for m in eval_matches if (t['match_id'] == m).any()]
    preds = fit_all(t, y, matches, {k: MODELS[k] for k in ('SP', 'SPD')})
    return {'n': int(len(t[y])), 'positives': int(t[y].sum()), **contrast(t, preds, 'SPD', 'SP', y, matches)}
