"""V2-002A DESCRIPTIVE-only directional-neutral team geometry and structural feature contracts."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Mapping, Optional, Tuple
from types import MappingProxyType

FEATURE_VERSION = 'v2-002a.features.1'
OUTPUT_CLASS = 'DESCRIPTIVE'
GEOMETRY_UNITS = MappingProxyType({
    'lateral_width_m': 'm',
    'longitudinal_span_m': 'm',
    'centroid_x_m': 'm',
    'centroid_y_m': 'm',
    'convex_hull_area_m2': 'm2',
    'centroid_dispersion_rms_m': 'm',
    'nn_min_m': 'm',
    'nn_median_m': 'm',
    'nn_mean_m': 'm',
    'nn_max_m': 'm',
    'between_team_centroid_distance_m': 'm',
    'ball_nearest_player_distance_m': 'm',
    'lookback_dt_s': 's',
})
SHAPE_LIMITATION_NOTE = 'observed-team shape (roster membership unknown; keeper included)'


def _check_finite_nonneg(name: str, value: Optional[float], *, allow_zero: bool = True) -> None:
    if value is None:
        return
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        raise ValueError(f'{name} must be finite float or None, got {value!r}')
    if value < 0.0 or (not allow_zero and value <= 0.0):
        raise ValueError(f'{name} out of domain: {value!r}')


def _check_finite_pair(name: str, pair: Optional[Tuple[float, float]]) -> None:
    if pair is None:
        return
    if not isinstance(pair, (tuple, list)) or len(pair) != 2:
        raise ValueError(f'{name} must be a 2-tuple or None')
    for v in pair:
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
            raise ValueError(f'{name} contains non-finite coordinate: {pair!r}')


@dataclass(frozen=True)
class TeamShapeFeatures:
    """Direction-neutral descriptive spatial measurements for one team at one observed frame."""

    team_id: str
    roster_count: int
    observed_count: int
    unique_observed_count: int
    roster_membership_status: str
    shape_valid: bool
    hull_valid: bool
    hull_degenerate: bool
    validity_reason: str
    lateral_width_m: Optional[float]
    longitudinal_span_m: Optional[float]
    centroid_xy_m: Optional[Tuple[float, float]]
    convex_hull_area_m2: Optional[float]
    centroid_dispersion_rms_m: Optional[float]
    nn_min_m: Optional[float]
    nn_median_m: Optional[float]
    nn_mean_m: Optional[float]
    nn_max_m: Optional[float]
    ball_nearest_player_distance_m: Optional[float]
    lookback_dt_s: Optional[float]
    delta_status: str
    delta_lateral_width_m: Optional[float]
    delta_longitudinal_span_m: Optional[float]
    delta_convex_hull_area_m2: Optional[float]
    delta_centroid_dispersion_rms_m: Optional[float]
    delta_nn_max_m: Optional[float]
    limitation_note: str = SHAPE_LIMITATION_NOTE

    def __post_init__(self) -> None:
        if not self.team_id or not isinstance(self.team_id, str):
            raise ValueError('team_id must be a non-empty string')
        if self.observed_count < 0 or self.unique_observed_count < 0 or self.observed_count > self.roster_count:
            raise ValueError('invalid observed/roster counts')
        if self.unique_observed_count > self.observed_count:
            raise ValueError('unique_observed_count cannot exceed observed_count')
        if self.centroid_xy_m is not None:
            _check_finite_pair('centroid_xy_m', tuple(self.centroid_xy_m))
            object.__setattr__(self, 'centroid_xy_m', (float(self.centroid_xy_m[0]), float(self.centroid_xy_m[1])))
        for fname in (
            'lateral_width_m',
            'longitudinal_span_m',
            'convex_hull_area_m2',
            'centroid_dispersion_rms_m',
            'nn_min_m',
            'nn_median_m',
            'nn_mean_m',
            'nn_max_m',
            'ball_nearest_player_distance_m',
        ):
            _check_finite_nonneg(fname, getattr(self, fname))
        if self.lookback_dt_s is not None:
            _check_finite_nonneg('lookback_dt_s', self.lookback_dt_s, allow_zero=False)
        for df in (
            'delta_lateral_width_m',
            'delta_longitudinal_span_m',
            'delta_convex_hull_area_m2',
            'delta_centroid_dispersion_rms_m',
            'delta_nn_max_m',
        ):
            val = getattr(self, df)
            if val is not None and (not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val)):
                raise ValueError(f'{df} must be finite float or None')

    def to_dict(self) -> dict[str, Any]:
        return {
            'team_id': self.team_id,
            'roster_count': self.roster_count,
            'observed_count': self.observed_count,
            'unique_observed_count': self.unique_observed_count,
            'roster_membership_status': self.roster_membership_status,
            'shape_valid': self.shape_valid,
            'hull_valid': self.hull_valid,
            'hull_degenerate': self.hull_degenerate,
            'validity_reason': self.validity_reason,
            'lateral_width_m': self.lateral_width_m,
            'longitudinal_span_m': self.longitudinal_span_m,
            'centroid_xy_m': list(self.centroid_xy_m) if self.centroid_xy_m is not None else None,
            'convex_hull_area_m2': self.convex_hull_area_m2,
            'centroid_dispersion_rms_m': self.centroid_dispersion_rms_m,
            'nn_min_m': self.nn_min_m,
            'nn_median_m': self.nn_median_m,
            'nn_mean_m': self.nn_mean_m,
            'nn_max_m': self.nn_max_m,
            'ball_nearest_player_distance_m': self.ball_nearest_player_distance_m,
            'lookback_dt_s': self.lookback_dt_s,
            'delta_status': self.delta_status,
            'delta_lateral_width_m': self.delta_lateral_width_m,
            'delta_longitudinal_span_m': self.delta_longitudinal_span_m,
            'delta_convex_hull_area_m2': self.delta_convex_hull_area_m2,
            'delta_centroid_dispersion_rms_m': self.delta_centroid_dispersion_rms_m,
            'delta_nn_max_m': self.delta_nn_max_m,
            'limitation_note': self.limitation_note,
        }


@dataclass(frozen=True)
class FrameDescriptiveFeatures:
    """Versioned, strictly past-only & outcome-blind frame feature record."""

    feature_version: str
    output_class: str
    match_id: str
    provider: str
    match_fingerprint_sha256: str
    period: int
    source_frame_id: int
    canonical_index: int
    source_timestamp_s: float
    ball_observed: bool
    ball_xy_m: Optional[Tuple[float, float]]
    ball_in_play_status: str
    between_team_centroid_distance_m: Optional[float]
    method: str
    units: Mapping[str, str]
    teams: Tuple[TeamShapeFeatures, ...]
    future_information_used: bool = False

    def __post_init__(self) -> None:
        if self.output_class != OUTPUT_CLASS:
            raise ValueError(f'output_class must be {OUTPUT_CLASS!r}')
        if self.future_information_used is not False:
            raise ValueError('V2-002A features forbid future information (future_information_used must be False)')
        if self.period < 1 or self.source_frame_id < 0 or self.canonical_index < 0:
            raise ValueError('invalid period/frame key')
        if not math.isfinite(self.source_timestamp_s) or self.source_timestamp_s < 0.0:
            raise ValueError('invalid source_timestamp_s')
        if self.ball_in_play_status not in ('active', 'inactive', 'unknown'):
            raise ValueError(f'invalid ball_in_play_status {self.ball_in_play_status!r}')
        if self.ball_xy_m is not None:
            _check_finite_pair('ball_xy_m', tuple(self.ball_xy_m))
            object.__setattr__(self, 'ball_xy_m', (float(self.ball_xy_m[0]), float(self.ball_xy_m[1])))
        if self.ball_observed and self.ball_xy_m is None:
            raise ValueError('ball_observed=True requires finite ball_xy_m')
        if not self.ball_observed and self.ball_xy_m is not None:
            raise ValueError('ball_observed=False forbids non-null ball_xy_m')
        _check_finite_nonneg('between_team_centroid_distance_m', self.between_team_centroid_distance_m)
        object.__setattr__(self, 'teams', tuple(self.teams))
        if not isinstance(self.units, Mapping):
            raise ValueError('units must be a mapping')
        object.__setattr__(self, 'units', MappingProxyType(dict(self.units)))

    def to_dict(self) -> dict[str, Any]:
        return {
            'feature_version': self.feature_version,
            'output_class': self.output_class,
            'future_information_used': self.future_information_used,
            'match_id': self.match_id,
            'provider': self.provider,
            'match_fingerprint_sha256': self.match_fingerprint_sha256,
            'period': self.period,
            'source_frame_id': self.source_frame_id,
            'canonical_index': self.canonical_index,
            'source_timestamp_s': self.source_timestamp_s,
            'ball_observed': self.ball_observed,
            'ball_xy_m': list(self.ball_xy_m) if self.ball_xy_m is not None else None,
            'ball_in_play_status': self.ball_in_play_status,
            'between_team_centroid_distance_m': self.between_team_centroid_distance_m,
            'method': self.method,
            'units': dict(self.units),
            'teams': [t.to_dict() for t in self.teams],
        }
