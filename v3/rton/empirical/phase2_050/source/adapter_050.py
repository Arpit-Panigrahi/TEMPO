"""Bounded source preparation. Real sources have no approved backend."""
from bisect import bisect_left
from dataclasses import dataclass
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path
import re
from struct import Struct
from time import monotonic

HEADER = b'TEMPO050-SYNTHETIC\n'
ROW = Struct('<iqqIIB83d')
MAX_SOURCE_BYTES = 2**31
MAX_INDEX_BYTES = 32 * 2**20
MAX_ROWS = 150_000
CADENCE_US = 40_000
SYNTHETIC = 'synthetic_fixture'


class SourceError(ValueError):
    """Source admission, integrity or window failure."""


@dataclass(frozen=True)
class Approval:
    kind: str
    index_sha256: str
    purpose: str
    anchor: tuple[int, int, int]
    decision_sha256: str | None = None


@dataclass(frozen=True)
class Entry:
    period: int
    time_us: int
    source_frame_id: int
    sha256: str

    @property
    def key(self):
        return self.period, self.time_us, self.source_frame_id


@dataclass(frozen=True)
class Index:
    root: Path
    match_id: str
    source_sha256: str
    index_sha256: str
    fingerprint: tuple
    entries: tuple[Entry, ...]


@dataclass(frozen=True)
class TrackingRow:
    period: int
    time_us: int
    source_frame_id: int
    observed_masks: tuple[int, int]
    ball_active: bool
    player_xy: tuple[tuple[float, float], ...]
    ball_xyz: tuple[float, float, float]


@dataclass(frozen=True)
class IO:
    ranges: tuple[tuple[int, int], ...]

    @property
    def logical_bytes(self):
        return sum(count for _, count in self.ranges)


def _require(condition, message):
    if not condition:
        raise SourceError(message)


def _digest(value):
    return isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value) is not None


def _synthetic(kind, match_id):
    _require(kind == SYNTHETIC, 'BLOCKED: real or unsupported source')
    _require(isinstance(match_id, str) and re.fullmatch(r'synthetic_[a-z0-9_]{1,64}', match_id),
             'unsupported synthetic match ID')


def _path(root, name):
    base = Path(root).absolute()
    _require(base.resolve(strict=True) == base and '..' not in base.parts,
             'noncanonical fixture root')
    path = base / name
    _require(path.resolve(strict=True) == path and path.is_file(),
             'fixture file must be an ordinary local file')
    return path


def _fingerprint(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _entry(raw):
    period, frame_id, time_us, *_ = ROW.unpack(raw)
    return Entry(period, time_us, frame_id, sha256(raw).hexdigest())


def _check_order(previous, current):
    _require(current.period > 0 and current.time_us >= 0 and current.source_frame_id >= 0,
             'invalid source key')
    if previous is not None:
        _require(previous.period <= current.period, 'period order')
        if previous.period == current.period:
            _require(current.time_us - previous.time_us >= CADENCE_US
                     and previous.source_frame_id < current.source_frame_id, 'source key order')


def build_index_050(root, match_id, *, expected_source_sha256, kind):
    _synthetic(kind, match_id)
    _require(_digest(expected_source_sha256), 'expected source digest required')
    path = _path(root, 'tracking_050.bin')
    deadline = monotonic() + 600
    with path.open('rb', buffering=0) as source:
        fingerprint = _fingerprint(os.fstat(source.fileno()))
        size = fingerprint[2]
        count, remainder = divmod(size - len(HEADER), ROW.size)
        _require(size <= MAX_SOURCE_BYTES and 0 < count <= MAX_ROWS and remainder == 0,
                 'unsupported source size or framing')
        header = source.read(len(HEADER))
        _require(header == HEADER, 'unsupported source header')
        digest = sha256(header)
        entries = []
        for _ in range(count):
            _require(monotonic() < deadline, 'index timeout')
            raw = source.read(ROW.size)
            _require(len(raw) == ROW.size, 'short source row')
            digest.update(raw)
            entry = _entry(raw)
            _check_order(entries[-1] if entries else None, entry)
            entries.append(entry)
        _require(fingerprint == _fingerprint(os.fstat(source.fileno())), 'source changed during scan')
    _require(digest.hexdigest() == expected_source_sha256, 'source digest mismatch')
    document = dict(version=1, match_id=match_id, source_sha256=expected_source_sha256,
                    fingerprint=fingerprint, entries=[(*entry.key, entry.sha256) for entry in entries])
    return json.dumps(document, separators=(',', ':')).encode('ascii'), IO(((0, size),))


def _read_entries(document):
    records = document['entries']
    _require(isinstance(records, list) and 0 < len(records) <= MAX_ROWS, 'index row count')
    entries = []
    for record in records:
        _require(isinstance(record, list) and len(record) == 4
                 and all(type(value) is int for value in record[:3])
                 and _digest(record[3]), 'invalid index row')
        entry = Entry(*record)
        _check_order(entries[-1] if entries else None, entry)
        entries.append(entry)
    return tuple(entries)


def load_index_050(root, approval):
    _synthetic(approval.kind, 'synthetic_index')
    _require(_digest(approval.index_sha256), 'invalid index approval digest')
    path = _path(root, 'index_050.json')
    with path.open('rb', buffering=0) as handle:
        raw = handle.read(MAX_INDEX_BYTES + 1)
    _require(len(raw) <= MAX_INDEX_BYTES and sha256(raw).hexdigest() == approval.index_sha256,
             'index approval mismatch')
    try:
        document = json.loads(raw)
        _require(isinstance(document, dict), 'invalid index object')
    except (UnicodeError, RecursionError, ValueError) as exc:
        raise SourceError('malformed index JSON') from exc
    _require(set(document) == {'version', 'match_id', 'source_sha256', 'fingerprint', 'entries'}
             and type(document['version']) is int and document['version'] == 1
             and _digest(document['source_sha256']), 'invalid index schema')
    _require(json.dumps(document, separators=(',', ':')).encode('ascii') == raw,
             'noncanonical index')
    _synthetic(approval.kind, document['match_id'])
    entries = _read_entries(document)
    fingerprint = document['fingerprint']
    _require(isinstance(fingerprint, list) and len(fingerprint) == 5
             and all(type(value) is int for value in fingerprint), 'invalid fingerprint')
    with _path(path.parent, 'tracking_050.bin').open('rb', buffering=0) as source:
        actual = _fingerprint(os.fstat(source.fileno()))
    _require(tuple(fingerprint) == actual and actual[2] == len(HEADER) + len(entries) * ROW.size,
             'source fingerprint or layout mismatch')
    return Index(path.parent, document['match_id'], document['source_sha256'],
                 approval.index_sha256, actual, entries)


def _anchor(index, approval, purpose, anchor):
    _synthetic(approval.kind, index.match_id)
    _require(approval.index_sha256 == index.index_sha256 and approval.purpose == purpose
             and approval.anchor == anchor and all(type(value) is int for value in anchor),
             'window outside approval')
    ordinal = bisect_left(index.entries, anchor, key=lambda entry: entry.key)
    _require(ordinal < len(index.entries) and index.entries[ordinal].key == anchor,
             'period/time/source-frame anchor mismatch')
    return ordinal


def _decode(raw):
    period, frame_id, time_us, left, right, active, *coords = ROW.unpack(raw)
    _require(left < 2**20 and right < 2**20 and active in (0, 1), 'invalid tracking masks or active flag')
    observed = left | (right << 20)
    points = tuple(zip(coords[:80:2], coords[1:80:2]))
    _require(all(all(map(isfinite, point)) for slot, point in enumerate(points)
                 if observed & (1 << slot)) and all(map(isfinite, coords[80:])),
             'nonfinite observed coordinates')
    return TrackingRow(period, time_us, frame_id, (left, right), bool(active), points, tuple(coords[80:]))


def _read(index, ordinals):
    rows, ranges = [], []
    path = _path(index.root, 'tracking_050.bin')
    with path.open('rb', buffering=0) as source:
        _require(index.fingerprint == _fingerprint(os.fstat(source.fileno())), 'source changed')
        for ordinal in ordinals:
            entry = index.entries[ordinal]
            offset = len(HEADER) + ordinal * ROW.size
            source.seek(offset)
            raw = source.read(ROW.size)
            _require(len(raw) == ROW.size and _entry(raw) == entry, 'row commitment mismatch')
            rows.append(_decode(raw))
            ranges.append((offset, len(raw)))
        _require(index.fingerprint == _fingerprint(os.fstat(source.fileno())), 'source changed')
    return tuple(rows), IO(tuple(ranges))


def read_prefix_050(index, approval, *, period, cutoff_us, source_frame_id, lookback_us):
    end = _anchor(index, approval, 'prefix', (period, cutoff_us, source_frame_id))
    _require(type(lookback_us) is int and 0 <= lookback_us <= 1_000_000, 'invalid prefix duration')
    start = end
    while start > 0:
        previous = index.entries[start - 1]
        if previous.period != period or previous.time_us < cutoff_us - lookback_us:
            break
        start -= 1
    _require(index.entries[start].time_us <= cutoff_us - lookback_us + CADENCE_US - 1,
             'prefix truncated')
    _require(all(index.entries[i + 1].time_us - index.entries[i].time_us == CADENCE_US
                 for i in range(start, end)), 'prefix clock gap')
    rows, ledger = _read(index, range(start, end + 1))
    masks = rows[-1].observed_masks
    _require(all(mask.bit_count() == 11 for mask in masks)
             and all(row.observed_masks == masks for row in rows), 'unstable or missing observed roster')
    return rows, ledger


def read_posthoc_050(index, approval, *, period, cutoff_us, source_frame_id, horizon_us, decision):
    anchor = _anchor(index, approval, 'posthoc', (period, cutoff_us, source_frame_id))
    _require(type(horizon_us) is int and horizon_us in (400_000, 1_000_000, 2_000_000)
             and isinstance(decision, bytes) and 0 < len(decision) <= 1_000_000
             and sha256(decision).hexdigest() == approval.decision_sha256, 'invalid posthoc seal')
    stop = anchor + 1
    while stop < len(index.entries):
        entry = index.entries[stop]
        if entry.period != period or entry.time_us > cutoff_us + horizon_us:
            break
        stop += 1
    return _read(index, range(anchor + 1, stop))


def rank_digest_050(match_id, period, source_frame_id):
    return sha256(f'3504|{match_id}|{period}|{source_frame_id}'.encode('utf-8')).hexdigest()

