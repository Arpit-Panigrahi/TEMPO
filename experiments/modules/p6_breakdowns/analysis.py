"""P6 evaluation payload after the outcome join (``experiments/p6_breakdowns/run.py`` stages 5-7).

Runs only inside ``module.evaluate`` (after ``require(access, match)`` for every match). Builds the
analysis table, the LOMO results per outcome, the descriptive mechanism (which reads future rows
by design) and the counts the report prints.
"""
from __future__ import annotations

from collections import Counter
import platform
import time
from typing import Dict, Mapping

import numpy as np

from experiments.core import tracking as Tr
from experiments.core.config import IDSSE_MATCHES, METRICA_MATCHES
from experiments.core.outcomes.events import SHOT_CLOCK_CAVEAT

from . import evaluate as V
from . import mechanism as Mx
from .outcomes import Y_COLS


def _option_stats(module, data) -> Dict[str, object]:
    from experiments.core.options.cache import OptionCache
    cache = OptionCache(module.option_config)
    secs, labels = [], Counter()
    for mid, d in data.items():
        recs = cache.records(mid)
        for _, _, row, holder in d['prep']['tasks']:
            r = recs[(int(row), holder)]
            for o in r['options'].values():
                labels[o['label'] or o['reason']] += 1
            if r.get('seconds'):
                secs.append(float(r['seconds']))
    a = np.array(secs)
    return {'labels': dict(labels),
            'seconds': {'evaluations': int(len(a)), 'mean': float(a.mean()) if len(a) else None,
                        'median': float(np.median(a)) if len(a) else None, 'worker_hours': float(a.sum() / 3600)}}


def payload(module, data: Mapping[str, Mapping[str, object]], access) -> Dict[str, object]:
    t0 = time.time()
    matches = tuple(data)
    rows, label_excl, shots, offsets, counts, avail = [], {}, {}, {}, {}, Counter()
    for mid, d in data.items():
        counts[mid] = d['prep']['counts']
        label_excl[mid] = Counter()
        shots[mid] = {'shot_events': d['info']['shot_events'], 'shot_events_unsynced': d['info']['shot_events_unsynced']}
        offsets[mid] = d['info'].get('event_offsets_s', {})
        for r in d['rows']:
            yy = d['labels'][r['key']]
            rows.append({**r, **yy})
            avail['m1'] += r['r_avail_1s'] == 1.0
            avail['m2'] += r['r_avail_2s'] == 1.0
            for y in Y_COLS:
                if yy[y] is None:
                    label_excl[mid][f'{y}:period_end'] += 1
    table = V.table(rows, Y_COLS)
    results = {y: V.evaluate(table, y, matches, [m for m in matches if m in IDSSE_MATCHES],
                             [m for m in matches if m in METRICA_MATCHES], primary=(y == 'box_entry_10s'))
               for y in Y_COLS}
    t_eval = time.time() - t0
    mechanism = _mechanism(module, data, rows, matches)
    opt = _option_stats(module, data)
    entry_t = [r['entry_after_s'] for r in rows if r.get('box_entry_10s') == 1]
    frozen = {k.split('/')[-1]: v for k, v in access.frozen.items() if not k.startswith('<')}
    import subprocess
    head = subprocess.run(['git', '-C', str(module.repo), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
    return {
        'matches': list(matches), 'plan_and_frozen_blobs': frozen, 'approved_commit': head,
        'frozen_all': dict(access.frozen),
        'registered_sample': module.n == module.n_registered, 'sample_per_match': module.n,
        'possession': {'dwell_s': module.cfg.dwell_s, 'tie_margin_m': module.cfg.tie_margin_m,
                       'radius_m': module.cfg.control_radius_m},
        'displaced_m': module.displaced_m, 'counts': counts,
        'label_exclusions': {k: dict(v) for k, v in label_excl.items()},
        'outcome_counts': {mid: {y: {'n': int(np.isfinite(table[y][table['match_id'] == mid]).sum()),
                                     'positives': int(np.nansum(table[y][table['match_id'] == mid]))}
                                 for y in Y_COLS} for mid in matches},
        'shots': shots, 'event_offsets_s': offsets, 'shot_caveat': SHOT_CLOCK_CAVEAT,
        'r_lag_availability': {'m1': int(avail['m1']), 'm2': int(avail['m2']), 'moments': len(rows)},
        'option_labels': opt['labels'], 'option_seconds': opt['seconds'],
        'entry_after_s': ({'median': float(np.median(entry_t)), 'p10': float(np.quantile(entry_t, 0.1)),
                           'p90': float(np.quantile(entry_t, 0.9))} if entry_t else None),
        'results': results, 'mechanism': mechanism,
        'timing': {'evaluation_s': t_eval, 'mechanism_s': time.time() - t0 - t_eval},
        'environment': {'python': platform.python_version(), 'workers': getattr(module, 'workers', None)},
        'rows': rows,
    }


def _mechanism(module, data, rows, matches) -> Dict[str, object]:
    units = [r for r in rows if r['box_entry_10s'] is not None]
    lags = Mx.pseudo_lags(units)
    mech_rows, drop = [], Counter()
    for mid in matches:
        trk = Tr.load(mid)
        ms = {m.key(): m for m in data[mid]['prep']['sampled']}
        for u in (u for u in units if u['match_id'] == mid):
            m = ms[u['key']]
            if u['box_entry_10s'] == 1:
                ref = m.t + u['entry_after_s']
            else:
                lag = lags.get((mid, m.third), lags.get(('*', m.third)))
                if lag is None:
                    drop['no_reference_lag'] += 1
                    continue
                ref = m.t + lag
            d = Mx.response(trk, m, ref, module.displaced_m)
            if d is None:
                drop['rows_or_structure_unavailable'] += 1
                continue
            mech_rows.append({'match_id': mid, 'third': m.third, 'entry': int(u['box_entry_10s']), **d})
    return {**Mx.run(mech_rows, list(matches), [m for m in matches if m in IDSSE_MATCHES],
                     [m for m in matches if m in METRICA_MATCHES]),
            'dropped': dict(drop), 'pseudo_lags': {f'{k[0]}|{k[1]}': v for k, v in lags.items()}}
