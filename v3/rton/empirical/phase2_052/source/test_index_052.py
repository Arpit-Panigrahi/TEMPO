import dataclasses
import time

import pytest

from v3.rton.empirical.phase2_050.model.model_050 import validate_prefix
from v3.rton.empirical.phase2_051.source.positions_051 import MATCH, digest, encode, stamp
from v3.rton.empirical.phase2_052.source import index_052 as index


def fixture(future=17):
    at = '2025-01-01T00:00:00.000Z'
    root = (f'<PutDataRequest MessageTime="{at}" RequestId="synthetic" TransmissionComplete="true" '
            f'TransmissionSuspended="false"><Positions EventTime="{at}">'
            f'<MetaData MatchId="{MATCH}" Type="observed"><PitchSize X="105" Y="68"/></MetaData>')

    def group(team, pid, x, y):
        tracking = ' Z="0.25" BallStatus="1" BallPossession="1"' if team == 'BALL' else ''
        frames = ''.join(f'<Frame N="{900+i}" T="2025-01-01T00:00:00.{40*i:03}Z" '
                         f'X="{x if i < 8 else future}" Y="{y}" A="0" D="0" M="0" S="0"{tracking}/>'
                         for i in range(9))
        return (f'<FrameSet GameSection="firstHalf" MatchId="{MATCH}" PersonId="{pid}" TeamId="{team}">'
                + frames + '</FrameSet>')

    return (root + ''.join(group(team, f'{team}{i}', i, y)
                           for team, y in [('H', 0), ('A', 20)] for i in range(11))
            + group('BALL', 'testball', 0, 0) + '</Positions></PutDataRequest>')


def build(folder, data, *, expected_sha=None):
    folder.mkdir()
    raw = data.encode()
    path = folder / 'fixture.xml'
    path.write_bytes(raw)
    out = folder / 'index'
    audit = {'source_reads': 0, 'source_bytes': 0, 'source_opens': 0}
    sha = index.build_fixture(path, out, {'H': 'home', 'A': 'away'},
                              expected_sha256=expected_sha or digest(raw), deadline=time.monotonic() + 30,
                              audit=audit)
    assert audit['source_opens'] == audit['source_reads'] == 1
    assert audit['source_bytes'] == len(raw)
    return out, sha


def authenticate(out, sha):
    binding = index.verify_database(out, trusted_manifest_sha256=sha)
    first = index.load_index(out, trusted_manifest_sha256=sha, trusted_access_sha256='0' * 64)
    assert first.binding.kind == 'synthetic_fixture'
    assert binding['counts'] == {'1': 9}
    identity = dataclasses.asdict(first.binding)
    decision = encode({'schema': 'rton.empirical.source_posthoc_decision.v051', 'source': identity,
                       'windows': [[1, 907, 280000, 400000]]})
    now = int(time.time())
    raw = encode({'schema': 'rton.empirical.source_access.v051', 'source': identity,
                  'issued_at': now - 1, 'expires_at': now + 30,
                  'purposes': ['rank', 'prefix', 'posthoc'],
                  'windows': {'prefix': [[1, 907, 280000], [1, 907, 280001]],
                              'posthoc': [[1, 907, 280000, 400000]]},
                  'decision_sha256': digest(decision)})
    return index.load_index(out, trusted_manifest_sha256=sha, trusted_access_sha256=digest(raw)), raw, decision


def test_frozen_model_and_future_isolation(tmp_path):
    model_inputs = []
    for future in (17, 19):
        out, sha = build(tmp_path / str(future), fixture(future))
        adapter, token, decision = authenticate(out, sha)
        keys = [(1, n, (n - 900) * 40000) for n in range(900, 909)]
        assert list(adapter.rank_keys(token)) == sorted(
            keys, key=lambda row: digest(f'3504|idsse_layout_fixture|1|{row[1]}'.encode()))
        args = dict(period=1, source_frame_id=907, cutoff_us=280000)
        model, receipt = adapter.read_prefix(token, **args)
        assert validate_prefix(model, adapter.binding).holder_id == 'home00'
        assert [tuple(row[:3]) for row in receipt['rows']] == keys[:-1]
        assert receipt['logical_bytes'] == sum(row[-1] for row in receipt['rows'])
        with pytest.raises(ValueError, match='DUAL_CUTOFF') as caught:
            adapter.read_prefix(token, **{**args, 'cutoff_us': 280001})
        assert caught.value.receipt['rows'] == []
        with pytest.raises(ValueError, match='POSTHOC_DECISION_SEAL'):
            adapter.read_posthoc(token, **args, horizon_us=400000, decision=b'{}')
        rows, receipt = adapter.read_posthoc(token, **args, horizon_us=400000, decision=decision)
        assert [row['source_frame_id'] for row in rows] == [908]
        assert rows[0]['players']['home00'][0] == f'{future}/1'
        assert [tuple(row[:3]) for row in receipt['rows']] == keys[-1:]
        model_inputs.append(model['frames'])
    assert model_inputs[0] == model_inputs[1]


@pytest.mark.parametrize('before, after, code', [
    ('<MetaData', '<Event/><MetaData', 'UNEXPECTED_TRACKING_LAYOUT'),
    ('<PitchSize', '<Unknown/><PitchSize', 'UNEXPECTED_TRACKING_LAYOUT'),
    ('<Positions ', '<Positions xmlns="urn:other" ', 'UNEXPECTED_TRACKING_LAYOUT'),
    ('<MetaData', '<MetaData EventId="e"', 'UNEXPECTED_TRACKING_ATTRIBUTES'),
    ('Type="observed"', 'Type="event"', 'TRACKING_PAYLOAD_ROLE'),
    ('MatchId="' + MATCH, 'MatchId="other', 'TRACKING_MATCH_ID'),
    ('<PitchSize X="105"', '<PitchSize X="106"', 'TRACKING_PITCH'),
    ('</MetaData>', '<PitchSize X="105" Y="68"/></MetaData>', 'TRACKING_ENVELOPE_CARDINALITY'),
    ('<MetaData MatchId=', '<MetaData MatchId=', 'FORBIDDEN_XML_CONSTRUCT'),
    ('BallStatus="1"', 'BallStatus="bad"', 'INVALID_BALL_STATUS'),
    ('N="900"', 'N="-1"', 'INVALID_SOURCE_FRAME_ID'),
    ('</PutDataRequest>', '', 'MALFORMED_OR_DUPLICATE_TRACKING'),
])
def test_fail_closed(tmp_path, before, after, code):
    raw = fixture().replace(before, after, 1)
    if code == 'FORBIDDEN_XML_CONSTRUCT':
        raw = '<!DOCTYPE d [<!ENTITY ext SYSTEM "file:///never-read">]>' + raw
    folder = tmp_path / 'case'
    with pytest.raises(ValueError, match=code):
        build(folder, raw)
    assert not (folder / 'index' / 'manifest.json').exists()


def test_full_hash_and_index_tamper(tmp_path):
    with pytest.raises(ValueError, match='SOURCE_SHA256_MISMATCH'):
        build(tmp_path / 'wrong', fixture(), expected_sha='0' * 64)
    out, sha = build(tmp_path / 'correct', fixture())
    with (out / 'rows.sqlite').open('ab') as stream:
        stream.write(b'x')
    with pytest.raises(ValueError, match='INDEX_DATABASE_CHANGED'):
        index.verify_database(out, trusted_manifest_sha256=sha)
    with pytest.raises(ValueError, match='INDEX_DATABASE_CHANGED'):
        index.load_index(out, trusted_manifest_sha256=sha, trusted_access_sha256='0' * 64)


def test_source_scope(tmp_path):
    path = tmp_path / 'other.xml'
    path.write_bytes(b'no')
    with pytest.raises(ValueError, match='FIXTURE_SOURCE_SCOPE'):
        index.build_fixture(path, tmp_path / 'index', {}, expected_sha256='0' * 64,
                            deadline=time.monotonic() + 30, audit={})
