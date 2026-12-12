import hashlib
import time

import pytest

from v3.rton.empirical.phase2_051.source import index_051 as src


def xml():
    frame = '<Frame N="17" T="2025-01-01T00:00:00+00:00" X="1" Y="-2" {}/>'
    return (
        '<PutDataRequest><Positions>'
        '<FrameSet GameSection="firstHalf" TeamId="H" PersonId="p">'
        + frame.format('') + '</FrameSet>'
        '<FrameSet GameSection="firstHalf" TeamId="BALL" PersonId="b">'
        + frame.format('Z=".25" BallStatus="1"') + '</FrameSet>'
        '</Positions></PutDataRequest>'
    )


def build(tmp_path, raw=None, *, limit=10000, deadline=600):
    source = tmp_path / 'fixture.xml'
    data = (xml() if raw is None else raw).encode()
    source.write_bytes(data)
    out = tmp_path / 'index'
    result = src.build_fixture(source, out, {'H': 'home', 'A': 'away'}, (),
                               expected_sha256=hashlib.sha256(data).hexdigest(),
                               byte_limit=limit, deadline=time.monotonic() + deadline)
    return out, result


def test_fixture(tmp_path):
    out, seal = build(tmp_path)
    index = src.load_index(out, trusted_manifest_sha256=seal, trusted_access_sha256='0' * 64)
    assert index.binding.kind == 'synthetic_fixture'
    assert index.manifest['counts'] == {'1': 1}
    assert index.manifest['source_bytes'] == len(xml())
    assert index.manifest['events_read'] == 0


@pytest.mark.parametrize('mutation', [
    lambda s: '<!DOCTYPE Positions [<!ENTITY x SYSTEM "file:///unused">]>' + s,
    lambda s: s.replace('<Positions>', '<Positions><Event/>'),
    lambda s: s.replace('X="1"', 'X="Infinity"'),
    lambda s: s.replace('N="17"', 'N="-1"'),
    lambda s: s.replace('00:00:00+00:00', '00:00:00'),
    lambda s: s.replace('BallStatus="1"', 'BallStatus="3"'),
    lambda s: s.replace('Z=".25" BallStatus="1"', 'Z=".25" BallStatus="1"').replace(
        '</FrameSet>', '<Frame N="16" T="2025-01-01T00:00:00+00:00"/></FrameSet>'),
    lambda s: s.replace('</Positions>', ''),
    lambda s: s.replace('TeamId="H"', 'TeamId="unknown"'),
    lambda s: s.replace('PersonId="p"', 'PersonId="b"'),
])
def test_invalid_layout(tmp_path, mutation):
    with pytest.raises(ValueError):
        build(tmp_path, mutation(xml()))
    assert not (tmp_path / 'index' / 'manifest.json').exists()


@pytest.mark.parametrize('kwargs', [{'limit': 25}, {'deadline': -1}])
def test_budget(tmp_path, kwargs):
    with pytest.raises(ValueError):
        build(tmp_path, **kwargs)


def test_index_tamper(tmp_path):
    out, seal = build(tmp_path)
    with (out / 'rows.sqlite').open('ab') as output:
        output.write(b'x')
    with pytest.raises(ValueError, match='INDEX'):
        src.load_index(out, trusted_manifest_sha256=seal, trusted_access_sha256='0' * 64)


def authorized(out, seal, purposes, windows=None, **extra):
    import dataclasses

    index = src.load_index(out, trusted_manifest_sha256=seal, trusted_access_sha256='0' * 64)
    raw = src.encode({'schema': 'rton.empirical.source_access.v051',
                      'source': dataclasses.asdict(index.binding),
                      'issued_at': int(time.time()) - 10, 'expires_at': int(time.time()) + 10,
                      'purposes': purposes, 'windows': windows or {}, **extra})
    return src.load_index(out, trusted_manifest_sha256=seal,
                          trusted_access_sha256=src.digest(raw)), raw


def test_prefix_and_future_isolation(tmp_path):
    import dataclasses

    source = xml().replace('</FrameSet>', '<Frame N="19" T="2025-01-01T00:00:00.04Z"/></FrameSet>')
    out, seal = build(tmp_path, source)
    anchor = [1, 17, 0]
    future = [*anchor, 400_000]
    binding = src.load_index(out, trusted_manifest_sha256=seal, trusted_access_sha256='0' * 64).binding
    decision = src.encode({'schema': 'rton.empirical.source_posthoc_decision.v051',
                           'source': dataclasses.asdict(binding), 'windows': [future]})
    index, access = authorized(out, seal, ['rank', 'prefix', 'posthoc'],
                               {'prefix': [anchor, [1, 17, 1]], 'posthoc': [future]},
                               decision_sha256=src.digest(decision))
    assert list(index.rank_keys(access)) == sorted(
        [(1, 17, 0), (1, 19, 40000)],
        key=lambda key: src.digest(f'3504|{src.FIXTURE}|1|{key[1]}'.encode()),
    )
    args = dict(period=1, source_frame_id=17, cutoff_us=0)
    prefix, audit = index.read_prefix(access, **args)
    assert prefix['frames'] == [
        {'period': 1, 't_s': '0/1', 'source_frame_id': 17, 'players': {'home00': ['1/1', '-2/1']},
         'ball': {'xyz': ['1/1', '-2/1', '1/4'], 'active': True, 'conflict': False}}
    ]
    assert audit['rows'][0][:3] == anchor
    assert audit['logical_bytes'] == audit['rows'][0][-1]
    with pytest.raises(ValueError, match='ACCESS_DIGEST'):
        index.read_prefix(access + b' ', **args)
    with pytest.raises(ValueError, match='ACCESS_WINDOW'):
        index.read_prefix(access, **{**args, 'source_frame_id': 19})
    with pytest.raises(ValueError, match='DUAL_CUTOFF') as exc:
        index.read_prefix(access, **{**args, 'cutoff_us': 1})
    assert exc.value.receipt['logical_bytes'] == 0
    with pytest.raises(ValueError, match='POSTHOC_DECISION_SEAL'):
        index.read_posthoc(access, **args, horizon_us=400_000, decision=b'{}')
    rows, audit = index.read_posthoc(access, **args, horizon_us=400_000, decision=decision)
    assert [(row['source_frame_id'], row['players'], row['ball']['xyz']) for row in rows] == [(19, {}, None)]
    assert audit['session_logical_bytes'] > audit['logical_bytes']
    assert src.verify_database(out, trusted_manifest_sha256=seal)['counts'] == {'1': 2}


def test_cross_entity_clock_conflict(tmp_path):
    source = xml().replace('Z=".25"', 'Z=".25"').replace(
        'N="17" T="2025-01-01T00:00:00+00:00" X="1" Y="-2" Z',
        'N="17" T="2025-01-01T00:00:00.01Z" X="1" Y="-2" Z')
    with pytest.raises(ValueError, match='SOURCE_CLOCK_CONFLICT'):
        build(tmp_path, source)


def test_governance_path_scope(tmp_path, monkeypatch):
    from v3.rton.empirical.phase2_051.source import launch_051 as launch

    evidence = tmp_path / 'phase2_051'
    gov = evidence / 'governance'
    gov.mkdir(parents=True)
    monkeypatch.setattr(launch, 'PHASE', evidence)
    monkeypatch.setattr(launch, 'ROOT', tmp_path)
    marker = gov / 'READY_051.json'
    raw = src.encode({'status': 'BLOCKED'})
    marker.write_bytes(raw)
    with pytest.raises(ValueError, match='GOVERNANCE_INDEX_NOT_READY'):
        launch.grant(src.digest(raw))
    with pytest.raises(ValueError, match='GOVERNANCE_MARKER_DIGEST'):
        launch.grant('0' * 64)
    policy = {'schema_version': 'rton.empirical.index_allowlist.v051',
              'status': 'READY', 'match_id': src.MATCH, 'deny_all_other_payload_paths': True,
              'static_metadata_allowlist': [], 'tracking_allowlist': [{'path': 'other.xml'}]}
    policy_raw = src.encode(policy)
    (gov / 'INDEX_ALLOWLIST_051.json').write_bytes(policy_raw)
    ready = {'status': 'READY', 'schema_version': 'rton.empirical.governance_ready.v051',
             'real_index_status': 'AUTHORIZED_PENDING_A_VERIFICATION',
             'files_sha256': {'INDEX_ALLOWLIST_051.json': src.digest(policy_raw)}}
    raw = src.encode(ready)
    marker.write_bytes(raw)
    with pytest.raises(ValueError, match='GOVERNANCE_ALLOWLIST_SCOPE'):
        launch.grant(src.digest(raw))


def test_neutral_tracking_groups(tmp_path):
    import sqlite3

    from v3.rton.empirical.phase2_051.source.positions_051 import Positions

    db = sqlite3.connect(':memory:')
    db.execute('CREATE TABLE samples (p, f, slot, ts, offset, payload)')
    parser = Positions(db, None, ())
    fixture = xml().replace('TeamId="H"', 'TeamId="DFL-CLU-FIXTURE"')
    parser.parser.Parse(fixture, True)
    assert parser.slots == {'p': 'team0_00'}
    assert db.execute('SELECT slot FROM samples ORDER BY slot').fetchall() == [('ball',), ('team0_00',)]

def test_governance_sealed_metadata():
    from v3.rton.empirical.phase2_051.source import launch_051 as launch

    path, approved = launch.grant('7818831d266be586ec1d390f08ab12a26b4a2b9c2fcede62027a09cc5c3e0027')
    assert path.name == launch.TRACKING
    assert approved['stat_fingerprint'][2] == 418524833


def test_windows_job_startup_and_cleanup(tmp_path, monkeypatch):
    import subprocess
    import sys

    from v3.rton.empirical.phase2_051.source import launch_051 as launch

    source_dir = tmp_path / 'source'
    source_dir.mkdir()
    monkeypatch.setattr(launch, 'PHASE', tmp_path)
    monkeypatch.setattr(launch, 'grant', lambda digest: None)
    original = subprocess.Popen

    def fixture_process(args, **kwargs):
        return original([sys.executable, '-B', '-c', 'import sys; sys.stdin.buffer.read()'], **kwargs)

    monkeypatch.setattr(launch.subprocess, 'Popen', fixture_process)
    result = launch.launch('0' * 64)
    assert result['exit'] == 0
    assert result['job']['active_processes'] == 0
    assert not (source_dir / 'one_source_pass_051.lock').exists()
    with pytest.raises(FileExistsError):
        launch.launch('0' * 64)
    with pytest.raises(ValueError, match='STARTUP_RECOVERY_NOT_ALLOWED'):
        launch.launch('0' * 64, startup_recovery=True)


@pytest.mark.parametrize('mutation, error', [
    (lambda s: s.replace('>\x00<', '><').replace('<Positions>', '<Positions>junk'), 'UNEXPECTED_XML_TEXT'),
    (lambda s: s.replace('X="1"', 'X="1z"'), 'INVALID_MEASUREMENT'),
    (lambda s: s.replace('</Positions>', '<FrameSet GameSection="firstHalf" TeamId="A" PersonId="p"/></Positions>'),
     'TEAM_ID_CONFLICT'),
    (lambda s: s.replace('</Positions>', '<FrameSet GameSection="firstHalf" TeamId="BALL" PersonId="c"/></Positions>'),
     'BALL_ID_CONFLICT'),
])
def test_explicit_invalid_measurement_reasons(tmp_path, mutation, error):
    with pytest.raises(ValueError, match=error):
        build(tmp_path, mutation(xml()))


def test_stale_access(tmp_path):
    out, seal = build(tmp_path)
    index, access = authorized(out, seal, ['rank'], expires_at=int(time.time()) - 1)
    with pytest.raises(ValueError, match='EXPIRY'):
        list(index.rank_keys(access))


def test_frozen_model_integration_and_future_mutation(tmp_path):
    from v3.rton.empirical.phase2_050.model.model_050 import validate_prefix

    def section(team, person, x, y, ball='', future_x=0):
        frames = []
        for i in range(9):
            measured_x = x if i < 8 else future_x
            frames.append(
                f'<Frame N="{900+i}" T="2025-01-01T00:00:00.{40*i:03}Z" '
                f'X="{measured_x}" Y="{y}" {ball}/>'
            )
        return (
            f'<FrameSet GameSection="firstHalf" TeamId="{team}" PersonId="{person}">'
            + ''.join(frames) + '</FrameSet>'
        )

    def run(folder, mutate):
        folder.mkdir()
        groups = [
            section(team, f'{team}{i}', i, y, future_x=mutate)
            for team, y in [('H', 0), ('A', 20)] for i in range(11)
        ] + [section('BALL', 'ball', 0, 0, 'Z="0" BallStatus="1"', future_x=mutate)]
        out, seal = build(folder, '<PutDataRequest><Positions>'
                          + ''.join(groups) + '</Positions></PutDataRequest>', limit=100_000)
        index, token = authorized(out, seal, ['prefix'], {'prefix': [[1, 907, 280_000]]})
        prefix, receipt = index.read_prefix(token, period=1, source_frame_id=907, cutoff_us=280_000)
        assert validate_prefix(prefix, index.binding).holder_id == 'home00'
        return prefix, receipt

    first, original_reads = run(tmp_path / 'original', 17)
    second, changed_reads = run(tmp_path / 'mutated', 500)
    assert first['source'] != second['source']
    assert first['frames'] == second['frames']
    assert first['roster'] == second['roster']
    # A variable-width future edit shifts later FrameSets, including causal source offsets.
    assert original_reads['logical_bytes'] == changed_reads['logical_bytes']
    assert [row[:3] for row in original_reads['rows']] == [row[:3] for row in changed_reads['rows']]
    assert [row[3] for row in original_reads['rows']] != [row[3] for row in changed_reads['rows']]
    assert [row[1] for row in original_reads['rows']] == list(range(900, 908))
