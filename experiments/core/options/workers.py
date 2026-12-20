"""Windows process pools whose workers die with their owning batch process."""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import contextmanager
import ctypes
from ctypes import wintypes as W
import os
import uuid


class _Limits(ctypes.Structure):
    _fields_ = [
        ('process_time', ctypes.c_int64), ('job_time', ctypes.c_int64),
        ('flags', W.DWORD), ('min_working_set', ctypes.c_size_t), ('max_working_set', ctypes.c_size_t),
        ('active_processes', W.DWORD), ('affinity', ctypes.c_size_t), ('priority', W.DWORD),
        ('scheduling', W.DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [('basic', _Limits), ('io', ctypes.c_uint64 * 6), ('memory', ctypes.c_size_t * 4)]


def _kernel():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    functions = {
        'CreateJobObjectW': (W.HANDLE, (W.LPVOID, W.LPCWSTR)),
        'SetInformationJobObject': (W.BOOL, (W.HANDLE, ctypes.c_int, W.LPVOID, W.DWORD)),
        'OpenJobObjectW': (W.HANDLE, (W.DWORD, W.BOOL, W.LPCWSTR)),
        'AssignProcessToJobObject': (W.BOOL, (W.HANDLE, W.HANDLE)),
        'CloseHandle': (W.BOOL, (W.HANDLE,)),
    }
    for name, (result, args) in functions.items():
        fn = getattr(kernel, name)
        fn.argtypes, fn.restype = args, result
    return kernel


def _checked(result):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())
    return result


def _register_worker():
    """Record this worker (pid, start time) next to the RTON lock so a successor can wait for it."""
    try:
        from ..lock import record_worker
        record_worker(os.getpid())
    except Exception:  # pragma: no cover - best effort; the successor then relies on the job object
        pass


def _attach(job_name):
    _register_worker()
    api = _kernel()
    job = _checked(api.OpenJobObjectW(1, False, job_name))  # JOB_OBJECT_ASSIGN_PROCESS
    try:
        _checked(api.AssignProcessToJobObject(job, W.HANDLE(-1)))  # current process
    finally:
        api.CloseHandle(job)


@contextmanager
def worker_pool(workers):
    if workers == 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            yield pool
        return
    if os.name != 'nt':
        with ProcessPoolExecutor(max_workers=workers, initializer=_register_worker) as pool:
            yield pool
        return
    api = _kernel()
    name = 'TEMPO-' + uuid.uuid4().hex
    job = _checked(api.CreateJobObjectW(None, name))
    try:
        limits = _ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        _checked(api.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
        with ProcessPoolExecutor(max_workers=workers, initializer=_attach, initargs=(name,)) as pool:
            yield pool
    finally:
        api.CloseHandle(job)
