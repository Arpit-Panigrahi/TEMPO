"""Outcome-blind assembly of moments and their t* features for one match.

``build_match`` takes tracking and pass rows, reduces the rows to locator fields, detects
moments and computes the carrier and pitch-control features from the t* snapshot. RTON option
sets are added by ``with_options``. No outcome, receiver, end location or next-event field is
read anywhere in this module; outcomes are joined later by ``outcomes.join``.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Sequence, Tuple

from . import features as Fe
from . import moments as M


def moment_features(trk, m: M.Moment):
    """Carrier (B0) and pitch-control features at t*, or (None, reason)."""
    snap = Fe.snapshot(trk, m.tstar_idx)
    if not Fe.teammates(snap, m.carrier_id):
        return None, 'options_unavailable'
    pc = Fe.pitch_control_features(snap, m.carrier_id, m.direction)
    if pc is None:
        return None, 'pitch_control_unavailable'
    return {**Fe.carrier_features(snap, m.carrier_id, m.direction), **pc,
            'n_teammates': float(len(Fe.teammates(snap, m.carrier_id))),
            'n_forward_teammates': float(len(Fe.forward_mates(snap, m.carrier_id, m.direction)))}, 'ok'


def build_match(trk, rows: Sequence[Mapping[str, object]]) -> Tuple[List[M.Moment], Dict[str, Dict[str, float]],
                                                                    Dict[str, int], Dict[str, object]]:
    """(moments, key -> features, exclusions, diagnostics) for one match, outcome-blind."""
    moments, excl, diag = M.detect_moments(trk, [M.locator(r) for r in rows])
    kept, feats = [], {}
    for m in moments:
        f, reason = moment_features(trk, m)
        if f is None:
            excl[reason] = excl.get(reason, 0) + 1
            continue
        kept.append(m)
        feats[m.key()] = f
    return kept, feats, excl, diag


def with_options(trk, moments: Sequence[M.Moment], feats: Mapping[str, Mapping[str, float]],
                 option_sets: Mapping[str, Mapping[str, object]]) -> Dict[str, Dict[str, float]]:
    """Add RTON option-set counts (``features.RTON_FEATURES``) to each moment's features."""
    out = {}
    for m in moments:
        snap = Fe.snapshot(trk, m.tstar_idx)
        labels = {mate: o['label'] for mate, o in option_sets[m.key()]['options'].items()}
        out[m.key()] = {**feats[m.key()],
                        **Fe.option_counts(labels, Fe.forward_mates(snap, m.carrier_id, m.direction))}
    return out
