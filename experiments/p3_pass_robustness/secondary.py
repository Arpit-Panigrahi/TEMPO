"""Secondary (descriptive): joint vs relaxed independent-edge feasibility of two-pass plans.

Uses RTON's unmodified comparator ``v3.rton.baselines.production_adapter.compare_production``:
``joint_E`` asks for one world in which both passes are feasible; ``relaxed_E`` allows
each pass (block) to be feasible in a different world. Outcomes are not used.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction as F
from functools import lru_cache
import math
from typing import Dict, List, Sequence

import numpy as np

from . import extract as E
from . import labels as L
from .paths import REPO_ROOT  # noqa: F401
from v3.rton.baselines.production_adapter import compare_production

SEED = 20261213
PER_MATCH = 34
TOTAL = 300
NEAREST = 3


def sample_frames(records: Sequence, eval_matches: Sequence[str]) -> List:
    rng = np.random.default_rng(SEED)
    out = []
    for mid in eval_matches:
        recs = [r for r in records if r.match_id == mid]
        pick = sorted(rng.choice(len(recs), size=min(PER_MATCH, len(recs)), replace=False).tolist())
        out.extend(recs[i] for i in pick)
    return out[:TOTAL]


def tau(d: float, capture: F) -> F:
    t = F(math.ceil(d / float(capture) / 0.1)) / 10
    return min(max(t, F(1, 5)), F(3))


def _dist(a, b) -> float:
    return math.hypot(float(a[0] - b[0]), float(a[1] - b[1]))


def build_two_pass(trk, idx: int, passer: str, st: L.RtonSettings):
    grid, dwell, capture = F(st.grid), F(st.min_dwell_s), F(st.capture_speed_limit_mps)
    states = L.release_states(trk, idx, grid)
    team = dict(zip(trk.player_ids, trk.player_team))
    if passer not in states:
        return None
    mates = [p for p in states if team[p] == team[passer] and p != passer]
    pos0 = {p: L._pos(s, F(0)) for p, s in states.items()}
    bs = sorted(mates, key=lambda p: (_dist(pos0[p], pos0[passer]), p))[:NEAREST]
    raw = []
    for b in bs:
        cs = sorted((p for p in mates if p != b), key=lambda p: (_dist(pos0[p], pos0[b]), p))[:NEAREST]
        t1 = tau(_dist(pos0[b], pos0[passer]), capture)
        for u1 in (t1, t1 + F(2, 5)):
            r2 = u1 + dwell
            for c in cs:
                t2 = tau(_dist(L._pos(states[b], u1), L._pos(states[c], r2)), capture)
                for u2 in (r2 + t2, r2 + t2 + F(2, 5)):
                    raw.append((b, c, u1, r2, u2))
    if not raw:
        return None
    horizon = max(u2 for *_, u2 in raw) + dwell
    plans = []
    for b, c, u1, r2, u2 in raw:
        sb, sc = states[b], states[c]
        ball = [(F(0), *pos0[passer]), (u1, *L._pos(sb, u1)), (r2, *L._pos(sb, r2)),
                (u2, *L._pos(sc, u2)), (horizon, *L._pos(sc, horizon))]
        plans.append({'id': f'{b}>{c}@{u1},{u2}', 'initial_holder': passer, 'ball_path': ball,
                      'passes': [{'passer': passer, 'receiver': b, 'release': F(0), 'receive': u1},
                                 {'passer': b, 'receiver': c, 'release': r2, 'receive': u2}]})
    roster = {p: team[p] for p in states}
    worlds = L.build_worlds(states, roster, team[passer], horizon, F(st.shift_pos_m), F(st.shift_vel_mps))
    config = {'horizon': horizon, 'contact_radius': F(st.contact_radius_m), 'capture_speed_limit': capture,
              'min_dwell': dwell, 'roster': roster, 'max_pair_checks': len(plans) * len(worlds)}
    return plans, worlds, config


@lru_cache(maxsize=2)
def _tracking(mid):
    return E.load_tracking(mid)


def _frame(task) -> Dict[str, object]:
    key, mid, idx, passer, st_dict = task
    st = L.RtonSettings(**st_dict)
    built = build_two_pass(_tracking(mid), idx, passer, st)
    if built is None:
        return {'key': key, 'plans': 0, 'differ': [], 'joint_valid': 0, 'relaxed_valid': 0}
    plans, worlds, config = built
    out = compare_production(plans, worlds, config)['plans']
    differ = []
    for pid, row in out.items():
        if row['joint_E'] != row['relaxed_E']:
            differ.append({'plan': pid, 'joint_E': row['joint_E'], 'relaxed_E': row['relaxed_E'],
                           'block_witnesses': [[w[1] for w in ws] for ws in row['block_witnesses']]})
    return {'key': key, 'plans': len(out), 'differ': differ,
            'joint_valid': sum(r['joint_E'] == 'VALID' for r in out.values()),
            'relaxed_valid': sum(r['relaxed_E'] == 'VALID' for r in out.values())}


def run(records, eval_matches, st: L.RtonSettings, workers: int) -> Dict[str, object]:
    frames = sample_frames(records, eval_matches)
    tasks = [(r.key(), r.match_id, r.release_idx, r.passer_id, st.as_dict()) for r in frames]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(_frame, tasks))
    return {'frames': len(rows), 'frames_with_plans': sum(r['plans'] > 0 for r in rows),
            'plans': sum(r['plans'] for r in rows),
            'joint_valid': sum(r['joint_valid'] for r in rows),
            'relaxed_valid': sum(r['relaxed_valid'] for r in rows),
            'plans_differ': sum(len(r['differ']) for r in rows),
            'frames_differ': sum(bool(r['differ']) for r in rows),
            'examples': [dict(frame=r['key'], **d) for r in rows for d in r['differ']][:10]}
