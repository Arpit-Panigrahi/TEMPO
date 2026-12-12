"""Resource, timing, logical I/O, and Windows/Python memory instrumentation for R10-C pipeline."""

from __future__ import annotations

import ctypes
import sys
import time
import tracemalloc
from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional

if sys.platform == "win32":
    import ctypes.wintypes as _wt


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
    _KERNEL32.GetCurrentProcess.restype = _wt.HANDLE
    _KERNEL32.K32GetProcessMemoryInfo.argtypes = [
        _wt.HANDLE,
        ctypes.POINTER(_PROCESS_MEMORY_COUNTERS_EX),
        _wt.DWORD,
    ]
    _KERNEL32.K32GetProcessMemoryInfo.restype = _wt.BOOL
else:
    _PROCESS_MEMORY_COUNTERS_EX = None
    _KERNEL32 = None


PILOT_CEILINGS: Dict[str, Any] = {
    "pilot_scope": "proposed_future_idsse_only_not_authorized_here",
    "max_anchors": 10,
    "max_candidates_per_anchor_horizon": 64,
    "worlds_per_anchor": 9,
    "horizons": ("2/5", "1/1", "2/1"),
    "max_pairs_per_method": 17280,  # 10 * 64 * 9 * 3
    "max_relaxed_blocks": 34560,    # 10 * 64 * 9 * 3 * 2
    "workers": 1,
    "max_memory_bytes": 2 * 1024 * 1024 * 1024,  # 2 GiB
    "per_anchor_walltime_cap_s": 60.0,
    "total_walltime_cap_s": 1800.0,
}


class PipelineResourceCapExceeded(RuntimeError):
    """Raised when an explicit walltime, memory, or ceiling guard triggers fail-closed."""

    def __init__(self, reason_code: str, detail: str) -> None:
        super().__init__(f"{reason_code}: {detail}")
        self.reason_code = reason_code
        self.detail = detail


@dataclass(frozen=True)
class ResourceLimits:
    """Explicit fail-closed walltime, memory, and matrix caps for R10-C pipeline runs."""

    per_anchor_walltime_cap_s: float = 60.0
    total_walltime_cap_s: float = 1800.0
    peak_memory_cap_bytes: int = 2 * 1024 * 1024 * 1024
    max_anchors: int = 10
    max_candidates: int = 64
    max_pair_checks_per_horizon: int = 576
    max_block_checks_per_horizon: int = 1152
    pilot_max_pairs_per_method: int = 17280
    pilot_max_relaxed_blocks: int = 34560
    workers: int = 1

    def __post_init__(self) -> None:
        if self.per_anchor_walltime_cap_s <= 0:
            raise ValueError("per_anchor_walltime_cap_s must be > 0")
        if self.total_walltime_cap_s <= 0:
            raise ValueError("total_walltime_cap_s must be > 0")
        if type(self.peak_memory_cap_bytes) is not int or self.peak_memory_cap_bytes <= 0:
            raise ValueError("peak_memory_cap_bytes must be positive int")
        if type(self.max_anchors) is not int or not 1 <= self.max_anchors <= 10:
            raise ValueError("max_anchors must be int in [1, 10]")
        if type(self.max_candidates) is not int or not 0 <= self.max_candidates <= 64:
            raise ValueError("max_candidates must be int in [0, 64]")
        if type(self.max_pair_checks_per_horizon) is not int or self.max_pair_checks_per_horizon < 0:
            raise ValueError("max_pair_checks_per_horizon must be nonnegative int")
        if type(self.max_block_checks_per_horizon) is not int or self.max_block_checks_per_horizon < 0:
            raise ValueError("max_block_checks_per_horizon must be nonnegative int")
        if type(self.workers) is not int or self.workers != 1:
            raise ValueError("R10-C pilot limits require single-worker execution (workers=1)")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _query_windows_memory() -> Dict[str, Optional[int]]:
    if sys.platform != "win32" or _KERNEL32 is None or _PROCESS_MEMORY_COUNTERS_EX is None:
        return {
            "os_measurement_available": False,
            "os_measurement_source": None,
            "peak_working_set_bytes": None,
            "working_set_bytes": None,
            "peak_pagefile_bytes": None,
            "private_bytes": None,
        }
    handle = _KERNEL32.GetCurrentProcess()
    pmc = _PROCESS_MEMORY_COUNTERS_EX()
    pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS_EX)
    ok = _KERNEL32.K32GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb)
    if not ok:
        return {
            "os_measurement_available": False,
            "os_measurement_source": "win32_K32GetProcessMemoryInfo_failed",
            "peak_working_set_bytes": None,
            "working_set_bytes": None,
            "peak_pagefile_bytes": None,
            "private_bytes": None,
        }
    return {
        "os_measurement_available": True,
        "os_measurement_source": "win32_K32GetProcessMemoryInfo",
        "peak_working_set_bytes": int(pmc.PeakWorkingSetSize),
        "working_set_bytes": int(pmc.WorkingSetSize),
        "peak_pagefile_bytes": int(pmc.PeakPagefileUsage),
        "private_bytes": int(pmc.PrivateUsage),
    }


def measure_process_memory() -> Dict[str, Any]:
    """Measure OS working set / RSS (when available) separately from tracemalloc Python heap.

    Unmeasured metrics are reported as ``None``, never ``0``.
    """
    os_mem = _query_windows_memory()
    if tracemalloc.is_tracing():
        tm_cur, tm_peak = tracemalloc.get_traced_memory()
        tm_available = True
    else:
        tm_cur, tm_peak = None, None
        tm_available = False

    return {
        **os_mem,
        "tracemalloc_available": tm_available,
        "tracemalloc_current_bytes": tm_cur,
        "tracemalloc_peak_bytes": tm_peak,
        "note": (
            "Distinguishes OS process working set (PeakWorkingSetSize/WorkingSetSize) "
            "from Python heap allocations (tracemalloc). Unmeasured counters are null, not 0."
        ),
    }


def check_resource_caps(
    *,
    limits: ResourceLimits,
    anchor_start_perf: float,
    total_start_perf: float,
    stage_label: str,
) -> Dict[str, Any]:
    """Verify walltime and OS working-set caps; raise ``PipelineResourceCapExceeded`` if exceeded."""
    now = time.perf_counter()
    anchor_elapsed = now - anchor_start_perf
    total_elapsed = now - total_start_perf
    if anchor_elapsed > limits.per_anchor_walltime_cap_s:
        raise PipelineResourceCapExceeded(
            "PER_ANCHOR_WALLTIME_CAP_EXCEEDED",
            f"Stage {stage_label}: anchor elapsed {anchor_elapsed:.6f}s > cap {limits.per_anchor_walltime_cap_s:.6f}s",
        )
    if total_elapsed > limits.total_walltime_cap_s:
        raise PipelineResourceCapExceeded(
            "TOTAL_WALLTIME_CAP_EXCEEDED",
            f"Stage {stage_label}: total elapsed {total_elapsed:.6f}s > cap {limits.total_walltime_cap_s:.6f}s",
        )
    mem = measure_process_memory()
    ws_bytes = mem.get("working_set_bytes")
    if ws_bytes is not None and ws_bytes > limits.peak_memory_cap_bytes:
        raise PipelineResourceCapExceeded(
            "MEMORY_CAP_EXCEEDED",
            f"Stage {stage_label}: working_set_bytes {ws_bytes} > cap {limits.peak_memory_cap_bytes}",
        )
    return mem


__all__ = [
    "PILOT_CEILINGS",
    "PipelineResourceCapExceeded",
    "ResourceLimits",
    "check_resource_caps",
    "measure_process_memory",
]
