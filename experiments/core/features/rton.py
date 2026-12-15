"""Block R: holder-anchored RTON option counts at t, their deltas to each lag, availability flags.

The option set at a row is anchored on **the holder committed at that row** (P6's design; P5's
review). A lag without an attacking-team holder (loose, contested, dead, unknown, or a defender
holding) has no option set: its deltas are 0 and its availability flag is 0.

| feature | definition |
| --- | --- |
| ``n_safe``, ``n_risky``, ``n_closed`` | robust / fragile / closed options at t (unknown and too-close not counted) |
| ``n_safe_fwd`` | robust options ahead of the holder |
| ``<count>_d<k>s`` | count(t) - count(t - k s), 0 if the lag is unavailable |
| ``r_avail_<k>s`` | 1 if the lag has an attacking-team holder (and therefore an option set) |

``demand`` lists the option sets a moment needs as ``(lag name, row, holder)``; the module turns
them into cache keys. ``rton`` reads the records back: ``{lag name: {'row', 'holder', 'options'}}``.
"""
from __future__ import annotations

from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from experiments.p3b_moments.features import option_counts

from ..moments import lag_holder, lag_name
from ..tracking import forward_mates, snapshot

R_STATIC = ('n_safe', 'n_risky', 'n_closed', 'n_safe_fwd')


def r_features(lags_s: Sequence[float] = (1.0, 2.0)) -> Tuple[str, ...]:
    return (R_STATIC + tuple(f'{f}_d{k:g}s' for f in R_STATIC for k in lags_s)
            + tuple(f'r_avail_{k:g}s' for k in lags_s))


def lag_holders(trk, m, states: np.ndarray) -> Dict[str, Optional[str]]:
    """Holder id committed at t and at each lag row if it is an attacking-team player, else None."""
    return {name: lag_holder(trk, states, row, m.team) for name, row in m.rows()}


def demand(trk, m, states: np.ndarray, at_t_only: bool = False) -> List[Tuple[str, int, str]]:
    """[(lag name, row, holder id)] option-set evaluations needed for this moment."""
    h = lag_holders(trk, m, states)
    rows = m.rows()[:1] if at_t_only else m.rows()
    return [(name, int(row), h[name]) for name, row in rows if h[name] is not None]


def counts(trk, row: int, holder_id: str, direction: str, options: Mapping[str, Mapping[str, object]]) -> Dict[str, float]:
    """safe / risky / closed / forward-safe counts with P3b's rule (unknown, too-close not counted)."""
    snap = snapshot(trk, row)
    c = option_counts({k: o['label'] for k, o in options.items()}, forward_mates(snap, holder_id, direction))
    return {'n_safe': c['n_robust'], 'n_risky': c['n_fragile'], 'n_closed': c['n_closed'],
            'n_safe_fwd': c['n_robust_fwd']}


def rton(trk, m, records: Mapping[str, Mapping[str, object]]) -> Dict[str, float]:
    """R from option-set records {lag name: {'row', 'holder', 'options'}}; 't' must be present."""
    c = {lag: counts(trk, r['row'], r['holder'], m.direction, r['options']) for lag, r in records.items()}
    out = dict(c['t'])
    for k, _ in m.lags:
        lag = lag_name(k)
        avail = lag in c
        out[f'r_avail_{k:g}s'] = float(avail)
        for f in R_STATIC:
            out[f'{f}_d{k:g}s'] = c['t'][f] - c[lag][f] if avail else 0.0
    return out


def records_from(trk, m, states: np.ndarray, get: Callable[[str, int, str], Optional[dict]]) -> Dict[str, Dict[str, object]]:
    """Records for ``rton`` from a lookup ``get(match_id, row, holder) -> options``; KeyError if missing."""
    out = {}
    for name, row, holder in demand(trk, m, states):
        opts = get(m.match_id, row, holder)
        if opts is None:
            raise KeyError(f'option set missing: {m.match_id} row {row} holder {holder} ({name} of {m.key()})')
        out[name] = {'row': row, 'holder': holder, 'options': opts}
    return out
