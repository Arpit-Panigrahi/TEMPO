"""Generic leakage harness: any module calls it with its own feature function.

* ``check_future_mutation(trk, status, moments, fn)``: for each moment, every tracking array and the
  feed's ball status are replaced on all rows after t with random values (positions, validity,
  velocities, status); ``fn(trk, status, m)`` must return a bitwise-identical result.
* ``check_event_mutation(trk, status, moments, fn, events)``: if ``fn`` takes an ``events`` argument,
  every event field is mutated (rows, teams, kinds, an extra shot) and the result must be bitwise
  identical; if it takes none, that is recorded (an outcome-free stage should take no events).

``fn`` must recompute everything it derives from tracking (possession, eligibility, option sets),
so a leak anywhere in that chain shows. "Bitwise" means identical IEEE-754 bits for every float
(``bitwise_equal``), identical dtype/shape/bytes for arrays, and equality for everything else.
"""
from __future__ import annotations

import copy
import inspect
import math
import struct
from typing import Callable, Dict, List, Mapping, Optional, Sequence

import numpy as np

from ..tracking import with_arrays


class LeakageError(AssertionError):
    pass


def mutate_after(trk, status: np.ndarray, row: int, seed: int):
    """(Tracking, status) with every array changed on all rows after ``row``; rows <= row untouched."""
    rng = np.random.default_rng(seed)
    xy, vel = trk.xy.copy(), trk.vel.copy()
    valid, vok = trk.valid.copy(), trk.vel_valid.copy()
    xy[row + 1:] = rng.uniform(0, 100, size=xy[row + 1:].shape)
    vel[row + 1:] = rng.normal(0, 8, size=vel[row + 1:].shape)
    valid[row + 1:] = rng.random(valid[row + 1:].shape) < 0.5
    vok[row + 1:] = rng.random(vok[row + 1:].shape) < 0.5
    st2 = np.asarray(status).copy()
    st2[row + 1:] = rng.integers(-1, 2, size=st2[row + 1:].shape)
    return with_arrays(trk, xy=xy, vel=vel, valid=valid, vel_valid=vok), st2


def mutate_events(events: Sequence[Mapping[str, object]], seed: int, n_rows: int = 1000) -> List[Dict[str, object]]:
    """A different event stream; the style cycles with ``seed % 3`` so no single coincidence can hide a leak.

    0: every event's row, team and kind changed, plus one extra home shot;
    1: no events at all;
    2: every event duplicated at a random row, plus two extra shots (one per team).
    """
    rng = np.random.default_rng(seed)
    src = [dict(e) for e in copy.deepcopy(list(events))]
    style = seed % 3
    if style == 1:
        return []
    if style == 2:
        out = src + [{**e, 'event_id': f'{e.get("event_id", i)}-dup', 'row': int(rng.integers(0, max(1, n_rows)))}
                     for i, e in enumerate(src)]
        return out + [{'event_id': f'extra-{tm}', 'period': 1, 'row': int(rng.integers(0, max(1, n_rows))),
                       'kind': 'SHOT/GOAL', 'team': tm} for tm in ('home', 'away')]
    for e in src:
        e['row'] = int(rng.integers(0, max(1, n_rows)))
        e['team'] = 'away' if e.get('team') == 'home' else 'home'
        e['kind'] = 'ShotAtGoal' if 'SHOT' not in str(e.get('kind', '')).upper() else 'PASS/'
    src.append({'event_id': 'extra', 'period': 1, 'row': int(n_rows // 2), 'kind': 'SHOT/GOAL', 'team': 'home'})
    return src


def _bits(x: float) -> bytes:
    return struct.pack('<d', float('nan') if math.isnan(x) else float(x))


def first_difference(a, b, path: str = '') -> Optional[str]:
    """Path of the first bitwise difference between two nested values, or None if identical."""
    if isinstance(a, (bool, np.bool_)) or isinstance(b, (bool, np.bool_)):
        return None if (type(a) is type(b) or {type(a), type(b)} <= {bool, np.bool_}) and bool(a) == bool(b) \
            else f'{path}: {a!r} != {b!r}'
    if isinstance(a, (float, np.floating)) or isinstance(b, (float, np.floating)):
        if not (isinstance(a, (float, np.floating)) and isinstance(b, (float, np.floating))):
            return f'{path}: type {type(a).__name__} != {type(b).__name__}'
        return None if _bits(a) == _bits(b) else f'{path}: {a!r} != {b!r}'
    if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        a2, b2 = np.asarray(a), np.asarray(b)
        same = a2.dtype == b2.dtype and a2.shape == b2.shape and a2.tobytes() == b2.tobytes()
        return None if same else f'{path}: arrays differ'
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        if set(a) != set(b):
            return f'{path}: keys differ {sorted(map(str, set(a) ^ set(b)))[:5]}'
        for k in a:
            d = first_difference(a[k], b[k], f'{path}.{k}')
            if d:
                return d
        return None
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            return f'{path}: length {len(a)} != {len(b)}'
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_difference(x, y, f'{path}[{i}]')
            if d:
                return d
        return None
    return None if a == b else f'{path}: {a!r} != {b!r}'


def bitwise_equal(a, b) -> bool:
    return first_difference(a, b) is None


def check_future_mutation(trk, status: np.ndarray, moments: Sequence, fn: Callable, seeds=(0, 1)) -> Dict[str, int]:
    """Raise LeakageError unless ``fn(trk, status, m)`` is unchanged by mutating every row after m.idx."""
    checked = 0
    for m in moments:
        base = fn(trk, status, m)
        for seed in seeds:
            t2, s2 = mutate_after(trk, status, m.idx, seed)
            d = first_difference(base, fn(t2, s2, m))
            if d:
                raise LeakageError(f'{m.key() if hasattr(m, "key") else m}: future rows changed the result at {d}')
            checked += 1
    return {'moments': len(moments), 'mutations': checked}


def takes_events(fn: Callable) -> bool:
    try:
        return 'events' in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def check_event_mutation(trk, status: np.ndarray, moments: Sequence, fn: Callable,
                         events: Sequence[Mapping[str, object]], seeds=(0, 1, 2)) -> Dict[str, object]:
    """Raise LeakageError unless the result is unchanged by mutating every event field."""
    if not takes_events(fn):
        for m in moments:
            if first_difference(fn(trk, status, m), fn(trk, status, m)):
                raise LeakageError(f'{m.key()}: result not deterministic')
        return {'moments': len(moments), 'takes_events': False}
    for m in moments:
        base = fn(trk, status, m, events=list(events))
        for seed in seeds:
            d = first_difference(base, fn(trk, status, m, events=mutate_events(events, seed, len(trk.t))))
            if d:
                raise LeakageError(f'{m.key()}: event fields changed the result at {d}')
    return {'moments': len(moments), 'takes_events': True, 'mutations': len(moments) * len(seeds)}
