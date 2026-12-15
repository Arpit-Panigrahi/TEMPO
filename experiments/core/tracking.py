"""Tracking access for every module: the P3 tracking cache, the feed's ball-in-play flag, snapshots.

* ``load(match_id)`` is the P3 cache (25 Hz, backward-difference velocities), read-only.
* ``feed_status`` / ``in_play`` are P6's rule (``experiments/p6_breakdowns/inplay.py``), unchanged:
  IDSSE uses the positions file's ``BallStatus`` attribute; Metrica has no flag, so a tracked ball
  stands in for it; in both a row is in play only if the ball is tracked and inside the pitch (+1 m).
  The IDSSE flag is cached under ``cache/core/ballstatus/``; P6's copies are reused if present.
* ``snapshot`` is P3b's one-row snapshot (row t plus its 0.2 s backward velocity).

Reads tracking only, never an event field.
"""
from __future__ import annotations

import shutil
from typing import Sequence

import numpy as np

from experiments.p3_pass_robustness import extract as E
from experiments.p3b_moments import features as Fe

from .config import core_dir, legacy_cache_dir

OOB_TOL_M = 1.0
Tracking = E.Tracking
snapshot = Fe.snapshot
to_attacking = Fe.to_attacking
teammates = Fe.teammates
forward_mates = Fe.forward_mates


def load(match_id: str) -> E.Tracking:
    return E.load_tracking(match_id)


def ensure_tracking(match_ids: Sequence[str], workers: int = 4):
    return E.extract_all(match_ids, workers=workers)


def _status_path(match_id: str):
    return core_dir('ballstatus') / f'{match_id}.npz'


def extract_status(match_id: str) -> str:
    """Cache the IDSSE BallStatus flag (reuses P6's cached copy when it exists)."""
    path = _status_path(match_id)
    if path.exists():
        return 'cached'
    legacy = legacy_cache_dir('p6') / f'{match_id}_ballstatus.npz'
    if legacy.exists():
        shutil.copyfile(legacy, path)
        return 'copied_from_p6'
    from v2.data import matches as M
    from v2.data.sources import get_source
    match = M.load(get_source(match_id))
    bip = (np.full(len(match.keys), -1, dtype=np.int8) if match.ball_in_play is None
           else np.asarray(match.ball_in_play, dtype=np.int8))
    np.savez_compressed(path, ball_in_play=bip, n=np.int64(len(match.keys)))
    return 'extracted'


def feed_status(trk) -> np.ndarray:
    """int8 per row: 1 alive, 0 dead, -1 not provided by the feed (Metrica, synthetic)."""
    if trk.provider != 'idsse':
        return np.full(len(trk.t), -1, dtype=np.int8)
    extract_status(trk.match_id)
    bip = np.load(_status_path(trk.match_id))['ball_in_play']
    if len(bip) != len(trk.t):
        raise RuntimeError(f'{trk.match_id}: BallStatus rows {len(bip)} != tracking rows {len(trk.t)}')
    return bip


def in_play(trk, status: np.ndarray) -> np.ndarray:
    """bool per row: ball tracked, inside the pitch (+1 m), and not flagged dead by the feed."""
    b = trk.xy[:, -1].astype(float)
    L, W = trk.pitch
    tracked = trk.valid[:, -1] & np.all(np.isfinite(b), axis=1)
    inside = ((b[:, 0] >= -OOB_TOL_M) & (b[:, 0] <= L + OOB_TOL_M)
              & (b[:, 1] >= -OOB_TOL_M) & (b[:, 1] <= W + OOB_TOL_M))
    if trk.provider == 'idsse':
        return tracked & inside & (status == 1)
    return tracked & inside


def with_arrays(trk, **arrays) -> E.Tracking:
    """A copy of ``trk`` with some arrays replaced (used by the leakage harness)."""
    fields = {k: getattr(trk, k) for k in trk.__dataclass_fields__}
    fields.update(arrays)
    return E.Tracking(**fields)
