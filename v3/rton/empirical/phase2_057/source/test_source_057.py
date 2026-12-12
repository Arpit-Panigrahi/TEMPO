import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pytest

from ...phase2_051.source.positions_051 import MATCH, digest, stamp
from ...phase2_056.source.roster_056 import token
from .ingest_057 import AuditParser, Tracking, parse_stage
from .pins_057 import evidence

KEY = bytes(32)
ROSTER = {'players': {token(KEY, 'person', 'P1'): [token(KEY, 'team', 'HOME'), 'home00']},
          'official_teams': []}
LITERAL = b''


def xml(groups, literal):
    return (f'<PutDataRequest MessageTime="" RequestId="" TransmissionComplete="" TransmissionSuspended="">'
            f'<Positions EventTime=""><MetaData MatchId="{MATCH}" Type="{literal.decode()}">'
            f'<PitchSize X="105" Y="68"/></MetaData>{groups}</Positions></PutDataRequest>').encode()


def group(person, team, *, suffix='', section='firstHalf', frames=None):
    person = f'PersonId="{person}"' if person is not None else ''
    if frames is None:
        frames = f'<Frame N="10000" T="2019-01-01T00:00:00Z" X="1" Y="2"{suffix}/>'
    return f'<FrameSet {person} TeamId="{team}" GameSection="{section}" MatchId="{MATCH}">{frames}</FrameSet>'


@pytest.fixture(scope='module')
def fixture():
    _, _, literal, _ = evidence()
    return literal


@pytest.mark.parametrize('role,person,team,suffix,blocking', [
    ('roster_player', 'P1', 'HOME', '', False),
    ('roster_team_mismatch', 'P1', 'OTHER', '', False),
    ('nonroster_excluded', 'P2', 'HOME', '', False),
    ('corroborated_official', 'P2', 'REFEREE', '', False),
    ('ball', 'B', 'bAlL', ' Z="0.2" BallStatus="1"', False),
    ('missing_person_id', None, 'HOME', '', True),
    ('malformed_person_id', 'P/2', 'HOME', '', True),
    ('ball_player_conflict', 'P1', 'ball', '', True),
])
def test_first_group(tmp_path, fixture, role, person, team, suffix, blocking):
    result = run(tmp_path, fixture, group(person, team, suffix=suffix))
    assert result['categories'][role]['count'] == 1
    assert result['quarantined_groups'] == int(blocking)
    assert result['frames'] == 1
    assert result['structural_complete']


def run(tmp_path, literal, groups):
    source = tmp_path / 'fixture.xml'
    data = xml(groups, literal)
    source.write_bytes(data)
    entry = {'stat_fingerprint': stamp(source.stat()), 'prior_local_sha256': digest(data)}
    audit = {'source_opens': 0, 'source_reads': 0, 'source_bytes': 0}
    parse_stage(source, tmp_path / 'stage.sqlite', entry, time.monotonic() + 10,
                audit, ROSTER, KEY, literal)
    return audit


def test_continuation(tmp_path, fixture):
    result = run(tmp_path, fixture, group('P1', 'OTHER') + group('P1', 'HOME') +
                 group('P2', 'HOME') + group('B', 'ball', section='secondHalf', suffix=' Z="0.2" BallStatus="1"'))
    assert result['historical_sha_matched']
    assert result['categories']['duplicate_group']['count'] == 1
    assert result['frames'] == 4
    assert result['periods']['2']['frames'] == 1
    assert result['periods']['2']['ball_status'] == {'active': 1}
    assert result['categories']['ball']['count'] == 1
    assert result['hash_only_bytes'] == 0
    with sqlite3.connect(tmp_path / 'stage.sqlite') as db:
        assert db.execute('SELECT count(*) FROM frames').fetchone() == (4,)


def test_syntax_and_security():
    for sample, category in [(b'<x></y>', 'xml_syntax'),
                             (b'<!DOCTYPE x SYSTEM "https://invalid.example"><x/>', 'forbidden_xml')]:
        audit = {}
        tracking = Tracking(sqlite3.connect(':memory:'), KEY, ROSTER, LITERAL)
        wrapper = AuditParser(tracking.parser, audit)
        wrapper.Parse(sample, False)
        wrapper.Parse(b' ', False)
        assert audit['parser_stop']['category'] == category




def test_retained_map_assignment(tmp_path, fixture, monkeypatch):
    from . import ingest_057

    _, join, _, _ = evidence()
    key = bytes.fromhex(join['key'])
    record_key, record = next(iter(join['roster']['players'].items()))

    def fixture_token(test_key, kind, value):
        if test_key != key:
            raise ValueError("fixture key mismatch")
        return record_key if (kind, value) == ('person', 'P1') else token(test_key, kind, value)

    monkeypatch.setattr(ingest_057, 'token', fixture_token)
    data = xml(group('P1', 'DIFFERENT'), fixture)
    source = tmp_path / 'fixture.xml'
    source.write_bytes(data)
    entry = {'stat_fingerprint': stamp(source.stat()), 'prior_local_sha256': digest(data)}
    audit = {'source_opens': 0, 'source_reads': 0, 'source_bytes': 0}
    stage = tmp_path / 'stage.sqlite'
    parse_stage(source, stage, entry, time.monotonic() + 10, audit, join['roster'], key, fixture)
    assert audit['categories']['roster_team_mismatch']['count'] == 1
    with sqlite3.connect(stage) as db:
        assert db.execute('SELECT slot, quarantine FROM groups').fetchall() == [(record[1], 0)]


def test_structural_taxonomy(tmp_path, fixture):
    frame = '<Frame N="1" T="2019-01-01T00:00:00Z" X="2" Y="3"/>'
    bad = '<Frame N="junk" T="junk" X="abc" BallStatus="maybe" Bad="1"/>'
    groups = (group('P1', 'REFEREE', frames=frame + frame + bad) + group('B', 'ball', frames='') +
              group('B', 'HOME', section='secondHalf') + group('C', 'ball', section='unknown'))
    result = run(tmp_path, fixture, groups)
    assert result['structural_complete']
    assert result['quarantined_groups'] == 4
    assert {'duplicate_frame', 'invalid_clock', 'invalid_frame_id', 'invalid_measurement_or_ball_status',
            'unknown_measurement_attributes', 'ball_fields_on_nonball', 'empty_group', 'unsupported_period',
            'conflicting_ball_and_nonball_role', 'multiple_ball_identities', 'roster_official_team_marker'
            } <= result['categories'].keys()


def test_release_candidate(tmp_path, fixture, monkeypatch):
    from . import release_057
    from .pins_057 import SOURCE_SHA

    roster = {'players': {}, 'official_teams': []}
    groups = []
    for side in ('home', 'away'):
        for index in range(20):
            person = f'{side}{index}'
            roster['players'][token(KEY, 'person', person)] = [token(KEY, 'team', side), f'{side}{index:02}']
            groups.append(group(person, side))
    groups.extend(group(f'X{i}', 'HOME') for i in range(6))
    groups.append(group('B', 'ball', suffix=' Z="0" BallStatus="1"'))
    groups.append(group('B', 'ball', section='secondHalf', frames=
                        '<Frame N="100000" T="2019-01-01T00:00:01Z" X="1" Y="1" Z="0" BallStatus="1"/>'))
    source, stage = tmp_path / 'fixture.xml', tmp_path / 'stage.sqlite'
    data = xml(''.join(groups), fixture)
    source.write_bytes(data)
    entry = {'stat_fingerprint': stamp(source.stat()), 'prior_local_sha256': digest(data)}
    audit = {'source_opens': 0, 'source_reads': 0, 'source_bytes': 0}
    deadline = time.monotonic() + 10
    parse_stage(source, stage, entry, deadline, audit, roster, KEY, fixture)
    monkeypatch.setattr(release_057, 'EXPECTED_COUNTS', {'1': 1, '2': 1})
    monkeypatch.setattr(release_057, 'EXPECTED_SPANS', [(1, 10000, 10000, 0, 0), (2, 100000, 100000, 1000000, 1000000)])
    index = tmp_path / 'index'
    assert len(release_057.build_index(stage, index, entry, audit, deadline)) == len(SOURCE_SHA)
    assert (index / 'manifest.json').is_file()
    with pytest.raises(ValueError, match='STAGE_DIGEST_MISMATCH'):
        release_057.build_index(stage, tmp_path / 'no-index', entry, {**audit, 'stage_sha256': 'wrong'}, deadline)


def test_shared_clock_conflict():
    from .release_057 import verify_shared_clock

    with sqlite3.connect(':memory:') as db:
        db.execute('CREATE TABLE samples(period, frame, offset, ts)')
        db.executemany('INSERT INTO samples VALUES (1, 100, ?, ?)', [(12, 3), (45, 4)])
        audit = {'categories': {}}
        with pytest.raises(ValueError, match='SOURCE_CLOCK_CONFLICT'):
            verify_shared_clock(db, audit)
    assert audit['categories']['cross_group_clock_conflict']['first_offset'] == 12


@pytest.mark.parametrize('changes,reason', [
    ({'historical_sha_matched': False}, 'TRACKING_IDENTITY_OR_STRUCTURE'),
    ({'quarantined_groups': 1}, 'UNRESOLVED_QUARANTINE'),
    ({'nonroster_exclusions': 7}, 'TRACKING_HISTORICAL_INVENTORY'),
])
def test_release_denials(changes, reason):
    from .release_057 import stage_gate

    good = {'historical_sha_matched': True, 'structural_complete': True, 'quarantined_groups': 0,
            'global_structural_error': False, 'nonroster_exclusions': 6}
    with pytest.raises(ValueError, match=reason):
        stage_gate({**good, **changes})


def test_grant_validation():
    from .pins_057 import verified_grant

    required = {'status': 'APPROVED'}
    now = datetime.now(timezone.utc)
    valid = {**required, 'expires_utc': (now + timedelta(minutes=1)).isoformat()}
    verified_grant(valid, required)
    with pytest.raises(ValueError, match='APPROVAL_SCOPE'):
        verified_grant({**valid, 'status': 'WITHHELD'}, required)
    with pytest.raises(ValueError, match='APPROVAL_EXPIRED'):
        verified_grant({**valid, 'expires_utc': now.isoformat()}, required)



def test_bound_index_grant(tmp_path, monkeypatch):
    from . import pins_057 as pins
    from ...phase2_056.source.launch_056 import atomic

    entry, _, _, retained = evidence()
    monkeypatch.setattr(pins, 'HOME', tmp_path)
    monkeypatch.setattr(pins, 'ACCEPTANCE', tmp_path)
    monkeypatch.setattr(pins, 'CODE', ('code.py',))
    source = tmp_path / 'code.py'
    source.write_bytes(b'pass')
    reports = ('fixture_tests.txt', 'fixture_trace.json')
    for name in reports:
        (tmp_path / name).write_bytes(b'pass')
    preflight = {
        'status': 'PREFLIGHT_READY', 'retained': retained, 'tracking_sha256': pins.SOURCE_SHA,
        'tracking_stat_fingerprint': entry['stat_fingerprint'], 'code_sha256': {'code.py': digest(b'pass')},
        'verification': {'test_exit': 0, 'line_percent': 80,
                         'files_sha256': {name: digest(b'pass') for name in reports}},
    }
    path = tmp_path / 'PREFLIGHT_READY_057.json'
    atomic(path, preflight)
    preflight_sha = pins.file_digest(path)
    grant = {
        'schema': 'rton.empirical.index_approval.v057', 'status': 'APPROVED',
        'preflight_sha256': preflight_sha, 'tracking_sha256': pins.SOURCE_SHA,
        'tracking_stat_fingerprint': entry['stat_fingerprint'], 'max_source_opens': 1,
        'max_input_bytes': pins.LIMIT, 'monotonic_seconds': 600, 'win32_job_memory_bytes': pins.LIMIT,
        'retries': 0, 'event_xml_opens': 0, 'static_metadata_opens': 0,
        'new_tracking_diagnostic_opens': 0, 'latch': 'source/one_index_057.lock',
        'expires_utc': (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
    }
    grant_path = tmp_path / 'INDEX_APPROVAL_057.json'
    atomic(grant_path, grant)
    approval_sha = pins.file_digest(grant_path)
    assert pins.index_grant(approval_sha, preflight_sha)[0] == entry
    source.write_bytes(b'changed')
    with pytest.raises(ValueError, match='PREFLIGHT_PIN'):
        pins.index_grant(approval_sha, preflight_sha)


def test_worker_denies_before_latch(tmp_path, monkeypatch):
    import json
    from . import launch_057 as launch

    monkeypatch.setattr(launch, 'HOME', tmp_path)
    attempt = tmp_path / launch.ATTEMPT
    attempt.mkdir()

    def denied(*_):
        raise ValueError('APPROVAL_SCOPE')

    monkeypatch.setattr(launch, 'index_grant', denied)
    assert launch.worker({'deadline': time.monotonic() + 10, 'grant_sha': 'mock', 'preflight_sha': 'mock'}) == 1
    result = json.loads((attempt / 'scan.json').read_bytes())
    assert result['source_opens'] == 0
    assert result['reason'] == 'APPROVAL_SCOPE'
    assert not (tmp_path / 'one_index_057.lock').exists()
    with pytest.raises(ValueError, match='APPROVAL_SCOPE'):
        launch.launch('mock', 'mock')


def test_bridge_requires_admission():
    from ..pilot import admission_057 as pilot

    with pytest.raises(ValueError, match='D_ADMISSION_REQUIRED'):
        pilot.verify_admission({})
    with pytest.raises(ValueError, match='ABSOLUTE_ADMISSION_AND_INDEX_PATHS_REQUIRED'):
        pilot.verify_admission({'admission': 'relative.json', 'admission_sha256': '1' * 64,
                                'index': 'index'})
