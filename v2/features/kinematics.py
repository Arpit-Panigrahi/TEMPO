"""Unclipped consecutive backward difference; no future or gap filling."""
import numpy as np


def backward_velocity(xy, valid, periods, times, max_gap_s=.25):
    if not np.isfinite(max_gap_s) or max_gap_s <= 0:
        raise ValueError('max_gap_s must be positive finite')
    velocity = np.full_like(xy, np.nan, dtype=float)
    mask = np.zeros_like(valid, dtype=bool)
    dt = np.diff(times)
    eligible = (np.diff(periods) == 0) & (dt > 0) & (dt <= max_gap_s)
    mask[1:] = valid[1:] & valid[:-1] & eligible[:, None]
    delta = xy[1:] - xy[:-1]
    np.divide(delta, dt[:, None, None], out=velocity[1:], where=mask[1:, :, None])
    return velocity, mask
