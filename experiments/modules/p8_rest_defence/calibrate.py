"""Game 1 only: the outcome-free RD calibration and the dev-mode event-count estimate of the plan.

    python -B -X utf8 -m experiments.modules.p8_rest_defence.calibrate

Reproduces ``rd.rear_block_calibration`` and ``dev_estimate`` in ``results/p8_frozen_config.json``
(this is the committed form of the scratch script the plan was written from). Dev-mode outcomes are
allowed on ``metrica_game_1`` only; no RD feature is tabulated against any outcome.
"""
from __future__ import annotations

from collections import Counter
import json
import sys
import time

import numpy as np

from experiments.core import moments as Mo
from experiments.core import tracking as Tr
from experiments.core.config import DEV_INDEX, DEV_MATCH
from experiments.core.guards.devmode import dev_access

from . import features as F
from . import paths as P
from . import rd as RD

K_RANGE = (3, 5)


def n_behind(trk, m) -> int:
    rest = [j for j in RD.a_outfield(trk, m.idx, m.team, m.direction) if j != m.holder_col]
    bx = RD.ball_x_at(trk, m.idx, m.direction)
    return int((RD.Db.to_att(trk.xy[m.idx, rest], m.direction, trk.pitch)[:, 0] < bx).sum())


def calibrate() -> dict:
    from . import outcomes as Out
    t0 = time.time()
    fz = P.frozen()
    trk = Tr.load(DEV_MATCH)
    p = F.prepare(trk, Tr.feed_status(trk), fz, DEV_INDEX)
    el = p['eligible']
    nb = np.array([n_behind(trk, m) for m in el])
    k = int(np.clip(np.median(nb), *K_RANGE))
    lab, info = Out.label(trk, el, p['in_play'], p['states'], dev_access('p8-calibrate'))
    th = {x: [0, 0, 0] for x in Mo.THIRDS}
    for m in el:
        L = lab[m.key()]
        if L[Out.TURNOVER] is None:
            continue
        th[m.third][0] += 1
        th[m.third][1] += L[Out.TURNOVER]
        th[m.third][2] += L[Out.JOINT]
    acc = info['accounting']
    s400 = {m.key() for m in Mo.sample(el, DEV_INDEX, 400, int(fz['moments']['seed']))}
    eps = {v['episode']: v for v in lab.values() if v[Out.TURNOVER] == 1}
    unc = acc['uncensored']
    return {
        'rear_block_calibration': {'median': float(np.median(nb)), 'k': k,
                                   'quantiles_p10_p25_p50_p75_p90': np.percentile(nb, [10, 25, 50, 75, 90]).tolist(),
                                   'mean': float(nb.mean()),
                                   'median_by_third': {x: float(np.median(nb[[m.third == x for m in el]])) for x in Mo.THIRDS},
                                   'dev_eligible_moments': len(el)},
        'dev_estimate': {
            'grid_moments': p['grid'], 'eligible': len(el), 'exclusions': p['exclusions'], 'uncensored': unc,
            'turnover_moments': acc.get('turnover', 0), 'turnover_rate': acc.get('turnover', 0) / unc,
            'danger_given_turnover_moments': acc.get('danger', 0),
            'danger_rate_given_turnover': acc.get('danger', 0) / max(1, acc.get('turnover', 0)),
            'joint_rate': acc.get('danger', 0) / unc, 'distinct_turnovers': info['distinct_turnovers'],
            'distinct_danger_episodes': acc['danger_episodes'],
            'box_entry_episodes': sum(v['danger_box_entry'] for v in eps.values()),
            'shot_episodes': sum(v['danger_shot'] for v in eps.values()),
            'by_third_moments_turnovers_positives': th,
            'sample400_turnovers_positives': [sum(lab[k_][Out.TURNOVER] == 1 for k_ in s400),
                                              sum(lab[k_][Out.JOINT] == 1 for k_ in s400)],
            'turnover_via_dead': acc.get('turnover_via_dead', 0)},
        'seconds': time.time() - t0}


def main() -> int:
    out = calibrate()
    fz = P.frozen()
    print(json.dumps(out, indent=1))
    same_k = out['rear_block_calibration']['k'] == fz['rd']['rear_block_k']
    same = all(out['dev_estimate'][k] == v for k, v in fz['dev_estimate'].items() if k in out['dev_estimate'])
    print(f'reproduces the frozen config: K {same_k}, dev estimate {same}')
    return 0 if same_k and same else 1


if __name__ == '__main__':
    sys.exit(main())
