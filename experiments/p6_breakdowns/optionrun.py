"""Resumable RTON option sets for P6 (ball-holder anchored at t, t - 1 s, t - 2 s).

Each finished chunk is appended to a per-match JSON-lines file under TEMPO_DATA_DIR/cache/p6/,
keyed by (moment key, lag) and checked against the row and holder, so a run interrupted by sleep
or a crash resumes where it stopped. A torn last line is ignored.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import time
from typing import Dict, List, Mapping, Sequence, Tuple

from experiments.p3_pass_robustness import labels as L
from experiments.p3b_moments import optionrun as O3

from . import features as F
from .paths import cache_dir

DEFAULT_WORKERS = O3.DEFAULT_WORKERS
Task = Tuple[str, str, int, str]   # (moment key, lag, row, holder id)


def cache_path(match_id: str, sid: str, tag: str = 'eval') -> Path:
    return cache_dir() / f'p6_options_{tag}_{sid}_{match_id}.jsonl'


def read_cache(path: Path) -> Dict[Tuple[str, str], Dict[str, object]]:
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
    trk = O3._tracking(match_id)
    res = []
    for key, lag, row, holder in items:
        t0 = time.perf_counter()
        opts = F.option_set_at(trk, row, holder, st)
        res.append({'key': key, 'lag': lag, 'row': int(row), 'holder': holder, 'options': opts,
                    'seconds': time.perf_counter() - t0})
    return res


def todo(tasks: Sequence[Task], cached: Mapping[Tuple[str, str], Mapping[str, object]]) -> List[Task]:
    return [x for x in tasks if (h := cached.get((x[0], x[1]))) is None or h['row'] != x[2] or h['holder'] != x[3]]


def label_match(match_id: str, tasks: Sequence[Task], st: L.RtonSettings, workers: int, chunk: int = 2,
                tag: str = 'eval', log=print) -> Dict[Tuple[str, str], Dict[str, object]]:
    path = cache_path(match_id, O3.settings_id(st), tag)
    cached = read_cache(path)
    work = todo(tasks, cached)
    log(f'    {match_id}: {len(tasks)} option sets, {len(work)} to do ({len(tasks) - len(work)} cached)')
    if work:
        chunks = [(match_id, work[i:i + chunk], st.as_dict()) for i in range(0, len(work), chunk)]
        t0 = time.time()
        with ProcessPoolExecutor(max_workers=workers) as pool, path.open('a', encoding='utf-8') as fh:
            for n, batch in enumerate(pool.map(_work, chunks), 1):
                for rec in batch:
                    fh.write(json.dumps(rec) + '\n')
                    cached[(rec['key'], rec['lag'])] = rec
                fh.flush()
                if n % 50 == 0 or n == len(chunks):
                    el = time.time() - t0
                    log(f'    {match_id}: {n}/{len(chunks)} chunks, {el / 60:.1f} min, '
                        f'eta {el / n * (len(chunks) - n) / 60:.1f} min')
    return cached


def label_in_process(trk, tasks: Sequence[Task], st: L.RtonSettings) -> Dict[Tuple[str, str], Dict[str, object]]:
    """Same records as ``label_match`` for a supplied Tracking, in this process, uncached (tests)."""
    return {(k, lag): {'key': k, 'lag': lag, 'row': row, 'holder': h, 'options': F.option_set_at(trk, row, h, st)}
            for k, lag, row, h in tasks}


def records_for(key: str, cached: Mapping[Tuple[str, str], Mapping[str, object]]) -> Dict[str, Dict[str, object]]:
    return {lag: {'row': r['row'], 'holder': r['holder'], 'options': r['options']}
            for (k, lag), r in cached.items() if k == key}
