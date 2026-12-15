"""Outcome-free, event-free calibration on the development match (metrica_game_1) only.

    python -B -X utf8 -m experiments.p6_breakdowns.calibrate      # writes results/p6_frozen_config.json

1. Possession dwell: the smallest dwell in DWELL_GRID for which at most 5% of team-possession
   changes revert to the previous team within 1.0 s (flicker criterion), with the 1.5 m control
   radius and a fixed 0.5 m contested tie margin.
2. Displacement threshold X: the 80th percentile, rounded to the nearest 0.5 m, of the distance of
   each tracked outfield defender from its 10 s rolling mean position, over all eligible Game 1
   grid moments (defending team = the team without the ball).

Reads tracking only (no event, no outcome). Game 1 never enters a fit or a test.
"""
from __future__ import annotations

import json
from typing import Dict

import numpy as np

from experiments.p3_pass_robustness import extract as E

from . import inplay as IP
from . import moments as Mo
from . import possession as Po
from . import structure as St
from .paths import FROZEN_PATH

DWELL_GRID = (0.12, 0.2, 0.32, 0.48, 0.64)
TIE_MARGIN_M = 0.5
MAX_REVERT = 0.05
REVERT_WINDOW_S = 1.0
DISPLACED_Q = 0.80
SAMPLE_PER_MATCH = 400


def team_changes(trk, states: np.ndarray):
    """[(period, time, team)] each time the team of the committed holder changes within a period."""
    out, last, per = [], None, None
    for i in np.flatnonzero(states >= 0):
        if trk.period[i] != per:
            per, last = trk.period[i], None
        tm = trk.player_team[states[i]]
        if last is not None and tm != last:
            out.append((int(trk.period[i]), float(trk.t[i]), tm))
        last = tm
    return out


def flicker(trk, in_play, dwell_s: float) -> Dict[str, float]:
    states = Po.possession(trk, in_play, Po.PossessionConfig(dwell_s=dwell_s, tie_margin_m=TIE_MARGIN_M))
    ch = team_changes(trk, states)
    rev = sum(1 for a, b in zip(ch, ch[1:]) if a[0] == b[0] and b[1] - a[1] <= REVERT_WINDOW_S)
    ip = states[in_play]
    return {'dwell_s': dwell_s, 'team_changes': len(ch), 'reverted_within_1s': rev,
            'revert_rate': rev / max(1, len(ch)), 'held': float((ip >= 0).mean()),
            'contested': float((ip == Po.CONTESTED).mean()), 'loose': float((ip == Po.LOOSE).mean())}


def run() -> Dict[str, object]:
    trk = E.load_tracking(E.DEV_MATCH)
    in_play = IP.in_play(trk, IP.feed_status(trk))
    grid = [flicker(trk, in_play, d) for d in DWELL_GRID]
    ok = [g for g in grid if g['revert_rate'] <= MAX_REVERT]
    dwell = (ok[0] if ok else grid[-1])['dwell_s']
    cfg = Po.PossessionConfig(dwell_s=dwell, tie_margin_m=TIE_MARGIN_M)
    states = Po.possession(trk, in_play, cfg)
    el = Mo.eligible(trk, in_play, states, displaced_m=np.inf)
    disp = []
    for m in el['eligible']:
        cols = St.outfield(trk, m.idx, m.defending, m.direction)
        disp.extend(St.displacement(trk, m.idx, cols).tolist())
    disp = np.array(disp)
    disp = disp[np.isfinite(disp)]
    q = float(np.quantile(disp, DISPLACED_Q))
    return {
        'dev_match': E.DEV_MATCH, 'outcomes_used': False, 'events_used': False,
        'possession': {'control_radius_m': Po.CONTROL_RADIUS_M, 'tie_margin_m': TIE_MARGIN_M, 'dwell_s': dwell,
                       'dwell_grid': list(DWELL_GRID), 'max_revert_rate': MAX_REVERT,
                       'revert_window_s': REVERT_WINDOW_S, 'calibration': grid},
        'displacement': {'rolling_s': St.ROLLING_S, 'quantile': DISPLACED_Q, 'quantile_value_m': q,
                         'displaced_m': round(q * 2) / 2, 'n_player_rows': int(len(disp)),
                         'dev_eligible_moments': len(el['eligible'])},
        'dev_grid': {'grid_moments': el['grid'], 'exclusions': el['exclusions']},
        'structure': {'backline_k': St.BACKLINE_K, 'min_outfield': St.MIN_OUTFIELD},
        'sampling': {'seed': Mo.SEED, 'per_match': SAMPLE_PER_MATCH, 'strata': list(Mo.THIRDS),
                     'allocation': 'proportional, largest remainder'},
        'grid_s': Mo.GRID_S, 'lags_s': list(Mo.LAGS_S),
    }


def load() -> Dict[str, object]:
    return json.loads(FROZEN_PATH.read_text(encoding='utf-8'))


def possession_config(frozen: Dict[str, object]) -> Po.PossessionConfig:
    p = frozen['possession']
    return Po.PossessionConfig(dwell_s=float(p['dwell_s']), tie_margin_m=float(p['tie_margin_m']),
                               control_radius_m=float(p['control_radius_m']))


if __name__ == '__main__':
    cfg = run()
    FROZEN_PATH.write_text(json.dumps(cfg, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: cfg[k] for k in ('possession', 'displacement', 'dev_grid')}, indent=1))
