"""Outcome-free RTON calibration on metrica_game_1 (results/p3b_plan.md, "Calibration").

Unit: Game 1 possession moments from the outcome-blind detector (no outcome, no
outcome-dependent eligibility). For each grid setting, every tracked teammate of the carrier
at t* is labelled; the criterion is the normalised entropy of the pooled
robust / fragile / closed distribution over all those options, subject to an unknown rate
<= 5%. Ties within 0.01 go to the setting closest to RTON defaults (contact radius, then
capture limit, then shift). Writes results/p3b_frozen_config.json.

``run`` takes pass rows reduced to locator fields; tests/test_leakage.py runs it on rows
with no outcome key at all.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from fractions import Fraction
import itertools
import json
import math
import time
from typing import Dict, List, Mapping, Optional, Sequence

import numpy as np

from experiments.p3_pass_robustness import extract as E
from experiments.p3_pass_robustness import labels as L
from experiments.p3_pass_robustness.paths import RESULTS_DIR

from . import moments as M
from . import optionrun as O

SEED = 20261213
SAMPLE = 60
CONTACT = ('1/2', '1', '3/2', '7/4', '2')
CAPTURE = ('12', '18', '24')
SHIFTS = (('1/4', '1/4'), ('1', '1'), ('2', '2'))
TIE = 0.01
MAX_UNKNOWN = 0.05
DEFAULTS = (Fraction(1, 2), Fraction(12), Fraction(1, 4))
FROZEN_PATH = RESULTS_DIR / 'p3b_frozen_config.json'


def grid() -> List[L.RtonSettings]:
    base = L.RtonSettings()
    return [replace(base, contact_radius_m=r, capture_speed_limit_mps=c, shift_pos_m=p, shift_vel_mps=v)
            for r, c, (p, v) in itertools.product(CONTACT, CAPTURE, SHIFTS)]


def entropy(counts: Mapping[str, int]) -> float:
    n = sum(counts.get(k, 0) for k in L.LABELS)
    if n == 0:
        return 0.0
    ps = [counts.get(k, 0) / n for k in L.LABELS if counts.get(k, 0)]
    return -sum(p * math.log(p) for p in ps) / math.log(3)


def summarise(option_sets: Mapping[str, Mapping[str, object]]) -> Dict[str, object]:
    """Pooled option-label counts over all moments; target_too_close options are not labels."""
    c: Counter = Counter()
    for d in option_sets.values():
        for o in d['options'].values():
            if o['label'] is not None:
                c[o['label']] += 1
            elif o['reason'] == 'unknown_cells':
                c['unknown'] += 1
            else:
                c[f"skipped:{o['reason']}"] += 1
    n = sum(c[k] for k in (*L.LABELS, 'unknown'))
    return {'counts': dict(c), 'n_options': n, 'unknown_rate': c['unknown'] / n if n else 1.0,
            'entropy': entropy(c)}


def choose(rows: Sequence[Mapping[str, object]]) -> Mapping[str, object]:
    ok = [r for r in rows if r['unknown_rate'] <= MAX_UNKNOWN]
    best = max(r['entropy'] for r in ok)
    tied = [r for r in ok if r['entropy'] >= best - TIE]

    def closeness(r):
        s = r['settings']
        return (abs(Fraction(s['contact_radius_m']) - DEFAULTS[0]),
                abs(Fraction(s['capture_speed_limit_mps']) - DEFAULTS[1]),
                abs(Fraction(s['shift_pos_m']) - DEFAULTS[2]))
    return min(tied, key=closeness)


def sample_moments(trk, rows: Sequence[Mapping[str, object]], size: int = SAMPLE, seed: int = SEED):
    """Outcome-blind Game 1 moments and a seeded sample of them."""
    moments, excl, diag = M.detect_moments(trk, [M.locator(r) for r in rows])
    rng = np.random.default_rng(seed)
    pick = sorted(rng.choice(len(moments), size=min(size, len(moments)), replace=False).tolist())
    return [moments[i] for i in pick], moments, excl


def run(trk=None, rows: Optional[Sequence[Mapping[str, object]]] = None, *, settings: Optional[Sequence] = None,
        size: int = SAMPLE, workers: int = O.DEFAULT_WORKERS, write: bool = True, tag: str = 'p3b_calib',
        in_process: bool = False):
    trk = trk if trk is not None else E.load_tracking(E.DEV_MATCH)
    rows = rows if rows is not None else [M.locator(r) for r in E.load_passes(E.DEV_MATCH)]
    sample, all_moments, excl = sample_moments(trk, rows, size)
    t0 = time.time()
    out = []
    for st in (settings or grid()):
        res = O.label_moments(sample, st, tag=tag, workers=workers, trk=trk if in_process else None)
        row = {'settings': st.as_dict(), **summarise(res),
               'mean_seconds_per_moment': float(np.mean([d['seconds'] for d in res.values()]))}
        out.append(row)
        print(f"  calib r={st.contact_radius_m} L={st.capture_speed_limit_mps} s={st.shift_pos_m}: "
              f"{row['counts']} H={row['entropy']:.3f}", flush=True)
    chosen = choose(out)
    frozen = {'dev_match': trk.match_id, 'seed': SEED, 'sample_moments': len(sample),
              'eligible_dev_moments': len(all_moments), 'dev_exclusions': excl,
              'criterion': 'max normalised entropy of pooled option labels over all teammates at t*, '
                           'unknown<=5%, ties (within 0.01) to the setting closest to RTON defaults',
              'outcomes_used': False,
              'outcomes_used_note': 'Moments come from the outcome-blind detector over all Game 1 passes; '
                                    'options are every tracked teammate at t*; no outcome, receiver, end '
                                    'location or outcome-based eligibility is read.',
              'frozen_settings': chosen['settings'], 'chosen_row': chosen, 'grid': out,
              'calibration_seconds': round(time.time() - t0, 1)}
    if write:
        FROZEN_PATH.write_text(json.dumps(frozen, indent=2), encoding='utf-8')
    return frozen


def load_frozen() -> L.RtonSettings:
    return L.RtonSettings(**json.loads(FROZEN_PATH.read_text(encoding='utf-8'))['frozen_settings'])


if __name__ == '__main__':
    print(json.dumps(run()['frozen_settings'], indent=2))
