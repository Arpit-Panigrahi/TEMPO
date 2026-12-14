"""Fit P3b model R once and freeze it as a small JSON for the 064 Match Center.

    python -B -X utf8 -m v3.rton.empirical.product_readiness_064.fit_risk_model [--check]

Input: TEMPO_DATA_DIR/cache/p3/p3b_rows.json, written by ``experiments.p3b_moments.run``
(frozen P3b features, outcome joined). Output: ``risk_model_064.json`` next to this file,
holding only scaler means/scales, coefficients and intercepts (no data rows).

Models written:
- ``folds[M]``: model R fitted on the 8 evaluation matches other than M (the P3b
  leave-one-match-out fold). The screen scores match M only with ``folds[M]``.
- ``development``: model R fitted on all 9 evaluation matches. Used only for
  metrica_game_1, the calibration match, which none of the 9 contains.

The script re-derives the P3b out-of-fold predictions from the JSON and checks that they
equal ``experiments.p3b_moments.evaluate.lomo_predict`` and that pooled log-loss matches the
registered P3b result. ``--check`` compares a fresh fit with the committed JSON.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from typing import Dict, List, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[4]
for _p in (ROOT, ROOT / 'src'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from experiments.p3_pass_robustness import extract as E  # noqa: E402
from experiments.p3_pass_robustness.paths import cache_dir  # noqa: E402
from experiments.p3b_moments import evaluate as V  # noqa: E402

HERE = Path(__file__).resolve().parent
MODEL_PATH = HERE / 'risk_model_064.json'
FEATURES = tuple(V.MODELS['R'])
Y = 'turnover_3s'
EVAL_MATCHES = tuple(m for m in E.ALL_MATCHES if m != E.DEV_MATCH)
REGISTERED_POOLED_LOGLOSS_R = 0.3771  # results/p3b_experiment.md, rounded to 4 dp


def load_table(rows_path: Path):
    rows = json.loads(rows_path.read_text(encoding='utf-8'))
    keep = [r for r in rows if r['match_id'] in EVAL_MATCHES and r[Y] is not None]
    X = np.array([[float(r[f]) for f in FEATURES] for r in keep], dtype=float)
    y = np.array([int(r[Y]) for r in keep], dtype=int)
    mids = np.array([r['match_id'] for r in keep])
    return X, y, mids


def export(model, trained_on: Sequence[str], n_train: int, base_rate: float) -> Dict[str, object]:
    sc, lr = model.named_steps['scale'], model.named_steps['lr']
    # base_rate: turnover rate of the TRAINING rows only; the screen's "typical rate" and
    # badge thresholds use it, so no outcome of the scored match reaches the pre-pass view.
    return {'trained_on': sorted(trained_on), 'n_train': int(n_train), 'base_rate': float(base_rate),
            'mean': sc.mean_.tolist(), 'scale': sc.scale_.tolist(),
            'coef': lr.coef_[0].tolist(), 'intercept': float(lr.intercept_[0])}


def score(spec: Dict[str, object], X: np.ndarray) -> np.ndarray:
    z = (X - np.asarray(spec['mean'])) / np.asarray(spec['scale'])
    logit = z @ np.asarray(spec['coef']) + float(spec['intercept'])
    return 1.0 / (1.0 + np.exp(-logit))


def fit(rows_path: Path) -> Dict[str, object]:
    X, y, mids = load_table(rows_path)
    folds = {}
    for held in EVAL_MATCHES:
        tr = mids != held
        folds[held] = export(V.make_model().fit(X[tr], y[tr]), sorted(set(mids[tr])), tr.sum(), y[tr].mean())
    dev = export(V.make_model().fit(X, y), sorted(set(mids)), len(y), y.mean())
    return {
        'name': 'P3b model R (B1 + RTON option-set counts)', 'outcome': 'turnover_3s',
        'features': list(FEATURES),
        'estimator': 'StandardScaler + LogisticRegression(C=1, lbfgs, max_iter=2000)',
        'source': 'TEMPO_DATA_DIR/cache/p3/p3b_rows.json (experiments.p3b_moments.run)',
        'source_sha256': hashlib.sha256(rows_path.read_bytes()).hexdigest(),
        'n_rows': int(len(y)), 'base_rate': float(y.mean()),
        # Descriptive only (never shown on the screen): per-match rate and row count.
        'per_match_rate': {m: float(y[mids == m].mean()) for m in EVAL_MATCHES},
        'per_match_n': {m: int((mids == m).sum()) for m in EVAL_MATCHES},
        'development_match': E.DEV_MATCH, 'folds': folds, 'development': dev,
    }


def verify(spec: Dict[str, object], rows_path: Path) -> Dict[str, float]:
    """JSON-scored out-of-fold predictions must equal the P3b pipeline's LOMO predictions."""
    X, y, mids = load_table(rows_path)
    table = {f: X[:, i] for i, f in enumerate(FEATURES)}
    table['match_id'], table[Y] = mids, y
    ref = V.lomo_predict(table, FEATURES, Y, EVAL_MATCHES)
    ours = np.full(len(y), np.nan)
    for held in EVAL_MATCHES:
        f = spec['folds'][held]
        assert held not in f['trained_on'], held
        assert abs(f['base_rate'] - y[mids != held].mean()) < 1e-12, held
        ours[mids == held] = score(f, X[mids == held])
    max_abs = float(np.max(np.abs(ours - ref)))
    p = np.clip(ours, 1e-15, 1 - 1e-15)
    ll = float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
    assert max_abs < 1e-9, f'JSON scoring differs from P3b LOMO predictions by {max_abs}'
    assert round(ll, 4) == REGISTERED_POOLED_LOGLOSS_R, ll
    return {'max_abs_diff_vs_p3b_lomo': max_abs, 'pooled_oof_logloss': ll, 'n': int(len(y))}


def main(argv: List[str] = None) -> int:
    ap = argparse.ArgumentParser(prog='python -m v3.rton.empirical.product_readiness_064.fit_risk_model')
    ap.add_argument('--check', action='store_true', help='refit and compare with the committed JSON')
    args = ap.parse_args(argv)
    rows_path = cache_dir() / 'p3b_rows.json'
    spec = fit(rows_path)
    check = verify(spec, rows_path)
    text = json.dumps(spec, indent=1) + '\n'
    if args.check:
        same = MODEL_PATH.read_text(encoding='utf-8') == text
        print(json.dumps({**check, 'committed_json_identical': same}))
        return 0 if same else 1
    MODEL_PATH.write_text(text, encoding='utf-8')
    print(json.dumps({**check, 'bytes': len(text.encode()), 'path': str(MODEL_PATH.relative_to(ROOT))}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
