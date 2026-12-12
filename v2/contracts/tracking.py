"""V2 factual column contract. No model, possession or substitution inference."""
from dataclasses import dataclass
from typing import Mapping, Optional
from types import MappingProxyType

import numpy as np

VERSION = 'v2-001b.1'


def protected(array):
    """Bytes-backed arrays cannot be made writable again by consumers."""
    a = np.ascontiguousarray(array)
    return np.frombuffer(a.tobytes(), dtype=a.dtype).reshape(a.shape)


def freeze(value):
    if isinstance(value, Mapping):
        return MappingProxyType({k: freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(freeze(v) for v in value)
    if value is None or isinstance(value, (str, bool, int, float)):
        if isinstance(value, float) and not np.isfinite(value):
            raise ValueError('nonfinite metadata')
        return value
    raise ValueError('metadata must contain immutable JSON-compatible values')


def transform_direction(xy, direction, length, width):
    if direction not in ('left_to_right', 'right_to_left'):
        raise ValueError('unknown attacking direction')
    a = np.asarray(xy, dtype=float)
    return a.copy() if direction == 'left_to_right' else np.array([length, width]) - a


def transform_velocity(velocity, direction):
    if direction not in ('left_to_right', 'right_to_left'):
        raise ValueError('unknown attacking direction')
    return np.asarray(velocity, dtype=float) * (1 if direction == 'left_to_right' else -1)


@dataclass(frozen=True)
class Player:
    player_id: str
    team_id: str
    source_label: str
    jersey_number: str

    def __post_init__(self):
        if not all(isinstance(x, str) and x for x in (self.player_id, self.team_id, self.source_label)):
            raise ValueError('invalid player identity')


@dataclass(frozen=True)
class Match:
    provider: str
    match_id: str
    pitch_length_m: float
    pitch_width_m: float
    keys: tuple
    timestamps: np.ndarray
    source_timestamps: np.ndarray
    players: tuple
    xy: np.ndarray  # players followed by ball, lower-left metres
    valid: np.ndarray
    row_present: np.ndarray
    ball_conflict: np.ndarray
    on_pitch: np.ndarray  # authoritative membership: 1 active, 0 inactive, -1 unknown
    velocity: np.ndarray
    velocity_valid: np.ndarray
    events: tuple
    directions: Mapping
    provenance: Mapping
    version: str = VERSION
    ball_z_m: Optional[np.ndarray] = None
    ball_z_valid: Optional[np.ndarray] = None
    ball_in_play: Optional[np.ndarray] = None

    def __post_init__(self):
        from v2.contracts.invariants import check_match
        check_match(self)
        for name in ('timestamps', 'source_timestamps', 'xy', 'valid', 'row_present',
                     'ball_conflict', 'on_pitch', 'velocity', 'velocity_valid'):
            object.__setattr__(self, name, protected(getattr(self, name)))
        for name in ('ball_z_m', 'ball_z_valid', 'ball_in_play'):
            val = getattr(self, name)
            if val is not None:
                object.__setattr__(self, name, protected(val))
        for name in ('keys', 'players', 'events'):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        object.__setattr__(self, 'directions', freeze(self.directions))
        object.__setattr__(self, 'provenance', freeze(self.provenance))

    @property
    def team_ids(self):
        return tuple(dict.fromkeys(p.team_id for p in self.players))

    def frame(self, index):
        if not isinstance(index, int) or not 0 <= index < len(self.keys):
            raise IndexError('frame index outside observed match')
        period, fid = self.keys[index]
        def state(j):
            return {'xy_m': self.xy[index, j].tolist() if self.valid[index, j] else None,
                    'velocity_mps': self.velocity[index, j].tolist() if self.velocity_valid[index, j] else None,
                    'observed': bool(self.valid[index, j])}
        z_m = (
            float(self.ball_z_m[index])
            if (self.ball_z_m is not None and self.ball_z_valid is not None and self.ball_z_valid[index])
            else None
        )
        in_play = (
            None
            if (self.ball_in_play is None or self.ball_in_play[index] == -1)
            else bool(self.ball_in_play[index])
        )
        missing_rows = (
            {team: not bool(self.row_present[index, 0]) for team in self.team_ids}
            if self.row_present.shape[1] == 1
            else {team: not bool(self.row_present[index, j]) for j, team in enumerate(self.team_ids)}
        )
        return {'provider': self.provider, 'match_id': self.match_id,
                'version': self.version, 'pitch_dimensions_m': [self.pitch_length_m, self.pitch_width_m],
                'provenance': {'source_convention': self.provenance['source_convention'],
                               'transform_version': self.provenance['transform_version'],
                               'velocity_method': self.provenance['kinematics']},
                'period': period, 'source_frame_id': fid,
                'source_timestamp_s': float(self.timestamps[index]),
                'attacking_direction': {s: self.directions.get((period, s), 'unknown') for s in self.team_ids},
                'direction_provenance': {s: next(({'kind': k, 'evidence': e} for p,t,k,e in self.provenance['direction_sources'] if p == period and t == s), {'kind': 'unknown', 'evidence': None}) for s in self.team_ids},
                'pitch_provenance': {'status': self.provenance['pitch_status'], 'source': self.provenance['pitch_source']},
                'observed_player_count': int(self.valid[index, :-1].sum()),
                'possession_team': None,
                'players': {p.player_id: dict(state(j), team_id=p.team_id,
                            on_pitch=None if self.on_pitch[index, j] == -1 else bool(self.on_pitch[index, j]))
                            for j, p in enumerate(self.players)},
                'ball': dict(state(-1), z_m=z_m, source=self.provider),
                'event_ids': [e.event_id for e in self.events if e.start.status in ('exact', 'aligned_within_tolerance') and e.start.index == index],
                'quality_flags': {'missing_team_rows': missing_rows,
                                  'ball_conflict': bool(self.ball_conflict[index]),
                                  'ball_in_play': in_play}}
