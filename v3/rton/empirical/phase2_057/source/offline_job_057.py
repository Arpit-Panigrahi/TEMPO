"""Bound the stage-only index recovery in a separate Windows Job."""
import json
import subprocess
import sys
import time

from ...phase2_051.source.positions_051 import LIMIT, checkpoint, encode
from ...phase2_052.source.launch_052 import Win32JobObject, _KERNEL32, _final_job_stats, _reap, checked_file, require_job
from ...phase2_056.source.launch_056 import atomic
from .pins_057 import ROOT, HOME, ATTEMPT
from .offline_057 import RUN, worker


def launch(preflight_sha, scan_sha, prior_job_sha, offline_ready_sha):
    import _winapi

    started = time.monotonic()
    directory = HOME / RUN
    directory.mkdir()
    prior = checked_file(HOME / ATTEMPT / 'job.json', prior_job_sha)
    deadline = started + min(225, 600 - prior['wall_seconds'])
    checkpoint(deadline)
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
                proc.communicate(encode({'deadline': deadline, 'preflight_sha': preflight_sha, 'scan_sha': scan_sha,
                                          'prior_job_sha': prior_job_sha, 'offline_ready_sha': offline_ready_sha}),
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
    if sys.argv[1] == '--worker':
        handle = int(sys.argv[2])
        try:
            require_job(handle)
        finally:
            _KERNEL32.CloseHandle(handle)
        return worker(json.loads(sys.stdin.buffer.read(4096)))
    return launch(*sys.argv[1:])


if __name__ == '__main__':
    raise SystemExit(main())

