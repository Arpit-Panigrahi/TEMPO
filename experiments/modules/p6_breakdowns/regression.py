"""P6 bitwise regression on the real caches: the core pipeline against P6's original pipeline.

    python -B -X utf8 -m experiments.modules.p6_breakdowns.regression [--matches ...] [--direct 10]

Outcome-free and event-free (reads tracking and the IDSSE BallStatus flag only). Per match:

1. ball status, in play and committed possession states: arrays identical;
2. grid count, exclusion counts, every eligible moment and the registered sample (400): identical;
3. B and D for every sampled moment: core values bitwise identical to P6's cached
   ``p6_features_eval_<match>.json`` (P6's original run output), and to a direct recomputation with
   P6's code on ``--direct`` moments;
4. R for every sampled moment whose option sets P6 cached: core R (option sets from the shared core
   cache) bitwise identical to P6's ``rton`` on P6's own option cache;
5. the core option tasks equal P6's tasks.

Writes ``cache/core/modules/p6_breakdowns/regression.json`` and exits 1 on any difference.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import time
from typing import Dict

import numpy as np

from experiments.core.config import EVAL_MATCHES, legacy_cache_dir
from experiments.core.guards.leakage import first_difference

SAMPLE = 400
SETTINGS_ID = '73dece0878'


def _moment_tuple(m) -> tuple:
    third = m.third
    if hasattr(m, 'm1'):
        return (m.match_id, m.idx, m.m1, m.m2, m.period, m.t, m.holder_col, m.holder_id, m.team, m.defending,
                m.direction, third)
    return (m.match_id, m.idx, m.lag_row(1.0), m.lag_row(2.0), m.period, m.t, m.holder_col, m.holder_id, m.team,
            m.defending, m.direction, third)


def check_match(args) -> Dict[str, object]:
    mid, idx, n_direct = args
    from experiments.core import tracking as Tr
    from experiments.core.options.cache import OptionCache
    from experiments.core.options.keys import OptionConfig
    from experiments.core.possession import PossessionConfig
    from experiments.p6_breakdowns import calibrate as Cal6
    from experiments.p6_breakdowns import dataset as D6
    from experiments.p6_breakdowns import features as F6
    from experiments.p6_breakdowns import inplay as IP6
    from experiments.p6_breakdowns import optionrun as OR6

    from . import features as F
    from . import paths as P

    t0 = time.time()
    diffs = []
    fz = P.frozen()
    assert fz == Cal6.load()
    cfg6, cfg = Cal6.possession_config(fz), PossessionConfig.from_frozen(fz)
    X = float(fz['displacement']['displaced_m'])
    trk = Tr.load(mid)
    st6, st = IP6.feed_status(trk), Tr.feed_status(trk)
    if first_difference(st6, st):
        diffs.append('ball status')
    p6 = D6.prepare(trk, st6, cfg6, X, idx, SAMPLE)
    pc = F.prepare(trk, st, cfg, X, idx, SAMPLE)
    for k in ('in_play', 'states', 'grid', 'exclusions', 'directions'):
        d = first_difference(p6[k], pc[k])
        if d:
            diffs.append(f'{k}: {d}')
    if [_moment_tuple(m) for m in p6['eligible']] != [_moment_tuple(m) for m in pc['eligible']]:
        diffs.append('eligible moments differ')
    if [_moment_tuple(m) for m in p6['sampled']] != [_moment_tuple(m) for m in pc['sampled']]:
        diffs.append('sampled moments differ')
    by6 = {m.key(): m for m in p6['sampled']}

    # B + D against P6's cached original output
    cached = json.loads((legacy_cache_dir('p6') / f'p6_features_eval_{mid}.json').read_text(encoding='utf-8'))
    if cached['keys'] != [m.key() for m in pc['sampled']]:
        diffs.append('P6 feature cache keys differ from the core sample')
    bd = {m.key(): F.outcome_free_features(trk, m, X, None) for m in pc['sampled']}
    n_bd = 0
    for k, v in bd.items():
        d = first_difference(cached['features'][k], v)
        if d:
            diffs.append(f'B/D {k}: {d}')
        n_bd += 1
    # direct recomputation with P6's code
    rng = np.random.default_rng(idx)
    keys = [m.key() for m in pc['sampled']]
    direct = [keys[i] for i in sorted(rng.choice(len(keys), min(n_direct, len(keys)), replace=False).tolist())]
    for k in direct:
        d = first_difference(D6.outcome_free_features(trk, by6[k], X, None), bd[k])
        if d:
            diffs.append(f'B/D direct {k}: {d}')

    # option tasks and R
    sampled6 = [m for m in p6['sampled'] if bd[m.key()] is not None]
    sampled = [m for m in pc['sampled'] if bd[m.key()] is not None]
    t6 = D6.option_tasks(trk, sampled6, p6['states'])
    tc = F.option_tasks(trk, sampled, pc['states'])
    if t6 != tc:
        diffs.append('option tasks differ')
    rec6 = OR6.read_cache(legacy_cache_dir('p6') / f'p6_options_eval_{SETTINGS_ID}_{mid}.jsonl')
    core = OptionCache(OptionConfig.frozen_p3b())
    need: Dict[str, list] = {}
    for key, lag, row, h in t6:
        need.setdefault(key, []).append((lag, row, h))
    n_r = 0
    for m6, m in zip(sampled6, sampled):
        tasks = need.get(m.key(), [])
        if not tasks or any((m.key(), lag) not in rec6 for lag, _, _ in tasks):
            continue
        r6 = F6.rton(trk, m6, OR6.records_for(m.key(), {k: v for k, v in rec6.items() if k[0] == m.key()}))
        recs = {lag: {'row': row, 'holder': h, 'options': core.get(core.config.key(mid, row, h))} for lag, row, h in tasks}
        if any(r['options'] is None for r in recs.values()):
            diffs.append(f'core cache missing a migrated set for {m.key()}')
            continue
        d = first_difference(r6, F.Rb.rton(trk, m, recs))
        if d:
            diffs.append(f'R {m.key()}: {d}')
        n_r += 1
    return {'match_id': mid, 'grid': pc['grid'], 'eligible': len(pc['eligible']), 'sampled': len(pc['sampled']),
            'bd_compared': n_bd, 'bd_direct': len(direct), 'r_compared': n_r, 'tasks': len(tc),
            'differences': diffs[:20], 'n_differences': len(diffs), 'seconds': time.time() - t0}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m experiments.modules.p6_breakdowns.regression')
    ap.add_argument('--matches', nargs='*', default=list(EVAL_MATCHES))
    ap.add_argument('--direct', type=int, default=10)
    ap.add_argument('--workers', type=int, default=9)
    args = ap.parse_args(argv)
    jobs = [(m, EVAL_MATCHES.index(m), args.direct) for m in args.matches]
    with ProcessPoolExecutor(max_workers=min(args.workers, len(jobs))) as pool:
        res = list(pool.map(check_match, jobs))
    for r in res:
        print(json.dumps({k: v for k, v in r.items() if k != 'differences'}), flush=True)
        for d in r['differences']:
            print('   DIFF', d)
    from .paths import cache_dir
    out = {'matches': res, 'total_differences': sum(r['n_differences'] for r in res),
           'bd_compared': sum(r['bd_compared'] for r in res), 'r_compared': sum(r['r_compared'] for r in res)}
    (cache_dir() / 'regression.json').write_text(json.dumps(out, indent=1), encoding='utf-8')
    print(f"TOTAL: {out['bd_compared']} B/D moments, {out['r_compared']} R moments, "
          f"{out['total_differences']} differences")
    return 0 if out['total_differences'] == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
