"""Parallel RTON labelling with per-match JSON caches under TEMPO_DATA_DIR/cache/p3/."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from functools import lru_cache
import hashlib
import json
import os
import time
from typing import Dict, Iterable, List, Sequence, Tuple

from . import extract as E
from . import labels as L
from .paths import cache_dir

DEFAULT_WORKERS = max(1, min(16, (os.cpu_count() or 2) - 4))


def settings_id(st: L.RtonSettings) -> str:
    return hashlib.sha256(json.dumps(st.as_dict(), sort_keys=True).encode()).hexdigest()[:10]


@lru_cache(maxsize=2)
def _tracking(match_id: str):
    return E.load_tracking(match_id)


def _work(task) -> List[Tuple[str, Dict[str, object], float]]:
    match_id, items, st_dict = task
    st = L.RtonSettings(**st_dict)
    trk = _tracking(match_id)
    out = []
    for key, idx, passer, target in items:
        t0 = time.perf_counter()
        res = L.label_option(trk, idx, passer, tuple(target), st)
        d = asdict(res)
        d.pop('per_plan', None)
        out.append((key, d, time.perf_counter() - t0))
    return out


def label_records(records, st: L.RtonSettings, variant: str = 'primary', *, workers: int = DEFAULT_WORKERS,
                  chunk: int = 8, tag: str = 'eval') -> Dict[str, Dict[str, object]]:
    """Label every record (cached per match + settings + variant). Returns key -> result dict."""
    sid = settings_id(st)
    by_match: Dict[str, list] = {}
    for r in records:
        by_match.setdefault(r.match_id, []).append(r)
    results: Dict[str, Dict[str, object]] = {}
    todo = []
    paths = {}
    for mid, recs in by_match.items():
        path = cache_dir() / f'labels_{tag}_{variant}_{sid}_{mid}.json'
        paths[mid] = path
        cached = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        for r in recs:
            if r.key() in cached:
                results[r.key()] = cached[r.key()]
            else:
                kind, val = r.target(variant)
                todo.append((mid, (r.key(), r.release_idx, r.passer_id, (kind, val))))
    tasks = []
    for mid in by_match:
        items = [it for m, it in todo if m == mid]
        for i in range(0, len(items), chunk):
            tasks.append((mid, items[i:i + chunk], st.as_dict()))
    if tasks:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for batch in pool.map(_work, tasks):
                for key, d, secs in batch:
                    d['seconds'] = secs
                    results[key] = d
    for mid, recs in by_match.items():
        paths[mid].write_text(json.dumps({r.key(): results[r.key()] for r in recs}), encoding='utf-8')
    return results
