"""Use sealed 052 layout and 051 exact observations with the static join."""
import hmac
import sqlite3
from xml.parsers import expat

from ...phase2_051.source.positions_051 import MATCH, PERIODS, REAL, checkpoint, digest, encode
from ...phase2_051.source.positions_051 import file_digest, merge, stamp
from ...phase2_052.source.index_052 import SCHEMA, publish_manifest
from ...phase2_052.source.positions_052 import ObservedPositions, PARENTS, measure, scan
from .roster_056 import OFFICIALS, token


class Tracking(ObservedPositions):
    def __init__(self, db, key, roster, literal):
        super().__init__(db, None, ())
        self.key, self.roster, self.literal = key, roster, literal

    def start(self, tag, attrs):
        if tag == 'MetaData':
            if attrs.keys() != {'MatchId', 'Type'} or attrs['MatchId'] != MATCH:
                raise ValueError('TRACKING_METADATA')
            if attrs['Type'].encode() != self.literal:
                raise ValueError('TRACKING_TYPE_FIXTURE_MISMATCH')
            if not self.path or self.path[-1] != PARENTS[tag] or tag in self.envelope:
                raise ValueError('TRACKING_METADATA_LAYOUT')
            self.path.append(tag)
            self.envelope.add(tag)
            return
        super().start(tag, attrs)

    def open_group(self, attrs):
        period = PERIODS.get(attrs['GameSection'])
        if period is None:
            raise ValueError('INVALID_PERIOD')
        team, person = attrs['TeamId'].strip(), attrs['PersonId'].strip()
        person_key = token(self.key, 'person', person)
        team_key = token(self.key, 'team', team)
        record = self.roster['players'].get(person_key)
        if team.casefold() == 'ball':
            if record is not None or self.ball not in (None, person_key):
                raise ValueError('BALL_ID_CONFLICT')
            self.ball, slot = person_key, 'ball'
        elif team in OFFICIALS or team_key in self.roster['official_teams']:
            if record is not None or self.ball == person_key:
                raise ValueError('OFFICIAL_ID_CONFLICT')
            self.official_sets += 1
            slot = None
        elif record is not None and team_key == record[0] and self.ball != person_key:
            slot = record[1]
            self.slots[person_key] = slot
        else:
            raise ValueError('UNVERIFIED_TRACKING_ROLE')
        self.group, self.previous = (period, slot), (-1, -1)


class FullDigestParser:
    """Preserve the full byte ledger even if the XML cannot be admitted."""
    def __init__(self, parser, audit):
        self.parser, self.audit, self.error = parser, audit, None

    def Parse(self, chunk, final):
        if self.error is not None:
            return
        try:
            self.parser.Parse(chunk, final)
        except (ValueError, expat.ExpatError, sqlite3.Error) as exc:
            code = str(exc) if type(exc) is ValueError and str(exc).isascii() and str(exc).isupper() else type(exc).__name__
            self.error = code
            self.audit['structural_errors'] = [[code, self.parser.CurrentByteIndex]]


def build(source, directory, limits, deadline, audit, roster, key, literal, roster_sha):
    directory.mkdir()
    path = directory / 'rows.sqlite'
    db = sqlite3.connect(path)
    try:
        db.executescript(SCHEMA)
        tracking = Tracking(db, key, roster, literal)
        parser = FullDigestParser(tracking.parser, audit)
        source_hash = scan(source, parser, limits['stat_fingerprint'], deadline, audit)
        if not hmac.compare_digest(source_hash, limits['prior_local_sha256']):
            raise ValueError('SOURCE_SHA256_MISMATCH')
        audit['historical_sha_matched'] = True
        if parser.error:
            raise ValueError(parser.error)
        counts, origin = merge(db, MATCH, deadline)
        sizes = {side: sum(slot.startswith(side) for slot in tracking.slots.values())
                 for side in ('home', 'away')}
        audit.update(observed_slots=sizes, official_framesets=tracking.official_sets,
                     measured_ball_frames=tracking.measured_ball_frames, active_ball_frames=tracking.active_ball_frames)
        if (sorted(sizes.values()) != [20, 20] or tracking.official_sets != 6
                or not tracking.measured_ball_frames or not tracking.active_ball_frames
                or counts != {'1': 70708, '2': 75259}):
            raise ValueError('TRACKING_HISTORICAL_INVENTORY')
        spans = db.execute('SELECT period,min(frame),max(frame),min(ts),max(ts) FROM rows GROUP BY period').fetchall()
        if spans != [(1, 10000, 80707, 0, 2828280000), (2, 100000, 175258, 3930760000, 6941080000)]:
            raise ValueError('TRACKING_HISTORICAL_CLOCKS')
        db.execute('DROP TABLE samples')
        db.execute('CREATE UNIQUE INDEX ranked ON rows(rank, period, frame, ts)')
        db.execute('CREATE UNIQUE INDEX clocked ON rows(period, ts, frame)')
        db.commit()
    finally:
        db.close()
    checkpoint(deadline)
    slots = sorted(tracking.slots.values())
    semantics = {'pitch_m': [105, 68], 'coordinates': 'source_centred_metres', 'slots': slots,
                 'roster_ready_sha256': roster_sha, 'official_framesets': tracking.official_sets}
    manifest = {
        'schema': 'rton.empirical.idsse_index.v051', 'kind': REAL, 'match_id': MATCH,
        'counts': counts, 'origin_utc_us': origin, 'source_bytes': audit['source_bytes'],
        'source_stat': limits['stat_fingerprint'], 'tracking_sha256': source_hash,
        'match_fingerprint_sha256': digest(encode([MATCH, source_hash, semantics])),
        'semantics_sha256': digest(encode(semantics)), 'events_read': 0,
        'indexed_observations': tracking.entries, 'slots': slots,
        'database_sha256': file_digest(path), 'database_stat': stamp(path.stat()),
        'official_checksum_verified': False,
    }
    return publish_manifest(directory, manifest, deadline)
