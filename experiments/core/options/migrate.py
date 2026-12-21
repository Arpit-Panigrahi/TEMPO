"""Alias P6's existing option caches into the shared core cache, without recomputation.

    python -B -X utf8 -m experiments.core.options.migrate [--verify 12] [--workers N]

P6 wrote ``TEMPO_DATA_DIR/cache/p6/p6_options_<tag>_<settings_id>_<match>.jsonl`` (tags ``eval``,
``smoke3``, ``profile``), one line per (moment, lag) with the row and holder it was anchored on. Each
line becomes the core record for ``(match, row, holder, settings_id)``; the same (row, holder) seen
under several moments or tags is stored once (and must be identical, else ``CacheConflict``).

Verification: a seeded random sample of migrated keys is recomputed with the core backend and
compared byte for byte (canonical JSON of the option set). The result is written next to the cache
as ``MIGRATION_p6.json``.
"""
from __future__ import annotations

import argparse
from .workers import worker_pool
import json
from pathlib import Path
import re
import time
from typing import Dict, List, Optional, Sequence

import numpy as np

from ..config import default_workers, legacy_cache_dir
from . import compute as C
from .cache import CacheConflict, OptionCache, canonical
from .keys import OptionConfig, legacy_settings_id, pin, tracking_checksum
from ..lock import rton_lock

P6_FILE = re.compile(r'^p6_options_(?P<tag>[^_]+)_(?P<sid>[0-9a-f]{10})_(?P<match>.+)\.jsonl$')
VERIFY_SEED = 20261216


def p6_files(src: Path, config_hash: str) -> List[Path]:
    out = []
    for p in sorted(src.glob('p6_options_*.jsonl')):
        m = P6_FILE.match(p.name)
        if m and m['sid'] == config_hash:
            out.append(p)
    return out


def read_p6(path: Path) -> List[Dict[str, object]]:
    recs = []
    lines = path.read_bytes().splitlines(keepends=True)
    for idx, line in enumerate(lines):
        try:
            r = json.loads(line)
        except (UnicodeError, ValueError):
            if idx == len(lines)-1 and not line.endswith(b'\n'):
                break
            raise
        recs.append({'frame': int(r['row']), 'holder_id': r['holder'], 'options': r['options'],
                     'seconds': r.get('seconds'), 'origin': f'p6:{path.name}'})
    return recs


def migrate(cache: OptionCache, src: Optional[Path] = None, n=12, workers=1) -> Dict[str, object]:
    if n < 1:
        raise ValueError('verification requires a positive sample')
    if cache.config.hash != OptionConfig.frozen_p3b().hash:
        raise ValueError('P6 migration requires the frozen RTON backend and settings')
    with rton_lock('verify and import P6 cache'):
        return _verified_import(cache, src or legacy_cache_dir('p6'), n, workers)


def _verified_import(cache, src, n, workers):
    files = p6_files(src, legacy_settings_id(cache.config))
    batches = [(p, P6_FILE.match(p.name)['match'], read_p6(p)) for p in files]
    rng = np.random.default_rng(VERIFY_SEED)
    expected = {}
    sample = set()
    for path, mid, records in batches:
        keys = []
        for r in records:
            key = (mid, r['frame'], r['holder_id'])
            if key in expected and canonical(expected[key]) != canonical(r['options']):
                raise CacheConflict(f'inconsistent legacy options for {key}')
            expected[key] = r['options']
            keys.append(key)
        if keys:
            sample.add(keys[int(rng.integers(len(keys)))])
    keys = sorted(expected)
    sample.update(keys[i] for i in rng.choice(len(keys), min(n,len(keys)), replace=False))
    # bind each match's input bytes once: verification recomputes from a pinned snapshot of exactly
    # those bytes, and every import write is published under (and re-verified against) that digest
    digest = {mid: cache._live_checksum(mid) for _, mid, _ in batches}
    snaps = {mid: (str(pin(mid, d)) if cache.config.input_checksum is tracking_checksum else None)
             for mid, d in digest.items()}
    tasks = [(cache.config.backend, k, dict(cache.config.settings), digest[k[0]], snaps[k[0]]) for k in sorted(sample)]
    with worker_pool(max(1, workers)) as pool:
        for key, opts, _ in pool.map(_recompute, tasks):
            if canonical(opts) != canonical(expected[key]):
                raise CacheConflict(f'legacy verification failed for {key}')
    per_file, per_match = {}, {}
    for path, mid, records in batches:
        new = cache.put(mid, records, f'p6:{path.name}', data_sha=digest[mid])
        per_file[path.name] = {'lines':len(records), 'new_keys':new}
        per_match[mid] = len(cache.records(mid, digest[mid]))
    return {'source':str(src), 'config_hash':cache.hash, 'files':per_file, 'keys_per_match':per_match,
            'unique_keys':sum(per_match.values()), 'lines':sum(v['lines'] for v in per_file.values()),
            'verification':{'seed':VERIFY_SEED,'sampled':len(sample),'identical':len(sample)}}


def _recompute(task):
    backend, key, settings, sha, snap = task
    t0 = time.perf_counter()
    opts = C.work((backend, key[0], [(key[1], key[2])], settings, sha, snap))[0]['options']
    return key, opts, time.perf_counter() - t0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m experiments.core.options.migrate')
    ap.add_argument('--verify', type=int, default=12)
    ap.add_argument('--workers', type=int, default=default_workers())
    args = ap.parse_args(argv)
    cache = OptionCache(OptionConfig.frozen_p3b())
    res = migrate(cache, n=args.verify, workers=args.workers)
    print(json.dumps(res, indent=1), flush=True)
    (cache.root / 'MIGRATION_p6.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    ok = not args.verify or res['verification']['identical'] == res['verification']['sampled']
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
