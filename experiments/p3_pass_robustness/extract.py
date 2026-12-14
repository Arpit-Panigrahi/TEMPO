"""Stage 1: load each match once with the V2 loaders and cache compact arrays.

Per match, ``cache/p3/<match_id>_tracking.npz`` holds positions, validity,
backward-difference velocities and clocks, and ``<match_id>_passes.json`` holds
the P2 pass table. Loading an IDSSE match takes about two minutes, so later
stages read only these caches.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np

from .paths import cache_dir

DEV_MATCH = 'metrica_game_1'
ALL_MATCHES = ('metrica_game_1', 'metrica_game_2', 'metrica_game_3',
               'DFL-MAT-J03WMX', 'DFL-MAT-J03WN1', 'DFL-MAT-J03WOH', 'DFL-MAT-J03WOY',
               'DFL-MAT-J03WPY', 'DFL-MAT-J03WQQ', 'DFL-MAT-J03WR9')
CACHE_VERSION = 1


@dataclass(frozen=True)
class Tracking:
    """Read-only per-match arrays. Column -1 of ``xy``/``valid`` is the ball."""
    match_id: str
    provider: str
    xy: np.ndarray          # (N, P+1, 2) float32, metres, lower-left origin
    valid: np.ndarray       # (N, P+1) bool
    vel: np.ndarray         # (N, P+1, 2) float32, backward difference (past frames only)
    vel_valid: np.ndarray   # (N, P+1) bool
    t: np.ndarray           # (N,) float64 seconds within period
    period: np.ndarray      # (N,) int16
    player_ids: tuple
    player_team: tuple
    pitch: tuple            # (length_m, width_m)

    def column(self, player_id: str) -> Optional[int]:
        try:
            return self.player_ids.index(player_id)
        except ValueError:
            return None


def _paths(match_id: str, base: Optional[Path] = None):
    d = base or cache_dir()
    return d / f'{match_id}_tracking.npz', d / f'{match_id}_passes.json'


def extract_one(match_id: str) -> Dict[str, object]:
    """Load one match via v2.data.matches (hash-verified) and write its cache files."""
    from v2.data import matches as M
    from v2.data import passes as P
    from v2.data.sources import get_source
    npz_path, json_path = _paths(match_id)
    if npz_path.exists() and json_path.exists():
        meta = json.loads(json_path.read_text(encoding='utf-8'))
        if meta.get('cache_version') == CACHE_VERSION:
            return {'match_id': match_id, 'status': 'cached', 'passes': len(meta['passes'])}
    match, rows = M.pass_table(get_source(match_id))
    np.savez_compressed(
        npz_path,
        xy=np.asarray(match.xy, dtype=np.float32), valid=np.asarray(match.valid, dtype=bool),
        vel=np.asarray(match.velocity, dtype=np.float32), vel_valid=np.asarray(match.velocity_valid, dtype=bool),
        t=np.asarray(match.timestamps, dtype=np.float64),
        period=np.asarray([k[0] for k in match.keys], dtype=np.int16),
        player_ids=np.asarray([p.player_id for p in match.players]),
        player_team=np.asarray([p.team_id for p in match.players]),
        pitch=np.asarray([match.pitch_length_m, match.pitch_width_m], dtype=np.float64))
    meta = {'cache_version': CACHE_VERSION, 'match_id': match_id, 'provider': match.provider,
            'kinematics': match.provenance['kinematics'], 'passes': P.rows_as_dicts(rows)}
    json_path.write_text(json.dumps(meta, default=list), encoding='utf-8')
    return {'match_id': match_id, 'status': 'extracted', 'passes': len(rows)}


def extract_all(match_ids: Sequence[str] = ALL_MATCHES, workers: int = 4) -> List[Dict[str, object]]:
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(extract_one, match_ids))


def load_tracking(match_id: str, base: Optional[Path] = None) -> Tracking:
    npz_path, json_path = _paths(match_id, base)
    z = np.load(npz_path, allow_pickle=False)
    meta = json.loads(json_path.read_text(encoding='utf-8'))
    return Tracking(match_id=match_id, provider=meta['provider'], xy=z['xy'], valid=z['valid'],
                    vel=z['vel'], vel_valid=z['vel_valid'], t=z['t'], period=z['period'],
                    player_ids=tuple(str(x) for x in z['player_ids']),
                    player_team=tuple(str(x) for x in z['player_team']),
                    pitch=tuple(float(x) for x in z['pitch']))


def load_passes(match_id: str, base: Optional[Path] = None) -> List[Dict[str, object]]:
    _, json_path = _paths(match_id, base)
    rows = json.loads(json_path.read_text(encoding='utf-8'))['passes']
    for r in rows:  # JSON turns tuples into lists
        for k in ('start_xy', 'end_xy', 'start_xy_att', 'end_xy_att'):
            if r.get(k) is not None:
                r[k] = tuple(r[k])
    return rows


if __name__ == '__main__':
    for row in extract_all():
        print(row, flush=True)
