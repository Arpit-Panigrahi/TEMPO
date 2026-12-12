def _ack(proc, seq):
    proc.stdin.write((json.dumps({"ack": seq}) + "\n").encode())
    proc.stdin.flush()

"""Windows-compatible single-worker spawn watchdog with Win32 Job Object memory enforcement."""


import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from v3.rton.empirical.phase1_041.runtime.ledger_041 import (
    CheckpointLedger,
    IpcBudgetExceededError,
    IpcTamperError,
)
from v3.rton.empirical.phase1_041.runtime.policy_041 import REPO_ROOT, RuntimeLimits

if sys.platform == "win32":
    import ctypes.wintypes as _wt

    _JOB_OBJECT_LIMIT_WORKINGSET = 0x00000001
    _JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
    _JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    _JOB_OBJECT_BASIC_ACCOUNTING_INFO_CLASS = 1
    _JOB_OBJECT_EXTENDED_LIMIT_INFO_CLASS = 9

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", _wt.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", _wt.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", _wt.DWORD),
            ("SchedulingClass", _wt.DWORD),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("TotalUserTime", ctypes.c_int64),
            ("TotalKernelTime", ctypes.c_int64),
            ("ThisPeriodTotalUserTime", ctypes.c_int64),
            ("ThisPeriodTotalKernelTime", ctypes.c_int64),
            ("TotalPageFaultCount", _wt.DWORD),
            ("TotalProcesses", _wt.DWORD),
            ("ActiveProcesses", _wt.DWORD),
            ("TotalTerminatedProcesses", _wt.DWORD),
        ]

    class _PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
        _fields_ = [
            ("cb", _wt.DWORD),
            ("PageFaultCount", _wt.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
            ("PrivateUsage", ctypes.c_size_t),
        ]

    _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _KERNEL32.CreateJobObjectW.argtypes = [ctypes.c_void_p, _wt.LPCWSTR]
    _KERNEL32.CreateJobObjectW.restype = _wt.HANDLE
    _KERNEL32.SetInformationJobObject.argtypes = [_wt.HANDLE, ctypes.c_int, ctypes.c_void_p, _wt.DWORD]
    _KERNEL32.SetInformationJobObject.restype = _wt.BOOL
    _KERNEL32.QueryInformationJobObject.argtypes = [
        _wt.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        _wt.DWORD,
        ctypes.POINTER(_wt.DWORD),
    ]
    _KERNEL32.QueryInformationJobObject.restype = _wt.BOOL
    _KERNEL32.AssignProcessToJobObject.argtypes = [_wt.HANDLE, _wt.HANDLE]
    _KERNEL32.AssignProcessToJobObject.restype = _wt.BOOL
    _KERNEL32.TerminateJobObject.argtypes = [_wt.HANDLE, _wt.UINT]
    _KERNEL32.TerminateJobObject.restype = _wt.BOOL
    _KERNEL32.CloseHandle.argtypes = [_wt.HANDLE]
    _KERNEL32.CloseHandle.restype = _wt.BOOL
    _KERNEL32.K32GetProcessMemoryInfo.argtypes = [
        _wt.HANDLE,
        ctypes.POINTER(_PROCESS_MEMORY_COUNTERS_EX),
        _wt.DWORD,
    ]
    _KERNEL32.K32GetProcessMemoryInfo.restype = _wt.BOOL
else:
    _KERNEL32 = None


class ResourceEnforcementUnavailableError(RuntimeError):
    """Raised fail-closed when Windows Job Object hard memory enforcement cannot be established."""

    def __init__(self, reason_code: str, detail: str) -> None:
        super().__init__(f"{reason_code}: {detail}")
        self.reason_code = reason_code
        self.detail = detail


class Win32JobObject:
    """Scoped Windows Job Object enforcing hard memory caps and zero-orphan termination."""

    def __init__(self, memory_limit_bytes: int) -> None:
        if sys.platform != "win32" or _KERNEL32 is None:
            raise ResourceEnforcementUnavailableError(
                "RESOURCE_ENFORCEMENT_UNAVAILABLE",
                f"Win32 Job Object enforcement requires win32 platform, got {sys.platform!r}",
            )
        self.memory_limit_bytes = int(memory_limit_bytes)
        self._handle = _KERNEL32.CreateJobObjectW(None, None)
        if not self._handle:
            err = ctypes.get_last_error()
            raise ResourceEnforcementUnavailableError(
                "RESOURCE_ENFORCEMENT_UNAVAILABLE",
                f"CreateJobObjectW failed with Win32 error {err}",
            )
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = (
            _JOB_OBJECT_LIMIT_JOB_MEMORY
            | _JOB_OBJECT_LIMIT_PROCESS_MEMORY
            | _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        )
        info.ProcessMemoryLimit = self.memory_limit_bytes
        info.JobMemoryLimit = self.memory_limit_bytes
        ok = _KERNEL32.SetInformationJobObject(
            self._handle,
            _JOB_OBJECT_EXTENDED_LIMIT_INFO_CLASS,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            err = ctypes.get_last_error()
            self.close()
            raise ResourceEnforcementUnavailableError(
                "RESOURCE_ENFORCEMENT_UNAVAILABLE",
                f"SetInformationJobObject failed with Win32 error {err}",
            )

    def assign_process(self, process_handle: int) -> None:
        if not self._handle:
            raise ResourceEnforcementUnavailableError("RESOURCE_ENFORCEMENT_UNAVAILABLE", "Job handle closed")
        ok = _KERNEL32.AssignProcessToJobObject(self._handle, _wt.HANDLE(process_handle))
        if not ok:
            err = ctypes.get_last_error()
            raise ResourceEnforcementUnavailableError(
                "RESOURCE_ENFORCEMENT_UNAVAILABLE",
                f"AssignProcessToJobObject failed with Win32 error {err}",
            )

    def query_job_stats(self) -> Dict[str, Optional[int]]:
        if not self._handle:
            return {
                "peak_job_memory_bytes": None,
                "peak_process_memory_bytes": None,
                "active_processes": None,
                "total_processes": None,
                "total_terminated_processes": None,
            }
        ext = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        ret_len = _wt.DWORD(0)
        ok_ext = _KERNEL32.QueryInformationJobObject(
            self._handle,
            _JOB_OBJECT_EXTENDED_LIMIT_INFO_CLASS,
            ctypes.byref(ext),
            ctypes.sizeof(ext),
            ctypes.byref(ret_len),
        )
        bai = _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
        ret_len2 = _wt.DWORD(0)
        ok_bai = _KERNEL32.QueryInformationJobObject(
            self._handle,
            _JOB_OBJECT_BASIC_ACCOUNTING_INFO_CLASS,
            ctypes.byref(bai),
            ctypes.sizeof(bai),
            ctypes.byref(ret_len2),
        )
        return {
            "peak_job_memory_bytes": int(ext.PeakJobMemoryUsed) if ok_ext else None,
            "peak_process_memory_bytes": int(ext.PeakProcessMemoryUsed) if ok_ext else None,
            "active_processes": int(bai.ActiveProcesses) if ok_bai else None,
            "total_processes": int(bai.TotalProcesses) if ok_bai else None,
            "total_terminated_processes": int(bai.TotalTerminatedProcesses) if ok_bai else None,
        }

    def query_process_memory(self, process_handle: int) -> Dict[str, Optional[int]]:
        pmc = _PROCESS_MEMORY_COUNTERS_EX()
        pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS_EX)
        ok = _KERNEL32.K32GetProcessMemoryInfo(_wt.HANDLE(process_handle), ctypes.byref(pmc), pmc.cb)
        if not ok:
            return {
                "working_set_bytes": None,
                "peak_working_set_bytes": None,
                "private_bytes": None,
                "peak_pagefile_bytes": None,
            }
        return {
            "working_set_bytes": int(pmc.WorkingSetSize),
            "peak_working_set_bytes": int(pmc.PeakWorkingSetSize),
            "private_bytes": int(pmc.PrivateUsage),
            "peak_pagefile_bytes": int(pmc.PeakPagefileUsage),
        }

    def terminate_job(self, exit_code: int = 1) -> bool:
        if not self._handle:
            return False
        return bool(_KERNEL32.TerminateJobObject(self._handle, _wt.UINT(exit_code)))

    def close(self) -> None:
        if self._handle:
            _KERNEL32.CloseHandle(self._handle)
            self._handle = None


def _drain_stdout_thread(
    stream: Any,
    out_q: "queue.Queue[Optional[bytes]]",
) -> None:
    try:
        while True:
            line = stream.readline()
            if not line:
                break
            out_q.put(line)
    finally:
        out_q.put(None)


def _drain_stderr_thread(
    stream: Any,
    chunks: List[bytes],
    max_bytes: int = 65536,
) -> None:
    total = 0
    while True:
        data = stream.read(4096)
        if not data:
            break
        if total < max_bytes:
            keep = data[: max_bytes - total]
            chunks.append(keep)
            total += len(keep)


def run_worker_subprocess(
    *,
    worker_request: Dict[str, Any],
    ledger: CheckpointLedger,
    limits: RuntimeLimits,
    anchor_start_monotonic: float,
    anchor_deadline_monotonic: float,
    total_deadline_monotonic: float,
    repo_root: Path = REPO_ROOT,
    poll_interval_s: float = 0.015,
) -> Dict[str, Any]:
    """Execute one bounded worker subprocess under Win32 Job Object and monotonic watchdog."""
    effective_deadline = min(anchor_deadline_monotonic, total_deadline_monotonic)
    deadline_reason = (
        "PER_ANCHOR_WALLTIME_CAP_EXCEEDED"
        if anchor_deadline_monotonic <= total_deadline_monotonic
        else "TOTAL_WALLTIME_CAP_EXCEEDED"
    )

    job: Optional[Win32JobObject] = None
    proc: Optional[subprocess.Popen[bytes]] = None
    stdout_q: "queue.Queue[Optional[bytes]]" = queue.Queue(maxsize=32)
    stderr_chunks: List[bytes] = []
    reader_t: Optional[threading.Thread] = None
    stderr_t: Optional[threading.Thread] = None

    cap_triggered_reason: Optional[str] = None
    cap_triggered_detail: Optional[str] = None
    terminated_by_watchdog = False
    peak_ws = 0
    peak_priv = 0
    last_ws: Optional[int] = None
    last_priv: Optional[int] = None

    try:
        # Fail closed if OS hard memory enforcement is unavailable
        job = Win32JobObject(limits.peak_memory_cap_bytes)

        now = time.monotonic()
        if now >= effective_deadline:
            return {
                "worker_spawned": False,
                "terminated_by_watchdog": False,
                "cap_reason": deadline_reason,
                "cap_detail": f"Deadline expired before worker spawn ({now - anchor_start_monotonic:.4f}s)",
                "exit_code": None,
                "job_stats": job.query_job_stats(),
                "peak_working_set_bytes": None,
                "peak_private_bytes": None,
                "stderr_tail": "",
            }

        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        env["OPENBLAS_NUM_THREADS"] = "1"
        env["OMP_NUM_THREADS"] = "1"
        env["MKL_NUM_THREADS"] = "1"
        env["NUMEXPR_NUM_THREADS"] = "1"
        prev_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{repo_root}{os.pathsep}{prev_pp}" if prev_pp else str(repo_root)

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            [sys.executable, "-B", "-u", "-m", "v3.rton.empirical.phase1_042.runtime._worker_042"],
            cwd=str(repo_root),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            creationflags=creationflags,
        )

        # Assign to Job Object BEFORE sending task payload to worker stdin
        job.assign_process(int(proc._handle))

        req_payload = {
            **worker_request,
            "anchor_remaining_s": max(0.0, effective_deadline - time.monotonic()),
            "deadline_reason": deadline_reason,
        }
        req_bytes = (json.dumps(req_payload, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode(
            "utf-8"
        )
        assert proc.stdin is not None
        proc.stdin.write(req_bytes)
        proc.stdin.flush()
        ledger.acknowledge = lambda seq: _ack(proc, seq)

        reader_t = threading.Thread(target=_drain_stdout_thread, args=(proc.stdout, stdout_q), daemon=True)
        stderr_t = threading.Thread(target=_drain_stderr_thread, args=(proc.stderr, stderr_chunks), daemon=True)
        reader_t.start()
        stderr_t.start()

        stdout_eof = False
        while True:
            # 1. Drain all currently queued IPC lines
            while not stdout_eof:
                try:
                    raw_line = stdout_q.get_nowait()
                except queue.Empty:
                    break
                if raw_line is None:
                    stdout_eof = True
                    break
                stripped = raw_line.rstrip(b"\r\n")
                if not stripped:
                    continue
                try:
                    ledger.append_raw_line(stripped, elapsed_s=time.monotonic() - anchor_start_monotonic)
                except (IpcTamperError, IpcBudgetExceededError) as exc:
                    cap_triggered_reason = exc.reason_code
                    cap_triggered_detail = exc.detail
                    ledger.tamper_error = {"reason_code": exc.reason_code, "detail": exc.detail}
                    terminated_by_watchdog = True
                    job.terminate_job(1)
                    break

            if cap_triggered_reason is not None:
                break

            # 2. Check memory enforcement (OS Job stats + WorkingSet + PrivateUsage)
            pmem = job.query_process_memory(int(proc._handle))
            jstats = job.query_job_stats()
            ws = pmem.get("working_set_bytes")
            pws = pmem.get("peak_working_set_bytes")
            priv = pmem.get("private_bytes")
            pjob = jstats.get("peak_job_memory_bytes")
            if ws is not None:
                last_ws = ws
                peak_ws = max(peak_ws, ws)
            if pws is not None:
                peak_ws = max(peak_ws, pws)
            if priv is not None:
                last_priv = priv
                peak_priv = max(peak_priv, priv)

            if (
                (ws is not None and ws > limits.peak_memory_cap_bytes)
                or (priv is not None and priv > limits.peak_memory_cap_bytes)
                or (pjob is not None and pjob > limits.peak_memory_cap_bytes)
            ):
                cap_triggered_reason = "MEMORY_CAP_EXCEEDED"
                cap_triggered_detail = (
                    f"Worker exceeded peak_memory_cap_bytes={limits.peak_memory_cap_bytes} "
                    f"(ws={ws}, priv={priv}, peak_job={pjob})"
                )
                terminated_by_watchdog = True
                job.terminate_job(1)
                break

            # 3. Check monotonic deadline
            now = time.monotonic()
            if now >= effective_deadline:
                cap_triggered_reason = deadline_reason
                cap_triggered_detail = (
                    f"Watchdog terminated worker at elapsed {now - anchor_start_monotonic:.4f}s "
                    f"(cap_reason={deadline_reason})"
                )
                terminated_by_watchdog = True
                job.terminate_job(1)
                break

            # 4. Check if child exited naturally
            rc = proc.poll()
            if rc is not None:
                # Wait briefly for stdout EOF so all pre-exit events are drained
                if not stdout_eof:
                    try:
                        while True:
                            wait_left = max(0.0, min(0.25, effective_deadline - time.monotonic()))
                            item = stdout_q.get(timeout=wait_left)
                            if item is None:
                                stdout_eof = True
                                break
                            stripped = item.rstrip(b"\r\n")
                            if stripped:
                                try:
                                    ledger.append_raw_line(
                                        stripped, elapsed_s=time.monotonic() - anchor_start_monotonic
                                    )
                                except (IpcTamperError, IpcBudgetExceededError) as exc:
                                    cap_triggered_reason = exc.reason_code
                                    cap_triggered_detail = exc.detail
                                    ledger.tamper_error = {"reason_code": exc.reason_code, "detail": exc.detail}
                                    break
                    except queue.Empty:
                        pass
                break

            # Sleep until next poll or next IPC message, capped by remaining deadline
            sleep_s = min(poll_interval_s, max(0.001, effective_deadline - time.monotonic()))
            try:
                item = stdout_q.get(timeout=sleep_s)
                if item is None:
                    stdout_eof = True
                else:
                    stripped = item.rstrip(b"\r\n")
                    if stripped:
                        try:
                            ledger.append_raw_line(stripped, elapsed_s=time.monotonic() - anchor_start_monotonic)
                        except (IpcTamperError, IpcBudgetExceededError) as exc:
                            cap_triggered_reason = exc.reason_code
                            cap_triggered_detail = exc.detail
                            ledger.tamper_error = {"reason_code": exc.reason_code, "detail": exc.detail}
                            terminated_by_watchdog = True
                            job.terminate_job(1)
                            break
            except queue.Empty:
                pass

        # Ensure full worker termination & exit verification (zero orphans)
        if proc.poll() is None:
            job.terminate_job(1)
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3.0)
        else:
            proc.wait(timeout=1.0)

        if reader_t is not None:
            reader_t.join(timeout=2.0)
        if stderr_t is not None:
            stderr_t.join(timeout=2.0)

        # Query final job stats BEFORE closing job handle
        final_jstats = job.query_job_stats()
        if final_jstats.get("active_processes") not in (0, None):
            job.terminate_job(1)
            time.sleep(0.05)
            final_jstats = job.query_job_stats()

        stderr_tail = b"".join(stderr_chunks).decode("utf-8", errors="replace")

        # Inspect worker exit / abort status if watchdog didn't already trigger
        if cap_triggered_reason is None:
            if ledger.worker_abort is not None:
                cap_triggered_reason = ledger.worker_abort["reason_code"]
                cap_triggered_detail = ledger.worker_abort["detail"]
            elif proc.returncode != 0:
                pjob_final = final_jstats.get("peak_job_memory_bytes")
                if (
                    "MemoryError" in stderr_tail
                    or (pjob_final is not None and pjob_final >= limits.peak_memory_cap_bytes)
                ):
                    cap_triggered_reason = "MEMORY_CAP_EXCEEDED"
                    cap_triggered_detail = (
                        f"Worker hit OS Job Object memory cap {limits.peak_memory_cap_bytes} "
                        f"(peak_job={pjob_final}, rc={proc.returncode})"
                    )
                else:
                    cap_triggered_reason = "WORKER_NONZERO_EXIT"
                    cap_triggered_detail = f"Worker exited with code {proc.returncode}: {stderr_tail[-500:]}"

        return {
            "worker_spawned": True,
            "worker_pid": proc.pid,
            "terminated_by_watchdog": terminated_by_watchdog,
            "cap_reason": cap_triggered_reason,
            "cap_detail": cap_triggered_detail,
            "exit_code": proc.returncode,
            "job_stats": final_jstats,
            "peak_working_set_bytes": peak_ws if peak_ws > 0 else last_ws,
            "peak_private_bytes": peak_priv if peak_priv > 0 else last_priv,
            "stderr_tail": stderr_tail[-2000:],
        }
    finally:
        if proc is not None:
            for stream_name in ("stdin", "stdout", "stderr"):
                st = getattr(proc, stream_name, None)
                if st is not None:
                    try:
                        st.close()
                    except Exception:
                        pass
            if proc.poll() is None:
                try:
                    if job is not None:
                        job.terminate_job(1)
                    proc.kill()
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
        if job is not None:
            job.close()


__all__ = [
    "ResourceEnforcementUnavailableError",
    "Win32JobObject",
    "run_worker_subprocess",
]
