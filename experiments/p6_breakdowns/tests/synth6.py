"""Synthetic match for P6 tests (no real data needed).

Home (7 players) attacks left to right; away has a goalkeeper and 7 outfield players. 25 Hz, 40 s,
one period. Ball: home:0 dribbles (rows 0-299), passes to home:1 (flight 300-339), home:1 dribbles
into the box (enters at row 435, 340-699), away:3 wins the ball (700-) and dribbles back.
"""
from __future__ import annotations

import copy

import numpy as np

from experiments.p3_pass_robustness.extract import Tracking

HZ = 25.0
N = 1000
HOME = [(30.0, 34.0), (45.0, 30.0), (40.0, 50.0), (35.0, 15.0), (10.0, 34.0), (20.0, 20.0), (20.0, 48.0)]
AWAY = [(100.0, 34.0), (80.0, 20.0), (82.0, 30.0), (81.0, 40.0), (79.0, 50.0), (65.0, 25.0), (66.0, 43.0),
        (55.0, 34.0)]


def match(n: int = N) -> Tracking:
    rng = np.random.default_rng(0)
    players = [f'home:{i}' for i in range(len(HOME))] + [f'away:{i}' for i in range(len(AWAY))]
    teams = ['home'] * len(HOME) + ['away'] * len(AWAY)
    P = len(players)
    t = np.arange(n) / HZ
    pos0 = np.array(HOME + AWAY, dtype=float)
    vel = rng.normal(0, 0.6, size=(P, 2))
    wob = rng.uniform(0.5, 2.0, size=(P, 2))
    xy = np.zeros((n, P + 1, 2))
    xy[:, :P] = pos0[None] + vel[None] * t[:, None, None] + wob[None] * np.sin(t[:, None, None] * 0.7 + np.arange(P)[None, :, None])
    xy[:, 0] = np.column_stack([30 + 3.0 * t, 34 + 0 * t])                      # home:0 dribbles right
    xy[:, 1] = np.column_stack([45 + 2.5 * np.minimum(t, 18.0), 30 + 0.2 * t])  # home:1 runs right, stops at x = 90
    ball = xy[:, 0] + [0.3, 0.0]
    for i in range(300, 340):                                                # pass flight
        a, b = xy[300, 0] + [0.3, 0.0], xy[340, 1] + [0.3, 0.0]
        ball[i] = a + (i - 300) / 40 * (b - a)
    ball[340:700] = xy[340:700, 1] + [0.3, 0.0]
    a3 = len(HOME) + 3
    xy[700:, a3] = xy[700, 1] + [0.8, 0.5] + np.column_stack([-3.0 * (t[700:] - t[700]), 0 * t[700:]])
    ball[700:] = xy[700:, a3] + [-0.3, 0.0]
    xy[:, P] = ball
    valid = np.ones((n, P + 1), dtype=bool)
    vel_a = np.zeros_like(xy, dtype=np.float32)
    return Tracking(match_id='synthetic6', provider='synthetic', xy=xy.astype(np.float32), valid=valid,
                    vel=vel_a, vel_valid=valid.copy(), t=t, period=np.ones(n, dtype=np.int16),
                    player_ids=tuple(players), player_team=tuple(teams), pitch=(105.0, 68.0))


def status(trk) -> np.ndarray:
    return np.full(len(trk.t), -1, dtype=np.int8)


def with_arrays(trk, **arrays):
    fields = {k: getattr(trk, k) for k in trk.__dataclass_fields__}
    fields.update(arrays)
    return Tracking(**fields)


def mutate_after(trk, st: np.ndarray, row: int, seed: int):
    """Every tracking array and the ball status changed on all rows after ``row``."""
    rng = np.random.default_rng(seed)
    xy, vel = trk.xy.copy(), trk.vel.copy()
    valid, vok = trk.valid.copy(), trk.vel_valid.copy()
    xy[row + 1:] = rng.uniform(0, 100, size=xy[row + 1:].shape)
    vel[row + 1:] = rng.normal(0, 8, size=vel[row + 1:].shape)
    valid[row + 1:] = rng.random(valid[row + 1:].shape) < 0.5
    vok[row + 1:] = rng.random(vok[row + 1:].shape) < 0.5
    st2 = st.copy()
    st2[row + 1:] = rng.integers(-1, 2, size=st2[row + 1:].shape)
    return with_arrays(trk, xy=xy, vel=vel, valid=valid, vel_valid=vok), st2


def events(seed: int = 0):
    rng = np.random.default_rng(seed)
    return [{'event_id': f'e{i}', 'period': 1, 'row': int(r), 'kind': k, 'team': tm}
            for i, (r, k, tm) in enumerate([(100, 'PASS/', 'home'), (650, 'SHOT/ON TARGET', 'home'),
                                            (int(rng.integers(0, 999)), 'ShotAtGoal', 'away')])]


def mutate_events(evs, seed: int):
    rng = np.random.default_rng(seed)
    out = copy.deepcopy(evs)
    for e in out:
        e['row'] = int(rng.integers(0, 999))
        e['team'] = 'away' if e['team'] == 'home' else 'home'
        e['kind'] = 'ShotAtGoal' if 'SHOT' not in e['kind'].upper() else 'PASS/'
    out.append({'event_id': 'extra', 'period': 1, 'row': 400, 'kind': 'SHOT/GOAL', 'team': 'home'})
    return out
