"""The shared option-set cache: ``cache/core/options/<config_hash>/<match_id>.jsonl``.

One JSON line per option set: ``{match_id, frame, holder_id, config_hash, options, seconds, origin}``.
Lines are appended per finished chunk and flushed to disk, so a run killed at any point loses at
most the chunk in flight; a torn last line is ignored on reading. Any module asking for the same
``OptionKey`` gets the stored record; a second record for a key with different options is a
``CacheConflict`` (it would mean the backend is not deterministic).
"""
from __future__ import annotations

from .workers import worker_pool
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from ..config import core_dir, default_workers
from ..lock import exclusive, rton_lock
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
        self._mem = {}
        manifest = self.root / 'manifest.json'
        with exclusive(self.root / 'manifest.lock', 'cache configuration', wait_s=60):
            if manifest.exists():
                if json.loads(manifest.read_bytes()) != config.manifest():
                    raise CacheConflict(f'configuration mismatch in {manifest}')
            else:
                self._replace(manifest, canonical(config.manifest()))

    @staticmethod
    def _replace(path, payload):
        with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            try:
                tmp.write(payload)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp.close()
                os.replace(tmp.name, path)
            finally:
                tmp.close()
                Path(tmp.name).unlink(missing_ok=True)

    def path(self, match_id):
        if Path(match_id).name != match_id or not match_id:
            raise ValueError('invalid match identifier')
        data_sha = self.config.key(match_id, 0, '').data_sha
        return self.root / f'{match_id}.{data_sha}.jsonl'

    def _read_locked(self, path, match_id):
        data = path.read_bytes() if path.exists() else b''
        if data and not data.endswith(b'\n'):
            data = data[:data.rfind(b'\n') + 1]
            self._replace(path, data)
        out = {}
        sha = self.config.input_checksum(match_id)
        for line in data.splitlines():
            r = json.loads(line)
            if (r.get('match_id') != match_id or r.get('data_sha') != sha
                    or r.get('config_hash') != self.hash or type(r.get('frame')) is not int
                    or not isinstance(r.get('holder_id'), str) or not isinstance(r.get('options'), dict)):
                raise CacheConflict(f'invalid record in {path}')
            k = (r['frame'], r['holder_id'])
            if k in out and canonical(out[k]['options']) != canonical(r['options']):
                raise CacheConflict(f'conflicting records in {path} for {k}')
            out[k] = r
        return data, out

    def records(self, match_id):
        path = self.path(match_id)
        if path not in self._mem:
            with exclusive(path.with_suffix('.lock'), 'cache read', wait_s=120):
                _, self._mem[path] = self._read_locked(path, match_id)
        return self._mem[path]

    def _check(self, key):
        if key != self.config.key(key.match_id, key.frame, key.holder_id):
            raise ValueError(f'option identity mismatch: {key}')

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
        path = self.path(match_id)
        with exclusive(path.with_suffix('.lock'), 'cache write', wait_s=120):
            data, have = self._read_locked(path, match_id)
            new = []
            for r in recs:
                k = (r['frame'], r['holder_id'])
                if type(k[0]) is not int or not isinstance(k[1], str) or not isinstance(r['options'], dict):
                    raise ValueError('invalid option record')
                if k in have:
                    if canonical(have[k]['options']) != canonical(r['options']):
                        raise CacheConflict(f'{match_id} frame {k[0]} holder {k[1]}: different option set')
                    continue
                rec = {**r, 'match_id': match_id, 'config_hash': self.hash,
                       'data_sha': self.config.input_checksum(match_id), 'origin': r.get('origin', origin)}
                have[k] = rec
                new.append(canonical(rec) + b'\n')
            if new:
                self._replace(path, data + b''.join(new))
            self._mem[path] = have
        return len(new)

    def ensure(self, keys: Iterable[OptionKey], workers: Optional[int] = None, chunk: int = 2,
               progress: Optional[Progress] = None, origin: str = 'computed', lock: bool = True,
               lock_wait_s: float = 0.0) -> Dict[str, int]:
        """Compute every missing key (resumable). ``workers`` <= 1 computes in this process."""
        keys = set(keys)
        if lock:
            with rton_lock(f"option sets {origin}", lock_wait_s):
                return self.ensure(keys, workers, chunk, progress, origin, lock=False)
        self.reload()
        todo = self.missing(keys)
        stats = {'requested': len(keys), 'to_compute': len(todo)}
        if not todo:
            return {**stats, 'computed': 0}
        workers = default_workers() if workers is None else workers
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
            with worker_pool(workers) as pool:
                for task, recs in zip(tasks, pool.map(C.work, tasks)):
                    handle(task[1], recs)
        return done


def lookup(cache: OptionCache) -> Callable[[str, int, str], Optional[Dict[str, Dict[str, object]]]]:
    """``fn(match_id, frame, holder_id) -> options or None`` for feature blocks."""
    return lambda mid, frame, holder: cache.get(cache.config.key(mid, frame, holder))
