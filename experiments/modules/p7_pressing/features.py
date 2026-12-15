"""P7 moments, nested sample and features (results/p7_plan.md), composed from core blocks.

* **Moments:** ``core.moments`` with P7's spec: 1 s grid, lags 1 s / 2 s, the ball in the box allowed,
  the extra check ``pressure_unavailable`` (P5's hull needs >= 4 tracked defenders at t and t - 1 s).
* **Sample:** strata = ball third x population (``p6``: also eligible under P6's spec; ``extra``: the
  rest). A ``p6`` stratum keeps P6's registered draw and tops it up with a simple random sample, so
  P7's sample contains P6's whenever the allocations allow, and P6's option sets are reused.
* **Features:** B (12), P (6: the core P block without the three columns that duplicate B), R (14,
  anchored on the holder committed at each lag), plus descriptive ``holder_ball_m`` and
  ``holder_changed_<k>s``.

Outcome-free and event-free: nothing here imports outcome code or reads a row after t.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Sequence, Set, Tuple

import numpy as np

from experiments.core import moments as Mo
from experiments.core import possession as Po
from experiments.core.features import compose
from experiments.core.features import baseline as Bb
from experiments.core.features import pressure as Pb
from experiments.core.features import rton as Rb
from experiments.core.features import structure as Db
from experiments.core.tracking import in_play as in_play_rows
from experiments.core.tracking import snapshot
from experiments.p5_pressing.pressure import defensive_hull

from . import paths as Pa

LAGS_S = (1.0, 2.0)
B_FEATURES = Bb.B_FEATURES
P_DUPLICATES = {'p_nearest_def_m': 'nearest_def_m', 'p_nearest_def_closing_mps': 'nearest_def_closing_mps',
                'p_carrier_speed_mps': 'holder_speed_mps'}
P_FEATURES = tuple(f for f in Pb.p_features('p_') if f not in P_DUPLICATES)
R_STATIC = Rb.R_STATIC
R_FEATURES = Rb.r_features(LAGS_S)
R_DELTA = tuple(f for f in R_FEATURES if f not in R_STATIC)
DESCRIPTIVE = ('holder_ball_m',) + tuple(f'holder_changed_{k:g}s' for k in LAGS_S)
POPULATIONS = ('p6', 'extra')
STRATA_ORDER: Tuple[Tuple[str, str], ...] = tuple((th, pop) for th in Mo.THIRDS for pop in POPULATIONS)
ELIGIBILITY_ORDER = tuple(c for c in Mo.BUILTIN_ORDER if c != 'ball_in_box') + ('pressure_unavailable',)
Task = Tuple[str, str, int, str]     # (moment key, lag name, row, holder id)


@dataclass(frozen=True)
class Design:
    """Registered values (results/p7_frozen_config.json and the inherited P6 values)."""
    possession: Po.PossessionConfig
    displaced_m: float
    p6_seed: int
    p6_n: int
    seed: int
    n: int
    min_defenders: int


def design(frozen: Optional[Mapping] = None) -> Design:
    fz = Pa.frozen() if frozen is None else frozen
    inh = fz['inherited']
    p = inh['possession']
    return Design(possession=Po.PossessionConfig(dwell_s=float(p['dwell_s']), tie_margin_m=float(p['tie_margin_m']),
                                                 control_radius_m=float(p['control_radius_m'])),
                  displaced_m=float(inh['p6_population']['displaced_m']),
                  p6_seed=int(inh['p6_sample']['seed']), p6_n=int(inh['p6_sample']['per_match']),
                  seed=int(fz['sampling']['seed']), n=int(fz['sampling']['per_match']),
                  min_defenders=int(fz['moments']['pressure_min_defenders']))


# ----------------------------------------------------------------------------- moments ---
def pressure_check(min_defenders: int):
    """'pressure_unavailable': P5's hull is defined at t and t - 1 s (>= ``min_defenders`` tracked defenders)."""
    if min_defenders != 4:
        raise ValueError('P5 defensive_hull is defined for >= 4 tracked defenders; the registered value is 4')

    def check(c) -> bool:
        holder = c.trk.player_ids[c.holder_col]
        rows = (c.idx, dict(c.lag_rows)[1.0])
        return all(defensive_hull(snapshot(c.trk, r), holder, c.direction) is not None for r in rows)
    return check


def moment_spec(d: Design) -> Mo.MomentSpec:
    return Mo.MomentSpec(grid_s=1.0, grid_tol_s=0.1, lags_s=LAGS_S, exclude_ball_in_box=False,
                         require_teammates=True,
                         extra_checks=(('pressure_unavailable', pressure_check(d.min_defenders)),),
                         strata=Mo.THIRD_STRATA)


def p6_spec(d: Design) -> Mo.MomentSpec:
    """P6's registered moment spec, rebuilt from core blocks (equal to the P6 module's ``moment_spec``)."""
    return Mo.MomentSpec(grid_s=1.0, grid_tol_s=0.1, lags_s=LAGS_S, exclude_ball_in_box=True,
                         require_teammates=True,
                         extra_checks=(('structure_unavailable', Db.structure_check(d.displaced_m)),),
                         strata=Mo.THIRD_STRATA)


def stratum(m: Mo.Moment, p6_idx: Set[int]) -> Tuple[str, str]:
    return (m.third, 'p6' if m.idx in p6_idx else 'extra')


def _srs(items: Sequence, k: int, rng: np.random.Generator) -> list:
    if k >= len(items):
        return list(items)
    return [items[i] for i in sorted(rng.choice(len(items), k, replace=False).tolist())]


def sample(eligible: Sequence[Mo.Moment], p6_eligible: Set[int], p6_sampled: Set[int], match_index: int,
           total: int, seed: int) -> Tuple[List[Mo.Moment], Dict[str, int]]:
    """Nested stratified sample (results/p7_plan.md "Sample"), back in stream order, and the allocation."""
    p6_idx = set(p6_eligible) & {m.idx for m in eligible}
    by = {s: [m for m in eligible if stratum(m, p6_idx) == s] for s in STRATA_ORDER}
    alloc = Mo.allocation({s: len(v) for s, v in by.items()}, total, STRATA_ORDER)
    out: List[Mo.Moment] = []
    for s_idx, s in enumerate(STRATA_ORDER):
        ms, k = by[s], alloc[s]
        rng = np.random.default_rng((seed, match_index, s_idx))
        if s[1] == 'p6':
            base = [m for m in ms if m.idx in p6_sampled]
            if k >= len(base):
                rest = [m for m in ms if m.idx not in p6_sampled]
                out.extend(base + _srs(rest, k - len(base), rng))
            else:
                out.extend(_srs(base, k, rng))
        else:
            out.extend(_srs(ms, k, rng))
    return sorted(out, key=lambda m: m.idx), {f'{th}|{pop}': int(alloc[(th, pop)]) for th, pop in STRATA_ORDER}


def prepare(trk, status: np.ndarray, d: Design, match_index: int, sample_size: int) -> Dict[str, object]:
    """In play, possession, both eligibility passes, P6's draw and P7's nested sample (outcome-blind)."""
    ip = in_play_rows(trk, status)
    states = Po.possession(trk, ip, d.possession)
    el = Mo.eligible(trk, ip, states, moment_spec(d))
    el6 = Mo.eligible(trk, ip, states, p6_spec(d))
    p6_sampled = Mo.sample(el6['eligible'], match_index, d.p6_n, d.p6_seed, Mo.THIRD_STRATA)
    p6_idx = {m.idx for m in el6['eligible']}
    sampled, alloc = sample(el['eligible'], p6_idx, {m.idx for m in p6_sampled}, match_index, sample_size, d.seed)
    in_sample = {m.idx for m in sampled}
    return {'in_play': ip, 'states': states, 'grid': el['grid'], 'exclusions': el['exclusions'],
            'eligible': el['eligible'], 'p6_population': sorted(p6_idx & {m.idx for m in el['eligible']}),
            'p6_exclusions': el6['exclusions'], 'p6_sampled': len(p6_sampled),
            'p6_sampled_in_sample': sum(m.idx in in_sample for m in p6_sampled),
            'sampled': sampled, 'allocation': alloc, 'directions': el['directions']}


# ----------------------------------------------------------------------------- features ---
def option_tasks(trk, moments: Sequence[Mo.Moment], states: np.ndarray) -> List[Task]:
    """Holder-anchored option sets: (moment key, lag name, row, holder committed at that row)."""
    return [(m.key(), lag, row, h) for m in moments for lag, row, h in Rb.demand(trk, m, states)]


def pressure(trk, m: Mo.Moment) -> Dict[str, float]:
    """Core P on the holder at t, without the columns that duplicate B."""
    p = Pb.pressure(trk, m, 1.0, prefix='p_')
    return {k: v for k, v in p.items() if k not in P_DUPLICATES}


def descriptive(trk, m: Mo.Moment, states: np.ndarray) -> Dict[str, float]:
    """Not in any model: holder-ball distance and whether each lag's holder is another teammate."""
    h = Rb.lag_holders(trk, m, states)
    out = {'holder_ball_m': Bb.holder_ball_m(trk, m)}
    for k in LAGS_S:
        lag = h[Mo.lag_name(k)]
        out[f'holder_changed_{k:g}s'] = float(lag is not None and lag != h['t'])
    return out


def bp_features(trk, m: Mo.Moment, states: np.ndarray) -> Optional[Dict[str, float]]:
    """B + P + descriptive for one moment, or None if pitch control (B) is unavailable."""
    return compose(Bb.baseline(trk, m), pressure(trk, m), descriptive(trk, m, states))


def records_for(key: str, recs: Mapping[Tuple[str, str], Mapping[str, object]]) -> Dict[str, Dict[str, object]]:
    return {lag: {'row': r['row'], 'holder': r['holder'], 'options': r['options']}
            for (k, lag), r in recs.items() if k == key}


def feature_row(trk, m: Mo.Moment, states: np.ndarray, records: Mapping[str, Mapping[str, object]]) -> Optional[Dict[str, float]]:
    """B + P + R (+ descriptive) for one moment; None if B is unavailable."""
    bp = bp_features(trk, m, states)
    return None if bp is None else compose(bp, Rb.rton(trk, m, records))


def moment_row(m: Mo.Moment, p6_idx: Set[int]) -> Dict[str, object]:
    """Identification fields carried into the analysis table (no outcome)."""
    th, pop = stratum(m, p6_idx)
    return {'match_id': m.match_id, 'key': m.key(), 'idx': m.idx, 'period': m.period, 't': m.t,
            'team': m.team, 'holder_id': m.holder_id, 'third': th, 'population': pop}
