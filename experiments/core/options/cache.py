"""The shared option-set cache: ``cache/core/options/<config_hash>/<match_id>.jsonl``.

One JSON line per option set: ``{match_id, frame, holder_id, config_hash, options, seconds, origin}``.
Lines are appended per finished chunk and flushed to disk, so a run killed at any point loses at
most the chunk in flight; a torn last line is ignored on reading. Any module asking for the same
``OptionKey`` gets the stored record; a second record for a key with different options is a
``CacheConflict`` (it would mean the backend is not deterministic).
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import json
import os
from pathlib import Path
import time
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from ..config import core_dir, default_workers
from ..lock import rton_lock
from . import compute as C
from .keys import OptionConfig, OptionKey

Progress = Callable[[Dict[str, object]], None]


class CacheConflict(RuntimeError):
    pass


def canonical(options: Mapping[str, object]) -> bytes:
    """Canonical bytes of an option set (bitwise comparison of two records)."""
    return json.dumps(options, sort_keys=True, separators=(',', ':')).encode()


class OptionCache:
    def __init__(self, config: OptionConfig, root: Optional[Path] = None):
        self.config = config
        self.hash = config.hash
        self.root = (root or core_dir('options')) / self.hash
        self.root.mkdir(parents=True, exist_ok=True)
        self._mem: Dict[str, Dict[Tuple[int, str], Dict[str, object]]] = {}

    # ---------------------------------------------------------------- reading ---
    def path(self, match_id: str) -> Path:
        return self.root / f'{match_id}.jsonl'

    def records(self, match_id: str) -> Dict[Tuple[int, str], Dict[str, object]]:
        if match_id not in self._mem:
            out: Dict[Tuple[int, str], Dict[str, object]] = {}
            p = self.path(match_id)
            if p.exists():
                for line in p.read_text(encoding='utf-8').splitlines():
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if rec.get('config_hash') == self.hash:
                        out[(int(rec['frame']), rec['holder_id'])] = rec
            self._mem[match_id] = out
        return self._mem[match_id]

    def _check(self, key: OptionKey) -> None:
        if key.config_hash != self.hash:
            raise ValueError(f'key {key} has config {key.config_hash}, cache is {self.hash}')

    def get(self, key: OptionKey) -> Optional[Dict[str, Dict[str, object]]]:
        self._check(key)
        rec = self.records(key.match_id).get((int(key.frame), key.holder_id))
        return None if rec is None else rec['options']

    def has(self, key: OptionKey) -> bool:
        return self.get(key) is not None

    def missing(self, keys: Iterable[OptionKey]) -> List[OptionKey]:
        return sorted({k for k in keys if not self.has(k)})

    def reload(self) -> None:
        self._mem.clear()

    # ---------------------------------------------------------------- writing ---
    def put(self, match_id: str, recs: Sequence[Mapping[str, object]], origin: str) -> int:
        """Append records ({frame, holder_id, options, seconds?}); returns how many were new."""
        have = self.records(match_id)
        new = []
        for r in recs:
            k = (int(r['frame']), r['holder_id'])
            old = have.get(k)
            if old is not None:
                if canonical(old['options']) != canonical(r['options']):
                    raise CacheConflict(f'{match_id} frame {k[0]} holder {k[1]}: different option set')
                continue
            rec = {'match_id': match_id, 'frame': k[0], 'holder_id': k[1], 'config_hash': self.hash,
                   'options': r['options'], 'seconds': r.get('seconds'), 'origin': r.get('origin', origin)}
            have[k] = rec
            new.append(rec)
        if new:
            with self.path(match_id).open('a', encoding='utf-8') as fh:
                for rec in new:
                    fh.write(json.dumps(rec) + '\n')
                fh.flush()
                os.fsync(fh.fileno())
        return len(new)

    def ensure(self, keys: Iterable[OptionKey], workers: Optional[int] = None, chunk: int = 2,
               progress: Optional[Progress] = None, origin: str = 'computed', lock: bool = True,
               lock_wait_s: float = 0.0) -> Dict[str, int]:
        """Compute every missing key (resumable). ``workers`` <= 1 computes in this process."""
        keys = set(keys)
        todo = self.missing(keys)
        stats = {'requested': len(keys), 'to_compute': len(todo)}
        if not todo:
            return {**stats, 'computed': 0}
        workers = default_workers() if workers is None else workers
        if lock:
            with rton_lock(f'option sets ({len(todo)}) {origin}', lock_wait_s):
                done = self._compute(todo, workers, chunk, progress, origin)
        else:
            done = self._compute(todo, workers, chunk, progress, origin)
        return {**stats, 'computed': done}

    def _compute(self, todo: Sequence[OptionKey], workers: int, chunk: int, progress, origin: str) -> int:
        settings, backend = dict(self.config.settings), self.config.backend
        tasks = []
        for i in range(0, len(todo), chunk):
            part = [k for k in todo[i:i + chunk]]
            by_match: Dict[str, List[Tuple[int, str]]] = {}
            for k in part:
                by_match.setdefault(k.match_id, []).append((k.frame, k.holder_id))
            tasks.extend((backend, mid, items, settings) for mid, items in by_match.items())
        t0, done = time.time(), 0

        def handle(mid: str, recs: List[Dict[str, object]]):
            nonlocal done
            self.put(mid, recs, origin)
            done += len(recs)
            if progress:
                el = time.time() - t0
                progress({'done': done, 'total': len(todo), 'elapsed_s': el, 'match_id': mid,
                          'wall_s_per_set': el / done if done else None})

        if workers <= 1:
            for task in tasks:
                handle(task[1], C.work(task))
        else:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                for task, recs in zip(tasks, pool.map(C.work, tasks)):
                    handle(task[1], recs)
        return done


def lookup(cache: OptionCache) -> Callable[[str, int, str], Optional[Dict[str, Dict[str, object]]]]:
    """``fn(match_id, frame, holder_id) -> options or None`` for feature blocks."""
    return lambda mid, frame, holder: cache.get(cache.config.key(mid, frame, holder))
