"""Option-set backends. A backend is ``fn(match_id, frame, holder_id, settings) -> {mate: record}``.

``rton_option_set`` is P6's ``features.option_set_at``: P3b's ``optionrun.option_set`` on the one-row
snapshot of ``frame`` anchored on ``holder_id`` (every tracked teammate is an option, labelled
robust / fragile / closed or unknown by P3's RTON adapter). Tracking is loaded once per process.
"""
from __future__ import annotations

from functools import lru_cache
import importlib
import time
from typing import Callable, Dict, List, Mapping, Sequence, Tuple

from experiments.p3_pass_robustness import labels as L
from experiments.p3b_moments import optionrun as O3

from ..tracking import load, snapshot

Backend = Callable[[str, int, str, Mapping[str, object]], Dict[str, Dict[str, object]]]
_TRACKING_OVERRIDE: Dict[str, object] = {}


@lru_cache(maxsize=2)
def _tracking(match_id: str, checksum: str):
    return load(match_id)


def tracking_for(match_id: str):
    """Tracking used by the backend (a test may register a synthetic match with ``use_tracking``)."""
    from .keys import tracking_checksum
    return _TRACKING_OVERRIDE.get(match_id) or _tracking(match_id, tracking_checksum(match_id))


def use_tracking(trk) -> None:
    """Register an in-memory Tracking for in-process computation (tests, synthetic matches)."""
    _TRACKING_OVERRIDE[trk.match_id] = trk


def option_set_on(trk, frame: int, holder_id: str, settings: Mapping[str, object]) -> Dict[str, Dict[str, object]]:
    return O3.option_set(snapshot(trk, int(frame)), holder_id, L.RtonSettings(**settings))


def rton_option_set(match_id: str, frame: int, holder_id: str, settings: Mapping[str, object]):
    return option_set_on(tracking_for(match_id), frame, holder_id, settings)


@lru_cache(maxsize=8)
def resolve(backend: str) -> Backend:
    mod, _, name = backend.partition(':')
    return getattr(importlib.import_module(mod), name)


@lru_cache(maxsize=2)
def _pinned(match_id: str, snapshot: str, expected: str):
    """Tracking from an immutable snapshot whose bytes are re-verified against ``expected``."""
    from pathlib import Path
    from ..tracking import load_file
    from .keys import InputChanged, verified_checksum
    if verified_checksum(Path(snapshot)) != expected:
        raise InputChanged(f'{match_id}: snapshot bytes are not {expected[:12]}')
    return load_file(match_id, Path(snapshot))


def work(task) -> List[Dict[str, object]]:
    """Worker entry point: (backend, match_id, [(frame, holder)], settings, data_sha, snapshot) -> records.

    With a snapshot (default backend), tracking is read from that pinned, verified file only, and every
    record carries the ``data_sha`` it was computed from.
    """
    backend, match_id, items, settings, expected, snapshot = task
    fn = resolve(backend)
    prev = _TRACKING_OVERRIDE.get(match_id)
    if snapshot is not None:            # pinned only for this task; retention is bounded by _pinned's LRU (2)
        _TRACKING_OVERRIDE[match_id] = _pinned(match_id, snapshot, expected)
    out = []
    try:
        for frame, holder in items:
            t0 = time.perf_counter()
            opts = fn(match_id, int(frame), holder, settings)
            out.append({'frame': int(frame), 'holder_id': holder, 'options': opts, 'data_sha': expected,
                        'seconds': time.perf_counter() - t0})
    finally:
        if snapshot is not None:
            if prev is None:
                _TRACKING_OVERRIDE.pop(match_id, None)
            else:
                _TRACKING_OVERRIDE[match_id] = prev
    return out
