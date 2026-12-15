"""Ball-in-play flag per tracking row, from the tracking feed only (never from events).

* IDSSE: the positions file's ``BallStatus`` attribute (1 = alive), read by the V2 IDSSE adapter,
  aligned row-for-row with the P3 tracking cache. Cached under TEMPO_DATA_DIR/cache/p6/.
* Metrica: the feed has no status flag; the ball is in play when its position is tracked
  (Metrica leaves the ball blank while it is dead).

In both cases a row is in play only if the ball is tracked and inside the pitch (+1 m).
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from typing import Dict, Sequence

import numpy as np

from .paths import cache_dir

OOB_TOL_M = 1.0


def _path(match_id: str):
    return cache_dir() / f'{match_id}_ballstatus.npz'


def extract_one(match_id: str) -> Dict[str, object]:
    path = _path(match_id)
    if path.exists():
        return {'match_id': match_id, 'status': 'cached'}
    from v2.data import matches as M
    from v2.data.sources import get_source
    match = M.load(get_source(match_id))
    bip = (np.full(len(match.keys), -1, dtype=np.int8) if match.ball_in_play is None
           else np.asarray(match.ball_in_play, dtype=np.int8))
    np.savez_compressed(path, ball_in_play=bip, n=np.int64(len(match.keys)))
    return {'match_id': match_id, 'status': 'extracted', 'rows': int(len(bip)),
            'alive': int((bip == 1).sum()), 'dead': int((bip == 0).sum()), 'unknown': int((bip == -1).sum())}


def extract_all(match_ids: Sequence[str], workers: int = 4):
    todo = [m for m in match_ids if m.startswith('DFL-')]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(extract_one, todo))


def feed_status(trk) -> np.ndarray:
    """int8 per row: 1 alive, 0 dead, -1 not provided by the feed."""
    if trk.provider != 'idsse':
        return np.full(len(trk.t), -1, dtype=np.int8)
    z = np.load(_path(trk.match_id))
    bip = z['ball_in_play']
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


if __name__ == '__main__':
    from experiments.p3_pass_robustness.extract import ALL_MATCHES
    for row in extract_all(ALL_MATCHES):
        print(row, flush=True)
