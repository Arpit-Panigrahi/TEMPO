"""Resource limits, pilot ceilings, and enforcement policy for TEMPO V3 Phase 1 (041) runtime."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Tuple

OWNED_RUNTIME_DIR = Path(__file__).resolve().parent
REPO_ROOT = OWNED_RUNTIME_DIR.parents[4]

PILOT_DEFAULT_HORIZONS: Tuple[str, ...] = ("2/5", "1/1", "2/1")

PHASE1_041_CEILINGS: Dict[str, Any] = {
    "pilot_scope": "proposed_future_idsse_only_not_authorized_here",
    "max_anchors": 10,
    "max_candidates_per_anchor_horizon": 64,
    "worlds_per_anchor": 9,
    "horizons": PILOT_DEFAULT_HORIZONS,
    "max_pairs_per_method": 17280,  # 10 * 64 * 9 * 3
    "max_relaxed_blocks": 34560,    # 10 * 64 * 9 * 3 * 2
    "max_pair_checks_per_horizon": 576,   # 64 * 9
    "max_block_checks_per_horizon": 1152, # 64 * 9 * 2
    "workers": 1,
    "max_memory_bytes": 2 * 1024 * 1024 * 1024,  # 2 GiB
    "per_anchor_walltime_cap_s": 60.0,
    "total_walltime_cap_s": 1800.0,
    "automatic_retries": 0,
}

RESOURCE_POLICY_SPEC: Dict[str, Any] = {
    "schema_version": "rton.empirical.phase1_041.resource_policy.v1",
    "clock_source": "monotonic",
    "anchor_clock_start": "before_storage_access_shared_across_all_horizons_and_both_methods",
    "pilot_clock_start": "before_first_anchor_shared_across_all_anchors",
    "automatic_retries": 0,
    "worker_concurrency": 1,
    "supervision_model": "windows_spawn_subprocess_plus_parent_watchdog",
    "termination_scope": "own_worker_job_object_only_never_process_wide",
    "memory_enforcement": {
        "os_mechanism": "win32_job_object_extended_limit_plus_parent_process_memory_info",
        "hard_os_limit_flags": [
            "JOB_OBJECT_LIMIT_JOB_MEMORY",
            "JOB_OBJECT_LIMIT_PROCESS_MEMORY",
            "JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE",
        ],
        "parent_poll_metrics": ["WorkingSetSize", "PrivateUsage", "PeakJobMemoryUsed"],
        "enforced_metric": (
            "Process-tree private committed memory (JobMemoryLimit / ProcessMemoryLimit) "
            "enforced by the OS kernel at allocation time, combined with parent polling of "
            "WorkingSetSize and PrivateUsage via K32GetProcessMemoryInfo and QueryInformationJobObject."
        ),
        "limitations": (
            "Windows JobMemoryLimit enforces private commit charge (PagefileUsage/PrivateUsage) "
            "across the job process tree rather than physical WorkingSetSize directly; shared "
            "file-backed pages are not charged against JobMemoryLimit, so the supervisory parent "
            "additionally monitors WorkingSetSize and terminates the worker if WorkingSetSize exceeds "
            "peak_memory_cap_bytes. Non-Windows or failed Job Object creation/assignment fails closed."
        ),
        "fail_closed_when_unavailable": True,
    },
    "ipc_policy": {
        "transport": "bounded_utf8_jsonl_over_stdio_pipe",
        "pickle_forbidden": True,
        "full_raw_data_forbidden": True,
        "max_line_bytes": 1_048_576,
        "max_events": 100_000,
        "max_total_bytes": 64 * 1024 * 1024,
    },
}


@dataclass(frozen=True)
class RuntimeLimits:
    """Fail-closed walltime, memory, matrix, and IPC caps (cannot exceed pilot ceilings)."""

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
    ipc_max_line_bytes: int = 1_048_576
    ipc_max_events: int = 100_000
    ipc_max_total_bytes: int = 64 * 1024 * 1024

    def __post_init__(self) -> None:
        if type(self.per_anchor_walltime_cap_s) not in (int, float) or not (
            0.0 < float(self.per_anchor_walltime_cap_s) <= PHASE1_041_CEILINGS["per_anchor_walltime_cap_s"]
        ):
            raise ValueError(
                f"per_anchor_walltime_cap_s must be in (0, {PHASE1_041_CEILINGS['per_anchor_walltime_cap_s']}]"
            )
        if type(self.total_walltime_cap_s) not in (int, float) or not (
            0.0 < float(self.total_walltime_cap_s) <= PHASE1_041_CEILINGS["total_walltime_cap_s"]
        ):
            raise ValueError(
                f"total_walltime_cap_s must be in (0, {PHASE1_041_CEILINGS['total_walltime_cap_s']}]"
            )
        if type(self.peak_memory_cap_bytes) is not int or not (
            1 <= self.peak_memory_cap_bytes <= PHASE1_041_CEILINGS["max_memory_bytes"]
        ):
            raise ValueError(
                f"peak_memory_cap_bytes must be int in [1, {PHASE1_041_CEILINGS['max_memory_bytes']}]"
            )
        if type(self.max_anchors) is not int or not (1 <= self.max_anchors <= PHASE1_041_CEILINGS["max_anchors"]):
            raise ValueError(f"max_anchors must be int in [1, {PHASE1_041_CEILINGS['max_anchors']}]")
        if type(self.max_candidates) is not int or not (
            0 <= self.max_candidates <= PHASE1_041_CEILINGS["max_candidates_per_anchor_horizon"]
        ):
            raise ValueError(
                f"max_candidates must be int in [0, {PHASE1_041_CEILINGS['max_candidates_per_anchor_horizon']}]"
            )
        if type(self.max_pair_checks_per_horizon) is not int or not (
            1 <= self.max_pair_checks_per_horizon <= PHASE1_041_CEILINGS["max_pair_checks_per_horizon"]
        ):
            raise ValueError(
                f"max_pair_checks_per_horizon must be int in [1, {PHASE1_041_CEILINGS['max_pair_checks_per_horizon']}]"
            )
        if type(self.max_block_checks_per_horizon) is not int or not (
            0 <= self.max_block_checks_per_horizon <= PHASE1_041_CEILINGS["max_block_checks_per_horizon"]
        ):
            raise ValueError(
                f"max_block_checks_per_horizon must be int in [0, {PHASE1_041_CEILINGS['max_block_checks_per_horizon']}]"
            )
        if type(self.pilot_max_pairs_per_method) is not int or not (
            1 <= self.pilot_max_pairs_per_method <= PHASE1_041_CEILINGS["max_pairs_per_method"]
        ):
            raise ValueError(
                f"pilot_max_pairs_per_method must be int in [1, {PHASE1_041_CEILINGS['max_pairs_per_method']}]"
            )
        if type(self.pilot_max_relaxed_blocks) is not int or not (
            0 <= self.pilot_max_relaxed_blocks <= PHASE1_041_CEILINGS["max_relaxed_blocks"]
        ):
            raise ValueError(
                f"pilot_max_relaxed_blocks must be int in [0, {PHASE1_041_CEILINGS['max_relaxed_blocks']}]"
            )
        if type(self.workers) is not int or self.workers != 1:
            raise ValueError("Phase 1 limits require single-worker execution (workers=1)")
        if type(self.ipc_max_line_bytes) is not int or self.ipc_max_line_bytes < 4096:
            raise ValueError("ipc_max_line_bytes must be int >= 4096")
        if type(self.ipc_max_events) is not int or self.ipc_max_events < 16:
            raise ValueError("ipc_max_events must be int >= 16")
        if type(self.ipc_max_total_bytes) is not int or self.ipc_max_total_bytes < 16384:
            raise ValueError("ipc_max_total_bytes must be int >= 16384")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


__all__ = [
    "OWNED_RUNTIME_DIR",
    "PHASE1_041_CEILINGS",
    "PILOT_DEFAULT_HORIZONS",
    "REPO_ROOT",
    "RESOURCE_POLICY_SPEC",
    "RuntimeLimits",
]
