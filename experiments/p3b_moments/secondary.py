"""Secondary (descriptive): joint vs relaxed two-pass feasibility at the registered horizon only.

Same plan family as P3 (results/p3_plan.md, "Secondary analysis"), built at t* from the one-row
snapshot, but every plan is checked on its own with its registered horizon
``u2 + min_dwell`` (last reception plus dwell). There is no common horizon and no extended
hold. Uses RTON's unmodified ``compare_production``. Outcomes are not used.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction as F
from functools import lru_cache
from typing import Dict, List, Sequence

import numpy as np

from experiments.p3_pass_robustness import extract as E
from experiments.p3_pass_robustness import labels as L
from experiments.p3_pass_robustness.secondary import NEAREST, _dist, tau
from experiments.p3_pass_robustness.paths import REPO_ROOT  # noqa: F401
from v3.rton.baselines.production_adapter import compare_production

from . import features as Fe

SEED = 20261213
PER_MATCH = 34
TOTAL = 300


def sample_moments(moments: Sequence, eval_matches: Sequence[str]) -> List:
    rng = np.random.default_rng(SEED)
    out = []
    for mid in eval_matches:
        ms = [m for m in moments if m.match_id == mid]
        if not ms:
            continue
        pick = sorted(rng.choice(len(ms), size=min(PER_MATCH, len(ms)), replace=False).tolist())
        out.extend(ms[i] for i in pick)
    return out[:TOTAL]


def build_plans(snap, carrier: str, st: L.RtonSettings):
    """[(plan, worlds, config)] with each plan's own registered horizon."""
    grid, dwell, capture = F(st.grid), F(st.min_dwell_s), F(st.capture_speed_limit_mps)
    states = L.release_states(snap, 0, grid)
    team = dict(zip(snap.player_ids, snap.player_team))
    if carrier not in states:
        return []
    mates = [p for p in states if team[p] == team[carrier] and p != carrier]
    pos0 = {p: L._pos(s, F(0)) for p, s in states.items()}
    roster = {p: team[p] for p in states}
    out = []
    for b in sorted(mates, key=lambda p: (_dist(pos0[p], pos0[carrier]), p))[:NEAREST]:
        cs = sorted((p for p in mates if p != b), key=lambda p: (_dist(pos0[p], pos0[b]), p))[:NEAREST]
        t1 = tau(_dist(pos0[b], pos0[carrier]), capture)
        for u1 in (t1, t1 + F(2, 5)):
            r2 = u1 + dwell
            for c in cs:
                t2 = tau(_dist(L._pos(states[b], u1), L._pos(states[c], r2)), capture)
                for u2 in (r2 + t2, r2 + t2 + F(2, 5)):
                    horizon = u2 + dwell
                    sb, sc = states[b], states[c]
                    ball = [(F(0), *pos0[carrier]), (u1, *L._pos(sb, u1)), (r2, *L._pos(sb, r2)),
                            (u2, *L._pos(sc, u2)), (horizon, *L._pos(sc, horizon))]
                    plan = {'id': f'{b}>{c}@{u1},{u2}', 'initial_holder': carrier, 'ball_path': ball,
                            'passes': [{'passer': carrier, 'receiver': b, 'release': F(0), 'receive': u1},
                                       {'passer': b, 'receiver': c, 'release': r2, 'receive': u2}]}
                    worlds = L.build_worlds(states, roster, team[carrier], horizon, F(st.shift_pos_m),
                                            F(st.shift_vel_mps))
                    config = {'horizon': horizon, 'contact_radius': F(st.contact_radius_m),
                              'capture_speed_limit': capture, 'min_dwell': dwell, 'roster': roster,
                              'max_pair_checks': len(worlds)}
                    out.append((plan, worlds, config))
    return out


@lru_cache(maxsize=2)
def _tracking(mid):
    return E.load_tracking(mid)


def _frame(task) -> Dict[str, object]:
    key, mid, tstar, carrier, st_dict = task
    st = L.RtonSettings(**st_dict)
    rows = []
    for plan, worlds, config in build_plans(Fe.snapshot(_tracking(mid), tstar), carrier, st):
        r = compare_production([plan], worlds, config)['plans'][plan['id']]
        rows.append({'plan': plan['id'], 'horizon': str(config['horizon']), 'joint_E': r['joint_E'],
                     'relaxed_E': r['relaxed_E'],
                     'block_witnesses': [[w[1] for w in ws] for ws in r['block_witnesses']]})
    differ = [r for r in rows if r['joint_E'] != r['relaxed_E']]
    return {'key': key, 'plans': len(rows), 'differ': differ,
            'joint_valid': sum(r['joint_E'] == 'VALID' for r in rows),
            'relaxed_valid': sum(r['relaxed_E'] == 'VALID' for r in rows)}


def run(moments, eval_matches, st: L.RtonSettings, workers: int) -> Dict[str, object]:
    frames = sample_moments(moments, eval_matches)
    tasks = [(m.key(), m.match_id, m.tstar_idx, m.carrier_id, st.as_dict()) for m in frames]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(_frame, tasks))
    return {'frames': len(rows), 'frames_with_plans': sum(r['plans'] > 0 for r in rows),
            'plans': sum(r['plans'] for r in rows),
            'joint_valid': sum(r['joint_valid'] for r in rows),
            'relaxed_valid': sum(r['relaxed_valid'] for r in rows),
            'plans_differ': sum(len(r['differ']) for r in rows),
            'frames_differ': sum(bool(r['differ']) for r in rows),
            'examples': [dict(frame=r['key'], **d) for r in rows for d in r['differ']][:10]}
