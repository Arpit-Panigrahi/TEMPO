"""Read-only data access for the 064 Match Center.

Moments come from ``TEMPO_DATA_DIR/cache/p4/<match>_moments.json`` (``build_moments``) and
replay frames from the P3 tracking caches ``TEMPO_DATA_DIR/cache/p3/<match>_tracking.npz``.
Nothing here computes RTON; turnover risk is a dot product with the frozen JSON model.

Responses are encoded once per match (or per frame chunk) and served as cached bytes.
"""
from __future__ import annotations

import base64
from collections import OrderedDict
import json
import math
from pathlib import Path
import threading
from typing import Dict, List, Mapping, Optional, Sequence

import numpy as np

from .risk import RiskModel

ALL_MATCHES = ('metrica_game_1', 'metrica_game_2', 'metrica_game_3',
               'DFL-MAT-J03WMX', 'DFL-MAT-J03WN1', 'DFL-MAT-J03WOH', 'DFL-MAT-J03WOY',
               'DFL-MAT-J03WPY', 'DFL-MAT-J03WQQ', 'DFL-MAT-J03WR9')
CHUNK_S = 20.0          # replay chunk length, seconds of match clock
STRIDE = 2              # every 2nd tracking row: 12.5 Hz for 25 Hz sources
MISSING = -9999         # sentinel for an untracked coordinate (decimetres)
TRACKING_CACHE = 4      # matches kept in memory
FRAME_CACHE = 256       # encoded chunks kept in memory


class NotBuilt(LookupError):
    """The match is known but its cached data has not been built."""


def _dumps(obj) -> bytes:
    return json.dumps(obj, separators=(',', ':'), allow_nan=False).encode('utf-8')


class Tracking:
    __slots__ = ('xy_dm', 't', 'period', 'n_cols')

    def __init__(self, npz_path: Path):
        z = np.load(npz_path, allow_pickle=False)
        xy, valid = z['xy'], z['valid']
        ok = valid & np.isfinite(xy).all(axis=2)
        dm = np.where(ok[..., None], np.round(np.nan_to_num(xy) * 10.0), MISSING)
        self.xy_dm = dm.astype(np.int16)
        self.t = np.asarray(z['t'], dtype=np.float64)
        self.period = np.asarray(z['period'])
        self.n_cols = int(xy.shape[1])


class MatchStore:
    def __init__(self, moments_dir: Path, tracking_dir: Path, model: RiskModel,
                 matches: Sequence[str] = ALL_MATCHES):
        self.moments_dir = Path(moments_dir)
        self.tracking_dir = Path(tracking_dir)
        self.model = model
        self.matches = tuple(matches)
        self._lock = threading.RLock()
        self._raw: Dict[str, dict] = {}
        self._moments_bytes: Dict[str, bytes] = {}
        self._catalog: Optional[bytes] = None
        self._tracking: 'OrderedDict[str, Tracking]' = OrderedDict()
        self._tracking_locks: Dict[str, threading.Lock] = {m: threading.Lock() for m in self.matches}
        self._frames: 'OrderedDict[tuple, bytes]' = OrderedDict()

    # ------------------------------------------------------------------ raw inputs ---
    def known(self, match_id: str) -> bool:
        return match_id in self.matches

    def raw(self, match_id: str) -> dict:
        with self._lock:
            if match_id not in self._raw:
                path = self.moments_dir / f'{match_id}_moments.json'
                if not path.is_file():
                    raise NotBuilt(match_id)
                self._raw[match_id] = json.loads(path.read_text(encoding='utf-8'))
            return self._raw[match_id]

    def tracking(self, match_id: str) -> Tracking:
        with self._lock:
            hit = self._tracking.get(match_id)
            if hit is not None:
                self._tracking.move_to_end(match_id)
                return hit
        with self._tracking_locks[match_id]:
            with self._lock:
                if match_id in self._tracking:
                    return self._tracking[match_id]
            path = self.tracking_dir / f'{match_id}_tracking.npz'
            if not path.is_file():
                raise NotBuilt(match_id)
            trk = Tracking(path)
            with self._lock:
                self._tracking[match_id] = trk
                while len(self._tracking) > TRACKING_CACHE:
                    self._tracking.popitem(last=False)
            return trk

    def warm(self, match_id: str) -> None:
        """Load a match's tracking in the background so its first replay chunk is fast."""
        with self._lock:
            if match_id in self._tracking:
                return
        threading.Thread(target=self._warm_quietly, args=(match_id,), daemon=True).start()

    def _warm_quietly(self, match_id: str) -> None:
        try:
            self.tracking(match_id)
        except (NotBuilt, OSError, ValueError):
            pass

    # --------------------------------------------------------------------- catalog ---
    def catalog(self) -> bytes:
        with self._lock:
            if self._catalog is None:
                items = []
                for mid in self.matches:
                    try:
                        d = self.raw(mid)
                    except NotBuilt:
                        items.append({'id': mid, 'label': mid, 'available': False, 'n_moments': 0})
                        continue
                    items.append({'id': mid, 'label': d['label'], 'provider': d['provider'], 'role': d['role'],
                                  'teams': d['teams'], 'n_moments': len(d['moments']), 'available': True})
                self._catalog = _dumps({'matches': items})
            return self._catalog

    # --------------------------------------------------------------------- moments ---
    def match_header(self, match_id: str) -> Dict[str, object]:
        d = self.raw(match_id)
        return {'id': match_id, 'label': d['label'], 'provider': d['provider'], 'role': d['role'],
                'pitch': d['pitch'], 'teams': d['teams'], 'directions': d['directions'],
                'periods': [{'period': p['period'], 'duration_s': round(p['duration_s'], 2)} for p in d['periods']],
                'players': d['players'], 'ball_col': len(d['players'])}

    def risk_for(self, match_id: str, moments: Sequence[Mapping[str, object]]):
        fold = self.model.model_for(match_id)
        if fold is None:
            return None, [None] * len(moments)
        return fold, [round(float(p), 4) for p in fold.score([m['features'] for m in moments])]

    def moments(self, match_id: str) -> bytes:
        """Everything TEMPO saw at each t*: positions, option labels, counts, risk. No outcome."""
        with self._lock:
            hit = self._moments_bytes.get(match_id)
        if hit is not None:
            return hit
        d = self.raw(match_id)
        trk = self.tracking(match_id)
        fold, risks = self.risk_for(match_id, d['moments'])
        out = []
        for m, risk in zip(d['moments'], risks):
            row = trk.xy_dm[m['tstar_idx']]
            snap = [[c, int(row[c, 0]), int(row[c, 1])] for c in range(trk.n_cols) if row[c, 0] != MISSING]
            labels = m['labels']
            out.append({'n': m['n'], 'period': m['period'], 'clock_s': m['clock_s'], 'carrier': m['carrier'],
                        'team': m['team'], 'direction': m['direction'], 'labels': labels,
                        'counts': {'robust': sum(v == 'robust' for v in labels.values()),
                                   'fragile': sum(v == 'fragile' for v in labels.values()),
                                   'closed': sum(v == 'closed' for v in labels.values()),
                                   'unassessed': sum(v is None for v in labels.values())},
                        'risk': risk, 'snap': snap})
        body = _dumps({'match': self.match_header(match_id),
                       'risk_model': None if fold is None else {**fold.describe(),
                                                                'base_rate': round(self.model.base_rate, 4)},
                       'moments': out})
        with self._lock:
            self._moments_bytes[match_id] = body
        return body

    def after(self, match_id: str, n: int) -> Dict[str, object]:
        """What actually happened after moment n: the pass target, its outcome, any turnover."""
        d = self.raw(match_id)
        if not 0 <= n < len(d['moments']):
            raise IndexError(n)
        m = d['moments'][n]
        a = m['after']
        rc = a['receiver']
        players = d['players']
        return {'n': n, 'receiver': rc,
                'receiver_shirt': players[rc]['shirt'] if rc is not None and rc < len(players) else None,
                'receiver_label_at_tstar': m['labels'].get(str(rc)) if rc is not None else None,
                'outcome': a['outcome'], 'end_xy': a['end_xy'], 'turnover_3s': a['turnover_3s'],
                'turnover_reason': a['turnover_reason'], 'loss_after_tstar_s': a['loss_after_tstar_s']}

    # ---------------------------------------------------------------------- frames ---
    def n_chunks(self, match_id: str, period: int) -> int:
        p = self._period(match_id, period)
        return int(math.floor(p['duration_s'] / CHUNK_S)) + 1

    def _period(self, match_id: str, period: int) -> Mapping[str, object]:
        for p in self.raw(match_id)['periods']:
            if p['period'] == period:
                return p
        raise KeyError(period)

    def frames(self, match_id: str, period: int, chunk: int) -> bytes:
        key = (match_id, period, chunk)
        with self._lock:
            hit = self._frames.get(key)
            if hit is not None:
                self._frames.move_to_end(key)
                return hit
        p = self._period(match_id, period)
        if not 0 <= chunk < self.n_chunks(match_id, period):
            raise IndexError(chunk)
        trk = self.tracking(match_id)
        s, e, t0 = p['start_idx'], p['end_idx'], p['t0']
        ts = trk.t[s:e + 1]
        i0 = s + int(np.searchsorted(ts, t0 + chunk * CHUNK_S - 1e-9))
        i1 = s + int(np.searchsorted(ts, t0 + (chunk + 1) * CHUNK_S - 1e-9))
        first = s + -(-(i0 - s) // STRIDE) * STRIDE
        idx = np.arange(first, i1, STRIDE)
        body = _dumps({'period': period, 'chunk': chunk, 'chunk_s': CHUNK_S, 'cols': trk.n_cols,
                       'missing': MISSING, 'n': int(len(idx)),
                       'clock': np.round(trk.t[idx] - t0, 3).tolist(),
                       # (n, cols, 2) int16 decimetres, little-endian, base64: cheap to encode and decode.
                       'xy_b64': base64.b64encode(trk.xy_dm[idx].astype('<i2').tobytes()).decode('ascii')})
        with self._lock:
            self._frames[key] = body
            while len(self._frames) > FRAME_CACHE:
                self._frames.popitem(last=False)
        return body
