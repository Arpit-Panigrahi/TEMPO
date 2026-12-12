"""Launch one bounded scan and seal its sanitized audit and candidate."""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from ...phase2_051.source.positions_051 import LIMIT, checkpoint, encode, file_digest
from ...phase2_052.source.launch_052 import Win32JobObject, _KERNEL32, _final_job_stats, _reap, require_job, write
from ...phase2_056.source.launch_056 import atomic, pin
from .ingest_057 import parse_stage
from .pins_057 import ATTEMPT, HOME, ROOT, index_grant
from .release_057 import build_index


def worker(request):
    directory = HOME / ATTEMPT
    deadline = request['deadline']
    started = time.monotonic()
    audit = dict(status='BLOCKED', source_opens=0, source_reads=0, source_bytes=0, event_opens=0,
                 static_metadata_opens=0, new_tracking_diagnostic_opens=0, retries=0)
    try:
        entry, join, literal = index_grant(request['grant_sha'], request['preflight_sha'])
        source = Path(entry['path'])
        if not 0 < entry['stat_fingerprint'][2] <= LIMIT:
            raise ValueError('SOURCE_BYTE_LIMIT')
        if shutil.disk_usage(directory).free < 3 * 2**30:
            raise ValueError('STAGE_DISK_BUDGET')
        pin(source, entry)
        checkpoint(deadline)
        write(HOME / 'one_index_057.lock', {k: request[k] for k in ('grant_sha', 'preflight_sha')})
        stage = directory / 'stage.sqlite'
        parse_stage(source, stage, entry, deadline, audit, join['roster'], bytes.fromhex(join['key']), literal)
        atomic(directory / 'structural.json', audit)
        manifest = build_index(stage, directory / 'index', entry, audit, deadline)
        audit.update(index_manifest_sha256=manifest, status='INDEX_CANDIDATE')
    except Exception as exc:
        code = str(exc)
        audit['reason'] = code if type(exc) is ValueError and code.isidentifier() and code.isupper() else type(exc).__name__
    finally:
        audit['worker_seconds'] = time.monotonic() - started
        atomic(directory / 'scan.json', audit)
    return int(audit['status'] == 'BLOCKED')


def launch(grant_sha, preflight_sha):
    import _winapi

    started = time.monotonic()
    index_grant(grant_sha, preflight_sha)
    directory = HOME / ATTEMPT
    directory.mkdir()
    deadline = started + 600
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
                proc.communicate(encode({'deadline': deadline, 'grant_sha': grant_sha, 'preflight_sha': preflight_sha}),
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
    except Exception as exc:
        code = str(exc)
        print(code if type(exc) is ValueError and code.isidentifier() and code.isupper() else type(exc).__name__)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())

