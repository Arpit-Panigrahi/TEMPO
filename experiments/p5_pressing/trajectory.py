"""Option trajectory: RTON option sets at t* - 1 s and t* - 2 s and the shrinkage features D.

The origin of every option set is the t* carrier, at all three times (results/p5_plan.md,
"Origin rule when the carrier changes"). Each earlier set is P3b's ``optionrun.option_set`` on
the one-row snapshot of that earlier row, with the frozen P3b settings.

Labelling is resumable: every finished chunk is appended to a per-match JSON-lines file under
TEMPO_DATA_DIR/cache/p5/, and a rerun skips (moment, lag) pairs already cached at the same row.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import time
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from experiments.p3_pass_robustness import labels as L
from experiments.p3b_moments import features as Fe
from experiments.p3b_moments import optionrun as O

from .paths import cache_dir

LAGS = ('m1', 'm2')
D_FEATURES = ('d_safe_1s', 'd_safe_2s', 'min_safe_2s')
EARLY_COUNTS = ('n_safe_m1', 'n_risky_m1', 'n_closed_m1', 'n_safe_m2', 'n_risky_m2', 'n_closed_m2')


def counts(options: Mapping[str, Mapping[str, object]]) -> Dict[str, float]:
    """safe / risky / closed counts from an option set (unknown and too-close are not counted)."""
    labels = [o['label'] for o in options.values()]
    return {'safe': float(labels.count('robust')), 'risky': float(labels.count('fragile')),
            'closed': float(labels.count('closed'))}


def option_set_at(trk, idx: int, carrier_id: str, st: L.RtonSettings) -> Dict[str, Dict[str, object]]:
    return O.option_set(Fe.snapshot(trk, idx), carrier_id, st)


def d_features(n_safe_t: float, early: Mapping[str, Mapping[str, float]]) -> Dict[str, float]:
    """D and the six earlier-time counts from the t* safe count and the m1 / m2 counts."""
    c1, c2 = early['m1'], early['m2']
    return {'n_safe_m1': c1['safe'], 'n_risky_m1': c1['risky'], 'n_closed_m1': c1['closed'],
            'n_safe_m2': c2['safe'], 'n_risky_m2': c2['risky'], 'n_closed_m2': c2['closed'],
            'd_safe_1s': n_safe_t - c1['safe'], 'd_safe_2s': n_safe_t - c2['safe'],
            'min_safe_2s': min(n_safe_t, c1['safe'], c2['safe'])}


# ------------------------------------------------------------------ resumable labelling ---

def cache_path(match_id: str, sid: str) -> Path:
    return cache_dir() / f'p5_trajectory_{sid}_{match_id}.jsonl'


def read_cache(path: Path) -> Dict[Tuple[str, str], Dict[str, object]]:
    """(key, lag) -> record. A torn last line (interrupted write) is ignored."""
    out: Dict[Tuple[str, str], Dict[str, object]] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding='utf-8').splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        out[(rec['key'], rec['lag'])] = rec
    return out


def _work(task):
    match_id, items, st_dict = task
    st = L.RtonSettings(**st_dict)
    trk = O._tracking(match_id)
    res = []
    for key, lag, idx, carrier in items:
        t0 = time.perf_counter()
        opts = option_set_at(trk, idx, carrier, st)
        res.append({'key': key, 'lag': lag, 'idx': int(idx), 'options': opts,
                    'seconds': time.perf_counter() - t0})
    return res


def todo_items(moments: Sequence, rows: Mapping[str, Mapping[str, int]],
               cached: Mapping[Tuple[str, str], Mapping[str, object]]) -> List[Tuple[str, str, int, str]]:
    out = []
    for m in moments:
        for lag in LAGS:
            idx = rows[m.key()][lag]
            hit = cached.get((m.key(), lag))
            if hit is None or hit['idx'] != idx:
                out.append((m.key(), lag, idx, m.carrier_id))
    return out


def label_match(match_id: str, moments: Sequence, rows: Mapping[str, Mapping[str, int]], st: L.RtonSettings,
                workers: int, chunk: int = 2, log=print) -> Dict[Tuple[str, str], Dict[str, object]]:
    """Option sets at m1 and m2 for every moment of one match; appends each finished chunk."""
    path = cache_path(match_id, O.settings_id(st))
    cached = read_cache(path)
    todo = todo_items(moments, rows, cached)
    log(f'    {match_id}: {len(moments)} moments, {len(todo)} evaluations to do '
        f'({2 * len(moments) - len(todo)} cached)')
    if todo:
        tasks = [(match_id, todo[i:i + chunk], st.as_dict()) for i in range(0, len(todo), chunk)]
        t0 = time.time()
        with ProcessPoolExecutor(max_workers=workers) as pool, path.open('a', encoding='utf-8') as fh:
            for n, batch in enumerate(pool.map(_work, tasks), 1):
                for rec in batch:
                    fh.write(json.dumps(rec) + '\n')
                    cached[(rec['key'], rec['lag'])] = rec
                fh.flush()
                if n % 50 == 0 or n == len(tasks):
                    el = time.time() - t0
                    log(f'    {match_id}: {n}/{len(tasks)} chunks, {el / 60:.1f} min, '
                        f'eta {el / n * (len(tasks) - n) / 60:.1f} min')
    return cached


def label_in_process(trk, moments: Sequence, rows: Mapping[str, Mapping[str, int]],
                     st: L.RtonSettings) -> Dict[Tuple[str, str], Dict[str, object]]:
    """Same records as ``label_match`` for a supplied Tracking, in this process, uncached (tests)."""
    out = {}
    for m in moments:
        for lag in LAGS:
            idx = rows[m.key()][lag]
            out[(m.key(), lag)] = {'key': m.key(), 'lag': lag, 'idx': idx,
                                   'options': option_set_at(trk, idx, m.carrier_id, st)}
    return out


def trajectory_features(n_safe_t: float, key: str,
                        records: Mapping[Tuple[str, str], Mapping[str, object]]) -> Optional[Dict[str, float]]:
    if any((key, lag) not in records for lag in LAGS):
        return None
    return d_features(n_safe_t, {lag: counts(records[(key, lag)]['options']) for lag in LAGS})


def seconds(records: Iterable[Mapping[str, object]]) -> List[float]:
    return [float(r['seconds']) for r in records if 'seconds' in r]
