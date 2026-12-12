"""Versioned prefix-only synthetic kinematics quality diagnostics (RTON-toy.1).

Design boundaries:
- Strictly prefix-only (causal): frame ``t`` depends only on frames ``<= t`` within
  the same period and contiguous gap-free causal segment. Future samples never
  influence earlier outputs, and previously emitted outputs are never modified.
- Diagnostic only: operates in floating-point tracking space, does NOT convert
  float diagnostics into exact ``fractions.Fraction`` geometry certificates, and
  never imports ``v3.rton.engine`` or sibling packages.
- Componentwise causal trailing Theil-Sen + median intercept is equivariant under
  axis reflection and axis swap, and is NOT rotation-equivariant in general.
- The 15.0 m/s diagnostic gross-step gate is a synthetic discontinuity check, not
  a biomechanical guarantee; flagged steps are never silently clipped/inflated.
- Missing/corrupt observations are never zero-filled and opponents are never
  silently dropped to certify a world clear.
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from statistics import median
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

QUALITY_API_VERSION = "rton.kinematics.quality.v1"

REASON_OK = "OK"
REASON_INITIAL_FRAME = "INITIAL_FRAME"
REASON_MISSING_POSITION = "MISSING_POSITION"
REASON_INVALID_TIMESTAMP = "INVALID_TIMESTAMP"
REASON_NON_CHRONOLOGICAL_TIMESTAMP = "NON_CHRONOLOGICAL_TIMESTAMP"
REASON_PERIOD_BOUNDARY = "PERIOD_BOUNDARY"
REASON_PERIOD_REGRESSION = "PERIOD_REGRESSION"
REASON_TIME_GAP = "TIME_GAP"
REASON_DT_BELOW_MIN = "DT_BELOW_MIN"
REASON_GROSS_STEP_ABSTENTION = "GROSS_STEP_ABSTENTION"
REASON_POST_SPIKE_ABSTENTION = "POST_SPIKE_ABSTENTION"
REASON_ESTIMATED_SPEED_EXCEEDS_GATE = "ESTIMATED_SPEED_EXCEEDS_GATE"
REASON_INSUFFICIENT_WINDOW_SAMPLES = "INSUFFICIENT_WINDOW_SAMPLES"
REASON_IDENTITY_RESET_WARMUP = "IDENTITY_RESET_WARMUP"
REASON_MISSING_ROSTER = "MISSING_ROSTER"
REASON_INVALID_ROSTER = "INVALID_ROSTER"
REASON_UNKNOWN_PLAYER = "UNKNOWN_PLAYER"
REASON_MISSING_PLAYER_OBSERVATION = "MISSING_PLAYER_OBSERVATION"
REASON_PLAYER_INELIGIBLE = "PLAYER_INELIGIBLE"
REASON_TIMESTAMP_ALIGNMENT_MISMATCH = "TIMESTAMP_ALIGNMENT_MISMATCH"

_WINDOW_EPS = 1e-12
_COMPLETENESS_FAILURE_REASONS = (
    REASON_INVALID_TIMESTAMP,
    REASON_NON_CHRONOLOGICAL_TIMESTAMP,
    REASON_PERIOD_REGRESSION,
    REASON_DT_BELOW_MIN,
    REASON_TIME_GAP,
)


def _require_finite_positive_float(value: Any, name: str) -> float:
    """Validate a strictly positive finite non-bool numeric config field."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, Fraction, numbers.Real)):
        raise ValueError(f"{name} must be a finite numeric value, got {type(value).__name__}")
    try:
        f = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be finite and > 0, got {value!r}") from exc
    if not math.isfinite(f) or f <= 0.0:
        raise ValueError(f"{name} must be finite and > 0, got {value!r}")
    return f


def _require_int_at_least(value: Any, minimum: int, name: str) -> int:
    """Validate an integer config field (excluding bool)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int >= {minimum}, got {value!r}")
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}, got {value!r}")
    return value


def _coerce_exact_real(value: Any) -> Optional[Fraction]:
    """Convert finite non-bool numeric value to exact Fraction without float rounding."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Fraction):
        try:
            f = float(value)
        except OverflowError:
            return None
        return value if math.isfinite(f) else None
    if isinstance(value, int):
        try:
            f = float(value)
        except OverflowError:
            return None
        return Fraction(value) if math.isfinite(f) else None
    if isinstance(value, float):
        return Fraction(value) if math.isfinite(value) else None
    if isinstance(value, Decimal):
        if not value.is_finite():
            return None
        if value == 0:
            return Fraction(0)
        adj = value.adjusted()
        if adj > 308:
            try:
                f = float(value)
            except (TypeError, ValueError, OverflowError):
                return None
            if not math.isfinite(f):
                return None
        if adj < -10000:
            return Fraction(1, 10**10001) if value > 0 else -Fraction(1, 10**10001)
        return Fraction(value)
    if isinstance(value, numbers.Rational):
        q = Fraction(int(value.numerator), int(value.denominator))
        try:
            f = float(q)
        except OverflowError:
            return None
        return q if math.isfinite(f) else None
    if isinstance(value, numbers.Real):
        try:
            f = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return Fraction(f) if math.isfinite(f) else None
    return None


def _coerce_finite_float(value: Any) -> Optional[float]:
    """Convert non-bool finite numeric value to float, else return None."""
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (int, float, Decimal, Fraction, numbers.Real)):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return f if math.isfinite(f) else None


def _coerce_period(value: Any) -> Optional[int]:
    """Convert non-bool int period value, else return None."""
    if value is None or isinstance(value, bool) or not isinstance(value, int):
        return None
    return int(value)


@dataclass(frozen=True)
class QualityConfig:
    """Configuration for prefix-only synthetic kinematics quality diagnostics."""

    window_sec: float = 0.28
    nominal_samples: int = 8
    min_samples: int = 5
    max_gap_sec: float = 0.25
    min_dt_sec: float = 1e-6
    gross_step_speed_mps: float = 15.0
    max_window_samples: Optional[int] = 64

    def __post_init__(self) -> None:
        object.__setattr__(self, "window_sec", _require_finite_positive_float(self.window_sec, "window_sec"))
        object.__setattr__(self, "max_gap_sec", _require_finite_positive_float(self.max_gap_sec, "max_gap_sec"))
        object.__setattr__(self, "min_dt_sec", _require_finite_positive_float(self.min_dt_sec, "min_dt_sec"))
        object.__setattr__(
            self,
            "gross_step_speed_mps",
            _require_finite_positive_float(self.gross_step_speed_mps, "gross_step_speed_mps"),
        )
        min_s = _require_int_at_least(self.min_samples, 2, "min_samples")
        nom_s = _require_int_at_least(self.nominal_samples, min_s, "nominal_samples")
        object.__setattr__(self, "min_samples", min_s)
        object.__setattr__(self, "nominal_samples", nom_s)
        if self.max_window_samples is not None:
            max_w = _require_int_at_least(self.max_window_samples, min_s, "max_window_samples")
            object.__setattr__(self, "max_window_samples", max_w)


@dataclass(frozen=True)
class PositionSample:
    """Immutable raw tracking observation for a single player at one timestamp."""

    timestamp_sec: Any
    x: Any = None
    y: Any = None
    period: Any = 1
    xy_valid: Optional[bool] = None


@dataclass(frozen=True)
class RawObservation:
    """Preserved raw input observation (never zero-filled or smoothed)."""

    valid: bool
    x: Optional[float]
    y: Optional[float]
    timestamp_sec: Optional[float]
    period: Optional[int]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "x": self.x,
            "y": self.y,
            "timestamp_sec": self.timestamp_sec,
            "period": self.period,
        }


@dataclass(frozen=True)
class BackwardDiffDiagnostic:
    """One-step causal backward finite-difference comparator."""

    valid: bool
    vx_mps: Optional[float]
    vy_mps: Optional[float]
    speed_mps: Optional[float]
    dt_sec: Optional[float]
    gross_step_flagged: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "vx_mps": self.vx_mps,
            "vy_mps": self.vy_mps,
            "speed_mps": self.speed_mps,
            "dt_sec": self.dt_sec,
            "gross_step_flagged": self.gross_step_flagged,
        }


@dataclass(frozen=True)
class TheilSenDiagnostic:
    """Causal trailing componentwise Theil-Sen + median intercept diagnostic."""

    valid: bool
    vx_mps: Optional[float]
    vy_mps: Optional[float]
    speed_mps: Optional[float]
    x_m: Optional[float]
    y_m: Optional[float]
    sample_count: int
    window_span_sec: Optional[float]
    rotation_equivariant: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "vx_mps": self.vx_mps,
            "vy_mps": self.vy_mps,
            "speed_mps": self.speed_mps,
            "x_m": self.x_m,
            "y_m": self.y_m,
            "sample_count": self.sample_count,
            "window_span_sec": self.window_span_sec,
            "rotation_equivariant": self.rotation_equivariant,
        }


@dataclass(frozen=True)
class PlayerFrameQuality:
    """Immutable per-player per-frame causal diagnostic output."""

    api_version: str
    player_id: str
    frame_index: int
    raw: RawObservation
    eligible: bool
    identity_reset: bool
    spike_excluded_prior: bool
    primary_reason: str
    reason_codes: Tuple[str, ...]
    backward_diff: BackwardDiffDiagnostic
    theil_sen: TheilSenDiagnostic
    diagnostic_only: bool = True
    certified_trajectory: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "api_version": self.api_version,
            "player_id": self.player_id,
            "frame_index": self.frame_index,
            "raw": self.raw.to_dict(),
            "eligible": self.eligible,
            "identity_reset": self.identity_reset,
            "spike_excluded_prior": self.spike_excluded_prior,
            "primary_reason": self.primary_reason,
            "reason_codes": list(self.reason_codes),
            "backward_diff": self.backward_diff.to_dict(),
            "theil_sen": self.theil_sen.to_dict(),
            "diagnostic_only": self.diagnostic_only,
            "certified_trajectory": self.certified_trajectory,
        }


@dataclass(frozen=True)
class _CleanPoint:
    t: float
    x: float
    y: float
    period: int


@dataclass(frozen=True)
class _PendingJumpState:
    pre_spike_buffer: Tuple[_CleanPoint, ...]
    pre_spike_anchor: _CleanPoint
    jump_point: _CleanPoint


_EMPTY_BACKWARD_DIFF = BackwardDiffDiagnostic(
    valid=False,
    vx_mps=None,
    vy_mps=None,
    speed_mps=None,
    dt_sec=None,
    gross_step_flagged=False,
)

_EMPTY_THEIL_SEN = TheilSenDiagnostic(
    valid=False,
    vx_mps=None,
    vy_mps=None,
    speed_mps=None,
    x_m=None,
    y_m=None,
    sample_count=0,
    window_span_sec=None,
    rotation_equivariant=False,
)


def _unpack_sample(sample: Union[PositionSample, Mapping[str, Any]]) -> Tuple[Any, Any, Any, Any, Optional[bool]]:
    """Extract raw fields from PositionSample or Mapping without mutating input."""
    if isinstance(sample, PositionSample):
        xy_flag = sample.xy_valid
        if xy_flag is not None and not isinstance(xy_flag, bool):
            xy_flag = False
        return sample.timestamp_sec, sample.x, sample.y, sample.period, xy_flag
    if isinstance(sample, Mapping):
        has_ts = "timestamp_sec" in sample
        has_t = "t" in sample
        if has_ts and has_t:
            raw_ts = sample["timestamp_sec"]
            raw_t = sample["t"]
            if isinstance(raw_ts, Decimal) and isinstance(raw_t, Decimal):
                t_raw = raw_ts if (raw_ts.is_finite() and raw_t.is_finite() and raw_ts == raw_t) else None
            else:
                q_ts = _coerce_exact_real(raw_ts)
                q_t = _coerce_exact_real(raw_t)
                t_raw = raw_ts if (q_ts is not None and q_t is not None and q_ts == q_t) else None
        elif has_ts:
            t_raw = sample["timestamp_sec"]
        elif has_t:
            t_raw = sample["t"]
        else:
            t_raw = None
        xy_flag = sample.get("xy_valid", None)
        if xy_flag is not None and not isinstance(xy_flag, bool):
            # Strict bool check: fail closed rather than coercing strings like "false" to True.
            xy_flag = False
        return t_raw, sample.get("x", None), sample.get("y", None), sample.get("period", 1), xy_flag
    raise TypeError(f"Expected PositionSample or Mapping, got {type(sample).__name__}")


def _slice_trailing_window(points: Sequence[_CleanPoint], current_t: float, config: QualityConfig) -> List[_CleanPoint]:
    """Select causal trailing window within ``config.window_sec`` and optional sample cap."""
    selected = [pt for pt in points if (current_t - pt.t) <= config.window_sec + _WINDOW_EPS]
    if config.max_window_samples is not None and len(selected) > config.max_window_samples:
        selected = selected[-config.max_window_samples :]
    return selected


def _compute_theil_sen(window: Sequence[_CleanPoint], current_t: float, config: QualityConfig) -> TheilSenDiagnostic:
    """Compute componentwise causal trailing Theil-Sen velocity and median intercept."""
    n = len(window)
    if n < config.min_samples:
        return TheilSenDiagnostic(
            valid=False,
            vx_mps=None,
            vy_mps=None,
            speed_mps=None,
            x_m=None,
            y_m=None,
            sample_count=n,
            window_span_sec=(current_t - window[0].t) if n >= 2 else None,
            rotation_equivariant=False,
        )

    slopes_x: List[float] = []
    slopes_y: List[float] = []
    for i in range(n - 1):
        pi = window[i]
        for j in range(i + 1, n):
            pj = window[j]
            dt = pj.t - pi.t
            if dt <= 0.0:
                return _EMPTY_THEIL_SEN
            slopes_x.append((pj.x - pi.x) / dt)
            slopes_y.append((pj.y - pi.y) / dt)

    vx = float(median(slopes_x))
    vy = float(median(slopes_y))
    # Median intercept anchored at current_t to minimize float cancellation.
    x_hat = float(median([pt.x + vx * (current_t - pt.t) for pt in window]))
    y_hat = float(median([pt.y + vy * (current_t - pt.t) for pt in window]))
    speed = float(math.hypot(vx, vy))
    if not (math.isfinite(vx) and math.isfinite(vy) and math.isfinite(x_hat) and math.isfinite(y_hat)):
        return _EMPTY_THEIL_SEN

    return TheilSenDiagnostic(
        valid=True,
        vx_mps=vx,
        vy_mps=vy,
        speed_mps=speed,
        x_m=x_hat,
        y_m=y_hat,
        sample_count=n,
        window_span_sec=float(current_t - window[0].t),
        rotation_equivariant=False,
    )


def _compute_backward_diff(
    prev_pt: Optional[_CleanPoint],
    curr_pt: _CleanPoint,
    config: QualityConfig,
) -> BackwardDiffDiagnostic:
    """Compute one-step causal backward difference comparator if contiguous."""
    if prev_pt is None or prev_pt.period != curr_pt.period:
        return _EMPTY_BACKWARD_DIFF
    dt = curr_pt.t - prev_pt.t
    if dt < config.min_dt_sec or dt > config.max_gap_sec:
        return _EMPTY_BACKWARD_DIFF
    vx = (curr_pt.x - prev_pt.x) / dt
    vy = (curr_pt.y - prev_pt.y) / dt
    speed = float(math.hypot(vx, vy))
    if not math.isfinite(speed):
        return _EMPTY_BACKWARD_DIFF
    return BackwardDiffDiagnostic(
        valid=True,
        vx_mps=float(vx),
        vy_mps=float(vy),
        speed_mps=speed,
        dt_sec=float(dt),
        gross_step_flagged=speed > config.gross_step_speed_mps,
    )


class PrefixKinematicsQualityTracker:
    """Strictly causal streaming tracker for a single player's tracking quality."""

    def __init__(self, player_id: str, config: QualityConfig = QualityConfig()) -> None:
        if not isinstance(player_id, str) or not player_id:
            raise ValueError("player_id must be a non-empty string")
        self._player_id = player_id
        self._config = config
        self._frame_index = 0
        self._last_period: Optional[int] = None
        self._last_t: Optional[float] = None
        self._prev_valid_point: Optional[_CleanPoint] = None
        self._clean_buffer: List[_CleanPoint] = []
        self._pending_jump: Optional[_PendingJumpState] = None

    def _emit_ineligible(
        self,
        *,
        raw: RawObservation,
        reasons: Tuple[str, ...],
        backward_diff: BackwardDiffDiagnostic = _EMPTY_BACKWARD_DIFF,
        theil_sen: TheilSenDiagnostic = _EMPTY_THEIL_SEN,
        identity_reset: bool = False,
        spike_excluded_prior: bool = False,
    ) -> PlayerFrameQuality:
        idx = self._frame_index
        self._frame_index += 1
        return PlayerFrameQuality(
            api_version=QUALITY_API_VERSION,
            player_id=self._player_id,
            frame_index=idx,
            raw=raw,
            eligible=False,
            identity_reset=identity_reset,
            spike_excluded_prior=spike_excluded_prior,
            primary_reason=reasons[0],
            reason_codes=reasons,
            backward_diff=backward_diff,
            theil_sen=theil_sen,
        )

    def _reset_segment(self) -> None:
        self._clean_buffer = []
        self._pending_jump = None

    def step(self, sample: Union[PositionSample, Mapping[str, Any]]) -> PlayerFrameQuality:
        """Consume one frame causally and return its immutable quality assessment."""
        t_raw, x_raw, y_raw, p_raw, xy_flag = _unpack_sample(sample)
        t_val = _coerce_finite_float(t_raw)
        p_val = _coerce_period(p_raw)
        x_val = _coerce_finite_float(x_raw)
        y_val = _coerce_finite_float(y_raw)

        if t_val is None or p_val is None:
            raw = RawObservation(valid=False, x=None, y=None, timestamp_sec=t_val, period=p_val)
            self._prev_valid_point = None
            self._reset_segment()
            return self._emit_ineligible(raw=raw, reasons=(REASON_INVALID_TIMESTAMP,))

        # Chronological checks use last seen valid timestamp/period without peeking ahead.
        period_regression = self._last_period is not None and p_val < self._last_period
        period_boundary = self._last_period is not None and p_val != self._last_period
        non_chronological = (
            self._last_period is not None
            and p_val == self._last_period
            and self._last_t is not None
            and t_val <= self._last_t
        )

        raw_pos_ok = (xy_flag is not False) and (x_val is not None) and (y_val is not None)
        raw = RawObservation(
            valid=raw_pos_ok,
            x=x_val if raw_pos_ok else None,
            y=y_val if raw_pos_ok else None,
            timestamp_sec=t_val,
            period=p_val,
        )

        if period_regression:
            self._prev_valid_point = None
            self._reset_segment()
            return self._emit_ineligible(raw=raw, reasons=(REASON_PERIOD_REGRESSION,))

        if non_chronological:
            self._prev_valid_point = None
            self._reset_segment()
            return self._emit_ineligible(raw=raw, reasons=(REASON_NON_CHRONOLOGICAL_TIMESTAMP,))

        prev_t_for_gap = self._last_t
        self._last_period = p_val
        self._last_t = t_val

        if period_boundary:
            self._reset_segment()
            if not raw_pos_ok:
                self._prev_valid_point = None
                return self._emit_ineligible(raw=raw, reasons=(REASON_PERIOD_BOUNDARY, REASON_MISSING_POSITION))
            curr_pt = _CleanPoint(t=t_val, x=raw.x, y=raw.y, period=p_val)  # type: ignore[arg-type]
            self._clean_buffer = [curr_pt]
            self._prev_valid_point = curr_pt
            return self._emit_ineligible(raw=raw, reasons=(REASON_PERIOD_BOUNDARY,))

        if not raw_pos_ok:
            self._prev_valid_point = None
            self._reset_segment()
            return self._emit_ineligible(raw=raw, reasons=(REASON_MISSING_POSITION,))

        curr_pt = _CleanPoint(t=t_val, x=raw.x, y=raw.y, period=p_val)  # type: ignore[arg-type]

        if prev_t_for_gap is None:
            self._clean_buffer = [curr_pt]
            self._prev_valid_point = curr_pt
            return self._emit_ineligible(
                raw=raw,
                reasons=(REASON_INITIAL_FRAME, REASON_INSUFFICIENT_WINDOW_SAMPLES),
            )

        dt_from_last_frame = t_val - prev_t_for_gap
        if dt_from_last_frame > self._config.max_gap_sec:
            self._reset_segment()
            self._clean_buffer = [curr_pt]
            self._prev_valid_point = curr_pt
            return self._emit_ineligible(raw=raw, reasons=(REASON_TIME_GAP,))

        if dt_from_last_frame < self._config.min_dt_sec:
            self._reset_segment()
            self._clean_buffer = [curr_pt]
            self._prev_valid_point = curr_pt
            return self._emit_ineligible(raw=raw, reasons=(REASON_DT_BELOW_MIN,))

        # If previous frame itself was invalid (missing), previous valid point is None: start fresh segment.
        if self._prev_valid_point is None:
            self._reset_segment()
            self._clean_buffer = [curr_pt]
            self._prev_valid_point = curr_pt
            return self._emit_ineligible(
                raw=raw,
                reasons=(REASON_INSUFFICIENT_WINDOW_SAMPLES,),
            )

        backward_diff = _compute_backward_diff(self._prev_valid_point, curr_pt, self._config)
        self._prev_valid_point = curr_pt

        # Handle pending gross-step disambiguation strictly from seen frames <= t.
        if self._pending_jump is not None:
            return self._resolve_pending_jump(curr_pt, raw, backward_diff)

        # Normal path: check whether current step triggers gross-step abstention.
        if backward_diff.gross_step_flagged:
            pre_buf = tuple(_slice_trailing_window(self._clean_buffer, curr_pt.t, self._config))
            pre_anchor = self._clean_buffer[-1] if self._clean_buffer else curr_pt
            diag_window = _slice_trailing_window(list(pre_buf) + [curr_pt], curr_pt.t, self._config)
            diag_ts = _compute_theil_sen(diag_window, curr_pt.t, self._config)
            self._pending_jump = _PendingJumpState(
                pre_spike_buffer=pre_buf,
                pre_spike_anchor=pre_anchor,
                jump_point=curr_pt,
            )
            return self._emit_ineligible(
                raw=raw,
                reasons=(REASON_GROSS_STEP_ABSTENTION,),
                backward_diff=backward_diff,
                theil_sen=diag_ts,
            )

        # Clean step: append to causal clean buffer and trim trailing window.
        self._clean_buffer = _slice_trailing_window(self._clean_buffer + [curr_pt], curr_pt.t, self._config)
        ts_diag = _compute_theil_sen(self._clean_buffer, curr_pt.t, self._config)

        if not ts_diag.valid:
            return self._emit_ineligible(
                raw=raw,
                reasons=(REASON_INSUFFICIENT_WINDOW_SAMPLES,),
                backward_diff=backward_diff,
                theil_sen=ts_diag,
            )

        if ts_diag.speed_mps is not None and ts_diag.speed_mps > self._config.gross_step_speed_mps:
            return self._emit_ineligible(
                raw=raw,
                reasons=(REASON_ESTIMATED_SPEED_EXCEEDS_GATE,),
                backward_diff=backward_diff,
                theil_sen=ts_diag,
            )

        idx = self._frame_index
        self._frame_index += 1
        return PlayerFrameQuality(
            api_version=QUALITY_API_VERSION,
            player_id=self._player_id,
            frame_index=idx,
            raw=raw,
            eligible=True,
            identity_reset=False,
            spike_excluded_prior=False,
            primary_reason=REASON_OK,
            reason_codes=(REASON_OK,),
            backward_diff=backward_diff,
            theil_sen=ts_diag,
        )

    def _resolve_pending_jump(
        self,
        curr_pt: _CleanPoint,
        raw: RawObservation,
        backward_diff: BackwardDiffDiagnostic,
    ) -> PlayerFrameQuality:
        """Resolve prior gross step as isolated 1-frame spike vs sustained jump."""
        pending = self._pending_jump
        assert pending is not None
        self._pending_jump = None

        if not backward_diff.gross_step_flagged:
            # Sustained jump confirmed: reset causal segment to [jump_point, curr_pt].
            self._clean_buffer = _slice_trailing_window([pending.jump_point, curr_pt], curr_pt.t, self._config)
            ts_diag = _compute_theil_sen(self._clean_buffer, curr_pt.t, self._config)
            reasons = (REASON_IDENTITY_RESET_WARMUP, REASON_INSUFFICIENT_WINDOW_SAMPLES) if not ts_diag.valid else (REASON_IDENTITY_RESET_WARMUP,)
            return self._emit_ineligible(
                raw=raw,
                reasons=reasons,
                backward_diff=backward_diff,
                theil_sen=ts_diag,
                identity_reset=True,
            )

        # Current frame also stepped wildly from jump_point; check return to pre_spike_anchor.
        pre = pending.pre_spike_anchor
        dt_pre = curr_pt.t - pre.t
        returned_to_pre_spike = (
            len(pending.pre_spike_buffer) > 0
            and pre.period == curr_pt.period
            and self._config.min_dt_sec <= dt_pre <= self._config.max_gap_sec
            and math.hypot(curr_pt.x - pre.x, curr_pt.y - pre.y) / dt_pre <= self._config.gross_step_speed_mps
        )
        if returned_to_pre_spike:
            # Confirmed 1-frame spike at t-1: exclude jump_point from clean buffer going forward.
            self._clean_buffer = _slice_trailing_window(
                list(pending.pre_spike_buffer) + [curr_pt], curr_pt.t, self._config
            )
            ts_diag = _compute_theil_sen(self._clean_buffer, curr_pt.t, self._config)
            return self._emit_ineligible(
                raw=raw,
                reasons=(REASON_POST_SPIKE_ABSTENTION,),
                backward_diff=backward_diff,
                theil_sen=ts_diag,
                spike_excluded_prior=True,
            )

        # Multi-frame wild teleportation: reset segment to current point and require warmup confirmation.
        self._clean_buffer = [curr_pt]
        self._pending_jump = _PendingJumpState(
            pre_spike_buffer=(),
            pre_spike_anchor=pending.jump_point,
            jump_point=curr_pt,
        )
        return self._emit_ineligible(
            raw=raw,
            reasons=(REASON_GROSS_STEP_ABSTENTION,),
            backward_diff=backward_diff,
            theil_sen=_EMPTY_THEIL_SEN,
            identity_reset=True,
        )


def evaluate_player_prefix(
    player_id: str,
    samples: Sequence[Union[PositionSample, Mapping[str, Any]]],
    config: QualityConfig = QualityConfig(),
) -> Tuple[PlayerFrameQuality, ...]:
    """Evaluate a sequence of samples causally in strict prefix order."""
    tracker = PrefixKinematicsQualityTracker(player_id=player_id, config=config)
    return tuple(tracker.step(s) for s in samples)


def _validate_roster(roster: Optional[Mapping[str, str]]) -> Tuple[bool, Tuple[str, ...]]:
    """Validate explicit two-team nonempty roster."""
    if not roster or not isinstance(roster, Mapping):
        return False, (REASON_MISSING_ROSTER,)
    teams = set()
    for pid, team in roster.items():
        if not isinstance(pid, str) or not pid or not isinstance(team, str) or not team:
            return False, (REASON_INVALID_ROSTER,)
        teams.add(team)
    if len(teams) != 2:
        return False, (REASON_INVALID_ROSTER,)
    return True, ()


def evaluate_world_prefix(
    player_samples: Mapping[str, Sequence[Union[PositionSample, Mapping[str, Any]]]],
    *,
    roster: Optional[Mapping[str, str]] = None,
    config: QualityConfig = QualityConfig(),
) -> Dict[str, Any]:
    """Evaluate prefix quality across all players without dropping any opponent."""
    if not isinstance(player_samples, Mapping):
        raise ValueError("player_samples must be a mapping of player_id -> samples")

    world_reasons: List[str] = []
    roster_ok, roster_reasons = _validate_roster(roster)
    if not roster_ok:
        world_reasons.extend(roster_reasons)

    invalid_observed_keys = [k for k in player_samples.keys() if not isinstance(k, str) or not k]
    valid_observed_ids = {k for k in player_samples.keys() if isinstance(k, str) and k}

    if roster_ok and roster is not None:
        expected_ids = set(roster.keys())
        missing_players = sorted(expected_ids - valid_observed_ids)
        unknown_players = sorted(valid_observed_ids - expected_ids) + sorted(repr(k) for k in invalid_observed_keys)
        if missing_players:
            world_reasons.append(REASON_MISSING_PLAYER_OBSERVATION)
        if unknown_players:
            world_reasons.append(REASON_UNKNOWN_PLAYER)
        all_player_ids = sorted(expected_ids | valid_observed_ids)
    else:
        missing_players = []
        unknown_players = sorted(repr(k) for k in invalid_observed_keys)
        if unknown_players:
            world_reasons.append(REASON_UNKNOWN_PLAYER)
        all_player_ids = sorted(valid_observed_ids)

    players_out: Dict[str, List[Dict[str, Any]]] = {}
    all_raw_complete = (
        roster_ok
        and not missing_players
        and not unknown_players
        and not invalid_observed_keys
        and len(all_player_ids) > 0
    )
    all_latest_eligible = all_raw_complete

    expected_len: Optional[int] = None
    ref_timeline: Optional[List[Tuple[Optional[int], Optional[float]]]] = None

    for pid in all_player_ids:
        if pid not in player_samples:
            players_out[pid] = []
            all_raw_complete = False
            all_latest_eligible = False
            continue

        seq = player_samples[pid]
        if isinstance(seq, (str, bytes, Mapping)) or not isinstance(seq, Sequence):
            players_out[pid] = []
            all_raw_complete = False
            all_latest_eligible = False
            if REASON_MISSING_PLAYER_OBSERVATION not in world_reasons:
                world_reasons.append(REASON_MISSING_PLAYER_OBSERVATION)
            continue

        if len(seq) == 0:
            players_out[pid] = []
            all_raw_complete = False
            all_latest_eligible = False
            if REASON_MISSING_PLAYER_OBSERVATION not in world_reasons:
                world_reasons.append(REASON_MISSING_PLAYER_OBSERVATION)
            continue

        frame_results = evaluate_player_prefix(pid, seq, config=config)
        players_out[pid] = [r.to_dict() for r in frame_results]

        timeline = [(r.raw.period, r.raw.timestamp_sec) for r in frame_results]
        if expected_len is None:
            expected_len = len(frame_results)
            ref_timeline = timeline
        elif len(frame_results) != expected_len or timeline != ref_timeline:
            all_raw_complete = False
            all_latest_eligible = False
            if REASON_TIMESTAMP_ALIGNMENT_MISMATCH not in world_reasons:
                world_reasons.append(REASON_TIMESTAMP_ALIGNMENT_MISMATCH)

        if any(not r.raw.valid for r in frame_results):
            all_raw_complete = False
            if REASON_MISSING_POSITION not in world_reasons:
                world_reasons.append(REASON_MISSING_POSITION)

        for r in frame_results:
            if r.primary_reason in _COMPLETENESS_FAILURE_REASONS:
                all_raw_complete = False
                if r.primary_reason not in world_reasons:
                    world_reasons.append(r.primary_reason)

        if not frame_results[-1].eligible:
            all_latest_eligible = False
            if REASON_PLAYER_INELIGIBLE not in world_reasons:
                world_reasons.append(REASON_PLAYER_INELIGIBLE)

    if not world_reasons and all_raw_complete and all_latest_eligible:
        world_reasons.append(REASON_OK)

    return {
        "api_version": QUALITY_API_VERSION,
        "world_complete": bool(all_raw_complete),
        "world_quality_ok": bool(all_raw_complete and all_latest_eligible),
        "missing_players": missing_players,
        "unknown_players": unknown_players,
        "reasons": world_reasons,
        "players": players_out,
        "diagnostic_only": True,
        "certified_trajectory": False,
    }


def assess_toy_world_flags(
    player_samples: Mapping[str, Sequence[Union[PositionSample, Mapping[str, Any]]]],
    *,
    roster: Optional[Mapping[str, str]],
    config: QualityConfig = QualityConfig(),
    world_id: str = "toy_world",
    evaluation_frame_index: int = -1,
) -> Dict[str, Any]:
    """Toy-world adapter returning ``complete`` and ``quality_ok`` flags.

    Does not import ``v3.rton.engine`` and never performs automatic
    float-to-Fraction conversion for certified geometry.
    """
    if not isinstance(world_id, str) or not world_id:
        raise ValueError("world_id must be a non-empty string")
    if isinstance(evaluation_frame_index, bool) or not isinstance(evaluation_frame_index, int):
        raise ValueError("evaluation_frame_index must be an int")

    if not isinstance(player_samples, Mapping):
        raise ValueError("player_samples must be a mapping of player_id -> samples")

    # Enforce strict prefix-only evaluation: slice each sequence up to evaluation_frame_index
    # so future frames beyond the evaluated index are never inspected.
    prefix_samples: Dict[Any, Any] = {}
    out_of_range_pids: set[str] = set()
    for pid, seq in player_samples.items():
        if isinstance(seq, (str, bytes, Mapping)) or not isinstance(seq, Sequence):
            prefix_samples[pid] = seq
            continue
        n = len(seq)
        target_idx = evaluation_frame_index if evaluation_frame_index >= 0 else n + evaluation_frame_index
        if 0 <= target_idx < n:
            prefix_samples[pid] = seq[: target_idx + 1]
        else:
            prefix_samples[pid] = []
            if isinstance(pid, str) and pid:
                out_of_range_pids.add(pid)

    world_eval = evaluate_world_prefix(prefix_samples, roster=roster, config=config)
    player_flags: Dict[str, Dict[str, Any]] = {}
    all_target_eligible = bool(world_eval["world_complete"])
    reasons = list(world_eval["reasons"])

    for pid, frames in world_eval["players"].items():
        if not frames or pid in out_of_range_pids:
            player_flags[pid] = {
                "complete": False,
                "quality_ok": False,
                "eligible": False,
                "raw_valid": False,
                "reasons": [REASON_MISSING_PLAYER_OBSERVATION],
            }
            all_target_eligible = False
            if REASON_MISSING_PLAYER_OBSERVATION not in reasons:
                reasons.append(REASON_MISSING_PLAYER_OBSERVATION)
            continue

        target = frames[-1]

        p_complete = (
            all(
                bool(f["raw"]["valid"])
                and f["primary_reason"] not in _COMPLETENESS_FAILURE_REASONS
                for f in frames
            )
            and (REASON_TIMESTAMP_ALIGNMENT_MISMATCH not in world_eval["reasons"])
        )
        p_eligible = bool(target["eligible"])
        p_quality_ok = p_complete and p_eligible
        if not p_quality_ok:
            all_target_eligible = False
            for rc in target["reason_codes"]:
                if rc != REASON_OK and rc not in reasons:
                    reasons.append(rc)

        player_flags[pid] = {
            "complete": p_complete,
            "quality_ok": p_quality_ok,
            "eligible": p_eligible,
            "raw_valid": bool(target["raw"]["valid"]),
            "reasons": list(target["reason_codes"]),
        }

    all_players_complete = (
        bool(world_eval["world_complete"])
        and bool(player_flags)
        and not out_of_range_pids
        and all(pf["complete"] for pf in player_flags.values())
    )
    overall_quality_ok = bool(all_players_complete and all_target_eligible)

    # Remove stale OK if any player failed completeness or target eligibility
    if not overall_quality_ok and REASON_OK in reasons:
        reasons.remove(REASON_OK)

    return {
        "api_version": QUALITY_API_VERSION,
        "world_id": world_id,
        "complete": all_players_complete,
        "quality_ok": overall_quality_ok,
        "reasons": reasons,
        "player_flags": player_flags,
        "diagnostic_only": True,
        "certified_trajectory": False,
        "note": (
            "Synthetic estimator diagnostic only; does not convert float diagnostics "
            "to exact rational geometry certificates."
        ),
    }


def _extract_gt_point(
    sample: Union[PositionSample, Mapping[str, Any]],
) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[int], Optional[float], Optional[float]]:
    if isinstance(sample, PositionSample):
        return (
            _coerce_finite_float(sample.timestamp_sec),
            _coerce_finite_float(sample.x),
            _coerce_finite_float(sample.y),
            _coerce_period(sample.period),
            None,
            None,
        )
    if isinstance(sample, Mapping):
        t_raw = sample.get("timestamp_sec", sample.get("t", None))
        return (
            _coerce_finite_float(t_raw),
            _coerce_finite_float(sample.get("x", None)),
            _coerce_finite_float(sample.get("y", None)),
            _coerce_period(sample.get("period", 1)),
            _coerce_finite_float(sample.get("vx", None)),
            _coerce_finite_float(sample.get("vy", None)),
        )
    raise TypeError(f"Expected PositionSample or Mapping, got {type(sample).__name__}")


def _compute_paired_error_metrics(
    dx_list: Sequence[float],
    dy_list: Sequence[float],
    dvx_list: Sequence[float],
    dvy_list: Sequence[float],
) -> Dict[str, Any]:
    """Compute per-component and Euclidean vector RMSE/MAE explicitly."""
    n_pos = len(dx_list)
    n_vel = len(dvx_list)
    if n_pos > 0:
        rmse_x = math.sqrt(sum(d * d for d in dx_list) / n_pos)
        rmse_y = math.sqrt(sum(d * d for d in dy_list) / n_pos)
        rmse_pos_vec = math.sqrt(sum(dx * dx + dy * dy for dx, dy in zip(dx_list, dy_list)) / n_pos)
        mae_pos_vec = sum(math.hypot(dx, dy) for dx, dy in zip(dx_list, dy_list)) / n_pos
    else:
        rmse_x = rmse_y = rmse_pos_vec = mae_pos_vec = None

    if n_vel > 0:
        rmse_vx = math.sqrt(sum(d * d for d in dvx_list) / n_vel)
        rmse_vy = math.sqrt(sum(d * d for d in dvy_list) / n_vel)
        rmse_vel_vec = math.sqrt(sum(dx * dx + dy * dy for dx, dy in zip(dvx_list, dvy_list)) / n_vel)
        mae_vel_vec = sum(math.hypot(dx, dy) for dx, dy in zip(dvx_list, dvy_list)) / n_vel
    else:
        rmse_vx = rmse_vy = rmse_vel_vec = mae_vel_vec = None

    return {
        "paired_pos_count": n_pos,
        "paired_vel_count": n_vel,
        "rmse_x_m": rmse_x,
        "rmse_y_m": rmse_y,
        "rmse_pos_vector_m": rmse_pos_vec,
        "mae_pos_vector_m": mae_pos_vec,
        "rmse_vx_mps": rmse_vx,
        "rmse_vy_mps": rmse_vy,
        "rmse_vel_vector_mps": rmse_vel_vec,
        "mae_vel_vector_mps": mae_vel_vec,
    }


def evaluate_posthoc_horizon_quality(
    predictions: Sequence[PlayerFrameQuality],
    ground_truth: Sequence[Union[PositionSample, Mapping[str, Any]]],
    *,
    config: QualityConfig = QualityConfig(),
) -> Dict[str, Any]:
    """Posthoc-only horizon evaluation comparing causal predictions to isolated GT.

    Never invoked by the causal predictor; future ground-truth quality and
    paired metrics are strictly offline evaluation diagnostics.
    """
    if len(predictions) != len(ground_truth):
        raise ValueError(
            f"predictions ({len(predictions)}) and ground_truth ({len(ground_truth)}) must have equal length"
        )

    gt_pts = [_extract_gt_point(s) for s in ground_truth]
    gt_missing = 0
    gt_gaps = 0
    gt_gross_steps = 0
    prev_gt: Optional[Tuple[float, float, float, int]] = None

    for t_val, x_val, y_val, p_val, _, _ in gt_pts:
        if t_val is None or x_val is None or y_val is None or p_val is None:
            gt_missing += 1
            prev_gt = None
            continue
        if prev_gt is not None and prev_gt[3] == p_val:
            dt = t_val - prev_gt[0]
            if dt > config.max_gap_sec:
                gt_gaps += 1
            elif dt >= config.min_dt_sec:
                spd = math.hypot(x_val - prev_gt[1], y_val - prev_gt[2]) / dt
                if spd > config.gross_step_speed_mps:
                    gt_gross_steps += 1
        prev_gt = (t_val, x_val, y_val, p_val)

    ts_dx: List[float] = []
    ts_dy: List[float] = []
    ts_dvx: List[float] = []
    ts_dvy: List[float] = []
    bd_dvx: List[float] = []
    bd_dvy: List[float] = []

    eligible_count = 0
    abstained_count = 0

    for idx, (pred, gt) in enumerate(zip(predictions, gt_pts)):
        if pred.eligible:
            eligible_count += 1
        else:
            abstained_count += 1

        t_gt, x_gt, y_gt, p_gt, vx_gt, vy_gt = gt
        if t_gt is None or x_gt is None or y_gt is None or p_gt is None:
            continue

        # Fallback posthoc GT velocity via backward diff if explicit vx/vy absent.
        if (vx_gt is None or vy_gt is None) and idx > 0:
            pt, px, py, pp, _, _ = gt_pts[idx - 1]
            if pt is not None and px is not None and py is not None and pp == p_gt:
                dt = t_gt - pt
                if config.min_dt_sec <= dt <= config.max_gap_sec:
                    vx_gt = (x_gt - px) / dt
                    vy_gt = (y_gt - py) / dt

        if pred.eligible and pred.theil_sen.valid:
            assert pred.theil_sen.x_m is not None and pred.theil_sen.y_m is not None
            ts_dx.append(pred.theil_sen.x_m - x_gt)
            ts_dy.append(pred.theil_sen.y_m - y_gt)
            if vx_gt is not None and vy_gt is not None:
                assert pred.theil_sen.vx_mps is not None and pred.theil_sen.vy_mps is not None
                ts_dvx.append(pred.theil_sen.vx_mps - vx_gt)
                ts_dvy.append(pred.theil_sen.vy_mps - vy_gt)

            if pred.backward_diff.valid and vx_gt is not None and vy_gt is not None:
                assert pred.backward_diff.vx_mps is not None and pred.backward_diff.vy_mps is not None
                bd_dvx.append(pred.backward_diff.vx_mps - vx_gt)
                bd_dvy.append(pred.backward_diff.vy_mps - vy_gt)

    gt_complete = len(gt_pts) > 0 and gt_missing == 0 and gt_gaps == 0

    return {
        "api_version": QUALITY_API_VERSION,
        "posthoc_only": True,
        "used_by_predictor": False,
        "ground_truth_isolated": True,
        "synthetic_diagnostic_only": True,
        "calibrated_error_radius": None,
        "error_radius_disclaimer": (
            "Error radii are externally assumed, not derived guarantees from RMSE; "
            "no conformal calibration performed."
        ),
        "gt_quality": {
            "total_frames": len(gt_pts),
            "gt_complete": gt_complete,
            "gt_missing_count": gt_missing,
            "gt_gap_count": gt_gaps,
            "gt_gross_step_count": gt_gross_steps,
        },
        "predictor_coverage": {
            "total_frames": len(predictions),
            "eligible_count": eligible_count,
            "abstained_count": abstained_count,
        },
        "theil_sen_metrics": _compute_paired_error_metrics(ts_dx, ts_dy, ts_dvx, ts_dvy),
        "backward_diff_metrics": _compute_paired_error_metrics([], [], bd_dvx, bd_dvy),
    }
