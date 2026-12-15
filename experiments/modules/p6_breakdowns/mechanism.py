"""Descriptive mechanism (results/p6_plan.md): do the back-line gap and compactness deteriorate more
in the 3 s before box entries than in matched non-entries from the same third? Association only.

Ported unchanged from experiments/p6_breakdowns/mechanism.py onto the core. This module reads future rows by design (the reference time is the entry, or a pseudo-entry time
for non-entries); it runs only after the outcome join and never feeds a model.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional, Sequence

import numpy as np

from experiments.core import moments as Mo
from experiments.core.features import structure as St

WINDOW_S = 3.0
REGISTERED = ('backline_max_gap_m', 'def_length_m', 'def_width_m')
DESCRIPTIVE = ('def_hull_m2',)
RESPONSES = REGISTERED + DESCRIPTIVE
N_BOOT, SEED = 2000, 20261213


def nearest_row(trk, period: int, time_s: float) -> Optional[int]:
    rows = np.flatnonzero(trk.period == period)
    k = int(rows[np.argmin(np.abs(trk.t[rows] - time_s))])
    return k if abs(float(trk.t[k]) - time_s) <= Mo.GRID_TOL_S else None


def pseudo_lags(units: Sequence[Mapping[str, object]]) -> Dict[tuple, float]:
    """Median entry lag per (match, third), with a per-third fallback over all matches."""
    out: Dict[tuple, float] = {}
    for th in Mo.THIRDS:
        lags = [u['entry_after_s'] for u in units if u['third'] == th and u['box_entry_10s'] == 1]
        if lags:
            out[('*', th)] = float(np.median(lags))
        for mid in {u['match_id'] for u in units}:
            ll = [u['entry_after_s'] for u in units if u['match_id'] == mid and u['third'] == th and u['box_entry_10s'] == 1]
            if ll:
                out[(mid, th)] = float(np.median(ll))
    return out


def response(trk, m, ref_time: float, displaced_m: float) -> Optional[Dict[str, float]]:
    r1 = nearest_row(trk, m.period, ref_time)
    r0 = nearest_row(trk, m.period, ref_time - WINDOW_S)
    if r0 is None or r1 is None:
        return None
    s0 = St.structure_at(trk, r0, m.defending, m.direction, displaced_m)
    s1 = St.structure_at(trk, r1, m.defending, m.direction, displaced_m)
    if s0 is None or s1 is None:
        return None
    return {f: s1[f] - s0[f] for f in RESPONSES}


def ols(y: np.ndarray, X: np.ndarray) -> np.ndarray:
    return np.linalg.lstsq(X, y, rcond=None)[0]


def design(rows: Sequence[Mapping[str, object]]) -> np.ndarray:
    th = np.array([r['third'] for r in rows])
    return np.column_stack([np.ones(len(rows)), np.array([r['entry'] for r in rows], float),
                            (th == 'middle').astype(float), (th == 'attacking').astype(float)])


def fit(rows: Sequence[Mapping[str, object]], matches: Sequence[str]) -> Dict[str, object]:
    rows = [r for r in rows if r['match_id'] in matches]
    X = design(rows)
    mids = np.array([r['match_id'] for r in rows])
    out = {'n': len(rows), 'entries': int(sum(r['entry'] for r in rows)), 'matches': len(set(mids)), 'coef': {}, 'ci': {},
           'mean_entry': {}, 'mean_non_entry': {}}
    rng = np.random.default_rng(SEED)
    present = sorted(set(mids))
    draws = rng.integers(0, len(present), size=(N_BOOT, len(present)))
    groups = {m: np.flatnonzero(mids == m) for m in present}
    for f in RESPONSES:
        y = np.array([r[f] for r in rows], float)
        out['coef'][f] = float(ols(y, X)[1])
        e = X[:, 1] == 1
        out['mean_entry'][f] = float(y[e].mean()) if e.any() else float('nan')
        out['mean_non_entry'][f] = float(y[~e].mean()) if (~e).any() else float('nan')
        stats = []
        for d in draws:
            idx = np.concatenate([groups[present[k]] for k in d])
            Xb = X[idx]
            if Xb[:, 1].min() == Xb[:, 1].max():
                continue
            stats.append(ols(y[idx], Xb)[1])
        out['ci'][f] = (float(np.quantile(stats, 0.025)), float(np.quantile(stats, 0.975)))
    out['reading'] = {f: ('before box entries the %s increased more than in matched non-entries (association)' % f
                          if out['ci'][f][0] > 0 else 'no reliable difference (CI includes 0 or is below it)')
                      for f in REGISTERED}
    return out


def run(units: Sequence[Mapping[str, object]], eval_matches, idsse, metrica) -> Dict[str, object]:
    return {'all': fit(units, eval_matches), 'idsse': fit(units, idsse), 'metrica': fit(units, metrica)}
