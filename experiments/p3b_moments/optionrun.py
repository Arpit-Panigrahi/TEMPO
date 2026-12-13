"""RTON option set at t*: one robust / fragile / closed label per teammate of the carrier.

Every option is (carrier -> teammate as a moving receiver) with P3's adapter
(``experiments.p3_pass_robustness.labels.label_option``) applied to the one-row t* snapshot,
so RTON sees positions and backward velocities at t* only. Results are cached per match and
settings under TEMPO_DATA_DIR/cache/p3/ (never in git).
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
import hashlib
import json
import os
import time
from typing import Dict, List, Sequence

from experiments.p3_pass_robustness import extract as E
from experiments.p3_pass_robustness import labels as L
from experiments.p3_pass_robustness.paths import cache_dir

from . import features as Fe

DEFAULT_WORKERS = max(1, min(16, (os.cpu_count() or 2) - 4))


def settings_id(st: L.RtonSettings) -> str:
    return hashlib.sha256(json.dumps(st.as_dict(), sort_keys=True).encode()).hexdigest()[:10]


def option_set(snap, carrier_id: str, st: L.RtonSettings) -> Dict[str, Dict[str, object]]:
    """teammate -> {label, reason, n_plans} for every tracked teammate of the carrier at t*."""
    out = {}
    for mate in Fe.teammates(snap, carrier_id):
        r = L.label_option(snap, 0, carrier_id, ('player', mate), st)
        out[mate] = {'label': r.label, 'reason': r.reason, 'n_plans': r.n_plans}
    return out


@lru_cache(maxsize=2)
def _tracking(match_id: str):
    return E.load_tracking(match_id)


def _work(task):
    match_id, items, st_dict = task
    st = L.RtonSettings(**st_dict)
    trk = _tracking(match_id)
    res = []
    for key, tstar, carrier in items:
        t0 = time.perf_counter()
        opts = option_set(Fe.snapshot(trk, tstar), carrier, st)
        res.append((key, {'options': opts, 'seconds': time.perf_counter() - t0}))
    return res


def label_in_process(trk, moments: Sequence, st: L.RtonSettings) -> Dict[str, Dict[str, object]]:
    """Same result as ``label_moments`` for a supplied Tracking, in this process, no cache."""
    out = {}
    for m in moments:
        t0 = time.perf_counter()
        out[m.key()] = {'options': option_set(Fe.snapshot(trk, m.tstar_idx), m.carrier_id, st),
                        'seconds': time.perf_counter() - t0, 'tstar_idx': m.tstar_idx}
    return out


def label_moments(moments: Sequence, st: L.RtonSettings, *, tag: str, workers: int = DEFAULT_WORKERS,
                  chunk: int = 2, trk=None) -> Dict[str, Dict[str, object]]:
    """key -> {'options': {mate: {...}}, 'seconds': float} for every moment (cached).

    With ``trk`` the moments are labelled in this process against that Tracking, uncached.
    """
    if trk is not None:
        return label_in_process(trk, moments, st)
    sid = settings_id(st)
    by_match: Dict[str, List] = {}
    for m in moments:
        by_match.setdefault(m.match_id, []).append(m)
    results: Dict[str, Dict[str, object]] = {}
    tasks, paths = [], {}
    for mid, ms in by_match.items():
        path = cache_dir() / f'p3b_options_{tag}_{sid}_{mid}.json'
        paths[mid] = path
        cached = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        todo = []
        for m in ms:
            hit = cached.get(m.key())
            if hit is not None and hit.get('tstar_idx') == m.tstar_idx:
                results[m.key()] = hit
            else:
                todo.append((m.key(), m.tstar_idx, m.carrier_id))
        for i in range(0, len(todo), chunk):
            tasks.append((mid, todo[i:i + chunk], st.as_dict()))
    tstar = {m.key(): m.tstar_idx for m in moments}
    if tasks:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for n, batch in enumerate(pool.map(_work, tasks), 1):
                for key, d in batch:
                    results[key] = {**d, 'tstar_idx': tstar[key]}
                if n % 200 == 0:
                    print(f'    options: {n}/{len(tasks)} chunks', flush=True)
    for mid, ms in by_match.items():
        paths[mid].write_text(json.dumps({m.key(): results[m.key()] for m in ms}), encoding='utf-8')
    return results
