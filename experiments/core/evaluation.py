"""Evaluation: LOMO logistic, paired match-level bootstrap, metrics, and the decision wording.

The primitives are P3b's / P3's, which the independent reviews verified:

* ``make_model``: standardise on the training folds only, logistic regression L2, C = 1, lbfgs,
  max_iter 2000 (P3b ``evaluate.make_model``).
* ``lomo_predict``: leave one evaluation match out; rows of any other match (Game 1) are in neither
  the train nor the test fold. Refuses an evaluation list that contains the development match.
* ``contrast``: paired per-moment log-loss difference a - b, its moment-weighted mean of per-match
  means, and the match-level percentile bootstrap (2,000 resamples, ``default_rng(20261213)``).
* ``scores``: log-loss, Brier, ROC-AUC and ECE (10 equal-width bins), per match and pooled.
* ``decision``: whole CI below 0 -> "<subject> adds value under this design" (or the module's exact
  supported sentence); otherwise exactly "an increment was not established".
"""
from __future__ import annotations

from typing import Dict, Mapping, Optional, Sequence

import numpy as np

from experiments.p3_pass_robustness import cv as P3CV
from experiments.p3b_moments import evaluate as V3

from .config import DEV_MATCH

ADDS_VALUE = 'adds value under this design'
NOT_ESTABLISHED = 'an increment was not established'
N_BOOT, SEED = P3CV.N_BOOT, P3CV.SEED

make_model = V3.make_model
lomo_splits = P3CV.lomo_splits
per_moment_logloss = P3CV.per_pass_logloss
metrics = P3CV.metrics
ece = P3CV.ece
reliability = P3CV.reliability
bootstrap_ci = P3CV.bootstrap_ci


class DevMatchInEvaluation(ValueError):
    pass


def _no_dev(matches: Sequence[str]) -> None:
    if DEV_MATCH in matches:
        raise DevMatchInEvaluation(f'{DEV_MATCH} is the development match and never enters a fit or a test')


def lomo_predict(table: Mapping[str, np.ndarray], features: Sequence[str], y_col: str,
                 eval_matches: Sequence[str]) -> np.ndarray:
    """Out-of-fold P(y = 1) for every row of an evaluation match (NaN elsewhere)."""
    _no_dev(eval_matches)
    return V3.lomo_predict(table, features, y_col, eval_matches)


def decision(ci: Mapping[str, float], supported: str = ADDS_VALUE) -> str:
    if not (supported.endswith(ADDS_VALUE) or supported.endswith('add value under this design')):
        raise ValueError(f'supported wording must end with "{ADDS_VALUE}" (or "add value under this design")')
    return supported if ci['hi'] < 0 else NOT_ESTABLISHED


def contrast(table: Mapping[str, np.ndarray], preds: Mapping[str, np.ndarray], a: str, b: str, y_col: str,
             matches: Sequence[str], supported: str = ADDS_VALUE, mask: Optional[np.ndarray] = None) -> Dict[str, object]:
    """Paired log-loss contrast a - b with the match-level bootstrap and the decision sentence."""
    _no_dev(matches)
    sel = np.ones(len(table[y_col]), dtype=bool) if mask is None else np.asarray(mask, dtype=bool)
    y, mids = table[y_col][sel], table['match_id'][sel]
    la, lb = per_moment_logloss(y, preds[a][sel]), per_moment_logloss(y, preds[b][sel])
    present = [m for m in matches if (mids == m).any()]
    rows = P3CV.per_match_deltas(mids, la, lb, present)
    ci = bootstrap_ci([r['delta'] for r in rows], [r['n'] for r in rows])
    return {'a': a, 'b': b, 'per_match': rows, 'ci': ci, 'decision': decision(ci, supported)}


def scores(y: np.ndarray, p: np.ndarray, match_ids: np.ndarray, matches: Sequence[str]) -> Dict[str, object]:
    """Pooled and per-match log-loss, Brier, AUC and ECE."""
    return {'pooled': metrics(y, p),
            'per_match': {m: metrics(y[match_ids == m], p[match_ids == m]) for m in matches if (match_ids == m).any()}}


def table(rows: Sequence[Mapping[str, object]], features: Sequence[str], y_cols: Sequence[str],
          extra: Sequence[str] = ()) -> Dict[str, np.ndarray]:
    """Column arrays from row dicts; a None outcome becomes NaN (excluded per outcome)."""
    t = {k: np.array([r[k] for r in rows], dtype=float) for k in tuple(features) + tuple(extra)}
    t['match_id'] = np.array([r['match_id'] for r in rows])
    for y in y_cols:
        t[y] = np.array([np.nan if r.get(y) is None else r[y] for r in rows], dtype=float)
    return t


def labelled(t_all: Mapping[str, np.ndarray], y: str, eval_matches: Sequence[str]):
    """Rows of evaluation matches with a defined ``y`` (as int), and the matches present."""
    _no_dev(eval_matches)
    keep = np.isin(t_all['match_id'], eval_matches) & np.isfinite(t_all[y])
    t = {k: v[keep] for k, v in t_all.items()}
    t[y] = t[y].astype(int)
    return t, [m for m in eval_matches if (t['match_id'] == m).any()]


UNDERPOWERED = 'underpowered'


def min_events(y, minimum: int, outcome: str = 'outcome') -> Optional[Dict[str, object]]:
    """Standard verdict when an outcome has too few events (positives or negatives) to evaluate.

    ``y`` holds binary labels; None and NaN are missing (excluded and counted in ``n_missing``); any
    other value raises. ``minimum`` must be an integer >= 1. Returns None if both classes have at least
    ``minimum`` events; otherwise a verdict whose ``decision`` is the registered ``NOT_ESTABLISHED``
    wording (never a claim of value). This is a **pooled** check: it does not guarantee that every
    cross-validation training fold contains both classes; fold support is the evaluator's check.
    """
    if isinstance(minimum, (bool, np.bool_)) or not isinstance(minimum, (int, np.integer)) or minimum < 1:
        raise ValueError(f'minimum must be an integer >= 1, not {minimum!r}')
    vals, missing = [], 0
    for v in y:
        if v is None or (isinstance(v, (float, np.floating)) and np.isnan(v)):
            missing += 1
        elif isinstance(v, (bool, np.bool_)) or v in (0, 1):
            vals.append(int(v))
        else:
            raise ValueError(f'{outcome}: labels must be 0 / 1 (or None / NaN for missing), not {v!r}')
    pos = sum(vals)
    neg = len(vals) - pos
    if min(pos, neg) >= minimum:
        return None
    return {'verdict': UNDERPOWERED, 'decision': NOT_ESTABLISHED, 'outcome': outcome, 'n': len(vals),
            'n_missing': missing, 'n_positive': pos, 'n_negative': neg, 'minimum': int(minimum),
            'reason': f'{outcome}: {min(pos, neg)} events in the rarer class < minimum {int(minimum)}; '
                      f'not evaluated ({NOT_ESTABLISHED})'}
