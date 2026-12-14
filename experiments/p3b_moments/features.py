"""Target-free features at the decision time t*.

``snapshot`` copies the t* row (positions, validity) and a backward-difference velocity
built from rows t* and t* - VEL_LAG_S into a one-row ``Tracking``. Every feature, the RTON
option set included, is computed from that snapshot, so no later row can be read.

Features know the ball carrier and his team (who is on the ball at t*), the attacking
direction (P2, from period-start positions) and the pitch size. They know nothing about the
pass target, the receiver, the end location, the next event or the outcome.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from experiments.p3_pass_robustness.extract import Tracking
from experiments.p3_pass_robustness.paths import REPO_ROOT  # noqa: F401  (src/ on sys.path)
from tempo.analytics.pitch_control import SpatialConfig, compute_team_arrival_surface

VEL_LAG_S = 0.2
VEL_MAX_GAP_S = 0.3
NEAR_M = (5.0, 10.0)

B0_FEATURES = ('carrier_goal_dist_m', 'carrier_x_att_m', 'carrier_speed_mps', 'opp_within_5m', 'opp_within_10m')
PC_FEATURES = ('pc_max', 'pc_n_above_half', 'pc_fwd_max')
RTON_FEATURES = ('n_robust', 'n_fragile', 'n_closed', 'n_robust_fwd')


def backward_velocity(trk, idx: int, lag_s: float = VEL_LAG_S) -> Tuple[np.ndarray, np.ndarray]:
    """(P+1, 2) velocity at row idx from rows idx and idx - lag (same period). Reads no later row."""
    j = max(1, int(round(lag_s / float(np.median(np.diff(trk.t[max(0, idx - 50):idx + 1]))
                                       if idx >= 2 else lag_s))))
    k = idx - j
    n = trk.xy.shape[1]
    if k < 0 or trk.period[k] != trk.period[idx]:
        return np.zeros((n, 2), dtype=np.float64), np.zeros(n, dtype=bool)
    dt = float(trk.t[idx] - trk.t[k])
    ok = trk.valid[idx] & trk.valid[k] & (0 < dt <= VEL_MAX_GAP_S)
    v = np.where(ok[:, None], (trk.xy[idx].astype(float) - trk.xy[k].astype(float)) / (dt if dt > 0 else 1.0), 0.0)
    ok = ok & np.all(np.isfinite(v), axis=1)
    return np.where(ok[:, None], v, 0.0), ok


def snapshot(trk, idx: int) -> Tracking:
    """One-row Tracking holding row idx and its backward velocity. Row 0 of the result is t*."""
    vel, vok = backward_velocity(trk, idx)
    return Tracking(match_id=trk.match_id, provider=trk.provider,
                    xy=np.array(trk.xy[idx:idx + 1], dtype=np.float32, copy=True),
                    valid=np.array(trk.valid[idx:idx + 1], dtype=bool, copy=True),
                    vel=vel[None].astype(np.float32), vel_valid=vok[None].copy(),
                    t=np.array(trk.t[idx:idx + 1], dtype=np.float64, copy=True),
                    period=np.array(trk.period[idx:idx + 1], copy=True),
                    player_ids=trk.player_ids, player_team=trk.player_team, pitch=trk.pitch)


def to_attacking(xy, direction: str, pitch) -> Tuple[float, float]:
    x, y = float(xy[0]), float(xy[1])
    if direction == 'left_to_right':
        return x, y
    if direction == 'right_to_left':
        return pitch[0] - x, pitch[1] - y
    raise ValueError(f'unknown attacking direction {direction!r}')


def teammates(snap: Tracking, carrier_id: str) -> List[str]:
    """Tracked teammates of the carrier at t* (carrier excluded), in roster order."""
    c = snap.column(carrier_id)
    team = snap.player_team[c]
    return [pid for j, pid in enumerate(snap.player_ids)
            if j != c and snap.player_team[j] == team and snap.valid[0, j]
            and np.all(np.isfinite(snap.xy[0, j]))]


def forward_mates(snap: Tracking, carrier_id: str, direction: str) -> List[str]:
    """Teammates strictly ahead of the carrier towards the opponent goal at t*."""
    c = snap.column(carrier_id)
    cx = to_attacking(snap.xy[0, c], direction, snap.pitch)[0]
    return [m for m in teammates(snap, carrier_id)
            if to_attacking(snap.xy[0, snap.column(m)], direction, snap.pitch)[0] > cx]


def carrier_features(snap: Tracking, carrier_id: str, direction: str) -> Dict[str, float]:
    c = snap.column(carrier_id)
    team = snap.player_team[c]
    cx, cy = to_attacking(snap.xy[0, c], direction, snap.pitch)
    L, W = snap.pitch
    speed = float(np.hypot(*snap.vel[0, c])) if snap.vel_valid[0, c] else 0.0
    opp = [j for j in range(len(snap.player_ids)) if snap.player_team[j] != team and snap.valid[0, j]]
    d = (np.linalg.norm(snap.xy[0, opp].astype(float) - snap.xy[0, c].astype(float), axis=1)
         if opp else np.zeros(0))
    return {'carrier_goal_dist_m': math.hypot(L - cx, W / 2 - cy), 'carrier_x_att_m': cx,
            'carrier_speed_mps': speed,
            'opp_within_5m': float((d <= NEAR_M[0]).sum()), 'opp_within_10m': float((d <= NEAR_M[1]).sum())}


def pitch_control_at(snap: Tracking, team: str, points: np.ndarray) -> Optional[np.ndarray]:
    """Attacking-team control probability at each point (fastest-arrival logistic, src/tempo)."""
    cfg = SpatialConfig(pitch_length_m=snap.pitch[0], pitch_width_m=snap.pitch[1])
    teams = np.asarray(snap.player_team)
    pos, ok = snap.xy[0, :-1].astype(float), snap.valid[0, :-1]
    vel, vok = snap.vel[0, :-1].astype(float), snap.vel_valid[0, :-1]
    grid = np.asarray(points, dtype=float).reshape(1, -1, 2)
    arrival = []
    for side in (teams == team, teams != team):
        res = compute_team_arrival_surface(grid, pos[side], vel[side], cfg,
                                           xy_valid_mask=ok[side], vel_valid_mask=vok[side])
        if not res.available:
            return None
        arrival.append(np.asarray(res.min_arrival_sec[0], dtype=float))
    logit = np.clip((arrival[1] - arrival[0]) / cfg.time_scale_sec, -60.0, 60.0)
    return 1.0 / (1.0 + np.exp(-logit))


def pitch_control_features(snap: Tracking, carrier_id: str, direction: str) -> Optional[Dict[str, float]]:
    mates = teammates(snap, carrier_id)
    if not mates:
        return None
    team = snap.player_team[snap.column(carrier_id)]
    pts = np.array([snap.xy[0, snap.column(m)] for m in mates], dtype=float)
    p = pitch_control_at(snap, team, pts)
    if p is None:
        return None
    fwd = set(forward_mates(snap, carrier_id, direction))
    pf = [float(pi) for m, pi in zip(mates, p) if m in fwd]
    return {'pc_max': float(p.max()), 'pc_n_above_half': float((p > 0.5).sum()),
            'pc_fwd_max': max(pf) if pf else 0.0}


def option_counts(labels: Dict[str, Optional[str]], fwd: List[str]) -> Dict[str, float]:
    """RTON option-set counts from per-teammate labels (None = unlabelled, not counted)."""
    vals = list(labels.values())
    return {'n_robust': float(vals.count('robust')), 'n_fragile': float(vals.count('fragile')),
            'n_closed': float(vals.count('closed')),
            'n_robust_fwd': float(sum(labels.get(m) == 'robust' for m in fwd))}
