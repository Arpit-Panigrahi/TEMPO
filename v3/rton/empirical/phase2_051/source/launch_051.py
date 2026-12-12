"""One-shot Windows Job launch for the exact independently approved tracking file."""
import json
import os
import sqlite3
import stat
import subprocess
import sys
import time
from pathlib import Path

from v3.rton.empirical.phase1_042.runtime.watchdog_042 import Win32JobObject
from v3.rton.empirical.phase1_043.runtime.watchdog_043 import _final_job_stats, _reap

from .index_051 import _build, _checked
from .positions_051 import LIMIT, MATCH, REAL, TRACKING, encode, stamp

PHASE = Path(__file__).resolve().parents[1]
ROOT = PHASE.parents[3]
LOCAL_SHA = 'd3dd92e509421a6466acb0a083c009035f1751bc5fd9ef42ffa8f20d01cf7d49'
MAX_SECONDS = 600


def grant(governance_sha):
    governance = PHASE / 'governance'
    with (governance / 'READY_051.json').open('rb') as stream:
        marker = _checked(stream.read(1048577), governance_sha, 'GOVERNANCE_MARKER_DIGEST')
    if (marker.get('status') != 'READY'
            or marker.get('schema_version') != 'rton.empirical.governance_ready.v051'
            or marker.get('real_index_status') != 'AUTHORIZED_PENDING_A_VERIFICATION'):
        raise ValueError('GOVERNANCE_INDEX_NOT_READY')
    expected = marker.get('files_sha256', {}).get('INDEX_ALLOWLIST_051.json')
    with (governance / 'INDEX_ALLOWLIST_051.json').open('rb') as stream:
        policy = _checked(stream.read(1048577), expected, 'GOVERNANCE_ALLOWLIST_DIGEST')
    return validate_policy(policy)


def validate_policy(policy):
    entries = policy.get('tracking_allowlist')
    if (policy.get('schema_version') != 'rton.empirical.index_allowlist.v051'
            or policy.get('status') != 'READY' or policy.get('match_id') != MATCH
            or policy.get('deny_all_other_payload_paths') is not True
            or policy.get('static_metadata_allowlist') != []
            or not isinstance(entries, list) or len(entries) != 1):
        raise ValueError('GOVERNANCE_ALLOWLIST_SCOPE')
    source = ROOT / TRACKING
    entry = entries[0]
    if (entry.get('path'), entry.get('relative_path'), entry.get('role'),
            entry.get('prior_local_sha256')) != (
        str(source), TRACKING, 'standalone_observed_tracking_xml', LOCAL_SHA
    ):
        raise ValueError('GOVERNANCE_ALLOWLIST_SCOPE')
    limits = policy.get('limits', {})
    pitch = policy.get('measurement_mapping', {}).get('pitch', {})
    if (limits.get('index_passes'), limits.get('logical_input_bytes'),
            limits.get('win32_job_memory_bytes'), limits.get('index_seconds'),
            limits.get('retries'), limits.get('output_root'),
            pitch.get('length_m'), pitch.get('width_m'), pitch.get('metadata_open_allowed')) != (
        1, LIMIT, LIMIT, MAX_SECONDS, 0, 'v3/rton/empirical/phase2_051/source', 105, 68, False
    ):
        raise ValueError('GOVERNANCE_ALLOWLIST_POLICY')
    info = source.lstat()
    attributes = getattr(info, 'st_file_attributes', 0)
    if (source.resolve(strict=True) != source or not stat.S_ISREG(info.st_mode)
            or attributes & 0x400 or attributes != entry.get('file_attributes')
            or info.st_nlink != 1 or entry.get('hard_link_count') != 1
            or stamp(info) != entry.get('stat_fingerprint')):
        raise ValueError('GOVERNANCE_ALLOWLIST_STAT')
    return source, entry

def launch(governance_sha, *, startup_recovery=False):
    start = time.monotonic()
    grant(governance_sha)
    job = Win32JobObject(LIMIT)
    source_dir = PHASE / 'source'
    initial = source_dir / 'one_index_attempt_051'
    if startup_recovery:
        error = (initial / 'worker.stderr').read_bytes()
        if not error.rstrip().endswith(b'ValueError: INDEX_JOB_REQUIRED') or (initial / 'index').exists():
            raise ValueError('STARTUP_RECOVERY_NOT_ALLOWED')
    attempt = source_dir / ('startup_recovery_051' if startup_recovery else initial.name)
    proc = None
    stats = {}
    timed_out = False
    try:
        attempt.mkdir()  # A retained attempt directory prevents another real scan.
        with (attempt / 'worker.stdout').open('xb') as stdout, (attempt / 'worker.stderr').open('xb') as stderr:
            proc = subprocess.Popen(
                [sys.executable, '-B', '-m', __spec__.name, '--worker'],
                cwd=ROOT, stdin=subprocess.PIPE, stdout=stdout, stderr=stderr,
                env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'},
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            job.assign_process(int(proc._handle))
            deadline = start + MAX_SECONDS
            if time.monotonic() >= deadline:
                raise TimeoutError('INDEX_DEADLINE_BEFORE_SCAN')
            try:
                proc.communicate(encode({'governance_sha': governance_sha, 'deadline': deadline, 'attempt': attempt.name}),
                                 timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                timed_out = True
    finally:
        if proc is not None:
            _reap(proc, job)
        stats = _final_job_stats(job)
        job.close()
    result = {'worker_pid': proc.pid, 'exit': proc.returncode, 'job': stats,
              'wall_seconds': time.monotonic() - start, 'timed_out': timed_out}
    with (attempt / 'job.json').open('xb') as stream:
        stream.write(encode(result))
    return result


def worker():
    import ctypes

    request = json.loads(sys.stdin.buffer.read(4096))
    kernel = ctypes.windll.kernel32
    from ctypes import wintypes

    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.IsProcessInJob.argtypes = (wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL))
    kernel.IsProcessInJob.restype = wintypes.BOOL
    member = wintypes.BOOL()
    if not kernel.IsProcessInJob(kernel.GetCurrentProcess(), None, ctypes.byref(member)) or not member.value:
        raise ValueError('INDEX_JOB_REQUIRED')
    source, policy = grant(request['governance_sha'])
    if request['attempt'] not in {'one_index_attempt_051', 'startup_recovery_051'}:
        raise ValueError('INDEX_ATTEMPT_SCOPE')
    source_dir = PHASE / 'source'
    attempt = source_dir / request['attempt']
    with (source_dir / 'one_source_pass_051.lock').open('xb') as latch:
        latch.write(encode({'attempt': attempt.name, 'pid': os.getpid()}))
    audit = {'source_bytes': 0, 'source_opens': 0}
    outcome = {'status': 'BLOCKED'}
    try:
        manifest_sha = _build(
            source, attempt / 'index', None, (),
            expected_sha256=LOCAL_SHA, expected_stat=policy['stat_fingerprint'], byte_limit=LIMIT,
            deadline=min(request['deadline'], time.monotonic() + MAX_SECONDS),
            kind=REAL, audit=audit,
        )
        outcome = {'status': 'INDEX_BUILT', 'manifest_sha256': manifest_sha}
    except (ValueError, sqlite3.Error, OSError) as exc:
        code = exc.args[0] if type(exc) is ValueError and exc.args else ''
        outcome['reason'] = code if isinstance(code, str) and code.isidentifier() else type(exc).__name__
    finally:
        with (attempt / 'scan.json').open('xb') as stream:
            stream.write(encode({**outcome, **audit, 'events_read': 0}))
    return 0 if outcome['status'] == 'INDEX_BUILT' else 1


if __name__ == '__main__':
    if sys.argv[1:] == ['--worker']:
        sys.exit(worker())
    if len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and sys.argv[2] != '--startup-recovery'):
        sys.exit('Expected the independently verified governance marker SHA-256.')
    result = launch(sys.argv[1], startup_recovery=len(sys.argv) == 3)
    print(json.dumps(result))
    sys.exit(result['exit'])
