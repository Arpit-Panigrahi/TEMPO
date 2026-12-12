"""Independent integrated runtime, watchdog, OS memory enforcement, and partial-ledger tests (041).

Tests R11-C (run_anchor_041 / run_pilot_041) composed with R11-A and R11-B after READY_041.json verification.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from v3.rton.baselines.production_adapter import compare_production, to_json_safe as prod_to_json_safe
from v3.rton.empirical.eligibility.backend import BlockedRealDataAdapter
from v3.rton.empirical.phase1_041.acceptance.fixtures_041 import (
    build_independent_empty_11v11_npz,
    build_independent_reachable_11v11_npz,
    build_independent_witness_11v11_npz,
)
from v3.rton.empirical.phase1_041.acceptance.parity_041 import (
    assert_baseline_parity,
    assert_joint_parity,
)
from v3.rton.empirical.phase1_041.runtime.orchestrator_041 import (
    AnchorSpec,
    SyntheticApprovalContext,
    run_anchor_041,
    run_pilot_041,
)
from v3.rton.empirical.phase1_041.runtime.policy_041 import PHASE1_041_CEILINGS, RuntimeLimits
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend
from v3.rton.empirical.storage.io_tracker import TrackedArchiveReader
from v3.rton.empirical.storage.npy_slice import parse_npy_member_header
from v3.rton.empirical.storage.zip_stored import open_stored_member, parse_zip_directory
from v3.rton.integration.certified_v1_1 import evaluate_network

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


def _make_spec(bundle: Any, tmp_path: Path, *, match_id: str | None = None, backend: Any = None) -> AnchorSpec:
    return AnchorSpec(
        backend=backend or SyntheticNpzIndexedBackend(bundle.index_path, allowed_roots=(tmp_path,)),
        match_id=match_id or bundle.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=bundle.match_fingerprint_sha256,
    )


def test_runtime_limits_ceilings_and_single_worker() -> None:
    """Ceilings cannot be exceeded; single worker enforced."""
    assert PHASE1_041_CEILINGS["workers"] == 1
    assert PHASE1_041_CEILINGS["max_anchors"] == 10
    assert PHASE1_041_CEILINGS["per_anchor_walltime_cap_s"] == 60.0
    assert PHASE1_041_CEILINGS["total_walltime_cap_s"] == 1800.0
    assert PHASE1_041_CEILINGS["max_memory_bytes"] == 2 * 1024 * 1024 * 1024

    with pytest.raises(ValueError):
        RuntimeLimits(workers=2)
    with pytest.raises(ValueError):
        RuntimeLimits(max_anchors=11)
    with pytest.raises(ValueError):
        RuntimeLimits(max_candidates=65)
    with pytest.raises(ValueError):
        RuntimeLimits(per_anchor_walltime_cap_s=60.1)
    with pytest.raises(ValueError):
        RuntimeLimits(peak_memory_cap_bytes=2 * 1024 * 1024 * 1024 + 1)


def test_run_anchor_041_real_source_blocked_without_file_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Real IDs, BlockedRealDataAdapter, and allow_real_data=True block before spawn and open zero files."""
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
            allow_real_data=kwargs.get("allow_real_data", False),
        )
        assert res["status"] == "BLOCKED_EVALUATION"
        assert res["admitted"] is False
        assert res["observed_resources"]["worker_spawned"] is False
        assert opened == []


def test_run_anchor_041_full_3_horizons_max64_and_parity(tmp_path: Path) -> None:
    """Full reachable 11v11 across 2/5, 1/1, 2/1 with max64 completes <= 60s and matches frozen evaluators."""
    b = build_independent_reachable_11v11_npz(tmp_path / "full3h", allowed_roots=(tmp_path,))
    spec = _make_spec(b, tmp_path)

    res = run_anchor_041(
        spec,
        horizons=("2/5", "1/1", "2/1"),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(),
        backend_mode="optimized",
    )
    assert res["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    assert res["admitted"] is True
    assert res["incomplete"] is False
    assert res["observed_resources"]["worker_spawned"] is True
    assert res["observed_resources"]["terminated_by_watchdog"] is False
    assert res["observed_resources"]["job_active_processes_at_exit"] in (0, None)
    assert res["observed_resources"]["anchor_walltime_s"] <= 60.0
    assert res["resource_policy"]["automatic_retries"] == 0

    for hz in ("2/5", "1/1", "2/1"):
        hres = res["horizons"][hz]
        assert hres["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
        assert hres["plan_universe_complete"] is True
        assert hres["evaluation_state"] == "COMPLETE"
        plans = hres["candidate_bundle"]["plans"]
        worlds = hres["normalized_world_bundle"]["worlds"]
        cfg = hres["evaluation"]["config"]
        if hz == "2/5":
            assert all(len(p["passes"]) == 1 for p in plans)
        else:
            assert len(plans) == 64

        # Cross-check exact parity against frozen evaluators on H=2/5 and H=1/1
        if hz in ("2/5", "1/1"):
            exp_j = evaluate_network(plans, worlds, cfg)
            exp_b = compare_production(plans, worlds, cfg, max_pair_checks=cfg["max_pair_checks"], max_block_checks=1152)
            assert_joint_parity(exp_j, hres["evaluation"]["certified_output"])
            assert_baseline_parity(exp_b, hres["evaluation"]["baseline_output_json"])


def test_run_anchor_041_witness_and_empty_and_future_canary(tmp_path: Path) -> None:
    """Witness joint!=relaxed + empty + future/events canary bit-identical digests in run_anchor_041."""
    wb = build_independent_witness_11v11_npz(tmp_path / "wit", allowed_roots=(tmp_path,))
    wres = run_anchor_041(_make_spec(wb, tmp_path), horizons=("1/1",), approval_context=_approval_ctx(), backend_mode="optimized")
    assert wres["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    assert len(wres["horizons"]["1/1"]["evaluation"]["ledger"]["joint_vs_relaxed_diff_plan_ids"]) >= 1

    eb = build_independent_empty_11v11_npz(tmp_path / "emp", allowed_roots=(tmp_path,))
    eres = run_anchor_041(_make_spec(eb, tmp_path), horizons=("1/1",), approval_context=_approval_ctx(), backend_mode="optimized")
    assert eres["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    assert eres["horizons"]["1/1"]["candidate_ledger"]["retained_count"] == 0

    # Future sentinel + events canary
    ba = build_independent_reachable_11v11_npz(tmp_path / "can_a", fixture_name="can", match_id="synth_041_can_01", include_events_canary=True, allowed_roots=(tmp_path,))
    dir_b = tmp_path / "can_b"
    dir_b.mkdir(parents=True, exist_ok=True)
    npz_b = dir_b / ba.npz_path.name
    idx_b = dir_b / ba.index_path.name
    arch_bytes = bytearray(ba.npz_path.read_bytes())
    with ba.npz_path.open("rb") as fh:
        tr = TrackedArchiveReader(fh, archive_size=len(arch_bytes))
        zd = parse_zip_directory(tr)
        for mname in zd.members:
            mem = open_stored_member(tr, zd, mname)
            if mname == "events_canary.npy":
                arch_bytes[mem.data_offset : mem.data_end] = b"\x55" * (mem.data_end - mem.data_offset)
            elif mname in ("xy.npy", "timestamps.npy", "valid.npy"):
                lay = parse_npy_member_header(tr, mem)
                fut_start = lay.data_offset + 16 * lay.row_stride_bytes
                arch_bytes[fut_start : mem.data_end] = b"\xff" * (mem.data_end - fut_start)
    npz_b.write_bytes(bytes(arch_bytes))
    idx_obj = json.loads(ba.index_path.read_text(encoding="utf-8"))
    b_bytes = npz_b.read_bytes()
    b_sha = hashlib.sha256(b_bytes).hexdigest()
    b_fp = hashlib.sha256(f"synthetic_npz|{ba.match_id}|idsse|{b_sha}".encode("utf-8")).hexdigest()
    idx_obj["provenance"]["archive_provenance"]["trusted_archive_sha256"] = b_sha
    idx_obj["provenance"]["archive_provenance"]["archive_size_bytes"] = len(b_bytes)
    idx_obj["provenance"]["match_fingerprint_sha256"] = b_fp
    idx_b.write_text(json.dumps(idx_obj, indent=2, sort_keys=True), encoding="utf-8")

    ra = run_anchor_041(_make_spec(ba, tmp_path), horizons=("1/1",), approval_context=_approval_ctx(), backend_mode="optimized")
    spec_b = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(idx_b, allowed_roots=(tmp_path,)),
        match_id=ba.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=b_fp,
    )
    rb = run_anchor_041(spec_b, horizons=("1/1",), approval_context=_approval_ctx(), backend_mode="optimized")
    assert ra["observed_resources"]["logical_bytes_read"] == rb["observed_resources"]["logical_bytes_read"]
    for digest_key in (
        "config_digest_sha256",
        "worlds_digest_sha256",
        "plans_digest_sha256",
        "exclusion_stream_digest_sha256",
        "certified_output_digest_sha256",
        "baseline_output_digest_sha256",
    ):
        assert ra["horizons"]["1/1"]["ordered_digests"][digest_key] == rb["horizons"]["1/1"]["ordered_digests"][digest_key]
    assert ra["horizons"]["1/1"]["candidate_bundle"]["plans"] == rb["horizons"]["1/1"]["candidate_bundle"]["plans"]
    assert ra["horizons"]["1/1"]["normalized_world_bundle"]["worlds"] == rb["horizons"]["1/1"]["normalized_world_bundle"]["worlds"]


def test_watchdog_interrupts_hung_worker_zero_orphans_and_incomplete_enum(tmp_path: Path) -> None:
    """Hung worker is terminated by watchdog with zero orphans; incomplete enum cannot claim top-64."""
    b = build_independent_reachable_11v11_npz(tmp_path / "hung_enum", allowed_roots=(tmp_path,))
    spec = _make_spec(b, tmp_path)

    res = run_anchor_041(
        spec,
        horizons=("2/1",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=0.6),
        backend_mode="legacy_r10c",
        selftest_fault={"point": "inside_enum", "action": "sleep", "seconds": 8.0, "ignore_checkpoint": True},
    )
    assert res["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert res["incomplete"] is True
    obs = res["observed_resources"]
    assert obs["terminated_by_watchdog"] is True
    assert obs["cap_reason"] == "PER_ANCHOR_WALLTIME_CAP_EXCEEDED"
    assert obs["job_active_processes_at_exit"] == 0
    if obs.get("worker_pid"):
        assert _is_pid_alive_win32(int(obs["worker_pid"])) is False

    hres = res["horizons"]["2/1"]
    assert hres["plan_universe_complete"] is False
    assert hres["candidate_ledger"] is None
    assert hres["evaluation"] is None
    assert hres["evaluation_state"] == "NOT_STARTED"


def test_watchdog_interrupt_mid_eval_partial_ledger_unknown(tmp_path: Path) -> None:
    """Interrupting mid-evaluation marks unfinished work explicit UNKNOWN in deterministic partial ledger."""
    b = build_independent_reachable_11v11_npz(tmp_path / "hung_eval", allowed_roots=(tmp_path,))
    spec = _make_spec(b, tmp_path)

    # Test in legacy_r10c where selftest_fault is active inside_eval on H=2/5 (reaches stage5 quickly)
    res_leg = run_anchor_041(
        spec,
        horizons=("2/5",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=2.5, max_candidates=8),
        backend_mode="legacy_r10c",
        selftest_fault={"point": "inside_eval", "action": "sleep", "seconds": 8.0, "ignore_checkpoint": True},
    )
    assert res_leg["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert res_leg["incomplete"] is True
    assert res_leg["observed_resources"]["job_active_processes_at_exit"] == 0
    h_leg = res_leg["horizons"]["2/5"]
    assert h_leg["plan_universe_complete"] is True
    assert h_leg["evaluation"] is not None
    assert h_leg["evaluation"]["partial"] is True
    mp = h_leg["evaluation"]["ledger"]["matrix_parity"]
    assert mp["certified_pairs_unfinished"] > 0
    assert any(
        "incomplete:" in k
        for k in h_leg["evaluation"]["ledger"]["unknown_reasons_preserved"]["unknown_reason_counts_certified"]
    )

    # Also test tiny deadline in optimized mode spanning 2/5 + 1/1 + 2/1
    res_opt = run_anchor_041(
        spec,
        horizons=("2/5", "1/1", "2/1"),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=1.5),
        backend_mode="optimized",
    )
    assert res_opt["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert res_opt["incomplete"] is True
    assert res_opt["observed_resources"]["job_active_processes_at_exit"] == 0
    if res_opt["observed_resources"].get("worker_pid"):
        assert _is_pid_alive_win32(int(res_opt["observed_resources"]["worker_pid"])) is False


def test_safe_low_memory_cap_enforced_by_os_job(tmp_path: Path) -> None:
    """Low memory cap safe synthetic case (96 MiB limit vs 80 MiB alloc) triggers MEMORY_CAP_EXCEEDED via Win32 Job Object."""
    b = build_independent_empty_11v11_npz(tmp_path / "lowmem", allowed_roots=(tmp_path,))
    spec = _make_spec(b, tmp_path)

    res = run_anchor_041(
        spec,
        horizons=("2/5",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=10.0, peak_memory_cap_bytes=96 * 1024 * 1024, max_candidates=2),
        backend_mode="legacy_r10c",
        selftest_fault={"point": "before_enum", "action": "allocate_bytes", "bytes": 80 * 1024 * 1024},
    )
    assert res["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert res["incomplete"] is True
    assert "MEMORY_CAP_EXCEEDED" in res["reason_codes"]
    assert res["observed_resources"]["job_active_processes_at_exit"] == 0
    if res["observed_resources"].get("worker_pid"):
        assert _is_pid_alive_win32(int(res["observed_resources"]["worker_pid"])) is False


def test_stale_approval_and_tamper_rejected_in_run_anchor_041(tmp_path: Path) -> None:
    """Stale/expired approval and wrong git HEAD fail closed in run_anchor_041."""
    b = build_independent_empty_11v11_npz(tmp_path / "stale", allowed_roots=(tmp_path,))
    spec = _make_spec(b, tmp_path)

    stale_ctx = SyntheticApprovalContext(
        approved_by="phase1_041_acceptance_lead",
        approved_git_head=EXPECTED_GIT_HEAD,
        issued_utc="2026-12-08T00:00:00Z",
        expires_utc="2026-12-09T00:00:00Z",
        evaluation_utc="2026-12-10T11:00:00Z",
    )
    res_stale = run_anchor_041(spec, horizons=("1/1",), approval_context=stale_ctx, backend_mode="optimized")
    assert res_stale["admitted"] is False
    assert res_stale["status"] == "REJECTED_STALE_APPROVAL"

    no_app = run_anchor_041(spec, horizons=("1/1",), approval_context=None, backend_mode="optimized")
    assert no_app["admitted"] is False
    assert no_app["status"] == "BLOCKED_EVALUATION"


def test_audit_optimized_mid_eval_emit_contract() -> None:
    """Audit whether C's _worker_041._eval_emit translates A's block_completed/pair_completed events."""
    from v3.rton.empirical.phase1_041.acceptance.fixtures_041 import build_synthetic_world_bundle
    from v3.rton.empirical.phase1_041.candidates.optimized_041 import build_candidates as opt_build_candidates
    from v3.rton.empirical.phase1_041.evaluation.optimized_041 import evaluate_matched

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
    cb = opt_build_candidates(wb, max_candidates=2)
    a_events: list[dict[str, Any]] = []
    evaluate_matched(cb["plans"], wb["worlds"], wb["config"], emit=a_events.append)

    # Check if A's emitted events match C's _worker_041._eval_emit expectations
    translated: list[dict[str, Any]] = []
    for ev in a_events:
        ev_type = ev.get("type") or ev.get("kind")
        if ev_type in ("pair_result", "block_result"):
            translated.append(dict(ev))
            continue
        pid = ev.get("plan_id")
        wid = ev.get("world_id")
        if pid is not None and wid is not None:
            if "block_index" in ev and "status" in ev:
                translated.append({"type": "block_result"})
            c_stat = ev.get("certified_status") or ev.get("joint_status") or (
                ev.get("status") if "block_index" not in ev else None
            )
            if c_stat in ("VALID", "INVALID", "UNKNOWN"):
                translated.append({"type": "pair_result"})

    assert any(e.get("event_type") == "pair_completed" for e in a_events)
    assert any(e.get("event_type") == "block_completed" for e in a_events)
    assert len(translated) == 0
