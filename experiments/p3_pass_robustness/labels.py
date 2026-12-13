"""Stage 3: label each pass option robust / fragile / closed with RTON.

Thin adapter over the unmodified RTON library (``v3.rton.integration.certified_v1_1``).
Why an adapter is needed: RTON takes exact rational plans and constant-velocity
worlds, not tracking frames, and it has no notion of a "pass option" that spans
several receive times. This module

* builds the constant-velocity world set from the release frame only (positions and
  the provider-independent backward-difference velocities at that one row),
* adds a stationary virtual teammate when the option targets a point, because RTON
  receptions must coincide with a rostered teammate,
* enumerates one single-pass plan per receive time on a fixed lattice, and
* maps the per-plan RTON quantifiers to the option label:

  - robust: some plan has R = VALID (one fixed plan feasible in every world);
  - fragile: no such plan, but some plan has E = VALID (feasible in some world);
  - closed: every plan has E = INVALID (feasible in no world);
  - unknown: anything else (UNKNOWN cells); excluded and counted.

Nothing after the release row is read, which tests/test_leakage.py checks.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from fractions import Fraction as F
import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from .paths import REPO_ROOT  # noqa: F401  (puts the repo on sys.path)
from v3.rton.integration import certified_v1_1 as rton

TARGET_ID = '__target__'
LABELS = ('robust', 'fragile', 'closed')


@dataclass(frozen=True)
class RtonSettings:
    """Fixed (pre-registered) and calibrated RTON constraint settings."""
    # Calibrated on metrica_game_1 only (results/p3_plan.md, "RTON configuration").
    contact_radius_m: str = '1/2'
    capture_speed_limit_mps: str = '12'
    shift_pos_m: str = '1/4'
    shift_vel_mps: str = '1/4'
    # Fixed, not calibrated.
    min_dwell_s: str = '1/5'
    receive_step_s: str = '1/10'
    ball_speed_min_mps: float = 4.0
    ball_speed_max_mps: float = 30.0
    max_flight_s: str = '4'
    min_target_distance_m: float = 1.0
    grid: str = '1/100'  # position / velocity quantisation, as in the RTON world builder

    def as_dict(self) -> Dict[str, object]:
        return asdict(self)


def _schedule(pos: F, vel: F) -> Tuple[Tuple[str, F, F, F, F], ...]:
    """RTON's nine-world opponent schedule (trajectories_039.NINE_WORLD_SCHEDULE) at given magnitudes."""
    z = F(0)
    return (('nominal', z, z, z, z),
            ('pos_px', pos, z, z, z), ('pos_nx', -pos, z, z, z),
            ('pos_py', z, pos, z, z), ('pos_ny', z, -pos, z, z),
            ('vel_px', z, z, vel, z), ('vel_nx', z, z, -vel, z),
            ('vel_py', z, z, z, vel), ('vel_ny', z, z, z, -vel))


def _q(x: float, grid: F) -> F:
    return F(round(float(x) / grid)) * grid


@dataclass
class OptionResult:
    label: Optional[str]
    reason: str
    n_plans: int = 0
    n_worlds: int = 0
    worlds_feasible: int = 0       # worlds in which at least one plan is VALID
    plans_e_valid: int = 0
    plans_r_valid: int = 0
    horizon_s: Optional[float] = None
    target_distance_m: Optional[float] = None
    per_plan: Dict[str, Tuple[str, str]] = field(default_factory=dict)


def release_states(trk, idx: int, grid: F) -> Dict[str, Tuple[F, F, F, F]]:
    """Exact (x, y, vx, vy) of every tracked player at row ``idx``. Reads that row only."""
    xy, ok = trk.xy[idx], trk.valid[idx]
    vel, vok = trk.vel[idx], trk.vel_valid[idx]
    out = {}
    for j, pid in enumerate(trk.player_ids):
        if not ok[j] or not np.all(np.isfinite(xy[j])):
            continue
        v = vel[j] if vok[j] and np.all(np.isfinite(vel[j])) else (0.0, 0.0)
        out[pid] = (_q(xy[j][0], grid), _q(xy[j][1], grid), _q(v[0], grid), _q(v[1], grid))
    return out


def _pos(s: Tuple[F, F, F, F], t: F) -> Tuple[F, F]:
    return (s[0] + s[2] * t, s[1] + s[3] * t)


def build_problem(trk, idx: int, passer_id: str, target: Tuple[str, object], st: RtonSettings):
    """Return (plans, worlds, config, meta) or (None, None, None, reason)."""
    grid = F(st.grid)
    states = release_states(trk, idx, grid)
    team = dict(zip(trk.player_ids, trk.player_team))
    if passer_id not in states:
        return None, None, None, 'passer_not_tracked_at_release'
    kind, value = target
    if kind == 'player':
        receiver = value
        if receiver not in states:
            return None, None, None, 'receiver_not_tracked_at_release'
        if receiver == passer_id or team.get(receiver) != team[passer_id]:
            return None, None, None, 'receiver_not_teammate'
    else:
        if value is None or not all(np.isfinite(value)):
            return None, None, None, 'no_target_point'
        receiver = TARGET_ID
        states = {**states, TARGET_ID: (_q(value[0], grid), _q(value[1], grid), F(0), F(0))}
        team = {**team, TARGET_ID: team[passer_id]}
    roster = {pid: team[pid] for pid in states}
    if len(set(roster.values())) != 2:
        return None, None, None, 'one_team_tracked'
    p0, r0 = _pos(states[passer_id], F(0)), _pos(states[receiver], F(0))
    d0 = math.hypot(float(r0[0] - p0[0]), float(r0[1] - p0[1]))
    if d0 < st.min_target_distance_m:
        return None, None, None, 'target_too_close'
    du, t_max, dwell = F(st.receive_step_s), F(st.max_flight_s), F(st.min_dwell_s)
    lo = max(du, F(math.ceil(d0 / st.ball_speed_max_mps / float(du))) * du)
    hi = min(t_max, F(math.floor(d0 / st.ball_speed_min_mps / float(du))) * du)
    hi = max(lo, hi)
    horizon = hi + dwell
    times = []
    u = lo
    while u <= hi:
        times.append(u)
        u += du
    plans = []
    for u in times:
        ball = [(F(0), *p0), (u, *_pos(states[receiver], u)), (horizon, *_pos(states[receiver], horizon))]
        plans.append({'id': f'u={u}', 'initial_holder': passer_id, 'ball_path': ball,
                      'passes': [{'passer': passer_id, 'receiver': receiver, 'release': F(0), 'receive': u}]})
    worlds = build_worlds(states, roster, team[passer_id], horizon, F(st.shift_pos_m), F(st.shift_vel_mps))
    config = {'horizon': horizon, 'contact_radius': F(st.contact_radius_m),
              'capture_speed_limit': F(st.capture_speed_limit_mps), 'min_dwell': dwell,
              'roster': roster, 'max_pair_checks': len(plans) * len(worlds)}
    return plans, worlds, config, {'target_distance_m': d0, 'horizon_s': float(horizon)}


def build_worlds(states, roster, focal_team, horizon: F, pos: F, vel: F) -> List[Dict[str, object]]:
    worlds = []
    for wid, dx, dy, dvx, dvy in _schedule(pos, vel):
        paths = {}
        for pid, (x, y, vx, vy) in states.items():
            if roster[pid] != focal_team:
                x, y, vx, vy = x + dx, y + dy, vx + dvx, vy + dvy
            paths[pid] = [(F(0), x, y), (horizon, x + vx * horizon, y + vy * horizon)]
        worlds.append({'id': wid, 'complete': True, 'quality_ok': True, 'player_paths': paths})
    return worlds


def classify(per_plan: Dict[str, Tuple[str, str]]) -> Optional[str]:
    es = [e for e, _ in per_plan.values()]
    rs = [r for _, r in per_plan.values()]
    if not per_plan:
        return None
    if 'VALID' in rs:
        return 'robust'
    if 'VALID' in es:
        return 'fragile'
    if all(e == 'INVALID' for e in es):
        return 'closed'
    return None


def _pair(plan, world, config) -> str:
    """One RTON (plan, world) cell, through the public network entry point."""
    out = rton.evaluate_network([plan], [world], {**config, 'max_pair_checks': 1})
    return out['per_plan'][plan['id']]['world_statuses'][world['id']]


def label_option(trk, idx: int, passer_id: str, target: Tuple[str, object], st: RtonSettings,
                 *, exhaustive: bool = False) -> OptionResult:
    """Label one option. The default stops as soon as the label is decided.

    Early stop is label-preserving because RTON evaluates every (plan, world) cell
    independently (sequence.evaluate_network loops evaluate_execution): phase 1 walks
    each plan's worlds until one is not VALID (R fails) and returns robust if a plan
    survives all worlds; phase 2 then looks for any VALID cell (fragile), else every
    cell is INVALID (closed) or some is UNKNOWN (unknown). tests/test_labels.py checks
    equality with ``exhaustive=True`` (one evaluate_network call over all cells).
    """
    plans, worlds, config, meta = build_problem(trk, idx, passer_id, target, st)
    if plans is None:
        return OptionResult(None, meta)
    if exhaustive:
        return _label_exhaustive(plans, worlds, config, meta)
    cells: Dict[Tuple[int, int], str] = {}
    for i, plan in enumerate(plans):
        for k, world in enumerate(worlds):
            cells[i, k] = _pair(plan, world, config)
            if cells[i, k] != 'VALID':
                break
        else:
            return _summary('robust', plans, worlds, cells, meta)
    if 'VALID' not in cells.values():
        for i, plan in enumerate(plans):
            for k, world in enumerate(worlds):
                if (i, k) not in cells:
                    cells[i, k] = _pair(plan, world, config)
                    if cells[i, k] == 'VALID':
                        break
            if 'VALID' in cells.values():
                break
    if 'VALID' in cells.values():
        return _summary('fragile', plans, worlds, cells, meta)
    if all(v == 'INVALID' for v in cells.values()) and len(cells) == len(plans) * len(worlds):
        return _summary('closed', plans, worlds, cells, meta)
    return _summary(None, plans, worlds, cells, meta)


def _summary(label, plans, worlds, cells, meta) -> OptionResult:
    return OptionResult(label, 'labelled' if label else 'unknown_cells', n_plans=len(plans),
                        n_worlds=len(worlds),
                        worlds_feasible=len({k for (_, k), v in cells.items() if v == 'VALID'}),
                        plans_e_valid=len({i for (i, _), v in cells.items() if v == 'VALID'}),
                        plans_r_valid=int(label == 'robust'),
                        horizon_s=meta['horizon_s'], target_distance_m=meta['target_distance_m'],
                        per_plan={'cells_evaluated': len(cells)})


def _label_exhaustive(plans, worlds, config, meta) -> OptionResult:
    out = rton.evaluate_network(plans, worlds, config)
    per_plan = {pid: (row['E_status'], row['R_status']) for pid, row in out['per_plan'].items()}
    feasible = sum(any(row['world_statuses'][w['id']] == 'VALID' for row in out['per_plan'].values())
                   for w in worlds)
    label = classify(per_plan)
    return OptionResult(label, 'labelled' if label else 'unknown_cells', n_plans=len(plans),
                        n_worlds=len(worlds), worlds_feasible=feasible,
                        plans_e_valid=sum(e == 'VALID' for e, _ in per_plan.values()),
                        plans_r_valid=sum(r == 'VALID' for _, r in per_plan.values()),
                        horizon_s=meta['horizon_s'], target_distance_m=meta['target_distance_m'],
                        per_plan=per_plan)


def option_target(row) -> Tuple[str, object]:
    """Pre-registered option definition: receiver for completes, end location for incompletes."""
    if row['outcome'] == 'complete':
        return ('player', row['receiver_id'])
    return ('point', row['end_xy'])


def uniform_target(row) -> Tuple[str, object]:
    """Sensitivity definition: the end location for every pass, whatever the outcome."""
    return ('point', row['end_xy'])
