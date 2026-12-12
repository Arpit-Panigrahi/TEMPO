"""Strict envelope for the 052 diagnostic specimen."""
import hashlib
import os
import sqlite3
from xml.parsers import expat

from v3.rton.empirical.phase2_051.source.positions_051 import (
    MATCH, Positions, checkpoint, measure, stamp,
)

PARENTS = {'PutDataRequest': '', 'Positions': 'PutDataRequest', 'MetaData': 'Positions',
           'PitchSize': 'MetaData', 'FrameSet': 'Positions', 'Frame': 'FrameSet'}
ATTRIBUTES = {
    'PutDataRequest': {'MessageTime', 'RequestId', 'TransmissionComplete', 'TransmissionSuspended'},
    'Positions': {'EventTime'},
    'MetaData': {'MatchId', 'Type'},
    'PitchSize': {'X', 'Y'},
    'FrameSet': {'GameSection', 'MatchId', 'PersonId', 'TeamId'},
}
FRAME_ATTRIBUTES = frozenset({'N', 'T', 'X', 'Y', 'A', 'D', 'M', 'S'})
BALL_FIELDS = frozenset({'Z', 'BallStatus', 'BallPossession'})


class ObservedPositions(Positions):
    def __init__(self, db, teams, audit):
        super().__init__(db, teams, ())
        self.audit = audit
        self.path = []
        self.envelope = set()
        self.group_keys = set()
        self.group_frames = 0
        self.active_ball_frames = 0
        self.measured_ball_frames = 0
        self.parser = expat.ParserCreate(namespace_separator=' ')
        self.parser.StartElementHandler = self.start
        self.parser.EndElementHandler = self.end
        self.parser.CharacterDataHandler = self.text
        self.parser.StartDoctypeDeclHandler = self.forbidden
        self.parser.EntityDeclHandler = self.forbidden
        self.parser.ExternalEntityRefHandler = self.forbidden
        self.parser.ProcessingInstructionHandler = self.forbidden

    def start(self, tag, attrs):
        parent = self.path[-1] if self.path else ''
        if tag not in PARENTS or PARENTS[tag] != parent:
            raise ValueError('UNEXPECTED_TRACKING_LAYOUT')
        self.path.append(tag)
        if tag == 'Frame':
            self.accept_frame(attrs)
            return
        if attrs.keys() != ATTRIBUTES[tag]:
            raise ValueError('UNEXPECTED_TRACKING_ATTRIBUTES')
        if tag == 'FrameSet':
            self.accept_group(attrs)
            return
        if tag in self.envelope:
            raise ValueError('TRACKING_ENVELOPE_CARDINALITY')
        self.envelope.add(tag)
        if tag == 'MetaData':
            if attrs['MatchId'] != MATCH:
                raise ValueError('TRACKING_MATCH_ID')
            if attrs['Type'].casefold() not in {'raw', 'observed', 'raw_observed', 'rawobserved'}:
                raise ValueError('TRACKING_PAYLOAD_ROLE')
        if tag == 'PitchSize' and tuple(measure(attrs[axis]) for axis in ('X', 'Y')) != ('105/1', '68/1'):
            raise ValueError('TRACKING_PITCH')

    def accept_group(self, attrs):
        if 'PitchSize' not in self.envelope:
            raise ValueError('TRACKING_PITCH_REQUIRED')
        if attrs['MatchId'] != MATCH:
            raise ValueError('TRACKING_MATCH_ID')
        team = attrs['TeamId']
        if team.casefold() == 'ball':
            attrs = {**attrs, 'TeamId': 'BALL'}
        key = attrs['GameSection'], attrs['PersonId']
        if key in self.group_keys or len(self.group_keys) >= 128:
            raise ValueError('TRACKING_GROUP_INVENTORY')
        self.group_keys.add(key)
        self.open_group(attrs)
        self.group_frames = 0

    def accept_frame(self, attrs):
        is_ball = self.group[1] == 'ball'
        allowed = FRAME_ATTRIBUTES | BALL_FIELDS if is_ball else FRAME_ATTRIBUTES
        if not {'N', 'T'} <= attrs.keys() <= allowed:
            raise ValueError('UNEXPECTED_TRACKING_ATTRIBUTES')
        if is_ball:
            self.active_ball_frames += attrs.get('BallStatus') == '1'
            self.measured_ball_frames += all(attrs.get(axis) not in (None, '') for axis in ('X', 'Y', 'Z'))
        self.frame(attrs)
        self.group_frames += 1

    def end(self, tag):
        if tag == 'FrameSet' and not self.group_frames:
            raise ValueError('EMPTY_FRAMESET')
        if tag == 'Positions' and (not self.group_keys or 'PitchSize' not in self.envelope):
            raise ValueError('INCOMPLETE_TRACKING_ENVELOPE')
        if tag == 'PutDataRequest' and 'Positions' not in self.envelope:
            raise ValueError('INCOMPLETE_TRACKING_ENVELOPE')
        self.path.pop()


def scan(source, parser, expected_stat, deadline, audit):
    hasher = hashlib.sha256()
    try:
        with source.open('rb', buffering=0) as stream:
            audit['source_opens'] += 1
            info = os.fstat(stream.fileno())
            opened = stamp(info)
            if opened[:4] != expected_stat[:4] or info.st_nlink != 1 or stamp(source.lstat()) != expected_stat:
                raise ValueError('SOURCE_STAT_CHANGED_BEFORE_SCAN')
            while audit['source_bytes'] < expected_stat[2]:
                checkpoint(deadline)
                audit['source_reads'] += 1
                chunk = stream.read(min(65536, expected_stat[2] - audit['source_bytes']))
                if not chunk:
                    raise ValueError('SOURCE_SHORT_READ')
                audit['source_bytes'] += len(chunk)
                hasher.update(chunk)
                parser.Parse(chunk, False)
            parser.Parse(b'', True)
            if stamp(os.fstat(stream.fileno())) != opened or stamp(source.lstat()) != expected_stat:
                raise ValueError('SOURCE_STAT_CHANGED_AFTER_SCAN')
    except (expat.ExpatError, sqlite3.IntegrityError) as exc:
        audit['parser_offset'] = parser.ErrorByteIndex
        raise ValueError('MALFORMED_OR_DUPLICATE_TRACKING') from exc
    except ValueError:
        audit['parser_offset'] = parser.CurrentByteIndex
        raise
    finally:
        audit['stream_sha256'] = hasher.hexdigest()
    return hasher.hexdigest()
