"""One-pass build with the unchanged 051 online and offline verification API."""
import hmac
import json
import os
import sqlite3

from v3.rton.empirical.phase2_051.source.index_051 import CAP, FIXTURE, Index, _manifest, verify_database
from v3.rton.empirical.phase2_051.source.positions_051 import (
    LIMIT, MATCH, REAL, checkpoint, digest, encode, file_digest, merge, stamp,
)

from .positions_052 import ObservedPositions, scan

SCHEMA = """
    PRAGMA journal_mode = OFF;
    PRAGMA temp_store = MEMORY;
    PRAGMA cache_size = -16384;
    PRAGMA page_size = 4096;
    PRAGMA max_page_count = 393216;
    PRAGMA secure_delete = ON;
    CREATE TABLE samples (
        period INTEGER, frame INTEGER, slot TEXT, ts INTEGER, offset INTEGER, payload BLOB,
        PRIMARY KEY (period, frame, slot)
    ) WITHOUT ROWID;
    CREATE TABLE rows (
        period INTEGER, frame INTEGER, ts INTEGER, rank TEXT, payload BLOB, sha TEXT,
        PRIMARY KEY (period, frame)
    ) WITHOUT ROWID;
"""


def load_index(directory, *, trusted_manifest_sha256, trusted_access_sha256):
    manifest = _manifest(directory, trusted_manifest_sha256)
    adapter = BoundedIndex(directory / 'rows.sqlite', manifest, trusted_manifest_sha256, trusted_access_sha256)
    adapter.check_stat()
    return adapter


class BoundedIndex(Index):
    def receipt(self, records, consumed):
        return {'logical_bytes': consumed, 'rows': records, 'session_logical_bytes': self.logical_bytes}

    def read_prefix(self, access, *, period, source_frame_id, cutoff_us):
        try:
            return super().read_prefix(access, period=period, source_frame_id=source_frame_id, cutoff_us=cutoff_us)
        except ValueError as exc:
            if not hasattr(exc, 'receipt'):
                exc.receipt = self.receipt([], 0)
            raise

    def read_posthoc(self, access, *, period, source_frame_id, cutoff_us, horizon_us, decision):
        try:
            return super().read_posthoc(access, period=period, source_frame_id=source_frame_id,
                                        cutoff_us=cutoff_us, horizon_us=horizon_us, decision=decision)
        except ValueError as exc:
            if not hasattr(exc, 'receipt'):
                exc.receipt = self.receipt([], 0)
            raise

    def _window(self, period, cutoff, frame, horizon):
        records, result, consumed = [], [], 0
        if (type(period) is not int or period not in (1, 2)
                or any(type(value) is not int or not 0 <= value < 2**62 for value in (cutoff, frame))
                or type(horizon) is not int or horizon not in (0, 400_000, 1_000_000, 2_000_000)):
            raise ValueError('INVALID_WINDOW')
        db = self.connect()
        try:
            if db.execute('SELECT ts FROM rows WHERE period=? AND frame=?', (period, frame)).fetchone() != (cutoff,):
                raise ValueError('DUAL_CUTOFF_MISMATCH')
            keys = self.window_keys(db, period, cutoff, frame, horizon)
            for fid, ts in keys:
                length, = db.execute('SELECT length(payload) FROM rows WHERE period=? AND frame=?',
                                     (period, fid)).fetchone()
                if consumed + length > CAP or self.logical_bytes + length > LIMIT:
                    raise ValueError('WINDOW_BUDGET')
                payload, sha = db.execute('SELECT payload, sha FROM rows WHERE period=? AND frame=?',
                                          (period, fid)).fetchone()
                consumed += len(payload)
                self.logical_bytes += len(payload)
                records.append([period, fid, ts, sha, len(payload)])
                if len(payload) != length or digest(payload) != sha:
                    raise ValueError('ROW_DIGEST_MISMATCH')
                row = json.loads(payload)
                if (row['period'], row['source_frame_id'], row['cutoff_us']) != (period, fid, ts):
                    raise ValueError('ROW_KEY_MISMATCH')
                result.append(row)
            self.check_stat()
        except (ValueError, sqlite3.Error) as exc:
            error = exc if isinstance(exc, ValueError) else ValueError('INDEX_READ_FAILED')
            error.receipt = self.receipt(records, consumed)
            if error is exc:
                raise
            raise error from exc
        finally:
            db.close()
        return result, self.receipt(records, consumed)

    @staticmethod
    def window_keys(db, period, cutoff, frame, horizon):
        if horizon:
            constraint = 'ts>? AND ts<=? AND frame>?'
            args = (cutoff, cutoff + horizon, frame)
        else:
            constraint = 'ts>=? AND ts<=? AND frame<=?'
            args = (cutoff - 280_000, cutoff, frame)
        keys = db.execute('SELECT frame, ts FROM rows INDEXED BY clocked '
                          f'WHERE period=? AND {constraint} ORDER BY ts LIMIT 65', (period, *args)).fetchall()
        if len(keys) > 64:
            raise ValueError('WINDOW_BUDGET')
        return keys


def validate_inventory(parser, db, audit):
    group_sizes = sorted(sum(slot.startswith(alias) for slot in parser.slots.values())
                         for alias in parser.groups.values())
    audit.update(anonymous_group_sizes=group_sizes, explicit_official_framesets=parser.official_sets,
                 measured_ball_frames=parser.measured_ball_frames, active_ball_frames=parser.active_ball_frames)
    if group_sizes != [20, 20] or parser.official_sets != 6:
        raise ValueError('TRACKING_ENTITY_ROLES_UNVERIFIED')
    if not (parser.ball and parser.measured_ball_frames and parser.active_ball_frames):
        raise ValueError('TRACKING_BALL_MEASUREMENTS_UNVERIFIED')
    spans = db.execute('SELECT period, min(frame), max(frame), min(ts), max(ts), count(*) '
                       'FROM rows GROUP BY period ORDER BY period').fetchall()
    if [(p, low, high, end - start, count) for p, low, high, start, end, count in spans] != [
        (1, 10000, 80707, 2828280000, 70708), (2, 100000, 175258, 3010320000, 75259),
    ] or spans[1][3] - spans[0][3] != 3930760000:
        raise ValueError('HISTORICAL_TRACKING_INVENTORY_MISMATCH')


def _build(source, directory, teams, *, expected_sha, expected_stat, deadline, kind, audit):
    if not 0 < expected_stat[2] <= LIMIT:
        raise ValueError('SOURCE_BYTE_LIMIT')
    checkpoint(deadline)
    directory.mkdir()
    path = directory / 'rows.sqlite'
    db = sqlite3.connect(path)
    match = MATCH if kind == REAL else FIXTURE
    try:
        db.executescript(SCHEMA)
        parser = ObservedPositions(db, teams, audit)
        source_hash = scan(source, parser.parser, expected_stat, deadline, audit)
        if not hmac.compare_digest(source_hash, expected_sha):
            raise ValueError('SOURCE_SHA256_MISMATCH')
        audit['historical_sha_matched'] = kind == REAL
        counts, origin = merge(db, match, deadline)
        if kind == REAL:
            validate_inventory(parser, db, audit)
        db.execute('DROP TABLE samples')
        db.execute('CREATE UNIQUE INDEX ranked ON rows(rank, period, frame, ts)')
        db.execute('CREATE UNIQUE INDEX clocked ON rows(period, ts, frame)')
        db.commit()
    finally:
        db.close()
    checkpoint(deadline)
    semantics = {'team_aliases': dict(teams) if teams is not None else parser.groups, 'excluded': [],
                 'pitch_m': [105, 68], 'coordinates': 'source_centred_metres'}
    manifest = {
        'schema': 'rton.empirical.idsse_index.v051', 'kind': kind, 'match_id': match,
        'counts': counts, 'origin_utc_us': origin, 'source_bytes': audit['source_bytes'],
        'source_stat': expected_stat, 'tracking_sha256': source_hash,
        'match_fingerprint_sha256': digest(encode([match, source_hash, semantics])),
        'semantics_sha256': digest(encode(semantics)), 'events_read': 0,
        'indexed_observations': parser.entries, 'slots': sorted(parser.slots.values()),
        'database_sha256': file_digest(path), 'database_stat': stamp(path.stat()),
        'official_checksum_verified': False,
    }
    return publish_manifest(directory, manifest, deadline)


def publish_manifest(directory, manifest, deadline):
    checkpoint(deadline)
    payload = encode(manifest)
    temporary = directory / 'manifest.pending'
    with temporary.open('xb') as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    checkpoint(deadline)
    temporary.rename(directory / 'manifest.json')
    return digest(payload)


def build_fixture(source, directory, teams, *, expected_sha256, deadline, audit):
    source = source.resolve(strict=True)
    if source.name != 'fixture.xml' or source.parent != directory.parent.resolve():
        raise ValueError('FIXTURE_SOURCE_SCOPE')
    return _build(source, directory, teams, expected_sha=expected_sha256, expected_stat=stamp(source.stat()),
                  deadline=deadline, kind='synthetic_fixture', audit=audit)


def build_real(source, entry, attempt, deadline, audit):
    from .launch_052 import HOME

    if str(source) != entry['path'] or attempt != HOME / 'index_attempt_052':
        raise ValueError('REAL_SOURCE_SCOPE')
    return _build(source, attempt / 'index', None, expected_sha=entry['prior_local_sha256'],
                  expected_stat=entry['stat_fingerprint'], deadline=deadline, kind=REAL, audit=audit)
