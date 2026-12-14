"""Synthetic match for P3b tests: moving players, a dribble, then a kick (no real data needed)."""
from __future__ import annotations

import copy

import numpy as np

from experiments.p3_pass_robustness.extract import Tracking

HZ = 25.0
KICK_ROWS = (100, 220)  # two passes: the ball leaves the carrier's feet at these rows
HOME = [(30.0, 34.0), (45.0, 30.0), (40.0, 50.0), (55.0, 20.0), (5.0, 34.0)]
AWAY = [(60.0, 34.0), (38.0, 36.0), (50.0, 45.0), (95.0, 34.0)]


def match(n: int = 320, period_split: int | None = None) -> Tracking:
    """Players drift at constant velocity; home:0 carries the ball, then kicks at KICK_ROWS[0];
    home:1 controls it and kicks again at KICK_ROWS[1]."""
    rng = np.random.default_rng(0)
    players = [f'home:{i}' for i in range(len(HOME))] + [f'away:{i}' for i in range(len(AWAY))]
    teams = ['home'] * len(HOME) + ['away'] * len(AWAY)
    P = len(players)
    t = np.arange(n) / HZ
    pos0 = np.array(HOME + AWAY, dtype=float)
    vel = rng.normal(0, 1.5, size=(P, 2))
    xy = np.zeros((n, P + 1, 2))
    xy[:, :P] = pos0[None] + vel[None] * t[:, None, None]
    k1, k2 = KICK_ROWS
    ball = xy[:, 0].copy() + [0.3, 0.0]                      # at home:0's feet
    for i in range(k1, n):                                   # first pass towards home:1
        tgt = xy[i, 1] + [0.3, 0.0]
        start = xy[k1, 0] + [0.3, 0.0]
        frac = min(1.0, (t[i] - t[k1]) * 15.0 / max(1e-6, np.linalg.norm(tgt - start)))
        ball[i] = start + frac * (tgt - start)
    ball[k2:] = xy[k2:, 1] + [0.3, 0.0]
    for i in range(k2, n):                                   # second pass, from home:1 to home:2
        start = xy[k2, 1] + [0.3, 0.0]
        tgt = xy[i, 2]
        frac = min(1.0, (t[i] - t[k2]) * 14.0 / max(1e-6, np.linalg.norm(tgt - start)))
        ball[i] = start + frac * (tgt - start)
    xy[:, P] = ball
    valid = np.ones((n, P + 1), dtype=bool)
    period = np.ones(n, dtype=np.int16)
    tt = t.copy()
    if period_split is not None:
        period[period_split:] = 2
        tt[period_split:] = np.arange(n - period_split) / HZ
    return Tracking(match_id='synthetic', provider='synthetic', xy=xy.astype(np.float32), valid=valid,
                    vel=np.zeros_like(xy, dtype=np.float32), vel_valid=valid.copy(), t=tt, period=period,
                    player_ids=tuple(players), player_team=tuple(teams), pitch=(105.0, 68.0))


def pass_rows():
    """Full P2-style rows: the event clock is 0.4 s early on pass 1 and 0.3 s late on pass 2."""
    k1, k2 = KICK_ROWS
    return [
        {'match_id': 'synthetic', 'event_id': 'e1', 'period': 1, 'team': 'home', 'passer_id': 'home:0',
         'release_index': k1 - 10, 'attack_direction': 'left_to_right', 'outcome': 'complete',
         'receiver_id': 'home:1', 'intended_receiver_id': 'home:1', 'end_xy': (45.0, 30.0), 'end_index': k1 + 25,
         'end_frame': k1 + 25, 'end_source': 'provider', 'kind': 'pass', 'outcome_source': 'PASS'},
        {'match_id': 'synthetic', 'event_id': 'e2', 'period': 1, 'team': 'home', 'passer_id': 'home:1',
         'release_index': k2 + 7, 'attack_direction': 'left_to_right', 'outcome': 'unknown',
         'receiver_id': None, 'intended_receiver_id': 'away:1', 'end_xy': None, 'end_index': None,
         'end_frame': None, 'end_source': 'next_event', 'kind': 'pass', 'outcome_source': 'Evaluation=<absent>'},
    ]


def mutate_events(rows, seed: int):
    """Every outcome-, receiver-, end- and next-event-related field changed."""
    rng = np.random.default_rng(seed)
    out = copy.deepcopy(rows)
    for r in out:
        r['outcome'] = {'complete': 'incomplete', 'incomplete': 'unknown', 'unknown': 'complete'}[r['outcome']]
        r['receiver_id'] = 'away:2' if r['receiver_id'] is None else None
        r['intended_receiver_id'] = f'away:{int(rng.integers(0, 4))}'
        r['end_xy'] = tuple(float(v) for v in rng.uniform(0, 100, 2))
        r['end_index'] = int(rng.integers(0, 300))
        r['end_frame'] = r['end_index']
        r['end_source'] = 'mutated_next_event'
        r['outcome_source'] = 'mutated'
        r['kind'] = 'cross'
    return out


def with_arrays(trk, **arrays):
    fields = {k: getattr(trk, k) for k in trk.__dataclass_fields__}
    fields.update(arrays)
    return Tracking(**fields)


def mutate_after(trk, row: int, seed: int):
    """Every tracking array changed on all rows after ``row``."""
    rng = np.random.default_rng(seed)
    xy, vel = trk.xy.copy(), trk.vel.copy()
    valid, vok = trk.valid.copy(), trk.vel_valid.copy()
    xy[row + 1:] = rng.uniform(0, 100, size=xy[row + 1:].shape)
    vel[row + 1:] = rng.normal(0, 8, size=vel[row + 1:].shape)
    valid[row + 1:] = rng.random(valid[row + 1:].shape) < 0.5
    vok[row + 1:] = rng.random(vok[row + 1:].shape) < 0.5
    return with_arrays(trk, xy=xy, vel=vel, valid=valid, vel_valid=vok)
