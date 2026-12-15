"""Demand-planner savings estimate for a queue of P6 + a pressing redesign + rest defence.

    python -B -X utf8 -m experiments.core.estimate [--workers-assumed 14]

Outcome-free (tracking and possession only). P6's demand is its registered sample and tasks. The
other two modules do not exist yet (Phase B), so their demands are **assumptions**, stated here:

* ``pressing_v2`` (the P5 redesign the reviews asked for): the same 1 s grid and causal possession,
  holder-anchored option sets at t, t - 1 s and t - 2 s, whole-possession sampling (ball in the box
  allowed, no structure check), 600 moments per match (P5's size), strata = ball third.
* ``rest_defence``: the same grid, option sets at t only, 400 moments per match, strata = ball third.

Two sampling scenarios: **independent** (each module draws with its own seed) and **coordinated**
(every module draws with P6's seed 20261215, so the samples overlap as much as their sizes and
eligibility allow). Hours = sets x mean worker seconds per set / workers, from P6's cached records
excluding those over ``SUSPENDED_S`` (P6's run was suspended by a 7 h standby; ``perf_counter``
kept counting, so those few records measure sleep, not compute).
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from typing import Dict, List

import numpy as np

from .config import EVAL_MATCHES, core_dir
from .options.cache import OptionCache
from .options.demand import plan, summary_lines
from .options.keys import OptionConfig

SUSPENDED_S = 600.0
SEEDS = {'independent': {'pressing_v2': 20261216, 'rest_defence': 20261217}, 'coordinated': {'pressing_v2': 20261215, 'rest_defence': 20261215}}


def _demands(args) -> Dict[str, Dict[str, list]]:
    mid, idx = args
    from . import moments as Mo
    from . import tracking as Tr
    from .features import rton as Rb
    from experiments.modules.p6_breakdowns.module import P6Module
    p6 = P6Module()
    cfg = OptionConfig.frozen_p3b()
    prep = p6.prepare(mid, idx)
    out = {s: {'p6_breakdowns': [k.as_tuple() for k in p6.option_demand(mid, prep)]} for s in SEEDS}
    trk = Tr.load(mid)
    wide = Mo.prepare(trk, Tr.feed_status(trk), p6.cfg, Mo.MomentSpec(exclude_ball_in_box=False), idx, 0)
    for scen, seeds in SEEDS.items():
        for name, n, at_t in (('pressing_v2', 600, False), ('rest_defence', 400, True)):
            ms = Mo.sample(wide['eligible'], idx, n, seeds[name])
            if name == 'rest_defence':
                ms = Mo.sample([m for m in wide['eligible'] if not Mo.in_opp_box(
                    *Tr.to_attacking(trk.xy[m.idx, -1], m.direction, trk.pitch), trk.pitch)], idx, n, seeds[name])
            out[scen][name] = [cfg.key(mid, row, h).as_tuple() for m in ms
                               for _, row, h in Rb.demand(trk, m, wide['states'], at_t_only=at_t)]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m experiments.core.estimate')
    ap.add_argument('--workers-assumed', type=int, default=14)
    args = ap.parse_args(argv)
    from .options.keys import OptionKey
    with ProcessPoolExecutor(max_workers=9) as pool:
        per_match = list(pool.map(_demands, [(m, i) for i, m in enumerate(EVAL_MATCHES)]))
    cache = OptionCache(OptionConfig.frozen_p3b())
    secs = [r['seconds'] for m in EVAL_MATCHES for r in cache.records(m).values()
            if r.get('seconds') and r['seconds'] <= SUSPENDED_S]
    s_per_set = float(np.mean(secs)) / args.workers_assumed
    order = ['p6_breakdowns', 'pressing_v2', 'rest_defence']
    out: Dict[str, object] = {'seconds_per_set_worker': float(np.mean(secs)), 'records_timed': len(secs),
                              'workers_assumed': args.workers_assumed}
    print(f'worker seconds per set: mean {np.mean(secs):.1f} over {len(secs)} records (<= {SUSPENDED_S:.0f} s); '
          f'{s_per_set:.2f} s wall per set at {args.workers_assumed} workers')
    for scen in SEEDS:
        demands: Dict[str, List[OptionKey]] = {n: [] for n in order}
        for pm in per_match:
            for n in order:
                demands[n].extend(OptionKey(*t) for t in pm[scen][n])
        p = plan(demands, cache, order)
        alone = {n: len(set(demands[n])) for n in order}
        out[scen] = {k: v for k, v in p.items() if k != 'schedule'}
        out[scen]['unique_if_run_separately'] = alone
        out[scen]['hours_naive'] = p['requested'] * s_per_set / 3600
        out[scen]['hours_planned'] = p['to_compute'] * s_per_set / 3600
        print(f'\n## {scen} sampling\n')
        print('\n'.join(summary_lines(p, s_per_set)))
        print(f"\nnaive (every task, no cache, no dedup): {p['requested']:,} sets = {out[scen]['hours_naive']:.1f} h; "
              f"planned: {p['to_compute']:,} sets = {out[scen]['hours_planned']:.1f} h "
              f"(dedup saves {p['saved_by_dedup']:,}, cache saves {p['saved_by_cache']:,})")
    (core_dir() / 'demand_estimate.json').write_text(json.dumps(out, indent=1), encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
