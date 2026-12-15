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
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import re
import time
from typing import Dict, List, Optional, Sequence

import numpy as np

from ..config import default_workers, legacy_cache_dir
from . import compute as C
from .cache import OptionCache, canonical
from .keys import OptionConfig, OptionKey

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
    for line in path.read_text(encoding='utf-8').splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        recs.append({'frame': int(r['row']), 'holder_id': r['holder'], 'options': r['options'],
                     'seconds': r.get('seconds'), 'origin': f'p6:{path.name}'})
    return recs


def migrate(cache: OptionCache, src: Optional[Path] = None) -> Dict[str, object]:
    src = src or legacy_cache_dir('p6')
    files = p6_files(src, cache.hash)
    per_file, per_match = {}, {}
    for p in files:
        match_id = P6_FILE.match(p.name)['match']
        recs = read_p6(p)
        new = cache.put(match_id, recs, f'p6:{p.name}')
        per_file[p.name] = {'lines': len(recs), 'new_keys': new}
        per_match[match_id] = len(cache.records(match_id))
    return {'source': str(src), 'config_hash': cache.hash, 'files': per_file, 'keys_per_match': per_match,
            'unique_keys': sum(per_match.values()), 'lines': sum(v['lines'] for v in per_file.values())}


def _recompute(task):
    backend, key, settings = task
    t0 = time.perf_counter()
    opts = C.resolve(backend)(key[0], key[1], key[2], settings)
    return key, opts, time.perf_counter() - t0


def verify(cache: OptionCache, matches: Sequence[str], n: int, workers: int, seed: int = VERIFY_SEED) -> Dict[str, object]:
    """Recompute ``n`` seeded random migrated keys and compare canonical bytes."""
    keys = sorted((m, f, h) for m in matches for (f, h) in cache.records(m))
    rng = np.random.default_rng(seed)
    pick = [keys[i] for i in sorted(rng.choice(len(keys), min(n, len(keys)), replace=False).tolist())]
    tasks = [(cache.config.backend, k, dict(cache.config.settings)) for k in pick]
    rows = []
    with ProcessPoolExecutor(max_workers=max(1, min(workers, len(tasks)))) as pool:
        for key, opts, secs in pool.map(_recompute, tasks):
            stored = cache.get(OptionKey(key[0], key[1], key[2], cache.hash))
            rows.append({'match_id': key[0], 'frame': key[1], 'holder_id': key[2], 'seconds': secs,
                         'identical': canonical(stored) == canonical(opts), 'n_options': len(opts)})
    return {'seed': seed, 'sampled': len(rows), 'identical': sum(r['identical'] for r in rows), 'rows': rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m experiments.core.options.migrate')
    ap.add_argument('--verify', type=int, default=12)
    ap.add_argument('--workers', type=int, default=default_workers())
    args = ap.parse_args(argv)
    cache = OptionCache(OptionConfig.frozen_p3b())
    res = migrate(cache)
    print(json.dumps({k: v for k, v in res.items() if k != 'files'}, indent=1), flush=True)
    if args.verify:
        from ..lock import rton_lock
        with rton_lock('migration verification'):
            res['verification'] = verify(cache, sorted(res['keys_per_match']), args.verify, args.workers)
        v = res['verification']
        print(f"verified {v['identical']}/{v['sampled']} bitwise identical", flush=True)
    (cache.root / 'MIGRATION_p6.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    ok = not args.verify or res['verification']['identical'] == res['verification']['sampled']
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
