import json
import subprocess
import sys
from pathlib import Path

import pytest

from v3.rton.empirical.phase2_051.source.positions_051 import digest, encode, stamp
from v3.rton.empirical.phase2_052.source import launch_052 as launch

MARKER = 'ed6f02e5f1b780f2ca22745b5675968bb2904e30eeb63cc6900fbc1e33c50bd8'


def test_grant_metadata_only():
    source, entry, policy = launch.grant(MARKER, 'diagnostic')
    assert stamp(source.lstat()) == entry['stat_fingerprint']
    assert entry['stat_fingerprint'][2] == 418524833
    assert len(policy) == 64
    with pytest.raises(ValueError, match='POLICY_DIGEST'):
        launch.grant('0' * 64, 'index')


def test_launch_real_job_fixture_only(tmp_path, monkeypatch):
    monkeypatch.setattr(launch, 'HOME', tmp_path)
    monkeypatch.setattr(launch, 'grant', lambda *_: (None, None, 'policy'))
    original = subprocess.Popen

    def child(argv, **kwargs):
        # Exercise the production inherited Job handle verification. The empty request cannot reach a file.
        proc = original(argv, **kwargs)
        communicate = proc.communicate
        proc.communicate = lambda input, timeout: communicate(b'{}', timeout=timeout)
        return proc

    monkeypatch.setattr(launch.subprocess, 'Popen', child)
    assert launch.launch('diagnostic', 'unused') == 1
    job = json.loads((tmp_path / 'diagnostic_attempt_052' / 'job.json').read_bytes())
    assert job['job']['active_processes'] == 0
    assert 0 < job['job']['peak_job_memory_bytes'] <= job['memory_limit_bytes'] == 2**31
    assert b"KeyError: 'mode'" in (tmp_path / 'diagnostic_attempt_052' / 'worker.stderr').read_bytes()
    with pytest.raises(FileExistsError):
        launch.launch('diagnostic', 'unused')


@pytest.mark.parametrize('xml, exit_code', [(b'<PutDataRequest/>', 0), (b'<!DOCTYPE d><d/>', 1)])
def test_exclusive_worker_latch(tmp_path, monkeypatch, xml, exit_code):
    fixture = tmp_path / 'fixture.xml'
    fixture.write_bytes(xml)
    attempt = tmp_path / 'diagnostic_attempt_052'
    attempt.mkdir()
    monkeypatch.setattr(launch, 'HOME', tmp_path)
    monkeypatch.setattr(launch, 'grant', lambda *_: (fixture, {'stat_fingerprint': stamp(fixture.stat())}, 'p'))
    request = {'mode': 'diagnostic', 'marker_sha': 'm', 'deadline': 10**15}
    assert launch.execute_worker(request) == exit_code
    audit = json.loads((attempt / 'scan.json').read_bytes())
    assert audit['source_opens'] == audit['source_reads'] == 1
    with pytest.raises(FileExistsError):
        launch.execute_worker(request)


def test_require_job_direct():
    with pytest.raises(ValueError, match='SOURCE_JOB_REQUIRED'):
        launch.require_job(1)


@pytest.mark.parametrize('argv, result', [
    (['diagnostic', 'marker'], ('diagnostic', 'marker')),
    (['index', 'marker', 'fixture'], ('index', 'marker', 'fixture')),
])
def test_cli_paths(monkeypatch, argv, result):
    monkeypatch.setattr(sys, 'argv', ['launcher', *argv])
    monkeypatch.setattr(launch, 'launch', lambda *args: args)
    assert launch.main() == result


def test_unknown_cli(monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['launcher'])
    with pytest.raises(SystemExit):
        launch.main()


def test_fixture_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(launch, 'HOME', tmp_path)
    (tmp_path / 'diagnostic_attempt_052').mkdir()
    evidence = {
        'diagnostic_attempt_052/scan.json': encode({'status': 'DIAGNOSTIC_COMPLETE', 'source_opens': 1,
            'source_reads': 1, 'source_bytes': 65536, 'policy_sha256': 'p',
            'partial_sha256': '1e05e0bbe89a5829baabd63f1a354609741454724a0974b82073ac6805cda822'}),
        'diagnostic_attempt_052/job.json': encode({'exit': 0, 'timed_out': False}),
        'direct_final.txt': b'test',
        'coverage_final.json': encode({'percent': 81}),
        **{name: b'code' for name in ['positions_052.py', 'index_052.py', 'launch_052.py', 'diagnostic_052.py']},
    }
    for name, payload in evidence.items():
        (tmp_path / name).write_bytes(payload)
    gate = encode({'status': 'PASS', 'policy_sha256': 'p', 'test_exit': 0, 'coverage_exit': 0,
                   'files_sha256': {name: digest(payload) for name, payload in evidence.items()}})
    (tmp_path / 'FIXTURE_GATE_052.json').write_bytes(gate)
    launch.verify_fixture_gate(digest(gate), 'p')
    with pytest.raises(ValueError, match='FIXTURE_GATE_SCOPE'):
        launch.verify_fixture_gate(digest(gate), 'other')
    (tmp_path / 'positions_052.py').write_bytes(b'tampered')
    with pytest.raises(ValueError, match='FIXTURE_GATE_DIGEST'):
        launch.verify_fixture_gate(digest(gate), 'p')
