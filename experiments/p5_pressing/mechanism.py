"""Mechanism analysis (descriptive; association, not causation; results/p5_plan.md).

OLS of d_safe_1s = n_robust(t*) - n_safe(t* - 1 s) on pressure at t* - 1 s, with a
match-clustered bootstrap: resample the evaluation matches with replacement, take all their
moments, refit; 2,000 resamples, numpy default_rng(20261213), percentile 95% CI. No outcome.
"""
from __future__ import annotations

from typing import Dict, Mapping, Sequence

import numpy as np

SEED = 20261213
N_BOOT = 2000
RESPONSE = 'd_safe_1s'
ADJUSTED = ('opp_within_5m_m1', 'closing_5m_mean_m1', 'n_safe_m1')
UNADJUSTED = ('opp_within_5m_m1', 'closing_5m_mean_m1')
HEADLINE = ('opp_within_5m_m1', 'closing_5m_mean_m1')


def ols(X: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Coefficients [intercept, *slopes] by least squares."""
    A = np.column_stack([np.ones(len(y)), X])
    return np.linalg.lstsq(A, y, rcond=None)[0]


def clustered_bootstrap(X: np.ndarray, y: np.ndarray, clusters: np.ndarray, n_boot: int = N_BOOT,
                        seed: int = SEED) -> np.ndarray:
    """(n_boot, 1 + k) coefficients, resampling whole clusters with replacement."""
    ids = list(dict.fromkeys(clusters.tolist()))
    rows = {c: np.flatnonzero(clusters == c) for c in ids}
    rng = np.random.default_rng(seed)
    out = np.empty((n_boot, X.shape[1] + 1))
    for b in range(n_boot):
        pick = rng.integers(0, len(ids), size=len(ids))
        idx = np.concatenate([rows[ids[i]] for i in pick])
        out[b] = ols(X[idx], y[idx])
    return out


def fit(t: Mapping[str, np.ndarray], predictors: Sequence[str], matches: Sequence[str]) -> Dict[str, object]:
    sel = np.isin(t['match_id'], matches)
    X = np.column_stack([t[p][sel] for p in predictors]).astype(float)
    y = t[RESPONSE][sel].astype(float)
    cl = t['match_id'][sel]
    coef = ols(X, y)
    boot = clustered_bootstrap(X, y, cl)
    names = ('intercept',) + tuple(predictors)
    return {'n': int(len(y)), 'matches': len(set(cl.tolist())),
            'coef': {n: float(c) for n, c in zip(names, coef)},
            'ci': {n: [float(np.quantile(boot[:, i], 0.025)), float(np.quantile(boot[:, i], 0.975))]
                   for i, n in enumerate(names)}}


def reading(res: Mapping[str, object], name: str) -> str:
    lo, hi = res['ci'][name]
    if hi < 0:
        return 'pressure is associated with a subsequent drop in safe options'
    if lo > 0:
        return 'pressure is associated with a subsequent rise in safe options'
    return 'no clear association'


def run(t: Mapping[str, np.ndarray], eval_matches: Sequence[str], idsse: Sequence[str],
        metrica: Sequence[str]) -> Dict[str, object]:
    out = {'adjusted': fit(t, ADJUSTED, eval_matches), 'unadjusted': fit(t, UNADJUSTED, eval_matches),
           'idsse_adjusted': fit(t, ADJUSTED, idsse), 'metrica_adjusted': fit(t, ADJUSTED, metrica)}
    out['reading'] = {h: reading(out['adjusted'], h) for h in HEADLINE}
    return out
