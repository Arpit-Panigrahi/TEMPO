"""One-shot offline source operations under the frozen Windows Job watchdog."""
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

from ...phase2_051.source.positions_051 import LIMIT, checkpoint, digest, encode, file_digest, stamp
from ...phase2_052.source.index_052 import publish_manifest
from ...phase2_052.source.launch_052 import Win32JobObject, _KERNEL32, _final_job_stats, _reap, require_job, write
from .policy_056 import HOME, ROOT, POLICY_SHA, DIAGNOSTIC_SEALS, TIMES, TYPE, approval, policy
from .roster_056 import project
from .tracking_056 import build


def atomic(path, value):
    temporary = path.with_suffix('.pending')
    with temporary.open('xb') as stream:
        stream.write(encode(value))
        stream.flush()
        os.fsync(stream.fileno())
    temporary.rename(path)


def pin(path, entry):
    info = path.lstat()
    if (path.resolve(strict=True) != path or path.parent != ROOT or info.st_nlink != 1
            or info.st_file_attributes != entry.get('file_attributes', 32)
            or stamp(info) != entry['stat_fingerprint']):
        raise ValueError('SOURCE_PATH_PIN')


def capture(path, entry, deadline, audit):
    checkpoint(deadline)
    with path.open('rb', buffering=0) as stream:
        audit['source_opens'] = 1
        info = os.fstat(stream.fileno())
        opened = stamp(info)
        if opened[:4] != entry['stat_fingerprint'][:4] or info.st_nlink != 1:
            raise ValueError('SOURCE_HANDLE_PIN')
        pin(path, entry)
        audit['source_reads'] = 1
        data = stream.read(entry['stat_fingerprint'][2])
        audit.update(source_bytes=len(data), stream_sha256=digest(data))
        if stamp(os.fstat(stream.fileno())) != opened:
            raise ValueError('SOURCE_HANDLE_CHANGED')
    pin(path, entry)
    if len(data) != entry['stat_fingerprint'][2] or audit['stream_sha256'] != entry['historical_local_sha256']:
        raise ValueError('STATIC_FULL_SHA256_MISMATCH')
    audit['historical_sha_matched'] = True
    return data


def worker(request):
    mode = request['mode']
    directory = HOME / f'{mode}_attempt_056'
    deadline = request['deadline']
    started = time.monotonic()
    audit = dict(status='BLOCKED', source_opens=0, source_reads=0, source_bytes=0, event_opens=0,
                 new_tracking_diagnostic_opens=0, policy_sha256=POLICY_SHA)
    try:
        current = policy()
        if mode == 'index':
            roster_sha, join = approval(request['approval_sha'])
            entry, = current['tracking_allowlist']
        else:
            entry = current['static_metadata_candidate']
        source = Path(entry['path'])
        pin(source, entry)
        write(HOME / f'one_{mode}_056.lock', {'policy_sha256': POLICY_SHA,
                                              'approval_sha256': request.get('approval_sha')})
        checkpoint(deadline)
        if mode == 'static':
            key = secrets.token_bytes(32)
            roster = project(capture(source, entry, deadline, audit), key)
            checkpoint(deadline)
            atomic(directory / 'offline_join.json', {'key': key.hex(), 'roster': roster})
            audit.update(static_metadata_opens=1, counts=roster['counts'], pitch_m=roster['pitch_m'],
                         official_team_count=len(roster['official_teams']), status='STATIC_PROJECTED')
        else:
            index = directory / 'index'
            manifest_sha = build(source, index, entry, deadline, audit, join['roster'],
                                 bytes.fromhex(join['key']), TYPE.read_bytes(), roster_sha)
            audit.update(index_manifest_sha256=manifest_sha, status='INDEX_BUILT')
    except Exception as exc:
        code = str(exc)
        audit['reason'] = code if type(exc) is ValueError and code.isidentifier() and code.isupper() else type(exc).__name__
    finally:
        audit['worker_seconds'] = time.monotonic() - started
        atomic(directory / 'scan.json', audit)
    return int(audit['status'] == 'BLOCKED')


def launch(mode, approval_sha=None):
    import _winapi

    started = time.monotonic()
    policy()
    if mode == 'index':
        approval(approval_sha)
    directory = HOME / f'{mode}_attempt_056'
    directory.mkdir()
    deadline = started + TIMES[mode]
    job = Win32JobObject(LIMIT)
    proc = None
    timed_out = False
    try:
        with (directory / 'worker.stdout').open('xb') as stdout, (directory / 'worker.stderr').open('xb') as stderr:
            parent = _winapi.GetCurrentProcess()
            handle = _winapi.DuplicateHandle(parent, job._handle, parent, 0, True, 2)
            try:
                startup = subprocess.STARTUPINFO(lpAttributeList={'handle_list': [handle]})
                proc = subprocess.Popen(
                    [sys.executable, '-B', '-m', __spec__.name, '--worker', str(handle)],
                    cwd=ROOT, stdin=subprocess.PIPE, stdout=stdout, stderr=stderr,
                    startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW,
                )
            finally:
                _winapi.CloseHandle(handle)
            job.assign_process(int(proc._handle))
            try:
                proc.communicate(encode({'mode': mode, 'deadline': deadline, 'approval_sha': approval_sha}),
                                 timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                timed_out = True
    finally:
        if proc is not None:
            _reap(proc, job)
        stats = _final_job_stats(job)
        job.close()
        atomic(directory / 'job.json', {
            'exit': None if proc is None else proc.returncode, 'job': stats, 'timed_out': timed_out,
            'memory_limit_bytes': LIMIT, 'wall_seconds': time.monotonic() - started,
        })
    return int(timed_out or proc is None or proc.returncode != 0)


def main():
    try:
        if sys.argv[1] == '--worker':
            handle = int(sys.argv[2])
            try:
                require_job(handle)
            finally:
                _KERNEL32.CloseHandle(handle)
            return worker(json.loads(sys.stdin.buffer.read(4096)))
        return launch(*sys.argv[1:])
    except Exception:
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
