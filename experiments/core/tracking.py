"""Tracking access for every module: a tracking-only cache, the feed's ball-in-play flag, snapshots.

* ``load(match_id)`` reads ``cache/core/tracking/<match>.npz``: positions, validity, backward
  velocities, clocks, roster, pitch **and the provider**, nothing else. On a miss it copies the
  arrays from P3's ``<match>_tracking.npz`` (a tracking-only file) and takes the provider from the
  match id. It never opens P3's ``<match>_passes.json`` (that file holds the pass table) or any
  event file, on the warm or the cold path.
* ``feed_status`` / ``in_play`` are P6's rule (``experiments/p6_breakdowns/inplay.py``), unchanged:
  IDSSE uses the positions file's ``BallStatus`` attribute; Metrica has no flag, so a tracked ball
  stands in for it; in both a row is in play only if the ball is tracked and inside the pitch (+1 m).
  The flag is read from ``cache/core/ballstatus/`` (or copied from P6's identical cache file).
* When a cache is missing altogether, ``TrackingMissing`` names the ingest command
  (``python -m experiments.core.ingest``). Ingest runs the full provider loaders, which also parse
  events, so it is a separate step in its own process, never part of a module stage.
* ``fingerprint(trk)`` is the input-data checksum (SHA-256 over every array and the roster) that
  option-set cache keys and batch artifacts carry.
* ``snapshot`` is P3b's one-row snapshot (row t plus its 0.2 s backward velocity).

Reads tracking only, never an event field.
"""
from __future__ import annotations

from typing import Optional

import hashlib
import os
from pathlib import Path
import shutil

import numpy as np

from experiments.p3_pass_robustness.extract import Tracking  # the shared dataclass (P3/P3b/P5/P6)
from experiments.p3b_moments import features as Fe

from .config import core_dir, legacy_cache_dir

OOB_TOL_M = 1.0
snapshot = Fe.snapshot
to_attacking = Fe.to_attacking
teammates = Fe.teammates
forward_mates = Fe.forward_mates
ARRAYS = ('xy', 'valid', 'vel', 'vel_valid', 't', 'period', 'player_ids', 'player_team', 'pitch')


class TrackingMissing(FileNotFoundError):
    pass


def provider_of(match_id: str) -> str:
    """Provider from the match id (the same value P3's extraction records)."""
    if match_id.startswith('DFL-'):
        return 'idsse'
    if match_id.startswith('metrica'):
        return 'metrica'
    raise ValueError(f'unknown provider for {match_id!r}')


def tracking_path(match_id: str) -> Path:
    return core_dir('tracking') / f'{match_id}.npz'


def _p3_tracking_file(match_id: str) -> Path:
    return legacy_cache_dir('p3') / f'{match_id}_tracking.npz'


def _atomic_copy(src: Path, dst: Path) -> None:
    tmp = dst.with_name(dst.name + f'.tmp{os.getpid()}')
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def import_tracking(match_id: str) -> str:
    """Build the core tracking file from P3's tracking-only npz (provider from the match id)."""
    path = tracking_path(match_id)
    if path.exists():
        return 'cached'
    src = _p3_tracking_file(match_id)
    if not src.exists():
        raise TrackingMissing(f'{match_id}: no tracking cache; run `python -B -X utf8 -m experiments.core.ingest '
                              f'--matches {match_id}` first (a separate step: the provider loader parses events)')
    with np.load(src, allow_pickle=False) as z:
        arrays = {k: z[k] for k in ARRAYS}
    tmp = path.with_name(path.name + f'.tmp{os.getpid()}.npz')
    np.savez_compressed(tmp, provider=np.asarray(provider_of(match_id)), match_id=np.asarray(match_id), **arrays)
    os.replace(tmp, path)
    return 'imported_from_p3'


def load(match_id: str) -> Tracking:
    path = tracking_path(match_id)
    if not path.exists():
        import_tracking(match_id)
    return load_file(match_id, path)


def load_file(match_id: str, path: Path) -> Tracking:
    """Decode one core tracking file (the live cache or a pinned snapshot)."""
    with np.load(path, allow_pickle=False) as z:
        if str(z['match_id']) != match_id:
            raise ValueError(f'{path} holds {z["match_id"]}, not {match_id}')
        return Tracking(match_id=match_id, provider=str(z['provider']), xy=z['xy'], valid=z['valid'],
                        vel=z['vel'], vel_valid=z['vel_valid'], t=z['t'], period=z['period'],
                        player_ids=tuple(str(x) for x in z['player_ids']),
                        player_team=tuple(str(x) for x in z['player_team']),
                        pitch=tuple(float(x) for x in z['pitch']))


def fingerprint(trk) -> str:
    """SHA-256 of the tracking content (arrays with dtype and shape, roster, pitch, provider, id)."""
    h = hashlib.sha256()
    h.update(repr((trk.match_id, trk.provider, tuple(trk.player_ids), tuple(trk.player_team),
                   tuple(float(x) for x in trk.pitch))).encode())
    for k in ('xy', 'valid', 'vel', 'vel_valid', 't', 'period'):
        a = np.ascontiguousarray(getattr(trk, k))
        h.update(f'{k}|{a.dtype.str}|{a.shape}|'.encode())
        h.update(memoryview(a).cast('B'))
    return h.hexdigest()


def status_path(match_id: str) -> Path:
    return core_dir('ballstatus') / f'{match_id}.npz'


def timeline_sha(t: np.ndarray, period: np.ndarray) -> str:
    """Digest of a row timeline (clock and period of every row)."""
    h = hashlib.sha256()
    h.update(np.ascontiguousarray(np.asarray(t, dtype=np.float64)).tobytes())
    h.update(np.ascontiguousarray(np.asarray(period, dtype=np.int16)).tobytes())
    return h.hexdigest()


def write_status(match_id: str, bip: np.ndarray, timeline: str, source: str) -> None:
    path = status_path(match_id)
    tmp = path.with_name(path.name + f'.tmp{os.getpid()}.npz')
    np.savez_compressed(tmp, ball_in_play=np.asarray(bip, dtype=np.int8), n=np.int64(len(bip)),
                        match_id=np.asarray(match_id), timeline=np.asarray(timeline), source=np.asarray(source))
    os.replace(tmp, path)


def import_status(match_id: str) -> str:
    """Core BallStatus file bound to this match and its tracking row timeline.

    A file written by ingest carries the provider's own timeline digest. P6's legacy file (and a
    core copy of it from before this binding) has only the flag and a row count: it is accepted only
    if the count equals the tracking rows, and is then bound to the tracking timeline with
    ``source = p6_legacy_length_checked`` so the binding is explicit.
    """
    path = status_path(match_id)
    if path.exists():
        with np.load(path, allow_pickle=False) as z:
            if 'timeline' in z.files:
                return 'cached'
            bip = z['ball_in_play']
    else:
        legacy = legacy_cache_dir('p6') / f'{match_id}_ballstatus.npz'
        if not legacy.exists():
            raise TrackingMissing(f'{match_id}: no BallStatus cache; run `python -B -X utf8 -m experiments.core.ingest '
                                  f'--matches {match_id}` first')
        with np.load(legacy, allow_pickle=False) as z:
            bip = z['ball_in_play']
    trk = load(match_id)
    if len(bip) != len(trk.t):
        raise RuntimeError(f'{match_id}: legacy BallStatus rows {len(bip)} != tracking rows {len(trk.t)}')
    write_status(match_id, bip, timeline_sha(trk.t, trk.period), 'p6_legacy_length_checked')
    return 'bound_from_p6'


def status_source(match_id: str) -> Optional[str]:
    """``provider`` (written by ingest from the provider feed and its own timeline),
    ``p6_legacy_length_checked`` (a legacy file bound by row count only), or None (no core file)."""
    path = status_path(match_id)
    if not path.exists():
        return None
    with np.load(path, allow_pickle=False) as z:
        return str(z['source']) if 'source' in z.files else 'unbound'


def require_provider_status(match_ids) -> None:
    """Registered runs: every IDSSE match needs a provider-derived BallStatus (provisioned beforehand by
    ``python -m experiments.core.ingest``); a legacy file bound by row count alone is refused."""
    bad = [m for m in match_ids if provider_of(m) == 'idsse' and status_source(m) != 'provider']
    if bad:
        raise TrackingMissing(f'registered run refused: no provider-derived BallStatus for {bad}; provision it with '
                              f'`python -B -X utf8 -m experiments.core.ingest --matches {" ".join(bad)}` first')


def feed_status(trk) -> np.ndarray:
    """int8 per row: 1 alive, 0 dead, -1 not provided by the feed (Metrica, synthetic)."""
    if trk.provider != 'idsse':
        return np.full(len(trk.t), -1, dtype=np.int8)
    import_status(trk.match_id)
    with np.load(status_path(trk.match_id), allow_pickle=False) as z:
        bip, mid, tl = z['ball_in_play'], str(z['match_id']), str(z['timeline'])
    if mid != trk.match_id or tl != timeline_sha(trk.t, trk.period) or len(bip) != len(trk.t):
        raise RuntimeError(f'{trk.match_id}: BallStatus file belongs to {mid} / another row timeline')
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


def with_arrays(trk, **arrays) -> Tracking:
    """A copy of ``trk`` with some fields replaced (used by the leakage harness)."""
    fields = {k: getattr(trk, k) for k in trk.__dataclass_fields__}
    fields.update(arrays)
    return type(trk)(**fields)
