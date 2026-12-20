"""Option-set cache identity (schema 2).

An option set is determined by the tracking it is computed on, the row, the holder it is anchored
on, the backend's settings and the backend's code. The key carries all of them:

``OptionKey(match_id, frame, holder_id, config_hash, data_sha)``

* ``config_hash``: the **full** SHA-256 of one uniform envelope
  ``{"schema": 2, "backend": <import path>, "settings": <settings>, "implementation": <revision>}``.
  Every backend, the default RTON one included, uses the same envelope, so no two (backend,
  settings, code) combinations can serialise alike, and there is no truncated digest to collide.
* ``implementation``: SHA-256 over the backend's source files (CRLF normalised), which for the RTON
  backend are the ``v3/rton`` engine / integration / physics modules it imports plus the adapter code
  (``RTON_SOURCES``); for any other backend, the file of the module that defines it.
* ``data_sha``: ``experiments.core.tracking.fingerprint`` of the match's tracking.

``settings_id`` (P3b's 10-character id, ``73dece0878`` for the frozen settings) is kept as a label
in the cache manifest only; it is not an identity.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import hashlib
import importlib.util
import json
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Mapping

from ..config import REPO_ROOT, RESULTS_DIR

SCHEMA = 2
DEFAULT_BACKEND = 'experiments.core.options.compute:rton_option_set'
# Every source file the default backend executes to compute an option set (a test checks this list
# covers every v3.rton module the backend imports).
RTON_SOURCES = (
    'experiments/core/options/compute.py',
    'experiments/core/tracking.py',                      # tracking decoder (core cache reader)
    'experiments/p3_pass_robustness/extract.py',         # Tracking dataclass
    'experiments/p3_pass_robustness/labels.py',
    'experiments/p3b_moments/optionrun.py',
    'experiments/p3b_moments/features.py',
    'v3/rton/engine/contract_v1_1.py', 'v3/rton/engine/sequence.py',
    'v3/rton/integration/certified_v1_1.py',
    'v3/rton/physics/certified_v1_1.py', 'v3/rton/physics/exact_v1_1.py', 'v3/rton/physics/primitives.py',
)
P3B_FROZEN = RESULTS_DIR / 'p3b_frozen_config.json'


@dataclass(frozen=True, order=True)
class OptionKey:
    match_id: str
    frame: int
    holder_id: str
    config_hash: str
    data_sha: str

    def as_tuple(self):
        return (self.match_id, int(self.frame), self.holder_id, self.config_hash, self.data_sha)


def _digest_files(paths) -> str:
    h = hashlib.sha256()
    for p in paths:
        p = Path(p)
        if not p.is_file():
            raise FileNotFoundError(f'implementation source missing: {p}')
        h.update(p.relative_to(REPO_ROOT).as_posix().encode() + b'\0' if p.is_relative_to(REPO_ROOT)
                 else p.name.encode() + b'\0')
        h.update(p.read_bytes().replace(b'\r\n', b'\n'))
        h.update(b'\0')
    return h.hexdigest()


def implementation_revision(backend: str = DEFAULT_BACKEND) -> str:
    """SHA-256 of the source the backend runs (see module docstring)."""
    if backend == DEFAULT_BACKEND:
        return _digest_files([REPO_ROOT / p for p in RTON_SOURCES])
    mod = backend.partition(':')[0]
    spec = importlib.util.find_spec(mod)
    if spec is None or not spec.origin:
        raise ValueError(f'backend module {mod!r} not found')
    return _digest_files([spec.origin])


def envelope(settings: Mapping[str, object], backend: str, implementation: str) -> bytes:
    return json.dumps({'schema': SCHEMA, 'backend': backend, 'settings': dict(settings),
                       'implementation': implementation}, sort_keys=True, separators=(',', ':')).encode()


def config_hash(settings: Mapping[str, object], backend: str = DEFAULT_BACKEND, implementation: str = None) -> str:
    impl = implementation_revision(backend) if implementation is None else implementation
    return hashlib.sha256(envelope(settings, backend, impl)).hexdigest()


def settings_id(settings: Mapping[str, object]) -> str:
    """P3b's 10-character settings id (a label only)."""
    return hashlib.sha256(json.dumps(dict(settings), sort_keys=True).encode()).hexdigest()[:10]


@lru_cache(maxsize=32)
def _tracking_sha(path, size, modified, changed, inode):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


class InputChanged(RuntimeError):
    """The tracking bytes are not the ones the option keys were built for."""


def verified_checksum(path: Path) -> str:
    """SHA-256 of the file's bytes, always re-read (never memoised by stat)."""
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def pin(match_id: str, expected: str) -> Path:
    """An immutable, content-addressed snapshot of the match's tracking with digest ``expected``.

    The live file is hashed byte for byte (no stat memo); if it is not ``expected`` the keys are stale
    and ``InputChanged`` is raised. The snapshot is copied, re-hashed, and only then used by workers.
    """
    from ..config import core_dir
    from ..tracking import tracking_path
    import os
    import shutil
    src = tracking_path(match_id)
    snap = core_dir('snapshots') / f'{match_id}.{expected}.npz'
    if not snap.exists():
        tmp = snap.with_name(snap.name + f'.tmp{os.getpid()}')
        shutil.copyfile(src, tmp)
        if verified_checksum(tmp) != expected:
            tmp.unlink(missing_ok=True)
            raise InputChanged(f'{match_id}: tracking bytes differ from the checksum the keys carry ({expected[:12]})')
        os.replace(tmp, snap)
    elif verified_checksum(snap) != expected:
        raise InputChanged(f'{match_id}: snapshot {snap.name} is corrupt')
    return snap


def tracking_checksum(match_id: str) -> str:
    from ..tracking import tracking_path, import_tracking
    path = tracking_path(match_id)
    if not path.exists():
        from ..lock import exclusive
        with exclusive(path.with_suffix(".import.lock"), "tracking import", wait_s=120):
            import_tracking(match_id)
    stat = path.stat()
    return _tracking_sha(path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino)


@dataclass(frozen=True, init=False)
class OptionConfig:
    _settings: str
    backend: str
    implementation: str
    input_checksum: Callable[[str], str]

    def __init__(self, settings, backend=DEFAULT_BACKEND, implementation='', input_checksum=tracking_checksum):
        object.__setattr__(self, '_settings', json.dumps(dict(settings), sort_keys=True))
        object.__setattr__(self, 'backend', backend)
        object.__setattr__(self, 'implementation', implementation or implementation_revision(backend))
        object.__setattr__(self, 'input_checksum', input_checksum)

    @property
    def settings(self):
        return MappingProxyType(json.loads(self._settings))

    @property
    def hash(self) -> str:
        return config_hash(self.settings, self.backend, self.implementation)

    def manifest(self) -> dict:
        return {'schema': SCHEMA, 'config_hash': self.hash, 'backend': self.backend,
                'settings': dict(self.settings), 'implementation': self.implementation,
                'settings_id': settings_id(self.settings)}

    def key(self, match_id: str, frame: int, holder_id: str, data_sha: str = None) -> OptionKey:
        data_sha = self.input_checksum(match_id) if data_sha is None else data_sha
        if len(data_sha) != 64 or any(ch not in '0123456789abcdef' for ch in data_sha):
            raise ValueError(f'option key for {match_id}: a full tracking checksum (data_sha) is required')
        return OptionKey(match_id, int(frame), holder_id, self.hash, data_sha)

    @classmethod
    def frozen_p3b(cls) -> 'OptionConfig':
        """The registered RTON settings (``results/p3b_frozen_config.json``) used by P3b, P5 and P6."""
        frozen = json.loads(P3B_FROZEN.read_text(encoding='utf-8'))['frozen_settings']
        from experiments.p3_pass_robustness.labels import RtonSettings
        return cls(settings=RtonSettings(**frozen).as_dict())


def legacy_settings_id(config: OptionConfig) -> str:
    return settings_id(config.settings)

