"""Independent policy validation and one-shot source worker."""
import ctypes
import json
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from v3.rton.empirical.phase1_042.runtime.watchdog_042 import (
    Win32JobObject, _KERNEL32, _JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
)
from v3.rton.empirical.phase1_043.runtime.watchdog_043 import _final_job_stats, _reap
from v3.rton.empirical.phase2_051.source.index_051 import _checked
from v3.rton.empirical.phase2_051.source.launch_051 import validate_policy
from v3.rton.empirical.phase2_051.source.positions_051 import LIMIT, checkpoint, encode, file_digest

from .diagnostic_052 import MAX_BYTES, capture

HOME = Path(__file__).resolve().parent
ROOT = HOME.parents[4]
POLICY = 'DIAGNOSTIC_INDEX_POLICY_052.json'
MARKER = 'EARLY_POLICY_READY_052.json'
HEAD = '0d60361e9eec379898cbb2bb67270901d7c1c41c'
LIMITS = {'diagnostic': (MAX_BYTES, 30), 'index': (LIMIT, 600)}
GOVERNANCE = 'v3/rton/empirical/phase2_051/governance/INDEX_ALLOWLIST_051.json'
GOVERNANCE_SHA = 'c5e1555da7c04bee0cec4c7dc703717a595ed4b841bc26dcbc2655bfbbaa5b65'


def checked_file(path, sha):
    with path.open('rb') as stream:
        return _checked(stream.read(1048577), sha, 'POLICY_DIGEST')


def grant(marker_sha, mode):
    directory = HOME.parent / 'acceptance'
    marker = checked_file(directory / MARKER, marker_sha)
    if (marker.get('schema_version'), marker.get('status'), marker.get('git_head'),
            marker.get('no_policy_writes_after_marker')) != (
            'rton.empirical.early_policy_ready.v052', 'READY', HEAD, True):
        raise ValueError('POLICY_MARKER_SCOPE')
    policy = checked_file(directory / POLICY, marker.get('files_sha256', {}).get(POLICY))
    if (policy.get('schema_version'), policy.get('status'), policy.get('git_head'),
            policy.get('deny_all_other_payload_paths'), policy.get('static_metadata_allowlist'),
            policy.get('source_admission_status')) != (
            'rton.empirical.diagnostic_index_policy.v052', 'READY', HEAD, True, [],
            'BLOCKED_PENDING_INDEPENDENT_VERIFICATION'):
        raise ValueError('POLICY_SCOPE')
    old = checked_file(ROOT / GOVERNANCE, GOVERNANCE_SHA)
    if any(policy.get(key) != old[key] for key in (
            'match_id', 'tracking_allowlist', 'measurement_mapping', 'blocked_paths')):
        raise ValueError('HISTORICAL_POLICY_SCOPE')
    if policy.get('basis_sha256', {}).get(GOVERNANCE) != GOVERNANCE_SHA:
        raise ValueError('HISTORICAL_POLICY_DIGEST')
    bound = policy[mode]
    max_bytes, max_seconds = LIMITS[mode]
    if (bound.get('max_attempts'), bound.get('max_source_opens'), bound.get('max_input_bytes'),
            bound.get('monotonic_seconds'), bound.get('win32_job_memory_bytes'),
            bound.get('max_reads' if mode == 'diagnostic' else 'retries')) != (
            1, 1, max_bytes, max_seconds, LIMIT, 1 if mode == 'diagnostic' else 0):
        raise ValueError('POLICY_LIMITS')
    return (*validate_policy(old), marker['files_sha256'][POLICY])


def require_job(handle):
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.IsProcessInJob.argtypes = (wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL))
    kernel.IsProcessInJob.restype = wintypes.BOOL
    member = wintypes.BOOL()
    if not kernel.IsProcessInJob(kernel.GetCurrentProcess(), handle, ctypes.byref(member)) or not member.value:
        raise ValueError('SOURCE_JOB_REQUIRED')
    limits = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    if (not _KERNEL32.QueryInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits), None)
            or limits.ProcessMemoryLimit != LIMIT or limits.JobMemoryLimit != LIMIT
            or limits.BasicLimitInformation.LimitFlags & 0x2300 != 0x2300):
        raise ValueError('SOURCE_JOB_LIMIT_REQUIRED')


def write(path, obj):
    with path.open('xb') as stream:
        stream.write(encode(obj))


def verify_fixture_gate(sha, policy_sha):
    gate = checked_file(HOME / 'FIXTURE_GATE_052.json', sha)
    if (gate.get('status'), gate.get('policy_sha256'), gate.get('test_exit'),
            gate.get('coverage_exit')) != ('PASS', policy_sha, 0, 0):
        raise ValueError('FIXTURE_GATE_SCOPE')
    paths = ('diagnostic_attempt_052/scan.json', 'diagnostic_attempt_052/job.json',
             'positions_052.py', 'index_052.py', 'launch_052.py', 'diagnostic_052.py',
             'direct_final.txt', 'coverage_final.json')
    if any(file_digest(HOME / name) != gate.get('files_sha256', {}).get(name) for name in paths):
        raise ValueError('FIXTURE_GATE_DIGEST')
    diagnostic = checked_file(HOME / paths[0], gate['files_sha256'][paths[0]])
    job = checked_file(HOME / paths[1], gate['files_sha256'][paths[1]])
    coverage = checked_file(HOME / paths[-1], gate['files_sha256'][paths[-1]])
    if (diagnostic.get('status'), diagnostic.get('source_opens'), diagnostic.get('source_reads'),
            diagnostic.get('source_bytes'), diagnostic.get('partial_sha256'), diagnostic.get('policy_sha256'),
            job.get('exit'), job.get('timed_out')) != (
            'DIAGNOSTIC_COMPLETE', 1, 1, MAX_BYTES,
            '1e05e0bbe89a5829baabd63f1a354609741454724a0974b82073ac6805cda822', policy_sha, 0, False):
        raise ValueError('DIAGNOSTIC_GATE_SCOPE')
    if coverage.get('percent', 0) < 80:
        raise ValueError('FIXTURE_COVERAGE')


def execute_worker(request):
    mode = request['mode']
    source, entry, policy_sha = grant(request['marker_sha'], mode)
    if mode == 'index':
        verify_fixture_gate(request['fixture_sha'], policy_sha)
    deadline = min(request['deadline'], time.monotonic() + LIMITS[mode][1])
    checkpoint(deadline)
    attempt = HOME / (mode + '_attempt_052')
    write(HOME / ('one_' + mode + '_052.lock'), {'policy_sha256': policy_sha})
    audit = {'source_opens': 0, 'source_reads': 0, 'source_bytes': 0,
             'event_opens': 0, 'metadata_opens': 0, 'policy_sha256': policy_sha}
    outcome = {'status': 'BLOCKED'}
    try:
        if mode == 'diagnostic':
            capture(source, entry['stat_fingerprint'], deadline, audit)
            outcome = {'status': 'DIAGNOSTIC_COMPLETE'}
        else:
            from .index_052 import build_real
            manifest_sha = build_real(source, entry, attempt, deadline, audit)
            outcome = {'status': 'INDEX_BUILT', 'manifest_sha256': manifest_sha}
    except Exception as exc:
        code = exc.args[0] if type(exc) is ValueError and exc.args else ''
        outcome['reason'] = code if isinstance(code, str) and code.isidentifier() else type(exc).__name__
    finally:
        write(attempt / 'scan.json', {**audit, **outcome})
    return int(outcome['status'] == 'BLOCKED')


def launch(mode, marker_sha, fixture_sha=None):
    import _winapi

    started = time.monotonic()
    _, _, policy_sha = grant(marker_sha, mode)
    if mode == 'index':
        verify_fixture_gate(fixture_sha, policy_sha)
    attempt = HOME / (mode + '_attempt_052')
    attempt.mkdir()
    deadline = started + LIMITS[mode][1]
    job = Win32JobObject(LIMIT)
    proc = None
    timed_out = False
    try:
        with (attempt / 'worker.stdout').open('xb') as stdout, (attempt / 'worker.stderr').open('xb') as stderr:
            parent = _winapi.GetCurrentProcess()
            handle = _winapi.DuplicateHandle(parent, job._handle, parent, 0, True, 2)
            try:
                startup = subprocess.STARTUPINFO(lpAttributeList={'handle_list': [handle]})
                proc = subprocess.Popen(
                    [sys.executable, '-B', '-m', __spec__.name, '--worker', str(handle)],
                    cwd=ROOT, stdin=subprocess.PIPE, stdout=stdout, stderr=stderr,
                    creationflags=subprocess.CREATE_NO_WINDOW, startupinfo=startup,
                )
            finally:
                _winapi.CloseHandle(handle)
            job.assign_process(int(proc._handle))
            try:
                proc.communicate(encode({'mode': mode, 'marker_sha': marker_sha, 'deadline': deadline,
                                         'fixture_sha': fixture_sha}),
                                 timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                timed_out = True
    finally:
        if proc is not None:
            _reap(proc, job)
        stats = _final_job_stats(job)
        job.close()
        write(attempt / 'job.json', {'exit': None if proc is None else proc.returncode,
                                    'job': stats, 'timed_out': timed_out, 'memory_limit_bytes': LIMIT,
                                    'wall_seconds': time.monotonic() - started})
    return int(timed_out or proc.returncode != 0)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--worker':
        handle = int(sys.argv[2])
        request = json.loads(sys.stdin.buffer.read(4096))
        try:
            require_job(handle)
        finally:
            _KERNEL32.CloseHandle(handle)
        return execute_worker(request)
    if len(sys.argv) == 3 and sys.argv[1] == 'diagnostic':
        return launch(*sys.argv[1:])
    if len(sys.argv) == 4 and sys.argv[1] == 'index':
        return launch(*sys.argv[1:])
    raise SystemExit('Expected diagnostic <policy marker SHA-256> or index <policy marker SHA-256> <fixture gate SHA-256>.')


if __name__ == '__main__':
    sys.exit(main())
