"""Calibrate RTON constraint settings on metrica_game_1 only (outcome-free criterion).

Grid, sample and criterion are fixed in results/p3_plan.md. Writes
results/p3_frozen_config.json, which is committed before any evaluation match is labelled.
"""
from __future__ import annotations

from dataclasses import replace
from fractions import Fraction
import itertools
import json
import math
import time
from collections import Counter
from typing import Dict, List

import numpy as np

from . import dataset as D
from . import labels as L
from . import labelrun as LR
from .extract import DEV_MATCH
from .paths import RESULTS_DIR

SEED = 20261213
SAMPLE = 200
CONTACT = ('1/2', '1', '3/2')
CAPTURE = ('12', '18', '24')
SHIFTS = (('1/4', '1/4'), ('1', '1'), ('2', '2'))
TIE = 0.01
MAX_UNKNOWN = 0.05
FROZEN_PATH = RESULTS_DIR / 'p3_frozen_config.json'


def grid() -> List[L.RtonSettings]:
    base = L.RtonSettings()
    return [replace(base, contact_radius_m=r, capture_speed_limit_mps=c, shift_pos_m=p, shift_vel_mps=v)
            for r, c, (p, v) in itertools.product(CONTACT, CAPTURE, SHIFTS)]


def entropy(counts: Dict[str, int]) -> float:
    n = sum(counts.get(k, 0) for k in L.LABELS)
    if n == 0:
        return 0.0
    ps = [counts.get(k, 0) / n for k in L.LABELS if counts.get(k, 0)]
    return -sum(p * math.log(p) for p in ps) / math.log(3)


def choose(rows: List[Dict[str, object]]) -> Dict[str, object]:
    """Pre-registered choice: max normalised entropy s.t. unknown <= 5%, ties to RTON defaults."""
    ok = [r for r in rows if r['unknown_rate'] <= MAX_UNKNOWN]
    best = max(r['entropy'] for r in ok)
    tied = [r for r in ok if r['entropy'] >= best - TIE]

    def closeness(r):
        s = r['settings']
        return (abs(Fraction(s['contact_radius_m']) - Fraction(1, 2)),
                abs(Fraction(s['capture_speed_limit_mps']) - 12),
                Fraction(s['shift_pos_m']))
    return min(tied, key=closeness)


def sample_records():
    recs, _, _ = D.build_match(DEV_MATCH)
    rng = np.random.default_rng(SEED)
    pick = sorted(rng.choice(len(recs), size=min(SAMPLE, len(recs)), replace=False).tolist())
    return [recs[i] for i in pick], len(recs)


def run() -> Dict[str, object]:
    sample, n_eligible = sample_records()
    rows = []
    t0 = time.time()
    for st in grid():
        res = LR.label_records(sample, st, 'primary', tag='calib')
        counts = Counter(r['label'] or 'unknown' for r in res.values())
        n = len(res)
        rows.append({'settings': st.as_dict(), 'counts': dict(counts), 'n': n,
                     'unknown_rate': counts.get('unknown', 0) / n, 'entropy': entropy(counts),
                     'mean_seconds': float(np.mean([r['seconds'] for r in res.values()]))})
        print(f"calib r={st.contact_radius_m} L={st.capture_speed_limit_mps} s={st.shift_pos_m}: "
              f"{dict(counts)} H={rows[-1]['entropy']:.3f}", flush=True)
    chosen = choose(rows)
    frozen = {'dev_match': DEV_MATCH, 'seed': SEED, 'sample_size': len(sample),
              'eligible_dev_passes': n_eligible, 'criterion': 'max normalised label entropy, unknown<=5%, '
              'ties (within 0.01) to the setting closest to RTON defaults',
              # Corrected after review: targets and eligibility were outcome-dependent upstream.
              'outcomes_used': True,
              'frozen_settings': chosen['settings'], 'chosen_row': chosen, 'grid': rows,
              'calibration_seconds': round(time.time() - t0, 1)}
    FROZEN_PATH.write_text(json.dumps(frozen, indent=2), encoding='utf-8')
    return frozen


def load_frozen() -> L.RtonSettings:
    d = json.loads(FROZEN_PATH.read_text(encoding='utf-8'))
    return L.RtonSettings(**d['frozen_settings'])


if __name__ == '__main__':
    out = run()
    print(json.dumps(out['frozen_settings'], indent=2))
