"""Audit the entire XML stream and keep a local projection for offline review."""
import hashlib
import re
import sqlite3
from xml.parsers import expat

from ...phase2_051.source.positions_051 import MATCH, PERIODS, clock, encode, file_digest, measure
from ...phase2_052.source.positions_052 import ATTRIBUTES, BALL_FIELDS, FRAME_ATTRIBUTES, PARENTS, scan
from ...phase2_056.source.roster_056 import OFFICIALS, token

FIELDS = ('N', 'T', 'X', 'Y', 'Z', 'BallStatus')
STAGE = """
PRAGMA page_size = 4096;
PRAGMA max_page_count = 262144;
PRAGMA cache_size = -16384;
PRAGMA journal_mode = OFF;
CREATE TABLE groups (offset INTEGER PRIMARY KEY, period INTEGER, person_token TEXT,
    team_token TEXT, role TEXT, slot TEXT, quarantine INTEGER, frames INTEGER, sha TEXT);
CREATE TABLE frames (offset INTEGER PRIMARY KEY, group_offset INTEGER, n INTEGER,
    ts INTEGER, payload BLOB, projected BLOB);
"""
ID = re.compile(r'[A-Za-z0-9_-]{1,96}')


def metric(value):
    if value is None or value.strip().lower() in ('', 'nan'):
        return None
    return measure(value.strip())


def reading(raw):
    x, y, z = (metric(v) for v in raw[2:5])
    status = (raw[5] or '').strip()
    if status:
        status = metric(status)
        if status not in ('0/1', '1/1'):
            raise ValueError('invalid status')
    return [x, y, z, {'0/1': False, '1/1': True}.get(status)]


class Tracking:
    def __init__(self, db, key, roster, literal):
        self.db, self.key, self.roster, self.literal = db, key, roster, literal
        self.path, self.envelope, self.keys, self.roles = [], set(), {}, {}
        self.categories, self.periods, self.bad_groups = {}, {}, set()
        self.group = None
        self.global_error = False
        self.group_count = self.frame_count = self.nonroster = 0
        self.measured_ball = self.active_ball = 0
        self.parser = expat.ParserCreate(namespace_separator=' ')
        self.parser.StartElementHandler = self.start
        self.parser.EndElementHandler = self.end
        self.parser.CharacterDataHandler = self.text
        self.parser.StartDoctypeDeclHandler = self.forbidden
        self.parser.EntityDeclHandler = self.forbidden
        self.parser.ExternalEntityRefHandler = self.forbidden
        self.parser.ProcessingInstructionHandler = self.forbidden

    @staticmethod
    def forbidden(*_):
        raise ValueError('FORBIDDEN_XML')

    def note(self, category, fatal=False):
        offset = self.parser.CurrentByteIndex
        count, _, hasher = self.categories.setdefault(category, (0, offset, hashlib.sha256()))
        hasher.update(encode([offset, self.group['offset'] if self.group else None]) + b'\n')
        self.categories[category] = count + 1, self.categories[category][1], hasher
        if fatal and self.group is not None:
            self.bad_groups.add(self.group['offset'])
        elif fatal:
            self.global_error = True

    def text(self, value):
        if value.strip():
            self.note('unexpected_xml_text', True)

    def start(self, tag, attrs):
        parent = self.path[-1] if self.path else ''
        if len(self.path) >= 32:
            raise ValueError('XML_DEPTH_LIMIT')
        self.path.append(tag)
        if tag == 'FrameSet' and parent == 'Positions' and self.group is None:
            self.open_group(attrs)
        elif tag == 'Frame' and parent == 'FrameSet' and self.group is not None:
            self.frame(attrs)
        elif tag not in PARENTS or PARENTS[tag] != parent or tag in ('Frame', 'FrameSet'):
            self.note('unexpected_layout', True)
        else:
            self.metadata(tag, attrs)

    def metadata(self, tag, attrs):
        if tag in self.envelope:
            self.note('envelope_cardinality', True)
        self.envelope.add(tag)
        if attrs.keys() != ATTRIBUTES[tag]:
            self.note('envelope_attributes', True)
        if tag == 'MetaData':
            if attrs.get('MatchId') != MATCH:
                self.note('match_id_mismatch', True)
            if attrs.get('Type', '').encode() != self.literal:
                self.note('type_differs_from_fixture')
        if tag == 'PitchSize':
            try:
                valid = [metric(attrs.get(axis)) for axis in ('X', 'Y')] == ['105/1', '68/1']
            except ValueError:
                valid = False
            if not valid:
                self.note('measurement_pitch_unresolved', True)

    def identity(self, kind, raw, *, fatal):
        value = (raw or '').strip()
        if not ID.fullmatch(value):
            self.note(('malformed_' if value else 'missing_') + kind + '_id', fatal)
            return None
        return token(self.key, kind, value)

    def classify(self, person, team, team_value):
        record = self.roster['players'].get(person)
        if team_value.casefold() == 'ball':
            if record is not None:
                self.note('ball_player_conflict', True)
            return 'ball', 'ball'
        official = team_value in OFFICIALS or team in self.roster['official_teams']
        if record is not None:
            if team != record[0]:
                self.note('roster_team_mismatch')
            if official:
                self.note('roster_official_team_marker')
            return 'roster_player', record[1]
        if person is None:
            return 'unresolved_person', None
        self.nonroster += 1
        return ('corroborated_official' if official else 'nonroster_excluded'), None

    def open_group(self, attrs):
        if self.group_count >= 256:
            raise ValueError('GROUP_STAGE_LIMIT')
        offset = self.parser.CurrentByteIndex
        period = PERIODS.get(attrs.get('GameSection', '').strip())
        self.group_count += 1
        self.group = {'offset': offset, 'period': period, 'frames': 0, 'previous': (-1, -1),
                      'hasher': hashlib.sha256(), 'depth': len(self.path), 'seen_frames': set()}
        if period is None:
            self.note('unsupported_period', True)
        counts = self.periods.setdefault(str(period), {'groups': 0, 'frames': 0})
        counts['groups'] += 1
        if attrs.keys() - ATTRIBUTES['FrameSet']:
            self.note('unknown_group_attributes', True)
        if attrs.get('MatchId') != MATCH:
            self.note('match_id_mismatch', True)
        if 'PitchSize' not in self.envelope:
            self.note('missing_pitch_before_group', True)
        team_value = attrs.get('TeamId', '').strip()
        person = self.identity('person', attrs.get('PersonId'), fatal=True)
        team = self.identity('team', attrs.get('TeamId'), fatal=False)
        role, slot = self.classify(person, team, team_value)
        self.note(role)
        self.group.update(person=person, team=team, role=role, slot=slot)
        self.check_identity(person, period, role)

    def check_identity(self, person, period, role):
        if person is None:
            return
        offset = self.group['offset']
        key = period, person
        if key in self.keys:
            self.note('duplicate_group', True)
            self.bad_groups.add(self.keys[key])
        else:
            self.keys[key] = offset
        self.roles.setdefault(person, []).append((role, offset))
        ball = self.roles.get('ball', [])
        if role == 'ball':
            for other, prior in ball:
                if other != person:
                    self.note('multiple_ball_identities', True)
                    self.bad_groups.add(prior)
            self.roles.setdefault('ball', []).append((person, offset))
        conflicting = [prior for kind, prior in self.roles[person]
                       if (kind == 'ball') != (role == 'ball')]
        if conflicting:
            self.note('conflicting_ball_and_nonball_role', True)
            self.bad_groups.update(conflicting)

    def frame(self, attrs):
        group, offset = self.group, self.parser.CurrentByteIndex
        group['frames'] += 1
        self.frame_count += 1
        counts = self.periods[str(group['period'])]
        counts['frames'] += 1
        raw = [attrs.get(name) for name in FIELDS]
        if any(value is not None and len(value) > 96 for value in raw):
            self.note('oversize_measurement_field', True)
            raw = [value[:96] if value else value for value in raw]
        ball = group['role'] == 'ball'
        if attrs.keys() - (FRAME_ATTRIBUTES | BALL_FIELDS):
            self.note('unknown_measurement_attributes', True)
        if not ball and attrs.keys() & BALL_FIELDS:
            self.note('ball_fields_on_nonball', True)
        n, ts = self.keys_for_frame(raw, counts)
        try:
            payload = reading(raw)
        except ValueError:
            self.note('invalid_measurement_or_ball_status', True)
            payload = None
        if ball and payload is not None:
            status = {True: 'active', False: 'inactive', None: 'missing'}[payload[3]]
            tally = counts.setdefault('ball_status', {})
            tally[status] = tally.get(status, 0) + 1
            if all(value is not None for value in payload[:3]):
                self.measured_ball += 1
            if payload[3] is True:
                self.active_ball += 1
        projected = encode(raw)
        group['hasher'].update(encode([offset, raw]) + b'\n')
        self.db.execute('INSERT INTO frames VALUES (?,?,?,?,?,?)',
                        (offset, group['offset'], n, ts, encode(payload), projected))

    def keys_for_frame(self, raw, counts):
        n = ts = None
        if re.fullmatch(r'[0-9]{1,12}', raw[0] or ''):
            n = int(raw[0])
        else:
            self.note('invalid_frame_id', True)
        try:
            ts = clock(raw[1] or '')
        except ValueError:
            self.note('invalid_clock', True)
        if n is not None and ts is not None:
            previous_n, previous_ts = self.group['previous']
            if n in self.group['seen_frames']:
                self.note('duplicate_frame', True)
            elif n < previous_n or ts <= previous_ts:
                self.note('nonincreasing_frame_or_clock', True)
            if len(self.group['seen_frames']) >= 200000:
                raise ValueError('FRAMESET_STAGE_LIMIT')
            self.group['seen_frames'].add(n)
            self.group['previous'] = n, ts
            for name, value in (('frame', n), ('clock_utc_us', ts)):
                counts[name + '_min'] = min(counts.get(name + '_min', value), value)
                counts[name + '_max'] = max(counts.get(name + '_max', value), value)
        return n, ts

    def end(self, tag):
        if tag == 'FrameSet' and self.group and self.group['depth'] == len(self.path):
            self.store_group()
        self.path.pop()

    def store_group(self):
        group = self.group
        if not group['frames']:
            self.note('empty_group', True)
        self.db.execute('INSERT INTO groups VALUES (?,?,?,?,?,?,?,?,?)',
                        (group['offset'], group['period'], group['person'], group['team'],
                         group['role'], group['slot'], 0, group['frames'], group['hasher'].hexdigest()))
        self.group = None

    def finish(self, audit):
        if not {'PutDataRequest', 'Positions', 'MetaData', 'PitchSize'} <= self.envelope or not self.group_count:
            self.note('incomplete_envelope', True)
        if self.group is not None:
            self.bad_groups.add(self.group['offset'])
            self.store_group()
        self.db.executemany('UPDATE groups SET quarantine=1 WHERE offset=?',
                            ((offset,) for offset in self.bad_groups))
        coverage = self.db.execute("SELECT period, substr(slot,1,4), count(DISTINCT slot) "
                                   "FROM groups WHERE role='roster_player' AND quarantine=0 GROUP BY 1,2")
        audit.update(categories={name: {'count': count, 'first_offset': first, 'evidence_sha256': hashed.hexdigest()}
                                 for name, (count, first, hashed) in self.categories.items()},
                     groups=self.group_count, frames=self.frame_count, periods=self.periods,
                     nonroster_exclusions=self.nonroster, measured_ball_frames=self.measured_ball,
                     active_ball_frames=self.active_ball, quarantined_groups=len(self.bad_groups),
                     roster_coverage=coverage.fetchall(), global_structural_error=self.global_error,
                     coordinate_units='source_centred_metres')


class AuditParser:
    def __init__(self, parser, audit):
        self.parser, self.audit = parser, audit
        self.complete = False

    @property
    def CurrentByteIndex(self):
        return self.parser.CurrentByteIndex

    def Parse(self, chunk, final):
        if 'parser_stop' in self.audit:
            return
        try:
            self.parser.Parse(chunk, final)
            self.complete = final
        except expat.ExpatError as exc:
            self.audit['parser_stop'] = {'category': 'xml_syntax', 'code': exc.code,
                                         'offset': self.parser.ErrorByteIndex}
        except ValueError as exc:
            self.audit['parser_stop'] = {'category': str(exc).lower(), 'offset': self.CurrentByteIndex}


def parse_stage(source, stage, entry, deadline, audit, roster, key, literal):
    db = sqlite3.connect(stage)
    try:
        db.executescript(STAGE)
        tracking = Tracking(db, key, roster, literal)
        parser = AuditParser(tracking.parser, audit)
        try:
            actual = scan(source, parser, entry['stat_fingerprint'], deadline, audit)
            audit['historical_sha_matched'] = actual == entry['prior_local_sha256']
        finally:
            tracking.finish(audit)
            db.commit()
            stop = audit.get('parser_stop')
            audit.update(structural_complete=parser.complete,
                         hash_only_bytes=max(0, audit['source_bytes'] - stop['offset']) if stop else 0)
    finally:
        db.close()
    audit['stage_sha256'] = file_digest(stage)


