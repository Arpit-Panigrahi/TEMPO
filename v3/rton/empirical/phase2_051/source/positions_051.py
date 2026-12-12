"""Streaming ingest for the documented IDSSE positions layout."""
import hashlib
import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from itertools import groupby
from xml.parsers import expat

LIMIT = 2**31
MATCH = 'DFL-MAT-J03WMX'
TRACKING = 'DFL_04_03_positions_raw_observed_DFL-COM-000001_DFL-MAT-J03WMX.xml'
REAL = 'idsse_tracking_measurement'
PERIODS = {'firstHalf': 1, 'secondHalf': 2}
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def stamp(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def checkpoint(deadline):
    if time.monotonic() >= deadline:
        raise ValueError('INDEX_DEADLINE')


def rational(value):
    return f'{value.numerator}/{value.denominator}'


def measure(value):
    if value is None or value == '':
        return None
    try:
        parsed = Decimal(value)
        if not parsed.is_finite() or abs(parsed) > 10000 or abs(parsed.as_tuple().exponent) > 12:
            raise ValueError('INVALID_MEASUREMENT')
        return rational(Fraction(parsed))
    except InvalidOperation as exc:
        raise ValueError('INVALID_MEASUREMENT') from exc


def clock(value):
    if not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)', value):
        raise ValueError('INVALID_CLOCK')
    time_delta = datetime.fromisoformat(value.replace('Z', '+00:00')) - EPOCH
    return (time_delta.days * 86400 + time_delta.seconds) * 1_000_000 + time_delta.microseconds


class Positions:
    def __init__(self, db, teams, excluded):
        if teams is not None and (sorted(teams.values()) != ['away', 'home'] or set(teams) & set(excluded)):
            raise ValueError('TEAM_MAPPING')
        self.db = db
        self.teams = None if teams is None else dict(teams)
        self.groups = {}
        self.official_sets = 0
        self.excluded = frozenset(excluded)
        self.depth = 0
        self.group = None
        self.slots = {}
        self.ball = None
        self.entries = 0
        self.parser = expat.ParserCreate()
        self.parser.StartElementHandler = self.start
        self.parser.EndElementHandler = self.end
        self.parser.CharacterDataHandler = self.text
        self.parser.StartDoctypeDeclHandler = self.forbidden
        self.parser.EntityDeclHandler = self.forbidden
        self.parser.ExternalEntityRefHandler = self.forbidden
        self.parser.ProcessingInstructionHandler = self.forbidden

    @staticmethod
    def forbidden(*args):
        raise ValueError('FORBIDDEN_XML_CONSTRUCT')

    @staticmethod
    def text(value):
        if value.strip():
            raise ValueError('UNEXPECTED_XML_TEXT')

    def start(self, tag, attrs):
        layout = ('PutDataRequest', 'Positions', 'FrameSet', 'Frame')
        if self.depth >= len(layout) or tag != layout[self.depth]:
            raise ValueError('UNEXPECTED_TRACKING_LAYOUT')
        self.depth += 1
        if tag == 'FrameSet':
            self.open_group(attrs)
        elif tag == 'Frame':
            self.frame(attrs)

    def end(self, tag):
        self.depth -= 1

    def open_group(self, attrs):
        period = PERIODS.get(attrs.get('GameSection'))
        team, player = attrs.get('TeamId', ''), attrs.get('PersonId', '')
        if period is None or not re.fullmatch('[A-Za-z0-9_-]{1,96}', player):
            raise ValueError('INVALID_FRAMESET')
        if team == 'BALL':
            if self.ball is not None and self.ball != player or player in self.slots:
                raise ValueError('BALL_ID_CONFLICT')
            self.ball = player
            slot = 'ball'
        elif team in self.excluded or (self.teams is None and team in {'REFEREE', 'Referee', 'DFL-CLU-REF'}):
            self.official_sets += 1
            slot = None
        elif self.teams is None and re.fullmatch(r'DFL-CLU-[A-Z0-9]+', team) and player != self.ball:
            if len(self.groups) >= 8 and team not in self.groups:
                raise ValueError('SOURCE_TEAM_GROUP_LIMIT')
            self.groups.setdefault(team, f'team{len(self.groups)}_')
            slot = self.player_slot(self.groups[team], player)
        elif self.teams is not None and team in self.teams and player != self.ball:
            slot = self.player_slot(self.teams[team], player)
        else:
            raise ValueError('UNAPPROVED_TEAM_OR_ENTITY')
        self.group = period, slot
        self.previous = (-1, -1)

    def player_slot(self, alias, player):
        if player not in self.slots:
            count = sum(slot.startswith(alias) for slot in self.slots.values())
            if count >= 64:
                raise ValueError('ROSTER_LIMIT')
            self.slots[player] = f'{alias}{count:02}'
        slot = self.slots[player]
        if not slot.startswith(alias):
            raise ValueError('TEAM_ID_CONFLICT')
        return slot

    def frame(self, attrs):
        period, slot = self.group
        frame_id = attrs.get('N', '')
        if not re.fullmatch('[0-9]{1,12}', frame_id):
            raise ValueError('INVALID_SOURCE_FRAME_ID')
        frame_id, time_us = int(frame_id), clock(attrs.get('T', ''))
        if frame_id <= self.previous[0] or time_us <= self.previous[1]:
            raise ValueError('FRAMESET_ORDER')
        self.previous = frame_id, time_us
        if slot is None:
            return
        x, y = (measure(attrs.get(axis)) for axis in ('X', 'Y'))
        z = measure(attrs.get('Z')) if slot == 'ball' else None
        status = attrs.get('BallStatus') if slot == 'ball' else None
        if status not in (None, '', '0', '1'):
            raise ValueError('INVALID_BALL_STATUS')
        payload = [x, y, z, {'0': False, '1': True}.get(status)]
        self.db.execute('INSERT INTO samples VALUES (?,?,?,?,?,?)',
                        (period, frame_id, slot, time_us, self.parser.CurrentByteIndex, encode(payload)))
        self.entries += 1


def scan(source, parser, expected_stat, byte_limit, deadline, audit):
    import os

    hasher = hashlib.sha256()
    try:
        with source.open('rb', buffering=0) as stream:
            audit['source_opens'] = 1
            info = os.fstat(stream.fileno())
            opened = stamp(info)
            if opened[:4] != expected_stat[:4] or info.st_nlink != 1 or stamp(source.stat()) != expected_stat:
                raise ValueError('SOURCE_STAT_CHANGED_BEFORE_SCAN')
            while audit['source_bytes'] < expected_stat[2]:
                checkpoint(deadline)
                count = min(65536, expected_stat[2] - audit['source_bytes'],
                            byte_limit - audit['source_bytes'])
                if count <= 0:
                    raise ValueError('SOURCE_BYTE_LIMIT')
                chunk = stream.read(count)
                if not chunk:
                    raise ValueError('SOURCE_SHORT_READ')
                audit['source_bytes'] += len(chunk)
                hasher.update(chunk)
                parser.Parse(chunk, False)
            parser.Parse(b'', True)
            if stamp(os.fstat(stream.fileno())) != opened or stamp(source.stat()) != expected_stat:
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


def joined(group):
    players, offsets = {}, {}
    ball = {'xyz': None, 'active': None, 'conflict': False}
    clocks = set()
    for _, _, slot, ts, offset, payload in group:
        clocks.add(ts)
        offsets[slot] = offset
        x, y, z, active = json.loads(payload)
        if slot == 'ball':
            ball = {'xyz': [x, y, z] if None not in (x, y, z) else None,
                    'active': active, 'conflict': False}
        elif None not in (x, y):
            players[slot] = [x, y]
    if len(clocks) != 1:
        raise ValueError('SOURCE_CLOCK_CONFLICT')
    return clocks.pop(), players, ball, offsets


def merge(db, match, deadline):
    origin = db.execute('SELECT min(ts) FROM samples').fetchone()[0]
    if origin is None:
        raise ValueError('EMPTY_TRACKING')
    counts, last = {}, {}
    data = db.execute('SELECT * FROM samples ORDER BY period, frame, slot')
    for (period, frame), group in groupby(data, lambda item: item[:2]):
        checkpoint(deadline)
        ts, players, ball, offsets = joined(group)
        if ts <= last.get(period, -1):
            raise ValueError('JOINED_CLOCK_ORDER')
        last[period] = ts
        elapsed = ts - origin
        payload = encode({'period': period, 'source_frame_id': frame, 'cutoff_us': elapsed,
                          'players': players, 'ball': ball, 'source_offsets': offsets})
        rank = digest(f'3504|{match}|{period}|{frame}'.encode('utf-8'))
        db.execute('INSERT INTO rows VALUES (?,?,?,?,?,?)',
                   (period, frame, elapsed, rank, payload, digest(payload)))
        counts[str(period)] = counts.get(str(period), 0) + 1
    return counts, origin
