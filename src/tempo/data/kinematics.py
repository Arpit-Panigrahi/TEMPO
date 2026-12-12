"""
Leakage-Safe Kinematics Engine (Phase 02).

Cleanly separates:
1. FeatureMode.PAST_ONLY_CAUSAL:
   Strictly past-only velocity/acceleration at frame index `t` using ONLY frames <= `t`
   within the same period, respecting true timestamps and gap boundaries (never peeking
   across `t + 1`, never interpolating missing stretches, never crossing periods).
2. FeatureMode.RETROSPECTIVE_CENTERED:
   Descriptive contiguous-segment Savitzky-Golay / symmetric gradient smoothing cleanly
   labeled as retrospective (non-causal).
3. FeatureMode.NONE:
   Leaves velocities/accelerations explicitly uncomputed (`vel_valid=False`, `NaN`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple
import numpy as np
from scipy.signal import savgol_filter

from tempo.data.world_state import FeatureMode


@dataclass(frozen=True)
class KinematicsConfig:
    mode: FeatureMode = FeatureMode.PAST_ONLY_CAUSAL
    max_speed_mps: Optional[float] = 11.5
    max_gap_sec: float = 0.25
    min_dt_sec: float = 1e-4
    causal_window_frames: int = 1  # 1 = backward difference (p[t]-p[t-1])/dt; >1 = trailing causal OLS
    retrospective_window_length: int = 7


def _clip_speed_vec(vx: float, vy: float, max_speed: Optional[float]) -> Tuple[float, float]:
    if max_speed is None:
        return vx, vy
    speed = float(np.hypot(vx, vy))
    if speed > max_speed and speed > 1e-12:
        scale = max_speed / speed
        return vx * scale, vy * scale
    return vx, vy


def _clip_speed_array(vels: np.ndarray, valid_mask: np.ndarray, max_speed: Optional[float]) -> np.ndarray:
    if max_speed is None or vels.size == 0:
        return vels
    out = vels.copy()
    valid_pts = out[valid_mask]
    if len(valid_pts) == 0:
        return out
    speeds = np.linalg.norm(valid_pts, axis=-1, keepdims=True)
    safe = np.maximum(speeds, 1e-12)
    scale = np.where(speeds > max_speed, max_speed / safe, 1.0)
    out[valid_mask] = valid_pts * scale
    return out


def compute_past_only_kinematics(
    coords_m: np.ndarray,
    xy_valid: np.ndarray,
    periods: np.ndarray,
    timestamps_sec: np.ndarray,
    config: KinematicsConfig = KinematicsConfig(mode=FeatureMode.PAST_ONLY_CAUSAL),
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Computes strictly past-only causal velocity (m/s) and acceleration (m/s^2).
    Output at frame `t` depends strictly on indices <= `t`.

    Validity rules:
    - Requires valid current frame `xy_valid[t]` and at least one prior contiguous
      valid observation within the same period with `min_dt_sec <= dt <= max_gap_sec`.
    - First frame of dataset/period, missing/invalid XY, duplicate/zero dt, or time gaps
      strictly yield `vel_valid[t] = False` (values remain `np.nan`).
    """
    arr = np.asarray(coords_m, dtype=float)
    val_mask = np.asarray(xy_valid, dtype=bool)
    per = np.asarray(periods, dtype=np.int64)
    ts = np.asarray(timestamps_sec, dtype=float)

    was_2d = arr.ndim == 2
    if was_2d:
        arr = arr[:, np.newaxis, :]
        val_mask = val_mask[:, np.newaxis]

    T, N, _ = arr.shape
    vels = np.full((T, N, 2), np.nan, dtype=float)
    vel_valid = np.zeros((T, N), dtype=bool)
    accels = np.full((T, N, 2), np.nan, dtype=float)
    accel_valid = np.zeros((T, N), dtype=bool)

    if T <= 1 or N == 0:
        if was_2d:
            return vels[:, 0, :], vel_valid[:, 0], accels[:, 0, :], accel_valid[:, 0]
        return vels, vel_valid, accels, accel_valid

    max_w = max(1, int(config.causal_window_frames))

    for p_idx in range(N):
        run_start: Optional[int] = None
        for t in range(T):
            curr_valid = (
                bool(val_mask[t, p_idx])
                and np.isfinite(arr[t, p_idx, 0])
                and np.isfinite(arr[t, p_idx, 1])
                and np.isfinite(ts[t])
            )
            if not curr_valid:
                run_start = None
                continue

            if run_start is None or t == 0 or per[t] != per[t - 1]:
                run_start = t
                continue

            dt_prev = float(ts[t] - ts[t - 1])
            if not (config.min_dt_sec <= dt_prev <= config.max_gap_sec):
                # Time gap, period boundary, or collapsed/duplicate timestamp restarts causal run
                run_start = t
                continue

            # Contiguous valid causal run [run_start .. t] of length >= 2
            hist_start = max(run_start, t - max_w)
            seg_len = t - hist_start + 1

            if max_w == 1 or seg_len == 2:
                vx = float(arr[t, p_idx, 0] - arr[t - 1, p_idx, 0]) / dt_prev
                vy = float(arr[t, p_idx, 1] - arr[t - 1, p_idx, 1]) / dt_prev
            else:
                # Trailing OLS slope using ONLY timestamps and coordinates in [hist_start .. t]
                t_win = ts[hist_start : t + 1] - ts[t]
                t_mean = float(np.mean(t_win))
                dt_cent = t_win - t_mean
                denom = float(np.dot(dt_cent, dt_cent))
                if denom <= 1e-12:
                    run_start = t
                    continue
                x_win = arr[hist_start : t + 1, p_idx, 0]
                y_win = arr[hist_start : t + 1, p_idx, 1]
                vx = float(np.dot(dt_cent, x_win - float(np.mean(x_win))) / denom)
                vy = float(np.dot(dt_cent, y_win - float(np.mean(y_win))) / denom)

            vx, vy = _clip_speed_vec(vx, vy, config.max_speed_mps)
            vels[t, p_idx, 0] = vx
            vels[t, p_idx, 1] = vy
            vel_valid[t, p_idx] = True

            # Causal acceleration requires valid consecutive velocity step
            if bool(vel_valid[t - 1, p_idx]) and np.isfinite(vels[t - 1, p_idx, 0]):
                ax = float(vx - vels[t - 1, p_idx, 0]) / dt_prev
                ay = float(vy - vels[t - 1, p_idx, 1]) / dt_prev
                if np.isfinite(ax) and np.isfinite(ay):
                    accels[t, p_idx, 0] = ax
                    accels[t, p_idx, 1] = ay
                    accel_valid[t, p_idx] = True

    if was_2d:
        return vels[:, 0, :], vel_valid[:, 0], accels[:, 0, :], accel_valid[:, 0]
    return vels, vel_valid, accels, accel_valid


def compute_retrospective_kinematics(
    coords_m: np.ndarray,
    xy_valid: np.ndarray,
    periods: np.ndarray,
    timestamps_sec: np.ndarray,
    config: KinematicsConfig = KinematicsConfig(mode=FeatureMode.RETROSPECTIVE_CENTERED),
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Descriptive retrospective smoothing within contiguous, gap-free, same-period runs.
    Uses centered Savitzky-Golay (window=7, polyorder=2) for runs >= 7 frames, and
    np.gradient for runs of length 2..6 (respecting run-local median dt).
    Explicitly non-causal (depends on future frames inside each observed run).
    """
    arr = np.asarray(coords_m, dtype=float)
    val_mask = np.asarray(xy_valid, dtype=bool)
    per = np.asarray(periods, dtype=np.int64)
    ts = np.asarray(timestamps_sec, dtype=float)

    was_2d = arr.ndim == 2
    if was_2d:
        arr = arr[:, np.newaxis, :]
        val_mask = val_mask[:, np.newaxis]

    T, N, _ = arr.shape
    vels = np.full((T, N, 2), np.nan, dtype=float)
    vel_valid = np.zeros((T, N), dtype=bool)
    accels = np.full((T, N, 2), np.nan, dtype=float)
    accel_valid = np.zeros((T, N), dtype=bool)

    if T <= 1 or N == 0:
        if was_2d:
            return vels[:, 0, :], vel_valid[:, 0], accels[:, 0, :], accel_valid[:, 0]
        return vels, vel_valid, accels, accel_valid

    win = max(3, int(config.retrospective_window_length))
    if win % 2 == 0:
        win += 1

    for p_idx in range(N):
        # Partition into contiguous same-period, valid-XY, gap-free runs [start, end)
        run_start: Optional[int] = None
        runs: list[tuple[int, int]] = []
        for t in range(T):
            curr_ok = (
                bool(val_mask[t, p_idx])
                and np.isfinite(arr[t, p_idx, 0])
                and np.isfinite(arr[t, p_idx, 1])
                and np.isfinite(ts[t])
            )
            if not curr_ok:
                if run_start is not None and t - run_start >= 2:
                    runs.append((run_start, t))
                run_start = None
                continue

            if run_start is None:
                run_start = t
                continue

            dt_prev = float(ts[t] - ts[t - 1])
            if per[t] != per[t - 1] or not (config.min_dt_sec <= dt_prev <= config.max_gap_sec):
                if t - run_start >= 2:
                    runs.append((run_start, t))
                run_start = t

        if run_start is not None and T - run_start >= 2:
            runs.append((run_start, T))

        for start, end in runs:
            seg = arr[start:end, p_idx, :]
            seg_ts = ts[start:end]
            dts = np.diff(seg_ts)
            med_dt = float(np.median(dts)) if len(dts) > 0 else 0.04
            uniform_enough = np.all(np.abs(dts - med_dt) <= 0.1 * max(med_dt, 1e-6))

            if len(seg) >= win and uniform_enough:
                vx = savgol_filter(seg[:, 0], window_length=win, polyorder=2, deriv=1, delta=med_dt)
                vy = savgol_filter(seg[:, 1], window_length=win, polyorder=2, deriv=1, delta=med_dt)
                seg_vel = np.column_stack([vx, vy])
            else:
                vx = np.gradient(seg[:, 0], seg_ts)
                vy = np.gradient(seg[:, 1], seg_ts)
                seg_vel = np.column_stack([vx, vy])

            vels[start:end, p_idx, :] = seg_vel
            vel_valid[start:end, p_idx] = True

            # Compute segment acceleration from timestamps cleanly
            if len(seg) >= 2:
                ax = np.gradient(seg_vel[:, 0], seg_ts)
                ay = np.gradient(seg_vel[:, 1], seg_ts)
                accels[start:end, p_idx, :] = np.column_stack([ax, ay])
                accel_valid[start:end, p_idx] = np.isfinite(ax) & np.isfinite(ay)

    vels = _clip_speed_array(vels, vel_valid, config.max_speed_mps)
    if was_2d:
        return vels[:, 0, :], vel_valid[:, 0], accels[:, 0, :], accel_valid[:, 0]
    return vels, vel_valid, accels, accel_valid


def compute_kinematics(
    coords_m: np.ndarray,
    xy_valid: np.ndarray,
    periods: np.ndarray,
    timestamps_sec: np.ndarray,
    config: Optional[KinematicsConfig] = None,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Dispatches cleanly by explicit FeatureMode."""
    cfg = config or KinematicsConfig()
    if cfg.mode == FeatureMode.NONE:
        arr = np.asarray(coords_m, dtype=float)
        shape_scalar = arr.shape[:-1]
        return (
            np.full(arr.shape, np.nan, dtype=float),
            np.zeros(shape_scalar, dtype=bool),
            np.full(arr.shape, np.nan, dtype=float),
            np.zeros(shape_scalar, dtype=bool),
        )
    if cfg.mode == FeatureMode.PAST_ONLY_CAUSAL:
        return compute_past_only_kinematics(coords_m, xy_valid, periods, timestamps_sec, cfg)
    if cfg.mode == FeatureMode.RETROSPECTIVE_CENTERED:
        return compute_retrospective_kinematics(coords_m, xy_valid, periods, timestamps_sec, cfg)
    raise ValueError(f"Unsupported FeatureMode: {cfg.mode}")


def fill_neutral_velocities(
    vels_mps: np.ndarray,
    vel_valid: np.ndarray,
    fallback: float = 0.0,
) -> Tuple[np.ndarray, int]:
    """
    Explicit boundary helper converting invalid/missing velocity entries into a finite
    fallback array for downstream legacy spatial engines without altering `vel_valid`.
    Returns `(finite_array, num_fallback_entries)`.
    """
    v_arr = np.asarray(vels_mps, dtype=float)
    mask = np.asarray(vel_valid, dtype=bool)
    ok = mask & np.isfinite(v_arr[..., 0]) & np.isfinite(v_arr[..., 1])
    fallback_count = int(np.sum(~ok))
    out = np.where(ok[..., np.newaxis], v_arr, float(fallback))
    return out, fallback_count
