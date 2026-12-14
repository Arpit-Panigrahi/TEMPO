"""Models, leave-one-match-out CV, metrics and the match-level bootstrap (results/p3_plan.md)."""
from __future__ import annotations

from typing import Dict, Iterable, List, Sequence, Tuple

import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

SEED = 20261213
N_BOOT = 2000
EPS = 1e-15

B0 = ('distance_m', 'abs_angle_rad', 'progress_m')
PPCF = ('ppcf_logit',)
LABEL_DUMMIES = ('is_robust', 'is_fragile')  # closed is the reference
MODELS: Dict[str, Tuple[Tuple[str, ...], Tuple[str, ...]]] = {
    # name: (continuous, unscaled)
    'B0': (B0, ()),
    'B1': (B0 + PPCF, ()),
    'R': (B0 + PPCF, LABEL_DUMMIES),
    'A': (B0, LABEL_DUMMIES),
}


# Post-hoc, exploratory (not pre-registered): a more flexible baseline, to see whether the
# label only corrects B1's linear-in-logit pitch-control and distance terms.
FLEX = ('ppcf_logit_sq', 'ppcf', 'distance_sq', 'distance_x_angle')
EXPLORATORY: Dict[str, Tuple[Tuple[str, ...], Tuple[str, ...]]] = {
    'B1x': (B0 + PPCF + FLEX, ()),
    'Rx': (B0 + PPCF + FLEX, LABEL_DUMMIES),
}
MODELS_ALL = {**MODELS, **EXPLORATORY}


def make_model(continuous: Sequence[str], unscaled: Sequence[str]) -> Pipeline:
    cont_idx = list(range(len(continuous)))
    raw_idx = list(range(len(continuous), len(continuous) + len(unscaled)))
    parts = [('scale', StandardScaler(), cont_idx)]
    if raw_idx:
        parts.append(('raw', 'passthrough', raw_idx))
    return Pipeline([('cols', ColumnTransformer(parts)),
                     ('lr', LogisticRegression(C=1.0, solver='lbfgs', max_iter=2000))])


def design(table: Dict[str, np.ndarray], model: str) -> np.ndarray:
    cont, raw = MODELS_ALL[model]
    return np.column_stack([table[c] for c in cont + raw]).astype(float)


def lomo_splits(match_ids: Sequence[str], eval_matches: Sequence[str]) -> List[Tuple[str, np.ndarray, np.ndarray]]:
    """(held_out, train_mask, test_mask) per evaluation match. Rows of other matches are in neither."""
    m = np.asarray(match_ids)
    evals = list(eval_matches)
    in_eval = np.isin(m, evals)
    return [(held, in_eval & (m != held), m == held) for held in evals]


def lomo_predict(table: Dict[str, np.ndarray], model: str, eval_matches: Sequence[str]) -> np.ndarray:
    """Out-of-fold P(complete) for every row of an evaluation match (NaN elsewhere)."""
    y = table['y']
    pred = np.full(len(y), np.nan)
    X = design(table, model)
    for _, tr, te in lomo_splits(table['match_id'], eval_matches):
        clf = make_model(*MODELS_ALL[model]).fit(X[tr], y[tr])
        pred[te] = clf.predict_proba(X[te])[:, 1]
    return pred


def per_pass_logloss(y: np.ndarray, p: np.ndarray) -> np.ndarray:
    p = np.clip(p, EPS, 1 - EPS)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def ece(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    edges = np.linspace(0, 1, bins + 1)
    which = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    total = 0.0
    for b in range(bins):
        sel = which == b
        if sel.any():
            total += sel.sum() * abs(p[sel].mean() - y[sel].mean())
    return float(total / len(y))


def metrics(y: np.ndarray, p: np.ndarray) -> Dict[str, float]:
    return {'n': int(len(y)), 'log_loss': float(per_pass_logloss(y, p).mean()),
            'brier': float(brier_score_loss(y, p)),
            'auc': float(roc_auc_score(y, p)) if len(set(y.tolist())) == 2 else float('nan'),
            'ece': ece(y, p)}


def per_match_deltas(match_ids: np.ndarray, loss_a: np.ndarray, loss_b: np.ndarray,
                     matches: Sequence[str]) -> List[Dict[str, float]]:
    """Mean per-pass loss difference (a - b) and pass count for each held-out match."""
    out = []
    for m in matches:
        sel = match_ids == m
        out.append({'match_id': m, 'n': int(sel.sum()), 'delta': float((loss_a[sel] - loss_b[sel]).mean())})
    return out


def weighted_delta(deltas: Sequence[float], counts: Sequence[int]) -> float:
    d, n = np.asarray(deltas, float), np.asarray(counts, float)
    return float((d * n).sum() / n.sum())


def bootstrap_ci(deltas: Sequence[float], counts: Sequence[int], n_boot: int = N_BOOT,
                 seed: int = SEED, level: float = 0.95) -> Dict[str, float]:
    """Match-level percentile bootstrap of the pass-weighted mean difference.

    Resampling matches and recomputing sum(per-pass differences) / passes over the
    resample equals weighting each sampled match's mean delta by its pass count.
    """
    d, n = np.asarray(deltas, float), np.asarray(counts, float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(d), size=(n_boot, len(d)))
    stats = (d[idx] * n[idx]).sum(axis=1) / n[idx].sum(axis=1)
    a = (1 - level) / 2
    return {'estimate': weighted_delta(d, n), 'lo': float(np.quantile(stats, a)),
            'hi': float(np.quantile(stats, 1 - a)), 'n_boot': n_boot, 'seed': seed}


def decision(ci: Dict[str, float]) -> str:
    return 'adds value' if ci['hi'] < 0 else 'no evidence of added value'


def reliability(y: np.ndarray, p: np.ndarray, bins: int = 10):
    edges = np.linspace(0, 1, bins + 1)
    which = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    rows = []
    for b in range(bins):
        sel = which == b
        if sel.any():
            rows.append((float(p[sel].mean()), float(y[sel].mean()), int(sel.sum())))
    return rows
