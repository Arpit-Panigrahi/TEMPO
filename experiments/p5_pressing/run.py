"""One command for P5 (resumable, safe to run detached):

    python -B -X utf8 -m experiments.p5_pressing.run [--workers N] [--no-outcomes] [--sample N]

moments (P3b) -> window eligibility -> sample -> S and P at t* -> option sets at t* - 1 s and
t* - 2 s (appended per chunk to TEMPO_DATA_DIR/cache/p5/) -> D -> join regain outcomes -> LOMO
evaluation, mechanism -> results/p5_experiment.md. Refuses unless results/p5_plan.md and
results/p3b_frozen_config.json are committed and unchanged. ``--no-outcomes`` stops before the
join (smoke checks); ``--sample`` overrides the registered 600 per match for smoke checks only and
then never writes the report.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import platform
import time
from typing import Dict, List

import numpy as np

from experiments.p3_pass_robustness import extract as E
from experiments.p3_pass_robustness.paths import cache_dir as p3_cache_dir
from experiments.p3b_moments import calibrate as C3
from experiments.p3b_moments import optionrun as O3
from experiments.p3b_moments import outcomes as Out3

from . import dataset as D
from . import evaluate as V
from . import freeze as F
from . import mechanism as Mx
from . import outcomes as Out
from . import trajectory as Tr
from . import window as W
from .paths import cache_dir

EVAL_MATCHES = tuple(m for m in E.ALL_MATCHES if m != E.DEV_MATCH)
IDSSE = tuple(m for m in EVAL_MATCHES if m.startswith('DFL-'))
METRICA = tuple(m for m in EVAL_MATCHES if m.startswith('metrica'))
Y_COLS = ('regain_5s', 'regain_3s', 'regain_5s_keep_pre')


def log(msg: str) -> None:
    print(time.strftime('%H:%M:%S'), msg, flush=True)


def p3b_options_at_tstar(match_id: str, moments, st) -> Dict[str, Dict[str, object]]:
    """P3b's t* option sets for these moments, read-only from the P3b cache (never rewritten)."""
    path = p3_cache_dir() / f'p3b_options_eval_{O3.settings_id(st)}_{match_id}.json'
    cached = json.loads(path.read_text(encoding='utf-8'))
    out = {}
    for m in moments:
        hit = cached.get(m.key())
        if hit is None or hit.get('tstar_idx') != m.tstar_idx:
            raise RuntimeError(f'P3b t* option set missing or stale for {m.key()} in {path.name}')
        out[m.key()] = hit
    return out


def descriptives(rows: List[Dict[str, object]]) -> Dict[str, object]:
    out: Dict[str, object] = {}
    for k in ('d_safe_1s', 'd_safe_2s', 'n_robust', 'n_safe_m1', 'n_safe_m2', 'min_safe_2s',
              'opp_within_5m', 'closing_5m_mean_mps', 'nearest_def_m', 'def_hull_m2', 'def_hull_d1s_m2'):
        v = np.array([r[k] for r in rows], dtype=float)
        out[k] = {'mean': float(v.mean()), 'median': float(np.median(v)), 'p10': float(np.quantile(v, 0.1)),
                  'p90': float(np.quantile(v, 0.9))}
    for k in ('d_safe_1s', 'd_safe_2s'):
        v = np.array([r[k] for r in rows], dtype=float)
        out[f'{k}_hist'] = {str(int(x)): int((v == x).sum()) for x in np.unique(v)}
    bins = {'<=-2': lambda d: d <= -2, '-1': lambda d: d == -1, '0': lambda d: d == 0, '+1': lambda d: d == 1,
            '>=+2': lambda d: d >= 2}
    by = {}
    for name, f in bins.items():
        sel = [r for r in rows if f(r['d_safe_1s'])]
        ys = [r['regain_5s'] for r in sel if r['regain_5s'] is not None]
        by[name] = {'n': len(sel), 'labelled': len(ys), 'regain_5s_rate': float(np.mean(ys)) if ys else None}
    out['regain_by_d_safe_1s'] = by
    for lag in ('m1', 'm2'):
        v = np.array([r[f'other_mate_nearer_ball_{lag}'] for r in rows], dtype=float)
        out[f'other_mate_nearer_ball_{lag}'] = {'share': float(np.nanmean(v)), 'ball_untracked': int(np.isnan(v).sum())}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m experiments.p5_pressing.run')
    ap.add_argument('--workers', type=int, default=O3.DEFAULT_WORKERS)
    ap.add_argument('--no-outcomes', action='store_true')
    ap.add_argument('--sample', type=int, default=W.SAMPLE_PER_MATCH)
    args = ap.parse_args(argv)
    registered = args.sample == W.SAMPLE_PER_MATCH
    timing: Dict[str, float] = {}
    t0 = time.time()

    log('[1/7] freeze check: plan and P3b frozen config committed and unchanged')
    frozen = F.check()
    st = C3.load_frozen()
    log(f'      {frozen}')

    log('[2/7] tracking caches (P3 extract)')
    E.extract_all(workers=4)

    log('[3/7] moments, window eligibility, sample, S and P (outcome-blind)')
    t = time.time()
    sel, feats, counts = {}, {}, {}
    for i, mid in enumerate(EVAL_MATCHES):
        trk = E.load_tracking(mid)
        s = D.select(trk, E.load_passes(mid), i, args.sample)
        opts = p3b_options_at_tstar(mid, s['sampled'], st)
        feats[mid] = {m.key(): D.outcome_free_features(trk, m, s['rows'][m.key()], s['feats'][m.key()],
                                                       opts[m.key()]) for m in s['sampled']}
        sel[mid] = s
        counts[mid] = {'p2_passes': s['diag']['n_rows'], 'p3b_moments': len(s['moments']),
                       'p3b_exclusions': s['p3b_exclusions'], 'p5_exclusions': s['p5_exclusions'],
                       'eligible': len(s['eligible']), 'sampled': len(s['sampled'])}
        log(f"      {mid}: {len(s['moments'])} P3b moments, {len(s['eligible'])} eligible, "
            f"{len(s['sampled'])} sampled; excluded {s['p5_exclusions']}")
    timing['features_s'] = time.time() - t

    log(f'[4/7] option sets at t* - 1 s and t* - 2 s ({args.workers} workers, resumable)')
    t = time.time()
    traj = {}
    for mid in EVAL_MATCHES:
        traj[mid] = Tr.label_match(mid, sel[mid]['sampled'], sel[mid]['rows'], st, args.workers, log=log)
    timing['trajectory_s'] = time.time() - t
    secs = np.array([s for mid in EVAL_MATCHES for s in Tr.seconds(
        traj[mid][(m.key(), lag)] for m in sel[mid]['sampled'] for lag in Tr.LAGS)])
    opt_labels: Counter = Counter()
    rows: List[Dict[str, object]] = []
    for mid in EVAL_MATCHES:
        for m in sel[mid]['sampled']:
            d = Tr.trajectory_features(feats[mid][m.key()]['n_robust'], m.key(), traj[mid])
            if d is None:
                raise RuntimeError(f'trajectory missing for {m.key()}')
            for lag in Tr.LAGS:
                for o in traj[mid][(m.key(), lag)]['options'].values():
                    opt_labels[o['label'] or o['reason']] += 1
            rows.append({'match_id': mid, 'key': m.key(), **feats[mid][m.key()], **d})
    log(f'      {len(rows)} moments with complete features; earlier-time option labels {dict(opt_labels)}')
    if args.no_outcomes:
        log('--no-outcomes: stopping before the outcome join')
        return 0

    log('[5/7] join regain outcomes (first read of outcome fields)')
    t = time.time()
    Out3.extract_all(EVAL_MATCHES, workers=4)
    label_excl: Dict[str, Counter] = {}
    by_key = {r['key']: r for r in rows}
    for mid in EVAL_MATCHES:
        trk = E.load_tracking(mid)
        y = Out.join(trk, sel[mid]['sampled'], E.load_passes(mid), Out3.load_events(mid),
                     sel[mid]['diag']['offsets_s'])
        label_excl[mid] = Counter()
        for m in sel[mid]['sampled']:
            yy = y[m.key()]
            by_key[m.key()].update(yy)
            for h in ('regain_5s', 'regain_3s'):
                if yy[h] is None:
                    label_excl[mid][f"{h}:{yy[f'{h}_reason']}"] += 1
    timing['join_s'] = time.time() - t

    log('[6/7] leave-one-match-out evaluation and mechanism')
    t = time.time()
    table = V.table(rows, Y_COLS)
    mech_t = {k: np.array([r[k] for r in rows], dtype=float)
              for k in Mx.ADJUSTED + (Mx.RESPONSE,)}
    mech_t['match_id'] = np.array([r['match_id'] for r in rows])
    results = {
        'regain_5s': V.evaluate(table, 'regain_5s', EVAL_MATCHES, IDSSE, METRICA),
        'regain_3s': V.evaluate(table, 'regain_3s', EVAL_MATCHES, IDSSE, METRICA),
        'sensitivity_keep_pre': V.primary_only(table, 'regain_5s_keep_pre', EVAL_MATCHES),
        'mechanism': Mx.run(mech_t, EVAL_MATCHES, IDSSE, METRICA),
    }
    regain_t = [r['regain_after_tstar_s'] for r in rows if r['regain_5s'] == 1]
    timing['evaluation_s'] = time.time() - t
    (cache_dir() / 'p5_rows.json').write_text(json.dumps(rows, default=str), encoding='utf-8')
    timing['total_wall_s'] = time.time() - t0

    payload = {
        'plan_and_frozen_commits': frozen, 'registered_sample': registered, 'sample_per_match': args.sample,
        'counts': counts, 'label_exclusions': {k: dict(v) for k, v in label_excl.items()},
        'outcome_counts': {mid: {y: {'n': int(np.isfinite(table[y][table['match_id'] == mid]).sum()),
                                     'positives': int(np.nansum(table[y][table['match_id'] == mid]))}
                                 for y in Y_COLS} for mid in EVAL_MATCHES},
        'earlier_option_labels': dict(opt_labels),
        'option_seconds': {'evaluations': int(len(secs)), 'mean': float(secs.mean()) if len(secs) else None,
                           'median': float(np.median(secs)) if len(secs) else None,
                           'cpu_hours': float(secs.sum() / 3600)},
        'regain_after_tstar_s': {'median': float(np.median(regain_t)), 'p10': float(np.quantile(regain_t, 0.1)),
                                 'p90': float(np.quantile(regain_t, 0.9))} if regain_t else None,
        'descriptives': descriptives(rows), 'results': results, 'timing': timing,
        'environment': {'python': platform.python_version(), 'workers': args.workers},
    }
    (cache_dir() / 'p5_results.json').write_text(json.dumps(payload, indent=1, default=str), encoding='utf-8')
    if not registered:
        log('non-registered --sample: results cached, report NOT written')
        return 0
    log('[7/7] report')
    from . import report
    report.write(payload)
    ci = results['regain_5s']['primary']['ci']
    log(f"done: {results['regain_5s']['primary']['decision']}; SPD - SP = {ci['estimate']:.4f} "
        f"[{ci['lo']:.4f}, {ci['hi']:.4f}]")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
