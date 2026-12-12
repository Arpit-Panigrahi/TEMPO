import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from v3.rton.empirical.phase2_050.source.adapter_050 import (
    Approval, HEADER, ROW, SourceError, build_index_050, load_index_050,
    rank_digest_050, read_posthoc_050, read_prefix_050,
)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def fixture(tmp_path, *, future=2, mask=2047, position=0, gap=0):
    root = tmp_path / 'synthetic'
    root.mkdir(exist_ok=True)
    source = root / 'tracking_050.bin'
    raw = HEADER + b''.join(
        ROW.pack(1, n, i * 40000 + (gap if i == 1 else 0), mask, 2047, 1,
                 *([position if i < 3 else future] * 80), 0, 0, 0)
        for i, n in enumerate((100, 103, 108, 110))
    )
    source.write_bytes(raw)
    (root / 'events.xml').write_bytes(b'EVENT SENTINEL')
    sidecar, ledger = build_index_050(root, 'synthetic_canary',
                                     expected_source_sha256=digest(raw), kind='synthetic_fixture')
    assert ledger.logical_bytes == len(raw)
    (root / 'index_050.json').write_bytes(sidecar)
    approval = Approval('synthetic_fixture', digest(sidecar), 'prefix', (1, 80000, 108))
    return root, approval


def prefix(index, approval, **overrides):
    args = dict(period=1, cutoff_us=80000, source_frame_id=108, lookback_us=80000)
    return read_prefix_050(index, approval, **(args | overrides))


def test_prefix_and_posthoc(tmp_path):
    root, token = fixture(tmp_path)
    index = load_index_050(root, token)
    rows, ledger = prefix(index, token)
    assert [row.source_frame_id for row in rows] == [100, 103, 108]
    assert ledger.ranges == tuple((len(HEADER) + i * ROW.size, ROW.size) for i in range(3))
    assert ledger.logical_bytes == 3 * ROW.size
    args = dict(period=1, cutoff_us=80000, source_frame_id=108, horizon_us=400000)
    with pytest.raises(SourceError):
        read_posthoc_050(index, token, decision=b'sealed', **args)
    token = replace(token, purpose='posthoc', decision_sha256=digest(b'sealed'))
    with pytest.raises(SourceError):
        read_posthoc_050(index, token, decision=b'tampered', **args)
    future, io = read_posthoc_050(index, token, decision=b'sealed', **args)
    assert [row.source_frame_id for row in future] == [110]
    assert io.ranges == ((len(HEADER) + 3 * ROW.size, ROW.size),)
    assert rank_digest_050(index.match_id, 1, 108) == digest(b'3504|synthetic_canary|1|108')


def test_future_and_event_canaries(tmp_path):
    root, token = fixture(tmp_path)
    before = prefix(load_index_050(root, token), token)
    root, token = fixture(tmp_path, future=900)
    (root / 'events.xml').write_bytes(b'CHANGED EVENT SENTINEL')
    assert prefix(load_index_050(root, token), token) == before


@pytest.mark.parametrize('change', [dict(period=2), dict(source_frame_id=103),
                                    dict(cutoff_us=79999), dict(lookback_us=1000001)])
def test_wrong_cutoff(tmp_path, change):
    root, token = fixture(tmp_path)
    with pytest.raises(SourceError):
        prefix(load_index_050(root, token), token, **change)


@pytest.mark.parametrize('options', [dict(mask=1023), dict(position=float('nan')), dict(gap=100)])
def test_invalid_rows(tmp_path, options):
    with pytest.raises(SourceError):
        root, token = fixture(tmp_path, **options)
        prefix(load_index_050(root, token), token)


def test_binding_and_rejection(tmp_path):
    root, token = fixture(tmp_path)
    index = load_index_050(root, token)
    with pytest.raises(SourceError):
        load_index_050(tmp_path / 'nonexistent', replace(token, kind='real'))
    with pytest.raises(SourceError):
        load_index_050(root, replace(token, index_sha256='0' * 64))
    with pytest.raises(SourceError):
        build_index_050(root, 'DFL-MAT-J03WMX', expected_source_sha256='0' * 64,
                        kind='synthetic_fixture')
    with pytest.raises(SourceError):
        load_index_050(root / '..' / root.name, token)
    source = root / 'tracking_050.bin'
    source.write_bytes(b'PK\x03\x04' + bytes(100))
    with pytest.raises(SourceError):
        prefix(index, token)
    with pytest.raises(SourceError):
        build_index_050(root, 'synthetic_canary', expected_source_sha256='0' * 64,
                        kind='synthetic_fixture')
    sidecar = root / 'index_050.json'
    sidecar.write_bytes(b'{"entries":[]}')
    with pytest.raises(SourceError):
        load_index_050(root, replace(token, index_sha256=digest(sidecar.read_bytes())))


def test_malformed_header_and_source_digest(tmp_path):
    root, _ = fixture(tmp_path)
    source = root / 'tracking_050.bin'
    good = source.read_bytes()
    source.write_bytes(b'PK' + good[2:])
    with pytest.raises(SourceError, match='source header'):
        build_index_050(root, 'synthetic_canary', expected_source_sha256=digest(good),
                        kind='synthetic_fixture')
    source.write_bytes(good)
    with pytest.raises(SourceError, match='source digest mismatch'):
        build_index_050(root, 'synthetic_canary', expected_source_sha256='0' * 64,
                        kind='synthetic_fixture')


def test_row_commitment_and_malformed_index(tmp_path):
    import json

    root, token = fixture(tmp_path)
    path = root / 'index_050.json'
    original = json.loads(path.read_bytes())
    for raw in (b'{', b'[]', b'{"version":1,"version":1}'):
        path.write_bytes(raw)
        with pytest.raises(SourceError):
            load_index_050(root, replace(token, index_sha256=digest(raw)))
    original['entries'][0][3] = '0' * 64
    raw = json.dumps(original, separators=(',', ':')).encode()
    path.write_bytes(raw)
    token = replace(token, index_sha256=digest(raw))
    with pytest.raises(SourceError, match='row commitment'):
        prefix(load_index_050(root, token), token)


def test_exact_dual_cutoff_even_with_matching_token(tmp_path):
    root, token = fixture(tmp_path)
    index = load_index_050(root, token)
    wrong = replace(token, anchor=(1, 80000, 103))
    with pytest.raises(SourceError, match='anchor mismatch'):
        prefix(index, wrong, source_frame_id=103)
    with pytest.raises(SourceError, match='prefix truncated'):
        prefix(index, token, lookback_us=160000)
