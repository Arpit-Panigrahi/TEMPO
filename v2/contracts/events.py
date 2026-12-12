"""Unmodified source event fields and exact-key alignment diagnostics."""
from dataclasses import dataclass
from typing import Optional
import math


@dataclass(frozen=True)
class Anchor:
    status: str
    period: int
    source_frame_id: Optional[int]
    source_timestamp_s: Optional[float]
    index: Optional[int] = None
    time_delta_s: Optional[float] = None
    tolerance_s: Optional[float] = None

    def __post_init__(self):
        valid_statuses = (
            'exact',
            'aligned_within_tolerance',
            'unsynchronized',
            'missing_frame',
            'clock_mismatch',
            'invalid_source',
        )
        if self.status not in valid_statuses or type(self.period) is not int or self.period < 1:
            raise ValueError('invalid anchor status/period')
        if self.source_frame_id is not None and type(self.source_frame_id) is not int:
            raise ValueError('invalid source frame type')
        if self.index is not None and (type(self.index) is not int or self.index < 0):
            raise ValueError('invalid anchor index')
        if any(v is not None and not math.isfinite(v) for v in (self.source_timestamp_s, self.time_delta_s)):
            raise ValueError('nonfinite anchor clock')
        if self.tolerance_s is not None and (not math.isfinite(self.tolerance_s) or self.tolerance_s <= 0):
            raise ValueError('invalid anchor tolerance')


@dataclass(frozen=True)
class Event:
    event_id: str  # provider has no event ID; stable one-based source record ordinal
    raw: tuple
    start: Anchor
    end: Anchor
    semantic_status: str = 'valid'
    semantic_reasons: tuple = ()

    def __post_init__(self):
        if not self.event_id or any(len(x) != 2 or not all(isinstance(v,str) for v in x) for x in self.raw):
            raise ValueError('invalid event raw fields')
        if self.semantic_status not in ('valid','unresolved','invalid_source'):
            raise ValueError('invalid semantic status')
        object.__setattr__(self, 'raw', tuple(tuple(x) for x in self.raw))
        object.__setattr__(self, 'semantic_reasons', tuple(self.semantic_reasons))
