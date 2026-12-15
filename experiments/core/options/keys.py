"""Option-set cache keys.

An option set is fully determined by the tracking row (frame), the holder it is anchored on and the
frozen RTON configuration, so the key is ``(match_id, frame, holder_id, config_hash)``.

``config_hash`` for the default RTON backend is P3b's ``settings_id`` (sha256 of the settings JSON
with sorted keys, first 10 hex characters), so the frozen P3b settings hash to ``73dece0878``,
the same id P6's cache files carry. Any other backend (tests) hashes its import path too.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Mapping

DEFAULT_BACKEND = 'experiments.core.options.compute:rton_option_set'


@dataclass(frozen=True, order=True)
class OptionKey:
    match_id: str
    frame: int
    holder_id: str
    config_hash: str

    def as_tuple(self):
        return (self.match_id, int(self.frame), self.holder_id, self.config_hash)


def config_hash(settings: Mapping[str, object], backend: str = DEFAULT_BACKEND) -> str:
    """Deterministic id of (backend, settings). Equal to P3b's ``settings_id`` for the RTON backend."""
    if backend == DEFAULT_BACKEND:
        payload = dict(settings)
    else:
        payload = {'backend': backend, 'settings': dict(settings)}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:10]


@dataclass(frozen=True)
class OptionConfig:
    """The frozen settings a module's option sets are computed with, and the backend function."""
    settings: Mapping[str, object]
    backend: str = DEFAULT_BACKEND

    @property
    def hash(self) -> str:
        return config_hash(self.settings, self.backend)

    def key(self, match_id: str, frame: int, holder_id: str) -> OptionKey:
        return OptionKey(match_id, int(frame), holder_id, self.hash)

    @classmethod
    def frozen_p3b(cls) -> 'OptionConfig':
        """The registered RTON settings (``results/p3b_frozen_config.json``) used by P3b, P5 and P6."""
        from experiments.p3b_moments import calibrate as C3
        return cls(settings=C3.load_frozen().as_dict())
