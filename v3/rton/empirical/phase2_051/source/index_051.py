"""Sealed event-free index and purpose-bound causal window reader."""
import hmac
import json
import re
import sqlite3
import time
from dataclasses import asdict
from fractions import Fraction

from v3.rton.empirical.acceptance.provenance_039 import load_json_no_duplicate_keys
from v3.rton.empirical.phase2_050.model.model_050 import CONTEXT, PREFIX_SCHEMA, SourceBinding

from .positions_051 import (
    LIMIT, MATCH, REAL, Positions, checkpoint, digest, encode, file_digest, merge,
    rational, scan, stamp,
)

FIXTURE = 'idsse_layout_fixture'
CAP = 5 * 1024 * 1024


def _build(source, directory, teams, excluded, *, expected_sha256, expected_stat,
           byte_limit, deadline, kind, audit):
    if not 0 < byte_limit <= LIMIT or not 0 < expected_stat[2] <= byte_limit:
        raise ValueError('SOURCE_BYTE_LIMIT')
    checkpoint(deadline)
    directory.mkdir()
    path = directory / 'rows.sqlite'
    db = sqlite3.connect(path)
    match = MATCH if kind == REAL else FIXTURE
    try:
        db.executescript("""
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
        """)
        parser = Positions(db, teams, excluded)
        source_hash = scan(source, parser.parser, expected_stat, byte_limit, deadline, audit)
        if not hmac.compare_digest(source_hash, expected_sha256):
            raise ValueError('SOURCE_SHA256_MISMATCH')
        if kind == REAL:
            team_counts = sorted(sum(slot.startswith(alias) for slot in parser.slots.values())
                                 for alias in parser.groups.values())
            audit.update({'anonymous_group_sizes': team_counts,
                          'explicit_official_framesets': parser.official_sets})
            if team_counts != [20, 20] or parser.official_sets != 6:
                raise ValueError('TRACKING_ENTITY_ROLES_UNVERIFIED')
        counts, origin = merge(db, match, deadline)
        if kind == REAL and (counts != {'1': 70708, '2': 75259} or parser.ball is None):
            raise ValueError('HISTORICAL_TRACKING_INVENTORY_MISMATCH')
        db.execute('DROP TABLE samples')
        db.execute('CREATE UNIQUE INDEX ranked ON rows(rank, period, frame, ts)')
        db.execute('CREATE UNIQUE INDEX clocked ON rows(period, ts, frame)')
        db.commit()
    finally:
        db.close()
    checkpoint(deadline)
    semantics = {'team_aliases': (dict(teams) if teams is not None else parser.groups), 'excluded': sorted(excluded),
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
    checkpoint(deadline)
    payload = encode(manifest)
    temporary = directory / 'manifest.pending'
    with temporary.open('xb') as stream:
        stream.write(payload)
        stream.flush()
    temporary.rename(directory / 'manifest.json')
    return digest(payload)


def build_fixture(source, directory, teams, excluded, *, expected_sha256, byte_limit, deadline):
    source = source.resolve(strict=True)
    if source.name != 'fixture.xml' or source.parent != directory.parent.resolve():
        raise ValueError('FIXTURE_SOURCE_SCOPE')
    return _build(source, directory, teams, excluded, expected_sha256=expected_sha256,
                  expected_stat=stamp(source.stat()), byte_limit=byte_limit, deadline=deadline,
                  kind='synthetic_fixture', audit={'source_bytes': 0})


def _checked(raw, expected, error):
    if not isinstance(expected, str) or not re.fullmatch('[a-f0-9]{64}', expected):
        raise ValueError(error)
    if not isinstance(raw, bytes) or len(raw) > CAP or not hmac.compare_digest(digest(raw), expected):
        raise ValueError(error)
    obj = load_json_no_duplicate_keys(raw.decode())
    if not isinstance(obj, dict):
        raise ValueError(error)
    return obj


def _manifest(directory, trusted_sha):
    with (directory / 'manifest.json').open('rb') as stream:
        manifest = _checked(stream.read(CAP + 1), trusted_sha, 'INDEX_MANIFEST')
    if manifest.get('schema') != 'rton.empirical.idsse_index.v051':
        raise ValueError('INDEX_SCHEMA')
    identity = manifest['kind'], manifest['match_id']
    if identity not in ((REAL, MATCH), ('synthetic_fixture', FIXTURE)):
        raise ValueError('INDEX_SOURCE_KIND')
    return manifest


def verify_database(directory, *, trusted_manifest_sha256):
    """Explicit offline full derived-database validation. Never use during prefix selection."""
    manifest = _manifest(directory, trusted_manifest_sha256)
    db = directory / 'rows.sqlite'
    if stamp(db.stat()) != manifest['database_stat'] or file_digest(db) != manifest['database_sha256']:
        raise ValueError('INDEX_DATABASE_CHANGED')
    return manifest


def load_index(directory, *, trusted_manifest_sha256, trusted_access_sha256):
    manifest = _manifest(directory, trusted_manifest_sha256)
    index = Index(directory / 'rows.sqlite', manifest, trusted_manifest_sha256, trusted_access_sha256)
    index.check_stat()
    return index


class Index:
    def __init__(self, path, manifest, manifest_hash, access_hash):
        self.path = path
        self._manifest = encode(manifest)
        self.stat = tuple(manifest['database_stat'])
        self.access_hash = access_hash
        self.binding = SourceBinding(manifest['kind'], manifest['match_id'], manifest['tracking_sha256'],
                                     manifest_hash, manifest['match_fingerprint_sha256'])
        self.logical_bytes = 0

    @property
    def manifest(self):
        return json.loads(self._manifest)

    def check_stat(self):
        if tuple(stamp(self.path.lstat())) != self.stat or self.path.is_symlink():
            raise ValueError('INDEX_DATABASE_CHANGED')

    def connect(self):
        self.check_stat()
        db = sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)
        db.execute('PRAGMA trusted_schema = OFF')
        db.execute('PRAGMA cache_size = -4096')
        return db

    def authorize(self, raw, purpose, window=None):
        access = _checked(raw, self.access_hash, 'SOURCE_ACCESS_DIGEST')
        now = time.time()
        if (access.get('schema') != 'rton.empirical.source_access.v051'
                or access.get('source') != asdict(self.binding)
                or type(access.get('issued_at')) is not int
                or type(access.get('expires_at')) is not int
                or not access['issued_at'] <= now < access['expires_at']
                or purpose not in access.get('purposes', [])):
            raise ValueError('SOURCE_ACCESS_SCOPE_OR_EXPIRY')
        if window is not None and window not in access.get('windows', {}).get(purpose, []):
            raise ValueError('SOURCE_ACCESS_WINDOW')
        return access

    def rank_keys(self, access):
        self.authorize(access, 'rank')
        db = self.connect()
        try:
            for row in db.execute('SELECT period, frame, ts FROM rows INDEXED BY ranked ORDER BY rank'):
                yield row
        finally:
            db.close()
        self.check_stat()

    def _window(self, period, cutoff, frame, horizon):
        if (type(period) is not int or period not in (1, 2)
                or any(type(value) is not int or not 0 <= value < 2**62 for value in (cutoff, frame))
                or horizon not in (0, 400_000, 1_000_000, 2_000_000)):
            raise ValueError('INVALID_WINDOW')
        db = self.connect()
        result, records, consumed = [], [], 0
        try:
            if db.execute('SELECT ts FROM rows WHERE period=? AND frame=?', (period, frame)).fetchone() != (cutoff,):
                raise ValueError('DUAL_CUTOFF_MISMATCH')
            if horizon:
                constraint = 'ts>? AND ts<=? AND frame>?'
                limits = (cutoff, cutoff + horizon, frame)
            else:
                constraint = 'ts>=? AND ts<=? AND frame<=?'
                limits = (cutoff - 280_000, cutoff, frame)
            query = ('SELECT frame, ts, payload, sha FROM rows INDEXED BY clocked '
                     f'WHERE period=? AND {constraint} ORDER BY ts LIMIT 65')
            for fid, ts, payload, sha in db.execute(query, (period, *limits)):
                logical = len(payload)
                consumed += logical
                self.logical_bytes += logical
                records.append([period, fid, ts, sha, logical])
                if consumed > CAP or self.logical_bytes > LIMIT or len(records) > 64:
                    raise ValueError('WINDOW_BUDGET')
                if digest(payload) != sha:
                    raise ValueError('ROW_DIGEST_MISMATCH')
                row = json.loads(payload)
                if (row['period'], row['source_frame_id'], row['cutoff_us']) != (period, fid, ts):
                    raise ValueError('ROW_KEY_MISMATCH')
                result.append(row)
        except ValueError as exc:
            exc.receipt = {'logical_bytes': consumed, 'rows': records,
                           'session_logical_bytes': self.logical_bytes}
            raise
        finally:
            db.close()
        self.check_stat()
        return result, {'logical_bytes': consumed, 'rows': records,
                        'session_logical_bytes': self.logical_bytes}

    def read_prefix(self, access, *, period, source_frame_id, cutoff_us):
        self.authorize(access, 'prefix', [period, source_frame_id, cutoff_us])
        rows, receipt = self._window(period, cutoff_us, source_frame_id, 0)
        frames = [
            {'period': row['period'], 'source_frame_id': row['source_frame_id'],
             't_s': rational(Fraction(row['cutoff_us'], 1_000_000)),
             'players': row['players'], 'ball': row['ball']}
            for row in rows
        ]
        cutoff = {'period': period, 'source_frame_id': source_frame_id,
                  't_s': rational(Fraction(cutoff_us, 1_000_000))}
        roster = {slot: slot[:-2] for slot in frames[-1]['players']}
        return {'schema_version': PREFIX_SCHEMA, 'source': asdict(self.binding),
                'context': dict(CONTEXT), 'cutoff': cutoff, 'roster': roster,
                'frames': frames}, receipt

    def read_posthoc(self, access, *, period, source_frame_id, cutoff_us, horizon_us, decision):
        window = [period, source_frame_id, cutoff_us, horizon_us]
        authorization = self.authorize(access, 'posthoc', window)
        seal = _checked(decision, authorization.get('decision_sha256'), 'POSTHOC_DECISION_SEAL')
        if (seal.get('schema') != 'rton.empirical.source_posthoc_decision.v051'
                or seal.get('source') != asdict(self.binding) or window not in seal.get('windows', [])
                or horizon_us == 0):
            raise ValueError('POSTHOC_DECISION_SCOPE')
        return self._window(period, cutoff_us, source_frame_id, horizon_us)
