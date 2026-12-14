"""One command for P3b: moments -> t* features -> RTON option sets -> join outcomes -> CV -> report.

    python -B -X utf8 -m experiments.p3b_moments.run [--workers N] [--skip-secondary]

Requires results/p3b_frozen_config.json to be committed and unchanged (calibration first:
``python -m experiments.p3b_moments.calibrate``). Outcomes are joined only after every
feature, option sets included, is computed. Writes results/p3b_experiment.md; intermediate
tables are cached under TEMPO_DATA_DIR/cache/p3/ (never in git).
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import platform
import subprocess
import time
from typing import Dict, List

import numpy as np

from experiments.p3_pass_robustness import extract as E
from experiments.p3_pass_robustness.paths import REPO_ROOT, cache_dir

from . import calibrate as C
from . import dataset as D
from . import evaluate as V
from . import features as Fe
from . import optionrun as O
from . import outcomes as Out
from . import posthoc as PH
from . import secondary as S2

EVAL_MATCHES = tuple(m for m in E.ALL_MATCHES if m != E.DEV_MATCH)
IDSSE = tuple(m for m in EVAL_MATCHES if m.startswith('DFL-'))
METRICA = tuple(m for m in EVAL_MATCHES if m.startswith('metrica'))
MAX_WALL_H = 5.0
FALLBACK_PER_MATCH = 400
FEATURES = Fe.B0_FEATURES + Fe.PC_FEATURES + Fe.RTON_FEATURES


def frozen_config_committed() -> str:
    """Commit that last touched the frozen config; raises if it is absent, uncommitted or modified."""
    rel = C.FROZEN_PATH.relative_to(REPO_ROOT).as_posix()
    git = ['git', '-C', str(REPO_ROOT)]
    subprocess.run(git + ['ls-files', '--error-unmatch', rel], check=True, capture_output=True)
    if subprocess.run(git + ['diff', '--quiet', 'HEAD', '--', rel]).returncode != 0:
        raise RuntimeError(f'{rel} differs from HEAD: commit the frozen calibration first')
    return subprocess.run(git + ['log', '-1', '--format=%h', '--', rel], check=True, capture_output=True,
                          text=True).stdout.strip()


def label_options(moments, st, workers) -> Dict[str, Dict[str, object]]:
    """Option sets for every moment, match by match; applies the pre-registered time fallback."""
    out: Dict[str, Dict[str, object]] = {}
    by_match: Dict[str, List] = {}
    for m in moments:
        by_match.setdefault(m.match_id, []).append(m)
    fallback = False
    t_first = None
    for i, mid in enumerate(EVAL_MATCHES):
        ms = by_match.get(mid, [])
        if fallback and len(ms) > FALLBACK_PER_MATCH:
            rng = np.random.default_rng(C.SEED)
            ms = [ms[j] for j in sorted(rng.choice(len(ms), FALLBACK_PER_MATCH, replace=False).tolist())]
        t = time.time()
        print(f'  [{i + 1}/{len(EVAL_MATCHES)}] {mid}: {len(ms)} moments', flush=True)
        out.update(O.label_moments(ms, st, tag='eval', workers=workers))
        if t_first is None:
            t_first = time.time() - t
            per = t_first / max(1, len(ms))
            projected_h = per * len(moments) / 3600
            print(f'    first match {t_first / 60:.1f} min; projected total {projected_h:.2f} h', flush=True)
            if projected_h > MAX_WALL_H and per > 0.5:  # a cached rerun is never "slow"
                fallback = True
    return out


def build_table(rows: List[Dict[str, object]]) -> Dict[str, np.ndarray]:
    t = {k: np.array([r[k] for r in rows], dtype=float) for k in FEATURES}
    t['match_id'] = np.array([r['match_id'] for r in rows])
    for y in ('turnover_3s', 'completion'):
        t[y] = np.array([np.nan if r[y] is None else r[y] for r in rows], dtype=float)
    return t


def distributions(rows: List[Dict[str, object]]) -> Dict[str, object]:
    """Option-count distributions and turnover / completion rate by n_robust (descriptive)."""
    out: Dict[str, object] = {}
    for scope, sel in [('all', lambda r: True), ('idsse', lambda r: r['match_id'] in IDSSE),
                       ('metrica', lambda r: r['match_id'] in METRICA)]:
        rs = [r for r in rows if sel(r)]
        out[scope] = {k: {'mean': float(np.mean([r[k] for r in rs])), 'median': float(np.median([r[k] for r in rs])),
                          'p10': float(np.quantile([r[k] for r in rs], 0.1)),
                          'p90': float(np.quantile([r[k] for r in rs], 0.9))}
                      for k in Fe.RTON_FEATURES + Fe.PC_FEATURES + ('n_teammates',)} if rs else {}
    by_robust = {}
    for b in ('0', '1', '2', '3', '4', '5+'):
        rs = [r for r in rows if (str(int(r['n_robust'])) == b if b != '5+' else r['n_robust'] >= 5)]
        to = [r['turnover_3s'] for r in rs if r['turnover_3s'] is not None]
        co = [r['completion'] for r in rs if r['completion'] is not None]
        by_robust[b] = {'n': len(rs), 'turnover_n': len(to), 'turnover_rate': float(np.mean(to)) if to else None,
                        'completion_n': len(co), 'completion_rate': float(np.mean(co)) if co else None}
    out['by_n_robust'] = by_robust
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m experiments.p3b_moments.run')
    ap.add_argument('--workers', type=int, default=O.DEFAULT_WORKERS)
    ap.add_argument('--skip-secondary', action='store_true')
    args = ap.parse_args(argv)
    timing: Dict[str, float] = {}
    t0 = time.time()

    print('[1/7] frozen calibration', flush=True)
    frozen_sha = frozen_config_committed()
    st = C.load_frozen()
    frozen = json.loads(C.FROZEN_PATH.read_text(encoding='utf-8'))

    print('[2/7] tracking caches (P3 extract)', flush=True)
    E.extract_all(workers=4)

    print('[3/7] moments and t* features (outcome-blind)', flush=True)
    t = time.time()
    moments, feats, exclusions, diags = [], {}, {}, {}
    for mid in EVAL_MATCHES:
        trk = E.load_tracking(mid)
        ms, f, excl, diag = D.build_match(trk, E.load_passes(mid))
        moments.extend(ms)
        feats.update(f)
        exclusions[mid] = excl
        diags[mid] = {'n_rows': diag['n_rows'], 'stage_a_detected': diag['stage_a_detected'],
                      'offsets_s': diag['offsets_s'], 'moments': len(ms),
                      'median_shift_s': float(np.median(diag['shift_s'])) if diag['shift_s'] else None}
    timing['moments_s'] = time.time() - t

    print(f'[4/7] RTON option sets for {len(moments)} moments ({args.workers} workers)', flush=True)
    t = time.time()
    options = label_options(moments, st, args.workers)
    timing['options_s'] = time.time() - t
    labelled = [m for m in moments if m.key() in options]
    full = {}
    opt_reasons: Counter = Counter()
    for mid in EVAL_MATCHES:
        ms = [m for m in labelled if m.match_id == mid]
        if ms:
            full.update(D.with_options(E.load_tracking(mid), ms, feats, options))
    for m in labelled:
        for o in options[m.key()]['options'].values():
            opt_reasons[o['label'] or o['reason']] += 1
    secs = np.array([options[m.key()]['seconds'] for m in labelled])

    print('[5/7] join outcomes (first read of outcome fields)', flush=True)
    t = time.time()
    Out.extract_all(EVAL_MATCHES, workers=4)
    rows: List[Dict[str, object]] = []
    label_excl: Dict[str, Counter] = {mid: Counter() for mid in EVAL_MATCHES}
    loss_times = []
    for mid in EVAL_MATCHES:
        ms = [m for m in labelled if m.match_id == mid]
        if not ms:
            continue
        trk = E.load_tracking(mid)
        y = Out.join(trk, ms, E.load_passes(mid), Out.load_events(mid), diags[mid]['offsets_s'])
        for m in ms:
            yy = y[m.key()]
            if yy['turnover_3s'] is None:
                label_excl[mid][yy['turnover_reason']] += 1
            elif yy['turnover_3s'] == 1:
                loss_times.append(yy['loss_after_tstar_s'])
            if yy['completion'] is None:
                label_excl[mid]['completion_unknown'] += 1
            # POST-HOC (posthoc.py): extra t* snapshot features for the B1+ baseline; never in FEATURES.
            extra = PH.plus_features(Fe.snapshot(trk, m.tstar_idx), m.carrier_id, m.direction)
            rows.append({'match_id': mid, 'key': m.key(), **extra, **full[m.key()], **yy})
    timing['join_s'] = time.time() - t

    print('[6/7] leave-one-match-out evaluation', flush=True)
    t = time.time()
    table = build_table(rows)
    primary = V.evaluate(table, 'turnover_3s', EVAL_MATCHES, IDSSE, METRICA)
    secondary_y = V.evaluate(table, 'completion', EVAL_MATCHES, IDSSE, METRICA)
    posthoc = PH.run(rows, EVAL_MATCHES, IDSSE, METRICA)  # POST-HOC, cannot change the decision
    (cache_dir() / 'p3b_rows.json').write_text(json.dumps(rows, default=str), encoding='utf-8')
    timing['evaluation_s'] = time.time() - t

    sec = None
    if not args.skip_secondary:
        print('[7/7] secondary: joint vs relaxed at the registered horizon', flush=True)
        t = time.time()
        sec = S2.run(labelled, EVAL_MATCHES, st, args.workers)
        timing['secondary_s'] = time.time() - t
    timing['total_wall_s'] = time.time() - t0

    payload = {
        'frozen': frozen, 'frozen_commit': frozen_sha, 'exclusions': exclusions, 'label_exclusions':
        {k: dict(v) for k, v in label_excl.items()}, 'diagnostics': diags,
        'counts': {mid: {'moments': sum(m.match_id == mid for m in moments),
                         'labelled': sum(m.match_id == mid for m in labelled),
                         'turnover_n': int(np.isfinite(table['turnover_3s'][table['match_id'] == mid]).sum()),
                         'turnovers': int(np.nansum(table['turnover_3s'][table['match_id'] == mid])),
                         'completion_n': int(np.isfinite(table['completion'][table['match_id'] == mid]).sum()),
                         'completes': int(np.nansum(table['completion'][table['match_id'] == mid]))}
                   for mid in EVAL_MATCHES},
        'option_reasons': dict(opt_reasons),
        'option_seconds': {'mean_per_moment': float(secs.mean()), 'median': float(np.median(secs)),
                           'p95': float(np.quantile(secs, 0.95)), 'cpu_hours': float(secs.sum() / 3600)},
        'loss_after_tstar_s': {'median': float(np.median(loss_times)) if loss_times else None,
                               'p10': float(np.quantile(loss_times, 0.1)) if loss_times else None,
                               'p90': float(np.quantile(loss_times, 0.9)) if loss_times else None},
        'sampled': any(sum(m.match_id == mid for m in labelled) < sum(m.match_id == mid for m in moments)
                       for mid in EVAL_MATCHES),
        'primary': primary, 'secondary_outcome': secondary_y, 'distributions': distributions(rows),
        'secondary': sec, 'posthoc': posthoc, 'timing': timing,
        'environment': {'python': platform.python_version(), 'machine': platform.machine(),
                        'workers': args.workers},
    }
    (cache_dir() / 'p3b_results.json').write_text(json.dumps(payload, indent=1, default=str), encoding='utf-8')
    from . import report
    report.write(payload)
    ci = primary['primary']['ci']
    print(f"done: decision = {primary['primary']['decision']}; R-B1 = {ci['estimate']:.4f} "
          f"[{ci['lo']:.4f}, {ci['hi']:.4f}]", flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
