"""Outcome-blind assembly of P5 moments and features for one match.

Moments, t* and the B0 / pitch-control features are P3b's (``experiments.p3b_moments.dataset``).
B1+ extras are P3b's ``posthoc.plus_features``; the static option counts at t* come from P3b's
option sets at t* (same frozen settings). P and D are added here. No outcome, receiver, end or
next-event field is read in this module.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Sequence, Tuple

from experiments.p3b_moments import dataset as D3
from experiments.p3b_moments import features as Fe
from experiments.p3b_moments import moments as M
from experiments.p3b_moments import posthoc as PH

from . import pressure as Pr
from . import trajectory as Tr
from . import window as W


def select(trk, pass_rows: Sequence[Mapping[str, object]], match_index: int,
           sample_size: int = W.SAMPLE_PER_MATCH) -> Dict[str, object]:
    """P3b moments -> P5 window eligibility -> the pre-registered sample, all outcome-blind."""
    moments, feats, excl3, diag = D3.build_match(trk, [M.locator(r) for r in pass_rows])
    elig, rows, excl5 = W.eligible(trk, moments)
    sampled = W.sample(elig, match_index, sample_size)
    return {'moments': moments, 'feats': feats, 'p3b_exclusions': excl3, 'diag': diag, 'eligible': elig,
            'rows': rows, 'p5_exclusions': excl5, 'sampled': sampled}


def outcome_free_features(trk, m, rows: Mapping[str, int], b1: Mapping[str, float],
                          options_t: Mapping[str, object]) -> Dict[str, float]:
    """S (B1+ and static counts at t*), P, mechanism pressure at t* - 1 s and descriptive flags."""
    static = D3.with_options(trk, [m], {m.key(): dict(b1)}, {m.key(): options_t})[m.key()]
    snap = Fe.snapshot(trk, m.tstar_idx)
    out = {**static, **PH.plus_features(snap, m.carrier_id, m.direction)}
    p = Pr.pressure_features(trk, m.tstar_idx, rows['m1'], m.carrier_id, m.direction)
    for k in ('opp_within_5m', 'opp_within_10m', 'carrier_speed_mps'):   # identical definitions in B0 and P
        assert p[k] == out[k], (k, p[k], out[k])
    out.update(p)
    out.update(Pr.mechanism_pressure(trk, rows['m1'], m.carrier_id))
    for lag in ('m1', 'm2'):
        flag = Pr.carrier_not_nearest_ball(trk, rows[lag], m.carrier_id)
        out[f'other_mate_nearer_ball_{lag}'] = float('nan') if flag is None else float(flag)
    return out


def assemble(trk, sampled: Sequence, rows: Mapping[str, Mapping[str, int]], feats: Mapping[str, Mapping[str, float]],
             options_t: Mapping[str, Mapping[str, object]],
             traj: Mapping[Tuple[str, str], Mapping[str, object]]) -> Tuple[List, Dict[str, Dict[str, float]]]:
    """(moments with complete features, key -> every P5 feature). Moments lacking a trajectory are dropped."""
    kept, out = [], {}
    for m in sampled:
        f = outcome_free_features(trk, m, rows[m.key()], feats[m.key()], options_t[m.key()])
        d = Tr.trajectory_features(f['n_robust'], m.key(), traj)
        if d is None:
            continue
        kept.append(m)
        out[m.key()] = {**f, **d}
    return kept, out
