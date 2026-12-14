"""One command for P3: extract -> calibrate (Game 1) -> label -> CV -> secondary -> report.

    python -B -X utf8 -m experiments.p3_pass_robustness.run [--workers N] [--skip-secondary]

Writes results/p3_experiment.md and results/p3_figures/*.png. Intermediate tables
are cached under TEMPO_DATA_DIR/cache/p3/ (never in git), so a rerun is fast.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import platform
import time
from typing import Dict, List

import numpy as np

from . import calibrate as C
from . import cv
from . import dataset as D
from . import extract as E
from . import features as Fe
from . import labelrun as LR
from . import secondary as S2
from .paths import cache_dir

EVAL_MATCHES = tuple(m for m in E.ALL_MATCHES if m != E.DEV_MATCH)
IDSSE = tuple(m for m in EVAL_MATCHES if m.startswith('DFL-'))
METRICA = tuple(m for m in EVAL_MATCHES if m.startswith('metrica'))


def _table(records, labels) -> Dict[str, np.ndarray]:
    lab = np.array([labels[r.key()]['label'] for r in records])
    t = {'match_id': np.array([r.match_id for r in records]), 'y': np.array([r.y for r in records]),
            'distance_m': np.array([r.distance_m for r in records]),
            'abs_angle_rad': np.array([r.abs_angle_rad for r in records]),
            'progress_m': np.array([r.progress_m for r in records]),
            'ppcf_logit': np.array([Fe.ppcf_logit(r.ppcf) for r in records]),
            'ppcf': np.array([r.ppcf for r in records]),
            'is_robust': (lab == 'robust').astype(float), 'is_fragile': (lab == 'fragile').astype(float),
            'label': lab}
    t['ppcf_logit_sq'] = t['ppcf_logit'] ** 2
    t['distance_sq'] = t['distance_m'] ** 2
    t['distance_x_angle'] = t['distance_m'] * t['abs_angle_rad']
    return t


def _contrast(table, preds, a: str, b: str, matches) -> Dict[str, object]:
    y, mids = table['y'], table['match_id']
    la, lb = cv.per_pass_logloss(y, preds[a]), cv.per_pass_logloss(y, preds[b])
    rows = cv.per_match_deltas(mids, la, lb, matches)
    ci = cv.bootstrap_ci([r['delta'] for r in rows], [r['n'] for r in rows])
    return {'a': a, 'b': b, 'per_match': rows, 'ci': ci, 'decision': cv.decision(ci)}


def evaluate(table) -> Dict[str, object]:
    ev = np.isin(table['match_id'], EVAL_MATCHES)
    t = {k: v[ev] for k, v in table.items()}
    preds = {m: cv.lomo_predict(t, m, EVAL_MATCHES) for m in cv.MODELS}
    pooled = {m: cv.metrics(t['y'], p) for m, p in preds.items()}
    per_match = {m: {mid: cv.metrics(t['y'][t['match_id'] == mid], p[t['match_id'] == mid])
                     for mid in EVAL_MATCHES} for m, p in preds.items()}
    out = {'pooled': pooled, 'per_match': per_match,
           'primary': _contrast(t, preds, 'R', 'B1', EVAL_MATCHES),
           'ablation': _contrast(t, preds, 'A', 'B0', EVAL_MATCHES),
           'idsse_only': _contrast(t, preds, 'R', 'B1', IDSSE),
           'metrica_only': _contrast(t, preds, 'R', 'B1', METRICA),
           'reliability': {m: cv.reliability(t['y'], p) for m, p in preds.items()}}
    # Post-hoc exploratory: flexible baseline with and without the label.
    for m in cv.EXPLORATORY:
        preds[m] = cv.lomo_predict(t, m, EVAL_MATCHES)
    out['exploratory'] = {'pooled': {m: cv.metrics(t['y'], preds[m]) for m in cv.EXPLORATORY},
                          'Rx_vs_B1x': _contrast(t, preds, 'Rx', 'B1x', EVAL_MATCHES),
                          'B1x_vs_B1': _contrast(t, preds, 'B1x', 'B1', EVAL_MATCHES)}
    # Coefficients of R fitted on all evaluation matches (descriptive only).
    X = cv.design(t, 'R')
    clf = cv.make_model(*cv.MODELS['R']).fit(X, t['y'])
    names = list(cv.MODELS['R'][0] + cv.MODELS['R'][1])
    out['r_coefficients'] = dict(zip(names, clf.named_steps['lr'].coef_[0].tolist()))
    return out


def label_distribution(table) -> Dict[str, object]:
    rows = {}
    for mid in EVAL_MATCHES:
        sel = table['match_id'] == mid
        rows[mid] = {lab: {'n': int((table['label'][sel] == lab).sum()),
                           'completion': (float(table['y'][sel][table['label'][sel] == lab].mean())
                                          if (table['label'][sel] == lab).any() else None)}
                     for lab in ('robust', 'fragile', 'closed')}
    ev = np.isin(table['match_id'], EVAL_MATCHES)
    rows['all'] = {lab: {'n': int((table['label'][ev] == lab).sum()),
                         'completion': float(table['y'][ev][table['label'][ev] == lab].mean())
                         if (table['label'][ev] == lab).any() else None}
                   for lab in ('robust', 'fragile', 'closed')}
    by_outcome = {o: dict(Counter(table['label'][ev & (table['y'] == yv)].tolist()))
                  for o, yv in (('complete', 1), ('incomplete', 0))}
    return {'per_match': rows, 'by_outcome': by_outcome}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m experiments.p3_pass_robustness.run')
    ap.add_argument('--workers', type=int, default=LR.DEFAULT_WORKERS)
    ap.add_argument('--skip-secondary', action='store_true')
    args = ap.parse_args(argv)
    timing: Dict[str, float] = {}
    t0 = time.time()

    print('[1/6] extract (cached after first run)', flush=True)
    E.extract_all(workers=4)
    timing['extract_s'] = time.time() - t0

    print('[2/6] calibration on metrica_game_1', flush=True)
    t = time.time()
    if not C.FROZEN_PATH.exists():
        C.run()
    st = C.load_frozen()
    frozen = json.loads(C.FROZEN_PATH.read_text(encoding='utf-8'))
    timing['calibration_s'] = frozen.get('calibration_seconds', time.time() - t)

    print('[3/6] build pass tables, snap, features', flush=True)
    t = time.time()
    records: List = []
    exclusions, diags = {}, {}
    for mid in EVAL_MATCHES:
        recs, excl, diag = D.build_match(mid)
        records.extend(recs)
        exclusions[mid], diags[mid] = dict(excl), diag
    timing['dataset_s'] = time.time() - t

    print(f'[4/6] RTON labels for {len(records)} passes ({args.workers} workers)', flush=True)
    t = time.time()
    labels = LR.label_records(records, st, 'primary', workers=args.workers)
    timing['label_primary_s'] = time.time() - t
    t = time.time()
    labels_u = LR.label_records(records, st, 'uniform', workers=args.workers)
    timing['label_uniform_s'] = time.time() - t
    final = []
    for r in records:
        if labels[r.key()]['label'] is None:
            exclusions[r.match_id]['rton_unknown'] = exclusions[r.match_id].get('rton_unknown', 0) + 1
        elif r.ppcf is None:
            exclusions[r.match_id]['ppcf_unavailable'] = exclusions[r.match_id].get('ppcf_unavailable', 0) + 1
        else:
            final.append(r)
    secs = np.array([labels[r.key()]['seconds'] for r in records])
    reasons = Counter(labels[r.key()]['reason'] for r in records)

    print('[5/6] leave-one-match-out evaluation', flush=True)
    t = time.time()
    table = _table(final, labels)
    results = evaluate(table)
    dist = label_distribution(table)
    usable_u = [r for r in final if labels_u[r.key()]['label'] is not None]
    table_u = _table(usable_u, labels_u)
    sens = evaluate(table_u)
    dist_u = label_distribution(table_u)
    timing['evaluation_s'] = time.time() - t

    secondary = None
    if not args.skip_secondary:
        print('[6/6] secondary two-pass analysis', flush=True)
        t = time.time()
        secondary = S2.run(final, EVAL_MATCHES, st, args.workers)
        timing['secondary_s'] = time.time() - t
    timing['total_wall_s'] = time.time() - t0

    payload = {
        'frozen': frozen, 'exclusions': exclusions, 'diagnostics': diags,
        'counts': {mid: {'final': int((table['match_id'] == mid).sum()),
                         'complete': int(table['y'][table['match_id'] == mid].sum())} for mid in EVAL_MATCHES},
        'label_seconds': {'mean': float(secs.mean()), 'median': float(np.median(secs)),
                          'p95': float(np.quantile(secs, 0.95)), 'sum': float(secs.sum())},
        'label_reasons': dict(reasons), 'results': results, 'distribution': dist,
        'sensitivity': {'results': sens, 'distribution': dist_u, 'n': len(usable_u)},
        'secondary': secondary, 'timing': timing,
        'environment': {'python': platform.python_version(), 'machine': platform.machine(),
                        'processor': platform.processor(), 'workers': args.workers},
    }
    (cache_dir() / 'p3_results.json').write_text(json.dumps(payload, indent=1, default=str), encoding='utf-8')
    from . import report
    report.write(payload)
    print(f"done: decision = {results['primary']['decision']}; CI = "
          f"[{results['primary']['ci']['lo']:.4f}, {results['primary']['ci']['hi']:.4f}]", flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
