"""The shared option-set cache: ``cache/core/options/<config_hash>/<match_id>.jsonl``.

One JSON line per option set: ``{match_id, frame, holder_id, config_hash, options, seconds, origin}``.
Lines are appended per finished chunk and flushed to disk, so a run killed at any point loses at
most the chunk in flight; a torn last line is repaired under the writer lock. Any module asking for the same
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
from .keys import InputChanged, OptionConfig, OptionKey, pin, tracking_checksum, verified_checksum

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
        self._mem, self._gen = {}, {}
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

    def path(self, match_id, data_sha=None):
        if Path(match_id).name != match_id or not match_id:
            raise ValueError('invalid match identifier')
        data_sha = self.config.key(match_id, 0, '').data_sha if data_sha is None else data_sha
        return self.root / f'{match_id}.{data_sha}.jsonl'

    def _read_locked(self, path, match_id, data_sha):
        data = path.read_bytes() if path.exists() else b''
        if data and not data.endswith(b'\n'):
            data = data[:data.rfind(b'\n') + 1]
            self._replace(path, data)
        out = {}
        for line in data.splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                raise CacheConflict(f'malformed record in {path}') from None
            if (r.get('match_id') != match_id or r.get('data_sha') != data_sha
                    or r.get('config_hash') != self.hash or type(r.get('frame')) is not int
                    or not isinstance(r.get('holder_id'), str) or not isinstance(r.get('options'), dict)):
                raise CacheConflict(f'invalid record in {path}')
            k = (r['frame'], r['holder_id'])
            if k in out and canonical(out[k]['options']) != canonical(r['options']):
                raise CacheConflict(f'conflicting records in {path} for {k}')
            out[k] = r
        return data, out

    @staticmethod
    def _generation(path):
        try:
            st = path.stat()
        except FileNotFoundError:
            return None
        return (st.st_size, st.st_mtime_ns, st.st_ino)

    def _view(self, match_id, data_sha, refresh=False):
        """Records of one match file. ``refresh`` re-reads only if the committed file generation changed
        (writes replace the file atomically), so many misses against one file parse it once."""
        path = self.path(match_id, data_sha)
        if path not in self._mem or (refresh and self._gen.get(path) != self._generation(path)):
            with exclusive(path.with_suffix('.lock'), 'cache read', wait_s=120):
                self._gen[path] = self._generation(path)
                _, self._mem[path] = self._read_locked(path, match_id, data_sha)
        return self._mem[path]

    def records(self, match_id, data_sha=None):
        sha = self.config.key(match_id, 0, '').data_sha if data_sha is None else data_sha
        return self._view(match_id, sha)

    def _check(self, key):
        if key != self.config.key(key.match_id, key.frame, key.holder_id):
            raise ValueError(f'option identity mismatch: {key} (config or input checksum differs)')

    def get(self, key: OptionKey) -> Optional[Dict[str, Dict[str, object]]]:
        """Stored options, or None. A miss re-reads the committed file, so a key another process
        (or another cache instance) has published since this view was loaded is found."""
        self._check(key)
        k = (int(key.frame), key.holder_id)
        rec = self._view(key.match_id, key.data_sha).get(k)
        if rec is None:
            rec = self._view(key.match_id, key.data_sha, refresh=True).get(k)
        return None if rec is None else rec['options']

    def has(self, key: OptionKey) -> bool:
        return self.get(key) is not None

    def missing(self, keys: Iterable[OptionKey]) -> List[OptionKey]:
        return sorted({k for k in keys if not self.has(k)})

    def reload(self) -> None:
        self._mem.clear()
        self._gen.clear()

    def _live_checksum(self, match_id: str) -> str:
        """The input checksum re-derived from the bytes now (no stat memo for the default input)."""
        if self.config.input_checksum is tracking_checksum:
            from ..tracking import tracking_path
            return verified_checksum(tracking_path(match_id))
        return self.config.input_checksum(match_id)

    def verify_inputs(self, keys: Iterable[OptionKey]) -> None:
        """Every (match, data_sha) of ``keys`` must equal the input's bytes now (no stat memo).

        A rewrite that keeps size and mtime makes the keys stale: ``InputChanged``, nothing is served.
        """
        for mid, sha in sorted({(k.match_id, k.data_sha) for k in keys}):
            live = self._live_checksum(mid)
            if live != sha:
                raise InputChanged(f'{mid}: keys carry input {sha[:12]}, the bytes are now {live[:12]}')

    # ---------------------------------------------------------------- writing ---
    def put(self, match_id: str, recs: Sequence[Mapping[str, object]], origin: str,
            data_sha: Optional[str] = None) -> int:
        """Publish records ({frame, holder_id, options, data_sha?, seconds?}); returns how many were new.

        Under the writer lock the live input checksum is re-derived from the bytes; every record must
        carry (or be published for) exactly that checksum, else ``InputChanged`` and nothing is written.
        """
        expected = data_sha or self.config.key(match_id, 0, '').data_sha
        path = self.path(match_id, expected)
        with exclusive(path.with_suffix('.lock'), 'cache write', wait_s=120):
            live = self._live_checksum(match_id)
            if live != expected:
                raise InputChanged(f'{match_id}: input changed during computation (computed for {expected[:12]}, '
                                   f'now {live[:12]}); nothing published')
            data, have = self._read_locked(path, match_id, expected)
            new = []
            for r in recs:
                k = (r['frame'], r['holder_id'])
                if type(k[0]) is not int or not isinstance(k[1], str) or not isinstance(r['options'], dict):
                    raise ValueError('invalid option record')
                if r.get('data_sha', expected) != expected:
                    raise InputChanged(f'{match_id} frame {k[0]}: record computed from {str(r.get("data_sha"))[:12]}, '
                                       f'not {expected[:12]}; nothing published')
                if k in have:
                    if canonical(have[k]['options']) != canonical(r['options']):
                        raise CacheConflict(f'{match_id} frame {k[0]} holder {k[1]}: different option set')
                    continue
                rec = {**r, 'match_id': match_id, 'config_hash': self.hash, 'data_sha': expected,
                       'origin': r.get('origin', origin)}
                have[k] = rec
                new.append(canonical(rec) + b'\n')
            if new:
                self._replace(path, data + b''.join(new))
            self._mem[path], self._gen[path] = have, self._generation(path)
        return len(new)

    def ensure(self, keys: Iterable[OptionKey], workers: Optional[int] = None, chunk: int = 2,
               progress: Optional[Progress] = None, origin: str = 'computed',
               lock_wait_s: float = 0.0) -> Dict[str, int]:
        """Compute every missing key under the machine-wide RTON lock (there is no unlocked path).

        Misses are re-read under the lock, so a stale snapshot never recomputes published keys.
        ``workers`` <= 1 computes in this process.
        """
        keys = set(keys)
        with rton_lock(f'option sets {origin}', lock_wait_s):
            self.reload()
            self.verify_inputs(keys)                       # also on an all-hit request
            todo = self.missing(keys)
            stats = {'requested': len(keys), 'to_compute': len(todo)}
            if not todo:
                return {**stats, 'computed': 0}
            workers = default_workers() if workers is None else workers
            return {**stats, 'computed': self._compute(todo, workers, chunk, progress, origin)}

    def _compute(self, todo: Sequence[OptionKey], workers: int, chunk: int, progress, origin: str) -> int:
        """Call only while holding the RTON lock (``ensure``)."""
        settings, backend = dict(self.config.settings), self.config.backend
        pinned: Dict[Tuple[str, str], Optional[str]] = {}
        for k in todo:                                      # bind each input at compute start
            if (k.match_id, k.data_sha) not in pinned:
                if self.config.input_checksum is tracking_checksum:
                    pinned[(k.match_id, k.data_sha)] = str(pin(k.match_id, k.data_sha))
                else:
                    if self._live_checksum(k.match_id) != k.data_sha:
                        raise InputChanged(f'{k.match_id}: keys carry {k.data_sha[:12]}, input is different')
                    pinned[(k.match_id, k.data_sha)] = None
        tasks = []
        for i in range(0, len(todo), chunk):
            by_match: Dict[Tuple[str, str], List[Tuple[int, str]]] = {}
            for k in todo[i:i + chunk]:
                by_match.setdefault((k.match_id, k.data_sha), []).append((k.frame, k.holder_id))
            tasks.extend((backend, mid, items, settings, sha, pinned[(mid, sha)])
                         for (mid, sha), items in by_match.items())
        t0, done = time.time(), 0

        def handle(task, recs: List[Dict[str, object]]):
            nonlocal done
            self.put(task[1], recs, origin, data_sha=task[4])
            done += len(recs)
            if progress:
                el = time.time() - t0
                progress({'done': done, 'total': len(todo), 'elapsed_s': el, 'match_id': task[1],
                          'wall_s_per_set': el / done if done else None})

        if workers <= 1:
            for task in tasks:
                handle(task, C.work(task))
        else:
            with worker_pool(workers) as pool:
                for task, recs in zip(tasks, pool.map(C.work, tasks)):
                    handle(task, recs)
        return done


class ScopedOptions:
    """Read-only, detached view for a module's feature stage.

    Built by reading exactly the planned keys once (before the feature callback runs); it keeps only
    their canonical bytes, never the cache object, a bound method or a path. ``get`` returns a fresh
    deep copy each call, so no module can mutate what another observes, and any unplanned key is
    refused before any lookup. A planned key that is not cached reads as None.
    """
    __slots__ = ('_values',)

    def __init__(self, cache: 'OptionCache', allowed: Iterable[OptionKey]):
        vals = {}
        for k in set(allowed):
            opts = cache.get(k)
            vals[k] = None if opts is None else canonical(opts)
        object.__setattr__(self, '_values', vals)

    def __setattr__(self, name, value):
        raise AttributeError('ScopedOptions is read-only')

    def get(self, key: OptionKey) -> Optional[Dict[str, Dict[str, object]]]:
        vals = object.__getattribute__(self, '_values')
        if key not in vals:
            raise PermissionError(f'option key {key.match_id} frame {key.frame} holder {key.holder_id} '
                                  'was not in this module\'s planned demand')
        raw = vals[key]
        return None if raw is None else json.loads(raw)

    def __reduce__(self):
        raise TypeError('ScopedOptions cannot be pickled')


def lookup(cache: OptionCache) -> Callable[[str, int, str], Optional[Dict[str, Dict[str, object]]]]:
    """``fn(match_id, frame, holder_id) -> options or None`` for feature blocks."""
    return lambda mid, frame, holder: cache.get(cache.config.key(mid, frame, holder))
