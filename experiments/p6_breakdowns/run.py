"""One command for P6 (resumable, safe to run detached):

    python -B -X utf8 -m experiments.p6_breakdowns.run [--workers N] [--no-outcomes] [--sample N]

freeze check -> tracking caches and IDSSE BallStatus -> causal possession, 1 s grid, eligibility,
stratified sample -> B and D (outcome-free, cached per match) -> holder-anchored option sets at t,
t - 1 s, t - 2 s (appended per chunk to TEMPO_DATA_DIR/cache/p6/) -> R -> outcome join -> LOMO
evaluation and mechanism -> results/p6_experiment.md.

Refuses unless results/p6_plan.md, results/p6_frozen_config.json and results/p3b_frozen_config.json
are committed and unchanged. ``--no-outcomes`` stops before the join (smoke checks); ``--sample``
overrides the registered 400 per match for smoke checks only and then never writes the report.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
import platform
import time
from typing import Dict, List

import numpy as np

from experiments.p3_pass_robustness import extract as E
from experiments.p3b_moments import calibrate as C3
from experiments.p3b_moments import outcomes as Out3

from . import calibrate as Cal
from . import dataset as D
from . import evaluate as V
from . import freeze as Fz
from . import inplay as IP
from . import mechanism as Mx
from . import optionrun as OR
from . import outcomes as Out
from .paths import cache_dir

EVAL_MATCHES = tuple(m for m in E.ALL_MATCHES if m != E.DEV_MATCH)
IDSSE = tuple(m for m in EVAL_MATCHES if m.startswith('DFL-'))
METRICA = tuple(m for m in EVAL_MATCHES if m.startswith('metrica'))
Y_COLS = ('box_entry_10s', 'shot_10s', 'regain_5s')


def keep_awake() -> None:
    """Ask Windows not to sleep while this process runs (released when it exits); no-op elsewhere."""
    if os.name == 'nt':
        try:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        except Exception as exc:  # pragma: no cover - best effort only
            print(f'keep_awake unavailable: {exc}', flush=True)


def log(msg: str) -> None:
    print(time.strftime('%H:%M:%S'), msg, flush=True)


def features_cached(mid: str, trk, prep, displaced_m: float, tag: str) -> Dict[str, Dict[str, float]]:
    """B + D per sampled moment, cached per match (outcome-free)."""
    path = cache_dir() / f'p6_features_{tag}_{mid}.json'
    keys = [m.key() for m in prep['sampled']]
    if path.exists():
        cached = json.loads(path.read_text(encoding='utf-8'))
        if cached.get('keys') == keys and cached.get('displaced_m') == displaced_m:
            return cached['features']
    feats = {m.key(): D.outcome_free_features(trk, m, displaced_m, None) for m in prep['sampled']}
    path.write_text(json.dumps({'keys': keys, 'displaced_m': displaced_m, 'features': feats}), encoding='utf-8')
    return feats


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m experiments.p6_breakdowns.run')
    ap.add_argument('--workers', type=int, default=OR.DEFAULT_WORKERS)
    ap.add_argument('--no-outcomes', action='store_true')
    ap.add_argument('--sample', type=int, default=None)
    args = ap.parse_args(argv)
    keep_awake()
    t0 = time.time()
    timing: Dict[str, float] = {}

    log('[1/8] freeze check: plan, P6 frozen config and P3b frozen config committed and unchanged')
    frozen_commits = Fz.check()
    frozen = Cal.load()
    cfg = Cal.possession_config(frozen)
    displaced_m = float(frozen['displacement']['displaced_m'])
    n_registered = int(frozen['sampling']['per_match'])
    n = n_registered if args.sample is None else args.sample
    registered = n == n_registered
    tag = 'eval' if registered else f'smoke{n}'
    st = C3.load_frozen()
    log(f'      {frozen_commits}; dwell {cfg.dwell_s} s, X {displaced_m} m, N {n} per match')

    log('[2/8] tracking caches (P3 extract) and IDSSE BallStatus')
    E.extract_all(workers=4)
    IP.extract_all(EVAL_MATCHES, workers=4)

    log('[3/8] possession, grid, eligibility, stratified sample, B and D (outcome-blind)')
    t = time.time()
    prep, feats, counts = {}, {}, {}
    for i, mid in enumerate(EVAL_MATCHES):
        trk = E.load_tracking(mid)
        p = D.prepare(trk, IP.feed_status(trk), cfg, displaced_m, i, n)
        f = features_cached(mid, trk, p, displaced_m, tag)
        pc_missing = [k for k, v in f.items() if v is None]
        p['sampled'] = [m for m in p['sampled'] if f[m.key()] is not None]
        prep[mid], feats[mid] = p, f
        counts[mid] = {'grid': p['grid'], 'exclusions': p['exclusions'], 'eligible': len(p['eligible']),
                       'eligible_by_third': dict(Counter(m.third for m in p['eligible'])),
                       'sampled_by_third': dict(Counter(m.third for m in p['sampled'])),
                       'pitch_control_unavailable': len(pc_missing), 'sampled': len(p['sampled']),
                       'directions': p['directions']}
        log(f"      {mid}: grid {p['grid']}, eligible {len(p['eligible'])}, sampled {len(p['sampled'])}; "
            f"excluded {p['exclusions']}")
    timing['features_s'] = time.time() - t

    log(f'[4/8] holder-anchored option sets at t, t - 1 s, t - 2 s ({args.workers} workers, resumable)')
    t = time.time()
    rows: List[Dict[str, object]] = []
    secs, avail, labels_seen = [], Counter(), Counter()
    for mid in EVAL_MATCHES:
        trk = E.load_tracking(mid)
        p = prep[mid]
        tasks = D.option_tasks(trk, p['sampled'], p['states'])
        cached = OR.label_match(mid, tasks, st, args.workers, tag=tag, log=log)
        by_key: Dict[str, Dict[str, dict]] = {}
        for (k, lag), r in cached.items():
            by_key.setdefault(k, {})[lag] = {'row': r['row'], 'holder': r['holder'], 'options': r['options']}
        need = {(k, lag) for k, lag, _, _ in tasks}
        for m in p['sampled']:
            recs = {lag: r for lag, r in by_key.get(m.key(), {}).items() if (m.key(), lag) in need}
            if 't' not in recs:
                raise RuntimeError(f'option set at t missing for {m.key()}')
            for lag, r in recs.items():
                for o in r['options'].values():
                    labels_seen[o['label'] or o['reason']] += 1
            avail['m1'] += 'm1' in recs
            avail['m2'] += 'm2' in recs
            rf = D.F.rton(trk, m, recs)
            rows.append({**D.moment_row(m), **feats[mid][m.key()], **rf})
        secs += [float(cached[x[:2]]['seconds']) for x in tasks if 'seconds' in cached[x[:2]]]
    timing['options_s'] = time.time() - t
    (cache_dir() / f'p6_features_rows_{tag}.json').write_text(json.dumps(rows), encoding='utf-8')
    log(f'      {len(rows)} moments with B, D and R; lag availability {dict(avail)}')
    if args.no_outcomes:
        log('--no-outcomes: stopping before the outcome join')
        return 0

    log('[5/8] join outcomes (first read of rows after t and of event fields)')
    t = time.time()
    Out3.extract_all(EVAL_MATCHES, workers=4)
    by_key = {r['key']: r for r in rows}
    label_excl: Dict[str, Counter] = {}
    shot_info, offsets_all = {}, {}
    for mid in EVAL_MATCHES:
        trk = E.load_tracking(mid)
        p = prep[mid]
        offsets = Out.period_offsets(trk, E.load_passes(mid))
        lab, info = Out.join(trk, p['sampled'], p['in_play'], p['states'], Out3.load_events(mid), offsets)
        shot_info[mid], offsets_all[mid] = info, offsets
        label_excl[mid] = Counter()
        for m in p['sampled']:
            yy = lab[m.key()]
            by_key[m.key()].update(yy)
            for y in Y_COLS:
                if yy[y] is None:
                    label_excl[mid][f'{y}:period_end'] += 1
    timing['join_s'] = time.time() - t

    log('[6/8] leave-one-match-out evaluation')
    t = time.time()
    table = V.table(rows, Y_COLS)
    results = {y: V.evaluate(table, y, EVAL_MATCHES, IDSSE, METRICA, primary=(y == 'box_entry_10s')) for y in Y_COLS}
    timing['evaluation_s'] = time.time() - t

    log('[7/8] descriptive mechanism')
    t = time.time()
    units = [r for r in rows if r['box_entry_10s'] is not None]
    lags = Mx.pseudo_lags(units)
    mech_rows, mech_drop = [], Counter()
    for mid in EVAL_MATCHES:
        trk = E.load_tracking(mid)
        ms = {m.key(): m for m in prep[mid]['sampled']}
        for u in (u for u in units if u['match_id'] == mid):
            m = ms[u['key']]
            if u['box_entry_10s'] == 1:
                ref = m.t + u['entry_after_s']
            else:
                lag = lags.get((mid, m.third), lags.get(('*', m.third)))
                if lag is None:
                    mech_drop['no_reference_lag'] += 1
                    continue
                ref = m.t + lag
            d = Mx.response(trk, m, ref, displaced_m)
            if d is None:
                mech_drop['rows_or_structure_unavailable'] += 1
                continue
            mech_rows.append({'match_id': mid, 'third': m.third, 'entry': int(u['box_entry_10s']), **d})
    mechanism = {**Mx.run(mech_rows, EVAL_MATCHES, IDSSE, METRICA), 'dropped': dict(mech_drop),
                 'pseudo_lags': {f'{k[0]}|{k[1]}': v for k, v in lags.items()}}
    timing['mechanism_s'] = time.time() - t
    (cache_dir() / f'p6_rows_{tag}.json').write_text(json.dumps(rows, default=str), encoding='utf-8')
    timing['total_wall_s'] = time.time() - t0

    secs_a = np.array(secs)
    entry_t = [r['entry_after_s'] for r in rows if r.get('box_entry_10s') == 1]
    payload = {
        'plan_and_frozen_commits': frozen_commits, 'registered_sample': registered, 'sample_per_match': n,
        'possession': {'dwell_s': cfg.dwell_s, 'tie_margin_m': cfg.tie_margin_m, 'radius_m': cfg.control_radius_m},
        'displaced_m': displaced_m, 'counts': counts,
        'label_exclusions': {k: dict(v) for k, v in label_excl.items()},
        'outcome_counts': {mid: {y: {'n': int(np.isfinite(table[y][table['match_id'] == mid]).sum()),
                                     'positives': int(np.nansum(table[y][table['match_id'] == mid]))}
                                 for y in Y_COLS} for mid in EVAL_MATCHES},
        'shots': shot_info, 'event_offsets_s': offsets_all,
        'r_lag_availability': {'m1': int(avail['m1']), 'm2': int(avail['m2']), 'moments': len(rows)},
        'option_labels': dict(labels_seen),
        'option_seconds': {'evaluations': int(len(secs_a)), 'mean': float(secs_a.mean()) if len(secs_a) else None,
                           'median': float(np.median(secs_a)) if len(secs_a) else None,
                           'worker_hours': float(secs_a.sum() / 3600)},
        'entry_after_s': ({'median': float(np.median(entry_t)), 'p10': float(np.quantile(entry_t, 0.1)),
                           'p90': float(np.quantile(entry_t, 0.9))} if entry_t else None),
        'results': results, 'mechanism': mechanism, 'timing': timing,
        'environment': {'python': platform.python_version(), 'workers': args.workers},
    }
    (cache_dir() / f'p6_results_{tag}.json').write_text(json.dumps(payload, indent=1, default=str), encoding='utf-8')
    if not registered:
        log('non-registered --sample: results cached, report NOT written')
        return 0
    log('[8/8] report')
    from . import report
    report.write(payload)
    ci = results['box_entry_10s']['BD_vs_B']['ci']
    log(f"done: {results['box_entry_10s']['BD_vs_B']['decision']}; BD - B = {ci['estimate']:.4f} "
        f"[{ci['lo']:.4f}, {ci['hi']:.4f}]")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
