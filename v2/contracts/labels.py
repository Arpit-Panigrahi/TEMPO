"""V2-002A Annotation & Pilot Task Manifest Contracts (Draft v0.1)."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Optional, Tuple

LABEL_SCHEMA_VERSION = 'v2-002a.annotation.1'
LABEL_VALUES: Tuple[str, ...] = ('breakdown', 'no_breakdown', 'ambiguous', 'tracking_invalid')
LABEL_TASK_STATUSES: Tuple[str, ...] = ('UNLABELLED', 'SINGLE_PASS', 'ADJUDICATION_REQUIRED', 'ADJUDICATED')
MECHANISM_VOCABULARY: Tuple[str, ...] = (
    'press_bypassed_or_broken',
    'cover_missing_or_delayed',
    'inter_player_or_inter_line_spacing',
    'defensive_line_deformation',
    'channel_or_space_access_opened',
    'transition_disorganization',
    'insufficient_context',
    'other_justified',
)
AFFECTED_UNITS: Tuple[str, ...] = (
    'first_line_press',
    'midfield_screen',
    'back_line',
    'wide_flank',
    'whole_team_compactness',
    'unknown',
)
CONFIDENCE_LEVELS: Tuple[str, ...] = ('low', 'medium', 'high')


@dataclass(frozen=True)
class AnnotationTask:
    """Blinded outcome-free exposure task presented for human annotation."""

    task_id: str
    schema_version: str
    match_id: str
    match_group: str
    provider: str
    domain_role: str
    period: int
    anchor_source_frame_id: int
    anchor_canonical_index: int
    anchor_time_s: float
    past_window_start_s: float
    past_window_end_s: float
    continuation_end_s: float
    continuation_available: bool
    tactical_context_flag: str
    ball_in_play_status: str
    label_status: str = 'UNLABELLED'

    def __post_init__(self) -> None:
        if not self.task_id or not self.match_id or not self.match_group:
            raise ValueError('task_id, match_id, match_group required')
        if self.schema_version != LABEL_SCHEMA_VERSION:
            raise ValueError(f'unsupported schema_version {self.schema_version!r}')
        if self.label_status not in LABEL_TASK_STATUSES:
            raise ValueError(f'invalid label_status {self.label_status!r}')
        if self.ball_in_play_status not in ('active', 'inactive', 'unknown'):
            raise ValueError('invalid ball_in_play_status')
        if self.period < 1 or self.anchor_source_frame_id < 0 or self.anchor_canonical_index < 0:
            raise ValueError('invalid anchor keys')
        if not (
            math.isfinite(self.past_window_start_s)
            and math.isfinite(self.past_window_end_s)
            and math.isfinite(self.anchor_time_s)
            and math.isfinite(self.continuation_end_s)
        ):
            raise ValueError('non-finite window bounds')
        if not (self.past_window_start_s <= self.past_window_end_s == self.anchor_time_s <= self.continuation_end_s):
            raise ValueError('invalid past/anchor/continuation ordering')

    def to_dict(self) -> dict[str, Any]:
        return {
            'task_id': self.task_id,
            'schema_version': self.schema_version,
            'match_id': self.match_id,
            'match_group': self.match_group,
            'provider': self.provider,
            'domain_role': self.domain_role,
            'period': self.period,
            'anchor_source_frame_id': self.anchor_source_frame_id,
            'anchor_canonical_index': self.anchor_canonical_index,
            'anchor_time_s': self.anchor_time_s,
            'past_window_start_s': self.past_window_start_s,
            'past_window_end_s': self.past_window_end_s,
            'continuation_end_s': self.continuation_end_s,
            'continuation_available': self.continuation_available,
            'tactical_context_flag': self.tactical_context_flag,
            'ball_in_play_status': self.ball_in_play_status,
            'label_status': self.label_status,
        }


@dataclass(frozen=True)
class AnnotationRecord:
    """Single blinded human reviewer judgment over one AnnotationTask."""

    task_id: str
    reviewer_id: str
    schema_version: str
    recorded_at_utc: str
    label: str
    onset_start_s: Optional[float]
    onset_end_s: Optional[float]
    mechanism_tags: Tuple[str, ...]
    affected_team_id: str
    affected_unit: str
    confidence: str
    justification: str
    alternative_interpretation: str
    outcome_blinded: bool

    def __post_init__(self) -> None:
        if self.schema_version != LABEL_SCHEMA_VERSION:
            raise ValueError(f'unsupported schema_version {self.schema_version!r}')
        if not self.task_id or not self.reviewer_id or not self.recorded_at_utc:
            raise ValueError('task_id, reviewer_id, and recorded_at_utc required')
        if self.label not in LABEL_VALUES:
            raise ValueError(f'invalid label {self.label!r}')
        if self.confidence not in CONFIDENCE_LEVELS:
            raise ValueError(f'invalid confidence {self.confidence!r}')
        if self.affected_unit not in AFFECTED_UNITS:
            raise ValueError(f'invalid affected_unit {self.affected_unit!r}')
        if not self.affected_team_id:
            raise ValueError('affected_team_id must be explicit team_id or "unknown"')
        if self.outcome_blinded is not True:
            raise ValueError('annotations must declare outcome_blinded=True')
        object.__setattr__(self, 'mechanism_tags', tuple(self.mechanism_tags))
        for tag in self.mechanism_tags:
            if tag not in MECHANISM_VOCABULARY:
                raise ValueError(f'unknown mechanism tag {tag!r}')
        if self.label == 'breakdown':
            if self.onset_start_s is None or self.onset_end_s is None:
                raise ValueError('breakdown requires explicit onset_start_s and onset_end_s')
            if not (math.isfinite(self.onset_start_s) and math.isfinite(self.onset_end_s)) or self.onset_start_s > self.onset_end_s:
                raise ValueError('invalid onset interval')
            if not self.mechanism_tags:
                raise ValueError('breakdown requires at least one mechanism tag')
        elif (self.onset_start_s is None) != (self.onset_end_s is None):
            raise ValueError('onset interval endpoints must both be set or both None')
        if not self.justification.strip():
            raise ValueError('justification cannot be empty')
        if not self.alternative_interpretation.strip():
            raise ValueError('alternative_interpretation cannot be empty')

    @property
    def onset_midpoint_s(self) -> Optional[float]:
        if self.onset_start_s is None or self.onset_end_s is None:
            return None
        return 0.5 * (self.onset_start_s + self.onset_end_s)

    def to_dict(self) -> dict[str, Any]:
        return {
            'task_id': self.task_id,
            'reviewer_id': self.reviewer_id,
            'schema_version': self.schema_version,
            'recorded_at_utc': self.recorded_at_utc,
            'label': self.label,
            'onset_start_s': self.onset_start_s,
            'onset_end_s': self.onset_end_s,
            'mechanism_tags': list(self.mechanism_tags),
            'affected_team_id': self.affected_team_id,
            'affected_unit': self.affected_unit,
            'confidence': self.confidence,
            'justification': self.justification,
            'alternative_interpretation': self.alternative_interpretation,
            'outcome_blinded': self.outcome_blinded,
        }
