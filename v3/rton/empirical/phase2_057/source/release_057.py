"""Construct the frozen row index from a reviewed stage without opening XML."""
import hashlib
import sqlite3
from contextlib import closing
from time import monotonic

from ...phase2_051.source.positions_051 import MATCH, REAL, checkpoint, digest, encode, file_digest, merge, stamp
from ...phase2_052.source.index_052 import SCHEMA, publish_manifest
from .pins_057 import ROSTER_056

EXPECTED_COUNTS = {'1': 70708, '2': 75259}
EXPECTED_SPANS = [(1, 10000, 80707, 0, 2828280000), (2, 100000, 175258, 3930760000, 6941080000)]


def stage_gate(audit):
    if not audit['historical_sha_matched'] or not audit['structural_complete']:
        raise ValueError('TRACKING_IDENTITY_OR_STRUCTURE')
    if audit['quarantined_groups'] or audit['global_structural_error']:
        raise ValueError('UNRESOLVED_QUARANTINE')
    if (audit['nonroster_exclusions'] != 6 or audit['categories'].get('ball', {}).get('count') != 2
            or not audit['measured_ball_frames'] or not audit['active_ball_frames']):
        raise ValueError('TRACKING_HISTORICAL_INVENTORY')


def verify_shared_clock(db, audit):
    hasher = hashlib.sha256()
    count, first = 0, None
    for period, frame, offset in db.execute(
            'SELECT period,frame,min(offset) FROM samples GROUP BY period,frame HAVING min(ts)<>max(ts)'):
        first = offset if first is None else min(first, offset)
        count += 1
        hasher.update(encode([period, frame, offset]) + b'\n')
    if count:
        audit['categories']['cross_group_clock_conflict'] = {
            'count': count, 'first_offset': first, 'evidence_sha256': hasher.hexdigest()}
        raise ValueError('SOURCE_CLOCK_CONFLICT')

def build_index(stage, directory, entry, audit, deadline):
    stage_gate(audit)
    if file_digest(stage) != audit['stage_sha256']:
        raise ValueError('STAGE_DIGEST_MISMATCH')
    directory.mkdir()
    path = directory / 'rows.sqlite'
    with closing(sqlite3.connect(path, uri=True)) as db:
        db.executescript(SCHEMA)
        db.execute('ATTACH DATABASE ? AS stage', (stage.as_uri() + '?mode=ro&immutable=1',))
        slots = [row[0] for row in db.execute("SELECT DISTINCT slot FROM stage.groups WHERE role='roster_player' ORDER BY slot")]
        if sum(s.startswith('home') for s in slots) != 20 or sum(s.startswith('away') for s in slots) != 20:
            raise ValueError('TRACKING_ROSTER_INVENTORY')
        db.set_progress_handler(lambda: int(deadline <= monotonic()), 10000)
        inserted = db.execute('INSERT INTO samples SELECT g.period,f.n,g.slot,f.ts,f.offset,f.payload '
                                  'FROM stage.frames f JOIN stage.groups g ON f.group_offset=g.offset '
                                  'WHERE g.slot IS NOT NULL AND g.quarantine=0').rowcount
        verify_shared_clock(db, audit)
        counts, origin = merge(db, MATCH, deadline)
        spans = db.execute('SELECT period,min(frame),max(frame),min(ts),max(ts) FROM rows GROUP BY period').fetchall()
        if counts != EXPECTED_COUNTS or spans != EXPECTED_SPANS:
            raise ValueError('TRACKING_HISTORICAL_CLOCKS')
        db.execute('DROP TABLE samples')
        db.execute('CREATE UNIQUE INDEX ranked ON rows(rank, period, frame, ts)')
        db.execute('CREATE UNIQUE INDEX clocked ON rows(period, ts, frame)')
        db.commit()
    checkpoint(deadline)
    source_hash = audit['stream_sha256']
    semantics = {'pitch_m': [105, 68], 'coordinates': 'source_centred_metres', 'slots': slots,
                 'roster_ready_sha256': ROSTER_056, 'nonroster_exclusions': audit['nonroster_exclusions'],
                 'role_join': 'static_person_id', 'ball_role': 'case_insensitive_team_id_ball'}
    manifest = {
        'schema': 'rton.empirical.idsse_index.v051', 'kind': REAL, 'match_id': MATCH,
        'counts': counts, 'origin_utc_us': origin, 'source_bytes': audit['source_bytes'],
        'source_stat': entry['stat_fingerprint'], 'tracking_sha256': source_hash,
        'match_fingerprint_sha256': digest(encode([MATCH, source_hash, semantics])),
        'semantics_sha256': digest(encode(semantics)), 'events_read': 0,
        'indexed_observations': inserted, 'slots': slots, 'database_sha256': file_digest(path),
        'database_stat': stamp(path.stat()), 'official_checksum_verified': False,
    }
    return publish_manifest(directory, manifest, deadline)




