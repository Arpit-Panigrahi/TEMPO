"""Versioned 051 launch of the accepted 043 watchdog protocol."""

import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from v3.rton.empirical.phase1_043.runtime.watchdog_043 import _read_frames, _reap, _final_job_stats

from v3.rton.empirical.phase1_041.runtime.ledger_041 import IpcBudgetExceededError, IpcTamperError
from v3.rton.empirical.phase1_041.runtime.policy_041 import REPO_ROOT
from v3.rton.empirical.phase1_042.runtime.watchdog_042 import (
    ResourceEnforcementUnavailableError,
    Win32JobObject,
    _drain_stderr_thread,
    _JOB_OBJECT_BASIC_ACCOUNTING_INFO_CLASS,
    _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION,
    _KERNEL32,
    _wt,
)


WORKER_MODULE = "v3.rton.empirical.phase2_051.pilot.worker_051"


def _spawn(repo_root, worker_module):
    env = dict(os.environ)
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1", OPENBLAS_NUM_THREADS="1",
               OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1")
    args = [sys.executable, "-B", "-u", "-m", worker_module]
    return subprocess.Popen(
        args, cwd=str(repo_root), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _job_cpu(job):
    accounting = _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
    returned = _wt.DWORD(0)
    ok = _KERNEL32.QueryInformationJobObject(
        job._handle, _JOB_OBJECT_BASIC_ACCOUNTING_INFO_CLASS, ctypes.byref(accounting),
        ctypes.sizeof(accounting), ctypes.byref(returned),
    )
    return (accounting.TotalUserTime + accounting.TotalKernelTime) / 10_000_000 if ok else None


def run_worker_subprocess(
    *, worker_request, ledger, limits, anchor_start_monotonic, anchor_deadline_monotonic,
    total_deadline_monotonic, repo_root=REPO_ROOT, worker_module=WORKER_MODULE,
):
    deadline = min(anchor_deadline_monotonic, total_deadline_monotonic)
    deadline_reason = (
        "PER_ANCHOR_WALLTIME_CAP_EXCEEDED" if deadline == anchor_deadline_monotonic
        else "TOTAL_WALLTIME_CAP_EXCEEDED"
    )
    job = Win32JobObject(limits.peak_memory_cap_bytes)
    proc = timer = reader = stderr_reader = None
    stop = threading.Event()
    expired = threading.Event()
    frames = queue.Queue(maxsize=8)
    stderr_chunks = []
    peak_ws = peak_private = 0
    reason = detail = None

    def expire():
        expired.set()
        job.terminate_job(1)

    def send_ack(payload):
        if expired.is_set() or time.monotonic() >= deadline:
            raise TimeoutError("Deadline expired before ACK")
        proc.stdin.write(payload + b"\n")
        proc.stdin.flush()

    try:
        if time.monotonic() >= deadline:
            return {"worker_spawned": False, "cap_reason": deadline_reason, "job_stats": job.query_job_stats()}
        proc = _spawn(Path(repo_root), worker_module)
        job.assign_process(int(proc._handle))
        timer = threading.Timer(max(0, deadline - time.monotonic()), expire)
        timer.daemon = True
        timer.start()
        reader = threading.Thread(target=_read_frames, args=(proc.stdout, frames, stop, ledger.max_line_bytes), daemon=True)
        stderr_reader = threading.Thread(target=_drain_stderr_thread, args=(proc.stderr, stderr_chunks), daemon=True)
        reader.start()
        stderr_reader.start()
        ledger.acknowledge = send_ack
        request = {**worker_request, "anchor_remaining_s": max(0, deadline - time.monotonic()),
                   "deadline_monotonic": deadline, "deadline_reason": deadline_reason}
        try:
            payload = (json.dumps(request, separators=(",", ":"), allow_nan=False) + "\n").encode()
            if len(payload) > 1024 * 1024:
                raise IpcBudgetExceededError("IPC_REQUEST_BUDGET_EXCEEDED", "Worker request exceeds 1 MiB")
            proc.stdin.write(payload)
            proc.stdin.flush()
            while not expired.is_set() and time.monotonic() < deadline:
                memory = job.query_process_memory(int(proc._handle))
                ws = memory.get("working_set_bytes") or 0
                private = memory.get("private_bytes") or 0
                peak_ws = max(peak_ws, ws, memory.get("peak_working_set_bytes") or 0)
                peak_private = max(peak_private, private)
                if max(ws, private) > limits.peak_memory_cap_bytes:
                    reason, detail = "MEMORY_CAP_EXCEEDED", "Worker exceeded sampled memory ceiling"
                    break
                try:
                    item = frames.get(timeout=max(0, min(0.015, deadline - time.monotonic())))
                except queue.Empty:
                    continue
                if item is None or expired.is_set() or time.monotonic() >= deadline:
                    break
                if isinstance(item, Exception):
                    raise item
                ledger.append_raw_line(item, elapsed_s=time.monotonic() - anchor_start_monotonic)
        except (IpcTamperError, IpcBudgetExceededError) as exc:
            reason, detail = exc.reason_code, exc.detail
            ledger.tamper_error = {"reason_code": reason, "detail": detail}
        except (OSError, TimeoutError, ValueError) as exc:
            reason, detail = "CHECKPOINT_IO_FAILED", str(exc)

        if reason is None and not expired.is_set() and time.monotonic() < deadline:
            try:
                proc.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                expire()
        if expired.is_set() or time.monotonic() >= deadline:
            reason, detail = deadline_reason, "Anchor or pilot deadline reached"
        terminated = (reason is not None and proc.poll() is None) or expired.is_set()
        _reap(proc, job)
        stop.set()
        reader.join()
        stderr_reader.join()
        stats = _final_job_stats(job)
        stderr = b"".join(stderr_chunks).decode("utf-8", errors="replace")
        if stats.get("active_processes") != 0:
            reason, detail = "WORKER_EXIT_UNVERIFIED", "Win32 Job did not confirm zero active processes"
        if reason is None and ledger.worker_abort:
            reason, detail = ledger.worker_abort["reason_code"], ledger.worker_abort["detail"]
        if reason is None and proc.returncode:
            job_peak = stats.get("peak_job_memory_bytes") or 0
            reason = ("MEMORY_CAP_EXCEEDED" if "MemoryError" in stderr or job_peak >= limits.peak_memory_cap_bytes
                      else "WORKER_NONZERO_EXIT")
            detail = stderr[-500:]
        return {
            "worker_spawned": True, "worker_pid": proc.pid, "terminated_by_watchdog": terminated,
            "cap_reason": reason, "cap_detail": detail, "exit_code": proc.returncode, "job_stats": stats, "job_cpu_s": _job_cpu(job),
            "peak_working_set_bytes": peak_ws or None, "peak_private_bytes": peak_private or None,
            "stderr_tail": stderr[-2000:],
        }
    finally:
        if timer is not None:
            timer.cancel()
            timer.join()
        stop.set()
        if proc is not None:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
            if reader is not None and reader.is_alive():
                reader.join()
            if stderr_reader is not None and stderr_reader.is_alive():
                stderr_reader.join()
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                stream.close()
        job.close()



