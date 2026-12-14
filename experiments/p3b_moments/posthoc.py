"""POST-HOC analyses for P3b. Not pre-registered; none of them can change the decision.

Added after the independent review of P3b (results/p3b_review.md):

1. **Stronger baseline B1+** (the reviewer's): B1 plus more teammate pitch-control summaries
   and openness counts, all from the same one-row t* snapshot (target-free, outcome-free).
   Models ``B1p`` = B1 + ``PLUS_FEATURES`` and ``Rp`` = B1p + RTON counts. Reported:
   B1p - B1, Rp - B1p on all 9 matches, IDSSE only, Metrica only, the subset where the ball is
   tracked and the carrier is within 2 m of it at t* (models refitted on that subset), and the mean per-moment Rp - B1p on complete vs incomplete
   passes.
2. **Turnover lower-bound sensitivity.** The registered ``turnover_3s`` has no lower bound on the
   loss time (``outcomes.turnover_label``), so a loss event whose clock-mapped time falls before
   t* still counts. This analysis drops those positives and refits the registered R - B1. The
   registered definition is unchanged.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Sequence

import numpy as np

from experiments.p3_pass_robustness import cv as P3CV
from experiments.p3_pass_robustness.extract import Tracking

from . import evaluate as V
from . import features as Fe

PC_THRESHOLDS = (0.70, 0.80, 0.90, 0.95, 0.99)
OPEN_M = (3.0, 5.0)
RING_M = (10.0, 15.0)
BALL_NEAR_M = 2.0
PLUS_FEATURES = (('pc_mean', 'pc_median', 'pc_min')
                 + tuple(f'pc_n_above_{int(round(100 * t))}' for t in PC_THRESHOLDS)
                 + ('n_forward_teammates', 'n_mates_open_3m', 'n_mates_open_5m', 'opp_ring_10_15m'))
MODELS = {
    'B1': V.MODELS['B1'],
    'R': V.MODELS['R'],
    'B1p': V.MODELS['B1'] + PLUS_FEATURES,
    'Rp': V.MODELS['B1'] + PLUS_FEATURES + Fe.RTON_FEATURES,
}


def plus_features(snap: Tracking, carrier_id: str, direction: str) -> Dict[str, float]:
    """B1+ extras and the carrier-ball distance at t* (one-row snapshot only)."""
    c = snap.column(carrier_id)
    team = snap.player_team[c]
    mates = Fe.teammates(snap, carrier_id)
    pts = np.array([snap.xy[0, snap.column(m)] for m in mates], dtype=float)
    p = Fe.pitch_control_at(snap, team, pts)
    opp = [j for j in range(len(snap.player_ids)) if snap.player_team[j] != team and snap.valid[0, j]]
    opp_xy = snap.xy[0, opp].astype(float) if opp else np.zeros((0, 2))
    near_opp = (np.linalg.norm(pts[:, None, :] - opp_xy[None], axis=2).min(axis=1)
                if len(opp) else np.full(len(mates), np.inf))
    d_carrier = np.linalg.norm(opp_xy - snap.xy[0, c].astype(float), axis=1) if len(opp) else np.zeros(0)
    out = {'pc_mean': float(p.mean()), 'pc_median': float(np.median(p)), 'pc_min': float(p.min())}
    for t in PC_THRESHOLDS:
        out[f'pc_n_above_{int(round(100 * t))}'] = float((p > t).sum())
    out['n_forward_teammates'] = float(len(Fe.forward_mates(snap, carrier_id, direction)))
    out['n_mates_open_3m'] = float((near_opp > OPEN_M[0]).sum())
    out['n_mates_open_5m'] = float((near_opp > OPEN_M[1]).sum())
    out['opp_ring_10_15m'] = float(((d_carrier > RING_M[0]) & (d_carrier <= RING_M[1])).sum())
    ball_ok = bool(snap.valid[0, -1]) and bool(np.all(np.isfinite(snap.xy[0, -1])))
    out['carrier_ball_m'] = (float(np.linalg.norm(snap.xy[0, -1].astype(float) - snap.xy[0, c].astype(float)))
                             if ball_ok else float('nan'))
    return out


def _table(rows: Sequence[Mapping[str, object]], keys: Sequence[str]) -> Dict[str, np.ndarray]:
    t = {k: np.array([r[k] for r in rows], dtype=float) for k in keys}
    t['match_id'] = np.array([r['match_id'] for r in rows])
    for y in ('turnover_3s', 'completion'):
        t[y] = np.array([np.nan if r[y] is None else r[y] for r in rows], dtype=float)
    t['loss_after_tstar_s'] = np.array([np.nan if r['loss_after_tstar_s'] is None else r['loss_after_tstar_s']
                                        for r in rows], dtype=float)
    return t


def _contrast(t, preds, a, b, y, matches, mask=None) -> Dict[str, object]:
    sel = np.ones(len(t[y]), dtype=bool) if mask is None else mask
    la, lb = V.per_pass_logloss(t[y][sel], preds[a][sel]), V.per_pass_logloss(t[y][sel], preds[b][sel])
    mids = t['match_id'][sel]
    present = [m for m in matches if (mids == m).any()]
    per = P3CV.per_match_deltas(mids, la, lb, present)
    ci = V.bootstrap_ci([r['delta'] for r in per], [r['n'] for r in per])
    return {'a': a, 'b': b, 'n': int(sel.sum()), 'per_match': per, 'ci': ci, 'decision': V.decision(ci)}


def _fit(t, y, matches) -> Dict[str, np.ndarray]:
    return {name: V.lomo_predict(t, feats, y, matches) for name, feats in MODELS.items()}


def run(rows: Sequence[Mapping[str, object]], eval_matches: Sequence[str], idsse: Sequence[str],
        metrica: Sequence[str]) -> Dict[str, object]:
    keys = sorted(set().union(*MODELS.values()) | {'carrier_ball_m'})
    t_all = _table(rows, keys)
    y = 'turnover_3s'
    keep = np.isfinite(t_all[y])
    t = {k: v[keep] for k, v in t_all.items()}
    matches = [m for m in eval_matches if (t['match_id'] == m).any()]
    preds = _fit(t, y, matches)
    near = np.isfinite(t['carrier_ball_m']) & (t['carrier_ball_m'] <= BALL_NEAR_M)
    comp = t['completion']
    out = {
        'n': int(len(t[y])),
        'pooled': {name: P3CV.metrics(t[y], p) for name, p in preds.items()},
        'R_vs_B1': _contrast(t, preds, 'R', 'B1', y, matches),
        'B1p_vs_B1': _contrast(t, preds, 'B1p', 'B1', y, matches),
        'Rp_vs_B1p': _contrast(t, preds, 'Rp', 'B1p', y, matches),
        'Rp_vs_B1p_idsse': _contrast(t, preds, 'Rp', 'B1p', y, [m for m in matches if m in idsse]),
        'Rp_vs_B1p_metrica': _contrast(t, preds, 'Rp', 'B1p', y, [m for m in matches if m in metrica]),
        # Subset: ball tracked and carrier within 2 m of it at t*; both models refitted on the subset.
        'Rp_vs_B1p_ball_near': _contrast({k: v[near] for k, v in t.items()},
                                         _fit({k: v[near] for k, v in t.items()}, y, matches), 'Rp', 'B1p', y,
                                         matches),
        'ball_near_n': int(near.sum()), 'ball_far_n': int((t['carrier_ball_m'] > BALL_NEAR_M).sum()),
        'ball_untracked_n': int(np.isnan(t['carrier_ball_m']).sum()),
    }
    d = V.per_pass_logloss(t[y], preds['Rp']) - V.per_pass_logloss(t[y], preds['B1p'])
    out['Rp_vs_B1p_by_completion'] = {
        lab: {'n': int((comp == v).sum()), 'mean_delta': float(d[comp == v].mean()) if (comp == v).any() else None}
        for lab, v in (('complete', 1.0), ('incomplete', 0.0))}
    # Sensitivity: drop positives whose clock-mapped loss falls before t* (registered rule unchanged).
    neg = (t[y] == 1) & (t['loss_after_tstar_s'] < 0)
    ts = {k: v[~neg] for k, v in t.items()}
    ps = {name: V.lomo_predict(ts, MODELS[name], y, matches) for name in ('B1', 'R')}
    out['lower_bound_sensitivity'] = {'dropped_positives': int(neg.sum()), 'positives': int((t[y] == 1).sum()),
                                      'R_vs_B1': _contrast(ts, ps, 'R', 'B1', y, matches)}
    return out
