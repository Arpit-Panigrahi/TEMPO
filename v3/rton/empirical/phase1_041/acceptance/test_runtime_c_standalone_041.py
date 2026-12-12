"""Independent standalone tests for Sibling C (runtime) without importing Sibling B.

Tests:
- Fail-closed BLOCKED_SIBLING_NOT_READY in backend_mode='optimized' when B READY_041.json is absent
- Ceilings and single-worker enforcement
- Real-source blocking without file opens
- Watchdog interrupt + zero orphan processes + deterministic partial ledger in legacy_r10c mode
- Win32 Job Object low-memory cap enforcement (safe synthetic allocation)
- Integration contract audit of C's _eval_emit vs A's emitted event schema
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List

import pytest

from v3.rton.empirical.eligibility.backend import BlockedRealDataAdapter
from v3.rton.empirical.phase1_041.acceptance.fixtures_041 import (
    build_independent_empty_11v11_npz,
    build_independent_reachable_11v11_npz,
)
from v3.rton.empirical.phase1_041.evaluation.optimized_041 import evaluate_matched
from v3.rton.empirical.phase1_041.runtime.ledger_041 import CheckpointLedger
from v3.rton.empirical.phase1_041.runtime.orchestrator_041 import (
    AnchorSpec,
    SyntheticApprovalContext,
    run_anchor_041,
)
from v3.rton.empirical.phase1_041.runtime.policy_041 import PHASE1_041_CEILINGS, RuntimeLimits
from v3.rton.empirical.phase1_041.runtime.resolver_041 import verify_sibling_ready
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend
from v3.rton.empirical.storage.io_tracker import TrackedArchiveReader
from v3.rton.empirical.storage.npy_slice import parse_npy_member_header
from v3.rton.empirical.storage.zip_stored import open_stored_member, parse_zip_directory

EXPECTED_GIT_HEAD = "45337adf42b6a40a453b9628059c8e3caf78fc55"


def _approval_ctx() -> SyntheticApprovalContext:
    return SyntheticApprovalContext(
        approved_by="phase1_041_acceptance_lead",
        approved_git_head=EXPECTED_GIT_HEAD,
        issued_utc="2026-12-10T00:00:00Z",
        expires_utc="2026-12-11T00:00:00Z",
        evaluation_utc="2026-12-10T11:00:00Z",
        assumption_conditional=True,
    )


def _is_pid_alive_win32(pid: int) -> bool:
    if sys.platform != "win32" or pid <= 0:
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return False
    try:
        code = ctypes.c_ulong(0)
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        return bool(ok and code.value == STILL_ACTIVE)
    finally:
        kernel32.CloseHandle(handle)


def _make_spec(bundle: Any, tmp_path: Path) -> AnchorSpec:
    return AnchorSpec(
        backend=SyntheticNpzIndexedBackend(bundle.index_path, allowed_roots=(tmp_path,)),
        match_id=bundle.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=bundle.match_fingerprint_sha256,
    )


def test_c_fail_closed_when_b_not_ready_and_a_verified(tmp_path: Path) -> None:
    """Verify A READY_041.json hashes pass and C blocks optimized mode cleanly when B lacks READY_041.json."""
    a_ver = verify_sibling_ready("evaluation")
    assert a_ver["status"] == "READY"

    b = build_independent_empty_11v11_npz(tmp_path / "b_missing", allowed_roots=(tmp_path,))
    res = run_anchor_041(
        _make_spec(b, tmp_path),
        horizons=("1/1",),
        approval_context=_approval_ctx(),
        backend_mode="optimized",
    )
    assert res["status"] == "BLOCKED_SIBLING_NOT_READY"
    assert res["admitted"] is False
    assert res["observed_resources"]["worker_spawned"] is False


def test_runtime_limits_and_real_source_block(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ceilings enforced; real sources block without opening files or spawning workers."""
    assert PHASE1_041_CEILINGS["workers"] == 1
    assert PHASE1_041_CEILINGS["per_anchor_walltime_cap_s"] == 60.0
    assert PHASE1_041_CEILINGS["max_memory_bytes"] == 2 * 1024 * 1024 * 1024

    with pytest.raises(ValueError):
        RuntimeLimits(workers=2)
    with pytest.raises(ValueError):
        RuntimeLimits(max_anchors=11)
    with pytest.raises(ValueError):
        RuntimeLimits(per_anchor_walltime_cap_s=61.0)
    with pytest.raises(ValueError):
        RuntimeLimits(peak_memory_cap_bytes=2 * 1024 * 1024 * 1024 + 1)

    b = build_independent_empty_11v11_npz(tmp_path / "real_blk", allowed_roots=(tmp_path,))
    be = SyntheticNpzIndexedBackend(b.index_path, allowed_roots=(tmp_path,))
    opened: list[str] = []
    orig_open = Path.open

    def _spy(self: Path, *args: Any, **kwargs: Any) -> Any:
        opened.append(str(self))
        return orig_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", _spy)
    for kwargs in [
        {"backend": BlockedRealDataAdapter(), "match_id": "DFL-MAT-J03WMX"},
        {"backend": be, "match_id": "metrica_game_1"},
        {"backend": be, "match_id": b.match_id, "allow_real_data": True},
    ]:
        spec = AnchorSpec(
            backend=kwargs["backend"],
            match_id=kwargs["match_id"],
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1030,
            prefix_cutoff_timestamp_s=Fraction(3, 5),
            prior_window_s=Fraction(7, 25),
        )
        res = run_anchor_041(
            spec,
            horizons=("1/1",),
            approval_context=_approval_ctx(),
            backend_mode="legacy_r10c",
            allow_real_data=kwargs.get("allow_real_data", False),
        )
        assert res["status"] == "BLOCKED_EVALUATION"
        assert res["observed_resources"]["worker_spawned"] is False
        assert opened == []


def test_watchdog_interrupt_zero_orphans_and_partial_ledgers(tmp_path: Path) -> None:
    """Watchdog interrupts hung worker with zero orphans; incomplete enum vs mid-eval partial ledger."""
    b = build_independent_reachable_11v11_npz(tmp_path / "hung", allowed_roots=(tmp_path,))
    spec = _make_spec(b, tmp_path)

    # 1. Hang inside enumeration -> plan_universe_complete=False, evaluation=None
    res_enum = run_anchor_041(
        spec,
        horizons=("2/1",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=0.6),
        backend_mode="legacy_r10c",
        selftest_fault={"point": "inside_enum", "action": "sleep", "seconds": 8.0, "ignore_checkpoint": True},
    )
    assert res_enum["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert res_enum["incomplete"] is True
    obs_e = res_enum["observed_resources"]
    assert obs_e["terminated_by_watchdog"] is True
    assert obs_e["job_active_processes_at_exit"] == 0
    if obs_e.get("worker_pid"):
        assert _is_pid_alive_win32(int(obs_e["worker_pid"])) is False
    h_enum = res_enum["horizons"]["2/1"]
    assert h_enum["plan_universe_complete"] is False
    assert h_enum["candidate_ledger"] is None
    assert h_enum["evaluation"] is None

    # 2. Hang inside evaluation (H=2/5 reaches stage5 quickly) -> plan_universe_complete=True, unfinished UNKNOWN
    res_eval = run_anchor_041(
        spec,
        horizons=("2/5",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=2.5, max_candidates=8),
        backend_mode="legacy_r10c",
        selftest_fault={"point": "inside_eval", "action": "sleep", "seconds": 8.0, "ignore_checkpoint": True},
    )
    assert res_eval["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert res_eval["observed_resources"]["job_active_processes_at_exit"] == 0
    h_eval = res_eval["horizons"]["2/5"]
    assert h_eval["plan_universe_complete"] is True
    assert h_eval["evaluation"]["partial"] is True
    mp = h_eval["evaluation"]["ledger"]["matrix_parity"]
    assert mp["certified_pairs_unfinished"] > 0


def test_os_job_low_memory_cap_enforced(tmp_path: Path) -> None:
    """Safe 48 MiB allocation under 32 MiB Win32 Job limit fails closed with MEMORY_CAP_EXCEEDED."""
    b = build_independent_empty_11v11_npz(tmp_path / "lowmem", allowed_roots=(tmp_path,))
    res = run_anchor_041(
        _make_spec(b, tmp_path),
        horizons=("1/1",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(peak_memory_cap_bytes=32 * 1024 * 1024),
        backend_mode="legacy_r10c",
        selftest_fault={"point": "before_enum", "action": "allocate_bytes", "bytes": 48 * 1024 * 1024},
    )
    assert res["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert "MEMORY_CAP_EXCEEDED" in res["reason_codes"]
    assert res["observed_resources"]["job_active_processes_at_exit"] == 0


def test_audit_a_emit_schema_vs_c_worker_eval_emit() -> None:
    """Verify whether C's _eval_emit adapter translates A's actual block_completed / pair_completed events."""
    from v3.rton.empirical.phase1_041.acceptance.fixtures_041 import build_synthetic_world_bundle
    from v3.rton.empirical.scenarios.candidates_040 import build_candidates as frozen_build_candidates

    wb = build_synthetic_world_bundle(
        anchor_key="synth_emit_audit|1|100",
        horizon_s="1/1",
        nominal_states={
            "home_01": {"x_m": "0/1", "y_m": "0/1", "vx_mps": "1/1", "vy_mps": "0/1"},
            "home_02": {"x_m": "3/1", "y_m": "0/1", "vx_mps": "1/1", "vy_mps": "0/1"},
            "home_03": {"x_m": "6/1", "y_m": "0/1", "vx_mps": "1/1", "vy_mps": "0/1"},
            "away_01": {"x_m": "50/1", "y_m": "50/1", "vx_mps": "0/1", "vy_mps": "0/1"},
        },
        roster={"home_01": "home", "home_02": "home", "home_03": "home", "away_01": "away"},
    )
    cb = frozen_build_candidates(wb, max_candidates=2)
    plans = cb["plans"]
    worlds = wb["worlds"]
    config = wb["config"]

    a_events: List[Dict[str, Any]] = []
    evaluate_matched(plans, worlds, config, emit=a_events.append)

    # Replicate C's _worker_041._eval_emit translation logic
    translated: List[Dict[str, Any]] = []
    for ev in a_events:
        ev_type = ev.get("type") or ev.get("kind")
        if ev_type in ("pair_result", "block_result"):
            translated.append(dict(ev))
            continue
        pid = ev.get("plan_id")
        wid = ev.get("world_id")
        if pid is not None and wid is not None:
            if "block_index" in ev and "status" in ev:
                translated.append({"type": "block_result", "plan_id": pid, "world_id": wid})
            c_stat = ev.get("certified_status") or ev.get("joint_status") or (
                ev.get("status") if "block_index" not in ev else None
            )
            if c_stat in ("VALID", "INVALID", "UNKNOWN"):
                translated.append({"type": "pair_result", "plan_id": pid, "world_id": wid})

    # Assert what we observe: A emits event_type='block_completed' with 'block_result':{'status':...}
    # and event_type='pair_completed' with 'joint_pair':{'status':...}, which C's _eval_emit drops!
    assert any(e.get("event_type") == "pair_completed" for e in a_events)
    assert any(e.get("event_type") == "block_completed" for e in a_events)
    assert len(translated) == 0, f"Unexpectedly translated {len(translated)} events"
