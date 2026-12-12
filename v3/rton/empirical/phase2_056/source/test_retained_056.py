"""Additional retained-evidence tests. No fixture opens a real source."""
import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest

from v3.rton.empirical.phase2_051.source.positions_051 import MATCH, digest, merge
from v3.rton.empirical.phase2_052.source.index_052 import SCHEMA
from v3.rton.empirical.phase2_056.source import launch_056 as launch, policy_056 as policy
from v3.rton.empirical.phase2_056.source.tracking_056 import FullDigestParser
from v3.rton.empirical.phase2_056.pilot.cli_056 import main
from test_source_056 import DOC, KEY, XML, Tracking, project

APPROVAL_SHA = '73c86b39c535cc8652788d22c338e5ebd2091490682b73d1924350332c07461a'


def test_rank_and_causal_row_noninterference():
    def ranked(doc, xml):
        with sqlite3.connect(':memory:') as db:
            db.executescript(SCHEMA)
            tracking = Tracking(db, KEY, project(doc, KEY), b'fixture_type')
            tracking.parser.Parse(xml, True)
            merge(db, MATCH, time.monotonic() + 5)
            return db.execute('SELECT period,frame,rank,payload,sha FROM rows ORDER BY rank').fetchall()

    original = ranked(DOC, XML)
    changed = ranked(DOC.replace(b'OUTCOME', b'SENTINEL'), XML.replace(b'OUTCOME', b'SENTINEL'))
    assert changed == original
    period, frame, rank, payload, row_sha = original[0]
    assert (period, frame, rank, digest(payload)) == (1, 10000, digest(f'3504|{MATCH}|1|10000'.encode()), row_sha)


def test_structural_error_receipt_contains_only_code_and_offset():
    with sqlite3.connect(':memory:') as db:
        db.executescript(SCHEMA)
        audit = {}
        tracking = Tracking(db, KEY, project(DOC, KEY), b'fixture_type')
        wrapped = FullDigestParser(tracking.parser, audit)
        wrapped.Parse(XML.replace(b'home_club', b'unapproved_role'), False)
        wrapped.Parse(b'', True)
        [(reason, offset)] = audit['structural_errors']
        assert reason == 'UNVERIFIED_TRACKING_ROLE' and offset > 0


def test_verified_historical_pins_and_invalid_approval():
    assert policy.policy()['static_metadata_candidate']['stat_fingerprint'][2] == 11930
    values = policy.checked_file(policy.ACCEPTANCE / 'INDEX_APPROVAL_056.json', APPROVAL_SHA)
    assert values['max_source_opens'] == 1
    with pytest.raises(ValueError, match='POLICY_DIGEST'):
        policy.approval('0' * 64)


def test_windows_job_subprocess_rejects_unapproved_request(tmp_path, monkeypatch):
    # Only the harness is redirected. The real worker starts under its Job
    # and independently rejects the bad approval against the retained seal.
    monkeypatch.setattr(launch, 'HOME', tmp_path)
    monkeypatch.setattr(launch, 'approval', lambda _: None)
    popen = launch.subprocess.Popen
    program = (
        "import sys; from pathlib import Path; "
        "from v3.rton.empirical.phase2_056.source import launch_056 as entry; "
        "entry.HOME = Path(sys.argv.pop()); sys.argv[1] = '--worker'; "
        "raise SystemExit(entry.main())"
    )

    def redirected_worker(args, **kwargs):
        return popen([sys.executable, '-B', '-c', program, 'worker', args[-1], str(tmp_path)], **kwargs)

    monkeypatch.setattr(launch.subprocess, 'Popen', redirected_worker)
    assert launch.launch('index', '0' * 64) == 1
    directory = tmp_path / 'index_attempt_056'
    job = json.loads((directory / 'job.json').read_bytes())
    assert job['exit'] == 1
    scan = json.loads((directory / 'scan.json').read_bytes())
    assert scan['reason'] == 'POLICY_DIGEST' and scan['source_opens'] == 0
    assert job['memory_limit_bytes'] == 2**31
    assert not job['timed_out']


def test_pilot_denies_missing_independent_admission(tmp_path, capsys):
    result = main(['selection', '--index', str(tmp_path / 'index'), '--output', str(tmp_path / 'out')])
    assert result == 2
    assert json.loads(capsys.readouterr().out)['reason'] == 'D_ADMISSION_REQUIRED'
    assert not (tmp_path / 'out').exists()



def test_worker_refuses_source_when_approval_is_invalid(tmp_path, monkeypatch):
    monkeypatch.setattr(launch, 'HOME', tmp_path)
    (tmp_path / 'index_attempt_056').mkdir()
    assert launch.worker({'mode': 'index', 'deadline': time.monotonic() + 3, 'approval_sha': '0' * 64}) == 1
    audit = json.loads((tmp_path / 'index_attempt_056' / 'scan.json').read_bytes())
    assert audit['source_opens'] == 0
    assert not (tmp_path / 'one_index_056.lock').exists()


def test_full_approval_scope_retained():
    ready_sha, join = policy.approval(APPROVAL_SHA)
    assert len(ready_sha) == 64 and join['roster']['counts'] == {'home': 20, 'away': 20}


def test_static_worker_uses_one_fixture_read(tmp_path, monkeypatch):
    from v3.rton.empirical.phase2_051.source.positions_051 import stamp

    fixture = tmp_path / 'fixture.xml'
    fixture.write_bytes(DOC)
    info = {'path': str(fixture), 'stat_fingerprint': stamp(fixture.stat()),
            'file_attributes': fixture.stat().st_file_attributes, 'historical_local_sha256': digest(DOC)}
    monkeypatch.setattr(launch, 'HOME', tmp_path)
    monkeypatch.setattr(launch, 'ROOT', tmp_path)
    monkeypatch.setattr(launch, 'policy', lambda: {'static_metadata_candidate': info})
    (tmp_path / 'static_attempt_056').mkdir()
    assert launch.worker({'mode': 'static', 'deadline': time.monotonic() + 5}) == 0
    scan = json.loads((tmp_path / 'static_attempt_056' / 'scan.json').read_bytes())
    assert scan['source_reads'] == 1 and scan['historical_sha_matched']
    assert launch.worker.__module__.endswith('launch_056')


def test_index_fixture_scan_retains_full_digest_on_role_rejection(tmp_path):
    from v3.rton.empirical.phase2_051.source.positions_051 import stamp
    from v3.rton.empirical.phase2_056.source.tracking_056 import build

    source = tmp_path / 'fixture.xml'
    xml = XML.replace(b'home_club', b'unknown')
    source.write_bytes(xml)
    args = {'stat_fingerprint': stamp(source.stat()), 'prior_local_sha256': digest(xml)}
    audit = dict(source_opens=0, source_bytes=0, source_reads=0)
    with pytest.raises(ValueError, match='UNVERIFIED_TRACKING_ROLE'):
        build(source, tmp_path / 'index', args, time.monotonic() + 5, audit,
              project(DOC, KEY), KEY, b'fixture_type', '0' * 64)
    assert (audit['source_bytes'], audit['stream_sha256'], audit['historical_sha_matched']) == (
        len(xml), digest(xml), True)
    assert not (tmp_path / 'index' / 'manifest.json').exists()


def test_index_manifest_fixture(tmp_path, monkeypatch):
    from v3.rton.empirical.phase2_051.source.positions_051 import stamp
    from v3.rton.empirical.phase2_052.source.index_052 import verify_database
    from v3.rton.empirical.phase2_056.source import tracking_056 as indexer

    roster = project(DOC, KEY)
    source = tmp_path / 'fixture.xml'
    source.write_bytes(XML)
    limits = {'stat_fingerprint': stamp(source.stat()), 'prior_local_sha256': digest(XML)}
    audit = dict(source_opens=0, source_bytes=0, source_reads=0)

    def historical_gate_fixture(db, match, deadline):
        counts, origin = merge(db, match, deadline)
        assert counts == {'1': 1}
        for period, frame, ts in [(1, 80707, 2828280000), (2, 100000, 3930760000),
                                  (2, 175258, 6941080000)]:
            db.execute('INSERT INTO rows VALUES(?,?,?,?,?,?)', (period, frame, ts, str(frame), b'{}', '0' * 64))
        return {'1': 70708, '2': 75259}, origin

    def fixture_parser(*args):
        parser = Tracking(*args)
        parser.slots.update({f'{team}{n:02}': f'{team}{n:02}' for team in ('home', 'away') for n in range(20)})
        parser.slots.pop('home00')
        parser.official_sets = 6
        return parser

    monkeypatch.setattr(indexer, 'merge', historical_gate_fixture)
    monkeypatch.setattr(indexer, 'Tracking', fixture_parser)
    directory = tmp_path / 'index'
    sha = indexer.build(source, directory, limits, time.monotonic() + 5, audit, roster, KEY,
                        b'fixture_type', '0' * 64)
    manifest = verify_database(directory, trusted_manifest_sha256=sha)
    assert manifest['tracking_sha256'] == digest(XML)
    assert manifest['events_read'] == 0


def test_roster_receipt_fixture(tmp_path, monkeypatch):
    from v3.rton.empirical.phase2_056.source import seal_roster_056

    monkeypatch.setattr(seal_roster_056, 'HOME', tmp_path)
    for name in seal_roster_056.FILES:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'{}')
    scan = {'status': 'STATIC_PROJECTED', 'historical_sha_matched': True, 'source_opens': 1,
            'source_reads': 1, 'source_bytes': 11930, 'stream_sha256': '0' * 64,
            'counts': {'home': 20, 'away': 20}, 'pitch_m': [105, 68], 'official_team_count': 0}
    (tmp_path / 'static_attempt_056' / 'scan.json').write_text(json.dumps(scan))
    (tmp_path / 'static_attempt_056' / 'job.json').write_text('{"exit":0,"timed_out":false}')
    seal_roster_056.seal()
    ready = json.loads((tmp_path / 'ROSTER_READY_056.json').read_bytes())
    assert ready['outcome_fields_admitted'] is False



def test_pilot_bridge_uses_sealed_runner(tmp_path, monkeypatch):
    from v3.rton.empirical.phase2_056.pilot import cli_056, worker_056

    monkeypatch.setattr(cli_056, 'verify_admission', lambda _: {})
    monkeypatch.setattr(cli_056, 'stage_access', lambda *_: b'access')
    monkeypatch.setattr(cli_056, 'run_selection', lambda *_, **__: {'status': 'SELECTION_INCOMPLETE'})
    assert cli_056.main(['selection', '--index', str(tmp_path / 'index'),
                         '--output', str(tmp_path / 'out')]) == 3
    assert worker_056.Adapter.__module__.endswith('worker_056')


def test_pilot_bridge_stops_at_blocked_source_seal(tmp_path, monkeypatch):
    from v3.rton.empirical.phase2_056.pilot import admission_056 as bridge
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import Blocked

    monkeypatch.setattr(bridge, 'HOME', tmp_path)
    index = tmp_path / bridge.INDEX_NAME
    approved = {
        'schema': bridge.SCHEMA, 'governance_sha256': bridge.GOVERNANCE,
        'checksum_resolution': 'authorized_policy_resolution',
        'checksum_resolution_sha256': bridge.POLICY_SHA, 'source_marker_sha256': '0' * 64,
    }
    monkeypatch.setattr(bridge, 'read_seal', lambda *_: (approved, b''))
    monkeypatch.setattr(bridge, 'validate_admission', lambda *_: None)
    request = {'admission': str(tmp_path / 'admission.json'), 'admission_sha256': '0' * 64,
               'index': str(index)}
    with pytest.raises(Blocked, match='DEPENDENCY_NOT_READY'):
        bridge.verify_admission(request)
    (tmp_path / 'READY_056.json').write_bytes(b'{"status":"BLOCKED"}')
    monkeypatch.setattr(bridge, 'pinned_json', lambda *_: {'status': 'BLOCKED'})
    with pytest.raises(Blocked, match='DEPENDENCY_BLOCKED'):
        bridge.verify_admission(request)

