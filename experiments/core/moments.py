"""Moments: a fixed-step grid of in-play tracking, causal eligibility, lag holders, stratified sample.

Generalised from P6 (``experiments/p6_breakdowns/moments.py``); with ``MomentSpec()`` defaults and
``THIRD_STRATA`` it reproduces P6's grid, eligibility order, moments and sample exactly.

* **Grid:** every ``grid_s`` from the first row of each period; grid time g maps to the last row with
  time <= g, used only if within ``grid_tol_s`` of g and in play.
* **Eligibility** at grid row i reads rows <= i only, checked in this order, each moment counted at
  the first failing check: contested, loose, unknown, ball_in_box (optional), direction_unknown,
  lag_row_missing, no_teammates (optional), then the module's extra checks in the order given.
* **Lag rows / lag holders:** the row of the same period nearest t - k (within ``grid_tol_s``), and
  the committed holder there (``lag_holder``).
* **Sample:** outcome-blind, seeded, stratified; the stratification keys are a parameter
  (``StrataSpec``). Proportional allocation by largest remainder; within stratum s a simple random
  sample from ``numpy.random.default_rng((seed, match_index, s))``.

Nothing here reads an event field or a row after t.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import itertools
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import possession as Po
from .tracking import snapshot, teammates, to_attacking

SEED = 20261215
GRID_S = 1.0
GRID_TOL_S = 0.1
LAGS_S = (1.0, 2.0)
MIN_PLAYERS_FOR_DIRECTION = 7
DIRECTION_ROWS = 250
BOX_DEPTH_M, BOX_HALF_WIDTH_M = 16.5, 20.16
THIRDS = ('defensive', 'middle', 'attacking')
BUILTIN_ORDER = ('contested', 'loose', 'unknown', 'ball_in_box', 'direction_unknown', 'lag_row_missing',
                 'no_teammates')


def other(team: str) -> str:
    return 'away' if team == 'home' else 'home'


def lag_name(lag_s: float) -> str:
    """'m1' for 1 s, 'm2' for 2 s, 'm0.5' for 0.5 s (P6's lag names)."""
    return f'm{lag_s:g}'


@dataclass(frozen=True)
class Moment:
    match_id: str
    idx: int                                   # tracking row of t
    period: int
    t: float
    holder_col: int
    holder_id: str
    team: str                                  # attacking team (the holder's)
    defending: str
    direction: str                             # attacking direction of the attacking team
    lags: Tuple[Tuple[float, int], ...]        # ((lag_s, row), ...)
    strata: Tuple[Tuple[str, str], ...]        # ((key, level), ...)

    def key(self) -> str:
        return f'{self.match_id}|{self.idx}'

    def lag_row(self, lag_s: float) -> int:
        return dict(self.lags)[lag_s]

    def rows(self) -> Tuple[Tuple[str, int], ...]:
        """(('t', idx), ('m1', row at t - 1 s), ...): the rows a block may read, by lag name."""
        return (('t', self.idx),) + tuple((lag_name(k), r) for k, r in self.lags)

    def stratum(self, key: str) -> str:
        return dict(self.strata)[key]

    @property
    def third(self) -> str:
        return self.stratum('third')


@dataclass(frozen=True)
class Candidate:
    """What an eligibility check or a stratum function may read: rows <= idx only."""
    trk: object
    idx: int
    states: np.ndarray
    holder_col: int
    team: str
    defending: str
    period: int
    direction: str
    lag_rows: Tuple[Tuple[float, int], ...]
    ball_att: Tuple[float, float]


Check = Callable[[Candidate], bool]            # True = passes
StratumFn = Callable[[Candidate], str]


def third_of(x_att: float, pitch) -> str:
    L = pitch[0]
    return THIRDS[0] if x_att < L / 3 else (THIRDS[1] if x_att < 2 * L / 3 else THIRDS[2])


@dataclass(frozen=True)
class StrataSpec:
    keys: Tuple[str, ...]
    levels: Mapping[str, Tuple[str, ...]]
    fns: Mapping[str, StratumFn] = field(default_factory=dict)

    def order(self) -> List[Tuple[str, ...]]:
        """Every stratum (tuple of levels, one per key) in product order; s is the index here."""
        return list(itertools.product(*(self.levels[k] for k in self.keys)))

    def values(self, c: Candidate) -> Tuple[Tuple[str, str], ...]:
        out = []
        for k in self.keys:
            if k == 'third' and k not in self.fns:
                v = third_of(c.ball_att[0], c.trk.pitch)
            else:
                v = self.fns[k](c)
            if v not in self.levels[k]:
                raise ValueError(f'stratum {k}={v!r} not in declared levels {self.levels[k]}')
            out.append((k, v))
        return tuple(out)


THIRD_STRATA = StrataSpec(keys=('third',), levels={'third': THIRDS})


@dataclass(frozen=True)
class MomentSpec:
    grid_s: float = GRID_S
    grid_tol_s: float = GRID_TOL_S
    lags_s: Tuple[float, ...] = LAGS_S
    exclude_ball_in_box: bool = True
    require_teammates: bool = True
    extra_checks: Tuple[Tuple[str, Check], ...] = ()
    strata: StrataSpec = THIRD_STRATA

    def order(self) -> Tuple[str, ...]:
        return BUILTIN_ORDER + tuple(n for n, _ in self.extra_checks)


def direction_evidence(trk) -> Dict[int, Tuple[int, str]]:
    """period -> (first row with usable team centroids, home team's direction), P2 rule.

    The direction of a period is known only **from that row on**: a moment before it is
    ``direction_unknown`` (``classify``), so no moment ever uses a centroid observed after its t.
    """
    teams = np.asarray(trk.player_team)
    home, away = teams == 'home', teams == 'away'
    out: Dict[int, Tuple[int, str]] = {}
    for p in sorted(set(int(x) for x in trk.period)):
        for i in np.flatnonzero(trk.period == p)[:DIRECTION_ROWS]:
            v = trk.valid[i, :-1]
            if (v & home).sum() >= MIN_PLAYERS_FOR_DIRECTION and (v & away).sum() >= MIN_PLAYERS_FOR_DIRECTION:
                hx = float(trk.xy[i, :-1][v & home, 0].mean())
                ax = float(trk.xy[i, :-1][v & away, 0].mean())
                if hx != ax:
                    out[p] = (int(i), 'left_to_right' if hx < ax else 'right_to_left')
                    break
    return out


def team_directions(trk, evidence: Optional[Mapping[int, Tuple[int, str]]] = None) -> Dict[Tuple[int, str], str]:
    """(period, team) -> attacking direction (P2 rule); see ``direction_evidence`` for when it is known."""
    ev = direction_evidence(trk) if evidence is None else evidence
    out = {}
    for p, (_, d) in ev.items():
        out[(p, 'home')] = d
        out[(p, 'away')] = 'right_to_left' if d == 'left_to_right' else 'left_to_right'
    return out


def direction_at(trk, idx: int, dirs: Mapping, since: Optional[Mapping[int, int]], team: str) -> Optional[str]:
    """Direction of ``team`` at row ``idx``; None before the period's first inference row."""
    per = int(trk.period[idx])
    if since is None:
        since = {p: row for p, (row, _) in direction_evidence(trk).items()}
    if per not in since or idx < since[per]:
        return None
    return dirs.get((per, team))


def grid_rows(trk, in_play: np.ndarray, grid_s: float = GRID_S, tol_s: float = GRID_TOL_S) -> List[int]:
    """In-play rows of the fixed-step grid (per period, from its first row)."""
    out = []
    for p in sorted(set(int(x) for x in trk.period)):
        rows = np.flatnonzero(trk.period == p)
        tt = trk.t[rows]
        for g in np.arange(tt[0], tt[-1] + 1e-9, grid_s):
            k = int(np.searchsorted(tt, g + 1e-9, side='right')) - 1
            if k >= 0 and g - tt[k] <= tol_s and in_play[rows[k]]:
                out.append(int(rows[k]))
    return sorted(set(out))


def earlier_row(trk, idx: int, lag_s: float, tol_s: float = GRID_TOL_S) -> Optional[int]:
    """Row of idx's period, at or before idx, nearest to t(idx) - lag_s; None if > tol_s away."""
    per = trk.period[idx]
    lo = max(0, idx - int(lag_s * 60) - 10)
    cand = np.arange(lo, idx + 1)
    cand = cand[trk.period[cand] == per]
    target = float(trk.t[idx]) - lag_s
    j = int(cand[np.argmin(np.abs(trk.t[cand] - target))])
    return j if abs(float(trk.t[j]) - target) <= tol_s else None


def lag_holder(trk, states: np.ndarray, row: int, team: Optional[str] = None) -> Optional[str]:
    """Holder id committed at ``row`` (optionally only if it plays for ``team``), else None."""
    s = int(states[row])
    if s < 0 or (team is not None and trk.player_team[s] != team):
        return None
    return trk.player_ids[s]


def in_opp_box(x_att: float, y_att: float, pitch) -> bool:
    L, W = pitch
    return x_att >= L - BOX_DEPTH_M and abs(y_att - W / 2) <= BOX_HALF_WIDTH_M


def classify(trk, idx: int, states: np.ndarray, dirs: Mapping, spec: MomentSpec,
             since: Optional[Mapping[int, int]] = None) -> Tuple[Optional[Moment], str]:
    """(Moment, 'ok') or (None, first failing check in ``spec.order()``). Reads rows <= idx.

    ``since`` (period -> first direction-inference row, from ``direction_evidence``) withholds the
    direction before that row; ``eligible`` always passes it.
    """
    s = int(states[idx])
    if s < 0:
        return None, {Po.CONTESTED: 'contested', Po.LOOSE: 'loose'}.get(s, 'unknown')
    team = trk.player_team[s]
    per = int(trk.period[idx])
    direction = direction_at(trk, idx, dirs, since, team)
    bx, by = (np.nan, np.nan) if direction is None else to_attacking(trk.xy[idx, -1], direction, trk.pitch)
    if spec.exclude_ball_in_box and direction is not None and in_opp_box(bx, by, trk.pitch):
        return None, 'ball_in_box'
    if direction is None:
        return None, 'direction_unknown'
    lags = [earlier_row(trk, idx, lag, spec.grid_tol_s) for lag in spec.lags_s]
    if any(k is None for k in lags):
        return None, 'lag_row_missing'
    if spec.require_teammates and not teammates(snapshot(trk, idx), trk.player_ids[s]):
        return None, 'no_teammates'
    cand = Candidate(trk=trk, idx=int(idx), states=states, holder_col=s, team=team, defending=other(team),
                     period=per, direction=direction, lag_rows=tuple(zip(spec.lags_s, (int(k) for k in lags))),
                     ball_att=(bx, by))
    for name, check in spec.extra_checks:
        if not check(cand):
            return None, name
    return Moment(match_id=trk.match_id, idx=int(idx), period=per, t=float(trk.t[idx]), holder_col=s,
                  holder_id=trk.player_ids[s], team=team, defending=cand.defending, direction=direction,
                  lags=cand.lag_rows, strata=spec.strata.values(cand)), 'ok'


def eligible(trk, in_play: np.ndarray, states: np.ndarray, spec: MomentSpec) -> Dict[str, object]:
    """Grid moments, exclusion counts and the eligible moments of one match (outcome-blind)."""
    ev = direction_evidence(trk)
    dirs, since = team_directions(trk, ev), {p: row for p, (row, _) in ev.items()}
    grid = grid_rows(trk, in_play, spec.grid_s, spec.grid_tol_s)
    keep, excl = [], {}
    for i in grid:
        m, reason = classify(trk, i, states, dirs, spec, since)
        if m is None:
            excl[reason] = excl.get(reason, 0) + 1
        else:
            keep.append(m)
    return {'grid': len(grid), 'eligible': keep, 'exclusions': excl,
            'directions': {f'{p}|{t}': d for (p, t), d in dirs.items()},
            'direction_rows': {str(p): r for p, r in since.items()}}


def allocation(sizes: Mapping, total: int, order: Sequence) -> Dict:
    """Proportional allocation of ``total`` over strata (largest remainder; ties in ``order``)."""
    n = sum(sizes.values())
    if n <= total:
        return dict(sizes)
    raw = {k: total * v / n for k, v in sizes.items()}
    out = {k: int(np.floor(x)) for k, x in raw.items()}
    rest = total - sum(out.values())
    pos = {k: i for i, k in enumerate(order)}
    for k in sorted(sizes, key=lambda k: (-(raw[k] - out[k]), pos[k]))[:rest]:
        out[k] += 1
    return out


def stratum_of(m: Moment, strata: StrataSpec) -> Tuple[str, ...]:
    return tuple(m.stratum(k) for k in strata.keys)


def sample(moments: Sequence[Moment], match_index: int, total: Optional[int], seed: int = SEED,
           strata: StrataSpec = THIRD_STRATA) -> List[Moment]:
    """Stratified simple random sample, back in stream order. Outcome-blind and deterministic.

    ``total=None`` is **census mode**: every eligible moment, in stream order (no draw)."""
    if total is None:
        return sorted(moments, key=lambda m: m.idx)
    if int(total) < 0:
        raise ValueError('sample size must be >= 0 or None (census)')
    order = strata.order()
    by = {s: [m for m in moments if stratum_of(m, strata) == s] for s in order}
    alloc = allocation({s: len(v) for s, v in by.items()}, total, order)
    out = []
    for s_idx, s in enumerate(order):
        ms = by[s]
        if alloc[s] >= len(ms):
            out.extend(ms)
            continue
        rng = np.random.default_rng((seed, match_index, s_idx))
        out.extend(ms[i] for i in sorted(rng.choice(len(ms), alloc[s], replace=False).tolist()))
    return sorted(out, key=lambda m: m.idx)


def prepare(trk, status: np.ndarray, cfg: Po.PossessionConfig, spec: MomentSpec, match_index: int,
            sample_size: Optional[int], seed: int = SEED) -> Dict[str, object]:
    """In play, committed possession, grid, eligibility and the stratified sample of one match
    (``sample_size=None``: census of every eligible moment)."""
    from .tracking import in_play as _in_play
    ip = _in_play(trk, status)
    states = Po.possession(trk, ip, cfg)
    el = eligible(trk, ip, states, spec)
    sampled = sample(el['eligible'], match_index, sample_size, seed, spec.strata)
    return {'in_play': ip, 'states': states, 'grid': el['grid'], 'exclusions': el['exclusions'],
            'eligible': el['eligible'], 'sampled': sampled, 'directions': el['directions'],
            'direction_rows': el['direction_rows']}
