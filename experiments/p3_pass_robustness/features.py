"""Baseline features: geometry (B0) and pitch control at the target (B1).

Pitch control is the existing fastest-arrival logistic model in
``src/tempo/analytics/pitch_control.py`` (Spearman-inspired reaction/speed
kinematics), used read-only through its public functions. Every input comes
from the release row: positions and backward-difference velocities.
"""
from __future__ import annotations

import math
from typing import Optional, Tuple

import numpy as np

from .paths import REPO_ROOT  # noqa: F401  (puts src/ on sys.path)
from tempo.analytics.pitch_control import SpatialConfig, compute_team_arrival_surface

PPCF_CLIP = 1e-3


def to_attacking(xy, direction: str, pitch) -> Tuple[float, float]:
    """Rotate so the passer's team attacks left to right (as v2 transform_direction)."""
    x, y = float(xy[0]), float(xy[1])
    if direction == 'left_to_right':
        return x, y
    if direction == 'right_to_left':
        return pitch[0] - x, pitch[1] - y
    raise ValueError(f'unknown attacking direction {direction!r}')


def geometry(start_att, end_att) -> Tuple[float, float, float]:
    """(distance m, |angle| rad from straight forward, forward progress m)."""
    dx, dy = end_att[0] - start_att[0], end_att[1] - start_att[1]
    return math.hypot(dx, dy), abs(math.atan2(dy, dx)), dx


def start_point(trk, idx: int, passer_col: int) -> Optional[Tuple[float, float]]:
    """Tracked ball at the release row, else the passer's position there."""
    if trk.valid[idx, -1] and np.all(np.isfinite(trk.xy[idx, -1])):
        return tuple(float(v) for v in trk.xy[idx, -1])
    if trk.valid[idx, passer_col]:
        return tuple(float(v) for v in trk.xy[idx, passer_col])
    return None


def ppcf_attack(trk, idx: int, team: str, point) -> Optional[float]:
    """Attacking-team pitch control at ``point`` from the release row only."""
    cfg = SpatialConfig(pitch_length_m=trk.pitch[0], pitch_width_m=trk.pitch[1])
    cols = np.arange(len(trk.player_ids))
    teams = np.asarray(trk.player_team)
    pos, ok = trk.xy[idx, :-1].astype(float), trk.valid[idx, :-1]
    vel, vok = trk.vel[idx, :-1].astype(float), trk.vel_valid[idx, :-1]
    grid = np.asarray(point, dtype=float).reshape(1, 1, 2)
    surfaces = []
    for side in (teams == team, teams != team):
        sel = cols[side]
        res = compute_team_arrival_surface(grid, pos[sel], vel[sel], cfg,
                                           xy_valid_mask=ok[sel], vel_valid_mask=vok[sel])
        if not res.available:
            return None
        surfaces.append(float(res.min_arrival_sec[0, 0]))
    t_att, t_def = surfaces
    # Same logistic as PitchControlEngine.evaluate_pitch_control.
    logit = float(np.clip((t_def - t_att) / cfg.time_scale_sec, -60.0, 60.0))
    return 1.0 / (1.0 + math.exp(-logit))


def ppcf_logit(p: float) -> float:
    p = min(max(p, PPCF_CLIP), 1.0 - PPCF_CLIP)
    return math.log(p / (1.0 - p))
