"""Comprehensive tests for TEMPO V3 Phase 1 (041) runtime composition, watchdog, memory cap, and partial results."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict

import pytest

from v3.rton.empirical.eligibility.backend import BlockedRealDataAdapter
from v3.rton.empirical.eligibility.ledger import ContextDeclaration
from v3.rton.empirical.phase1_041.runtime.fixtures_041 import (
    build_empty_candidate_11v11_npz_fixture,
    build_joint_vs_relaxed_witness_11v11_npz_fixture,
    build_reachable_11v11_npz_fixture,
)
from v3.rton.empirical.phase1_041.runtime.ledger_041 import (
    CheckpointLedger,
    IpcBudgetExceededError,
    IpcTamperError,
)
from v3.rton.empirical.phase1_041.runtime.orchestrator_041 import (
    AnchorSpec,
    SyntheticApprovalContext,
    run_anchor_041,
    run_pilot_041,
)
from v3.rton.empirical.phase1_041.runtime.policy_041 import (
    OWNED_RUNTIME_DIR,
    REPO_ROOT,
    RESOURCE_POLICY_SPEC,
    RuntimeLimits,
)
from v3.rton.empirical.phase1_041.runtime.resolver_041 import (
    SiblingNotReadyError,
    SiblingTamperError,
    verify_sibling_ready,
)
from v3.rton.empirical.pipeline_040.pipeline_040 import (
    AnchorSpec as Pipeline040AnchorSpec,
    SyntheticApprovalContext as Pipeline040ApprovalCtx,
    run_anchor_horizon as run_pipeline_040_anchor_horizon,
)
from v3.rton.empirical.pipeline_040.metrics_040 import ResourceLimits as Pipeline040Limits
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend

EXPECTED_GIT_HEAD = "45337adf42b6a40a453b9628059c8e3caf78fc55"


def _approval_ctx() -> SyntheticApprovalContext:
    return SyntheticApprovalContext(
        approved_by="phase1_041_runtime_pytest",
        approved_git_head=EXPECTED_GIT_HEAD,
        issued_utc="2026-12-10T00:00:00Z",
        expires_utc="2026-12-11T00:00:00Z",
        evaluation_utc="2026-12-10T10:00:00Z",
        assumption_conditional=True,
    )


def _roots(tmp_path: Path) -> tuple[Path, ...]:
    return (tmp_path,)


def _reachable_spec(tmp_path: Path) -> AnchorSpec:
    b = build_reachable_11v11_npz_fixture(tmp_path / "reach", allowed_roots=_roots(tmp_path))
    return AnchorSpec(
        backend=SyntheticNpzIndexedBackend(b.index_path, allowed_roots=_roots(tmp_path)),
        match_id=b.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        context_decl=ContextDeclaration(),
        expected_match_fingerprint_sha256=b.match_fingerprint_sha256,
    )


def test_runtime_limits_cannot_exceed_pilot_ceilings_and_policy_honest() -> None:
    """Caps cannot be increased above pilot ceilings; policy reports exact metric and limitations."""
    with pytest.raises(ValueError):
        RuntimeLimits(per_anchor_walltime_cap_s=60.1)
    with pytest.raises(ValueError):
        RuntimeLimits(total_walltime_cap_s=1800.1)
    with pytest.raises(ValueError):
        RuntimeLimits(peak_memory_cap_bytes=2 * 1024 * 1024 * 1024 + 1)
    with pytest.raises(ValueError):
        RuntimeLimits(max_anchors=11)
    with pytest.raises(ValueError):
        RuntimeLimits(max_candidates=65)
    with pytest.raises(ValueError):
        RuntimeLimits(workers=2)
    with pytest.raises(ValueError):
        RuntimeLimits(max_pair_checks_per_horizon=577)
    with pytest.raises(ValueError):
        RuntimeLimits(max_block_checks_per_horizon=1153)

    mem_pol = RESOURCE_POLICY_SPEC["memory_enforcement"]
    assert mem_pol["fail_closed_when_unavailable"] is True
    assert "WorkingSetSize" in mem_pol["limitations"]
    assert "JobMemoryLimit" in mem_pol["enforced_metric"]


def test_lazy_sibling_ready_verification_and_tamper_rejection(tmp_path: Path) -> None:
    """Sibling READY_041.json verification succeeds when valid and fails closed on missing/non-READY/tampered."""
    fake_repo = tmp_path / "fake_repo"
    cand_dir = fake_repo / "v3" / "rton" / "empirical" / "phase1_041" / "candidates"
    cand_dir.mkdir(parents=True, exist_ok=True)
    target_py = cand_dir / "optimized_041.py"
    target_py.write_text("def build_candidates(bundle, *, max_candidates=64, exclusion_sink=None, rank_fn=None, checkpoint=None):\n    return {}\n", encoding="utf-8")
    target_sha = hashlib.sha256(target_py.read_bytes()).hexdigest()

    # 1. Missing READY_041.json
    with pytest.raises(SiblingNotReadyError):
        verify_sibling_ready("candidates", repo_root=fake_repo)

    # 2. PARTIAL / BLOCKED status rejected
    ready_file = cand_dir / "READY_041.json"
    ready_file.write_text(
        json.dumps(
            {
                "status": "PARTIAL",
                "files_sha256": {"v3/rton/empirical/phase1_041/candidates/optimized_041.py": target_sha},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(SiblingNotReadyError):
        verify_sibling_ready("candidates", repo_root=fake_repo)

    # 3. Valid READY_041.json passes
    ready_file.write_text(
        json.dumps(
            {
                "status": "READY",
                "files_sha256": {"v3/rton/empirical/phase1_041/candidates/optimized_041.py": target_sha},
            }
        ),
        encoding="utf-8",
    )
    ver = verify_sibling_ready("candidates", repo_root=fake_repo)
    assert ver["status"] == "READY"
    assert ver["verified_files_sha256"]["v3/rton/empirical/phase1_041/candidates/optimized_041.py"] == target_sha

    # 4. Tampered sibling file fails closed
    target_py.write_text("# tampered\n", encoding="utf-8")
    with pytest.raises(SiblingTamperError):
        verify_sibling_ready("candidates", repo_root=fake_repo)

    # 5. Path escape fails closed
    ready_file.write_text(
        json.dumps(
            {
                "status": "READY",
                "files_sha256": {"../evaluation/optimized_041.py": target_sha},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(SiblingTamperError):
        verify_sibling_ready("candidates", repo_root=fake_repo)


def test_real_source_and_real_io_paths_blocked_without_worker_spawn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real IDs, BlockedRealDataAdapter, allow_real_data=True, and real paths fail closed without opening files."""
    eb = build_empty_candidate_11v11_npz_fixture(tmp_path / "real_chk", allowed_roots=_roots(tmp_path))
    be = SyntheticNpzIndexedBackend(eb.index_path, allowed_roots=_roots(tmp_path))

    opened_paths: list[str] = []
    orig_open = Path.open

    def _spy_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        opened_paths.append(str(self))
        return orig_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", _spy_open)

    # 1. BlockedRealDataAdapter
    res1 = run_anchor_041(
        AnchorSpec(
            backend=BlockedRealDataAdapter(),
            match_id="DFL-MAT-J03WMX",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=100,
            prefix_cutoff_timestamp_s=Fraction(4, 1),
            prior_window_s=Fraction(7, 25),
        ),
        horizons=("1/1",),
        approval_context=_approval_ctx(),
        backend_mode="legacy_r10c",
    )
    assert res1["status"] == "BLOCKED_EVALUATION"
    assert res1["observed_resources"]["worker_spawned"] is False
    assert opened_paths == []

    # 2. allow_real_data=True on synthetic backend
    res2 = run_anchor_041(
        AnchorSpec(
            backend=be,
            match_id=eb.match_id,
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1050,
            prefix_cutoff_timestamp_s=Fraction(100, 1),
            prior_window_s=Fraction(7, 25),
        ),
        horizons=("1/1",),
        approval_context=_approval_ctx(),
        backend_mode="legacy_r10c",
        allow_real_data=True,
    )
    assert res2["status"] == "BLOCKED_EVALUATION"
    assert res2["observed_resources"]["worker_spawned"] is False
    assert opened_paths == []

    # 3. Real match ID metrica_game_1
    res3 = run_anchor_041(
        AnchorSpec(
            backend=be,
            match_id="metrica_game_1",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1050,
            prefix_cutoff_timestamp_s=Fraction(100, 1),
            prior_window_s=Fraction(7, 25),
        ),
        horizons=("1/1",),
        approval_context=_approval_ctx(),
        backend_mode="legacy_r10c",
    )
    assert res3["status"] == "BLOCKED_EVALUATION"
    assert opened_paths == []

    # 4. Forbidden real directory path fails closed
    real_dir = REPO_ROOT / "data" / "idsse" / "fake.npz_index.json"
    with pytest.raises(Exception):
        SyntheticNpzIndexedBackend(real_dir, allowed_roots=(REPO_ROOT / "data" / "idsse",))


def test_frozen_r10c_parity_reachable_witness_and_zero_plans(tmp_path: Path) -> None:
    """Actual frozen R10-C in spawned worker produces exact bit-identical digests, witness diff, and 0-plan case."""
    # 1. Reachable parity vs pipeline_040 at H=2/5 and H=1/1 (max_candidates=4)
    b_reach = build_reachable_11v11_npz_fixture(tmp_path / "reach_p", allowed_roots=_roots(tmp_path))
    spec_041 = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(b_reach.index_path, allowed_roots=_roots(tmp_path)),
        match_id=b_reach.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        request_id="req-r10c-pipeline",
        expected_match_fingerprint_sha256=b_reach.match_fingerprint_sha256,
    )
    res_041 = run_anchor_041(
        spec_041,
        horizons=("2/5", "1/1"),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(max_candidates=4),
        backend_mode="legacy_r10c",
    )
    assert res_041["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    assert res_041["admitted"] is True
    assert res_041["incomplete"] is False
    assert res_041["observed_resources"]["job_active_processes_at_exit"] == 0

    spec_040 = Pipeline040AnchorSpec(
        backend=SyntheticNpzIndexedBackend(b_reach.index_path, allowed_roots=_roots(tmp_path)),
        match_id=b_reach.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=b_reach.match_fingerprint_sha256,
    )
    ctx_040 = Pipeline040ApprovalCtx(
        approved_by="phase1_041_runtime_pytest",
        approved_git_head=EXPECTED_GIT_HEAD,
        issued_utc="2026-12-10T00:00:00Z",
        expires_utc="2026-12-11T00:00:00Z",
        evaluation_utc="2026-12-10T10:00:00Z",
        assumption_conditional=True,
    )
    for hz in ("2/5", "1/1"):
        ref = run_pipeline_040_anchor_horizon(
            spec_040,
            horizon_s=hz,
            approval_context=ctx_040,
            limits=Pipeline040Limits(max_candidates=4),
        )
        got = res_041["horizons"][hz]
        for k in (
            "config_digest_sha256",
            "worlds_digest_sha256",
            "plans_digest_sha256",
            "exclusion_stream_digest_sha256",
            "certified_output_digest_sha256",
            "baseline_output_digest_sha256",
        ):
            assert got["ordered_digests"][k] == ref["ordered_digests"][k]
        assert got["evaluation"]["ledger"] == ref["evaluation"]["ledger"]

    # 2. Witness fixture: joint_E='INVALID' vs relaxed_E='VALID' + closed contact d^2 == 1/4
    b_wit = build_joint_vs_relaxed_witness_11v11_npz_fixture(tmp_path / "wit_p", allowed_roots=_roots(tmp_path))
    wit_spec = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(b_wit.index_path, allowed_roots=_roots(tmp_path)),
        match_id=b_wit.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=b_wit.match_fingerprint_sha256,
    )
    wit_res = run_anchor_041(
        wit_spec,
        horizons=("1/1",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(max_candidates=18),
        backend_mode="legacy_r10c",
    )
    assert wit_res["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    w_ledger = wit_res["horizons"]["1/1"]["evaluation"]["ledger"]
    diff_ids = w_ledger["joint_vs_relaxed_diff_plan_ids"]
    assert len(diff_ids) >= 1
    assert any(
        row["joint_E"] == "INVALID" and row["relaxed_E"] == "VALID"
        for row in w_ledger["per_plan_witness_ledger"]
        if row["plan_id"] in diff_ids
    )

    # 3. Zero-candidate empty fixture
    b_emp = build_empty_candidate_11v11_npz_fixture(tmp_path / "emp_p", allowed_roots=_roots(tmp_path))
    emp_spec = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(b_emp.index_path, allowed_roots=_roots(tmp_path)),
        match_id=b_emp.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1050,
        prefix_cutoff_timestamp_s=Fraction(100, 1),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1050,
        anchor_timestamp_s=Fraction(100, 1),
        expected_match_fingerprint_sha256=b_emp.match_fingerprint_sha256,
    )
    emp_res = run_anchor_041(
        emp_spec,
        horizons=("1/1",),
        approval_context=_approval_ctx(),
        backend_mode="legacy_r10c",
    )
    assert emp_res["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    assert emp_res["horizons"]["1/1"]["candidate_ledger"]["retained_count"] == 0
    assert emp_res["horizons"]["1/1"]["evaluation"]["ledger"]["matrix_parity"]["certified_pairs_checked"] == 0


def test_stale_and_missing_approval_fail_closed(tmp_path: Path) -> None:
    """Missing or stale approval fails closed in spawned runtime without evaluation."""
    b_emp = build_empty_candidate_11v11_npz_fixture(tmp_path / "app_chk", allowed_roots=_roots(tmp_path))
    spec = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(b_emp.index_path, allowed_roots=_roots(tmp_path)),
        match_id=b_emp.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1050,
        prefix_cutoff_timestamp_s=Fraction(100, 1),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1050,
        anchor_timestamp_s=Fraction(100, 1),
        expected_match_fingerprint_sha256=b_emp.match_fingerprint_sha256,
    )
    no_app = run_anchor_041(spec, horizons=("1/1",), approval_context=None, backend_mode="legacy_r10c")
    assert no_app["admitted"] is False
    assert no_app["status"] == "BLOCKED_EVALUATION"
    assert no_app["horizons"]["1/1"]["evaluation"] is None

    stale_ctx = SyntheticApprovalContext(
        approved_by="phase1_041_runtime_pytest",
        approved_git_head=EXPECTED_GIT_HEAD,
        issued_utc="2026-12-08T00:00:00Z",
        expires_utc="2026-12-09T00:00:00Z",
        evaluation_utc="2026-12-10T10:00:00Z",
    )
    stale_res = run_anchor_041(spec, horizons=("1/1",), approval_context=stale_ctx, backend_mode="legacy_r10c")
    assert stale_res["admitted"] is False
    assert stale_res["status"] == "REJECTED_STALE_APPROVAL"
    assert stale_res["horizons"]["1/1"]["evaluation"] is None


def test_watchdog_hang_before_and_inside_enumeration_no_partial_freeze(tmp_path: Path) -> None:
    """Hang before/inside enumeration terminates worker cleanly without freezing partial plan universe."""
    spec = _reachable_spec(tmp_path)

    # 1. Hard hang BEFORE enumeration (ignores cooperative checkpoint -> parent deadline kills worker)
    res_hang = run_anchor_041(
        spec,
        horizons=("2/5", "1/1"),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=0.6, max_candidates=4),
        backend_mode="mock",
        selftest_fault={"point": "before_enum", "action": "sleep", "seconds": 10.0, "ignore_checkpoint": True},
    )
    assert res_hang["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert res_hang["incomplete"] is True
    assert "PER_ANCHOR_WALLTIME_CAP_EXCEEDED" in res_hang["reason_codes"]
    assert res_hang["observed_resources"]["terminated_by_watchdog"] is True
    assert res_hang["observed_resources"]["job_active_processes_at_exit"] == 0
    for hz in ("2/5", "1/1"):
        hres = res_hang["horizons"][hz]
        assert hres["plan_universe_complete"] is False
        assert hres["plan_universe_state"] == "NOT_YET_GENERATED"
        assert hres["evaluation_state"] == "NOT_STARTED"
        assert hres["candidate_ledger"] is None
        assert hres["evaluation"] is None

    # 2. Hang INSIDE enumeration -> distinguishes INTERRUPTED_NOT_GENERATED vs NOT_YET_GENERATED
    res_enum = run_anchor_041(
        spec,
        horizons=("2/5", "1/1"),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=0.8, max_candidates=4),
        backend_mode="mock",
        selftest_fault={"point": "inside_enum", "action": "sleep", "seconds": 10.0, "ignore_checkpoint": True},
    )
    assert res_enum["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert res_enum["observed_resources"]["job_active_processes_at_exit"] == 0
    assert res_enum["horizons"]["2/5"]["plan_universe_complete"] is False
    assert res_enum["horizons"]["2/5"]["plan_universe_state"] == "INTERRUPTED_NOT_GENERATED"
    assert res_enum["horizons"]["2/5"]["evaluation"] is None
    assert res_enum["horizons"]["1/1"]["plan_universe_state"] == "NOT_YET_GENERATED"
    assert res_enum["horizons"]["1/1"]["evaluation"] is None


def test_watchdog_interrupt_inside_evaluation_deterministic_partial_matrix_and_bounds(tmp_path: Path) -> None:
    """Interrupting inside evaluation preserves deterministic completed pairs/blocks and exact UNKNOWN bounds."""
    spec = _reachable_spec(tmp_path)
    res = run_anchor_041(
        spec,
        horizons=("2/5", "1/1"),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=3.4, max_candidates=4),
        backend_mode="mock",
        selftest_fault={"point": "inside_eval", "action": "sleep", "seconds": 0.25, "ignore_checkpoint": False},
    )
    assert res["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert res["incomplete"] is True
    assert res["observed_resources"]["job_active_processes_at_exit"] == 0

    h25 = res["horizons"]["2/5"]
    assert hres_valid_partial(h25)
    # 1-pass plan at H=2/5 has 9 worlds -> interrupting at ~1.0s with 0.25s/call yields partial pairs > 0 and < 9
    mp = h25["evaluation"]["ledger"]["matrix_parity"]
    assert mp["certified_pairs_checked"] > 0
    assert mp["certified_pairs_unfinished"] > 0
    assert mp["certified_pairs_checked"] + mp["certified_pairs_unfinished"] == mp["expected_scheduled_pairs"]
    assert h25["evaluation_state"] == "PARTIALLY_EVALUATED"
    assert h25["ordered_digests"]["candidate_bundle_digest_sha256"] is not None

    # Second horizon was never generated
    assert res["horizons"]["1/1"]["plan_universe_complete"] is False
    assert res["horizons"]["1/1"]["plan_universe_state"] == "NOT_YET_GENERATED"
    assert res["horizons"]["1/1"]["evaluation"] is None


def hres_valid_partial(hres: Dict[str, Any]) -> bool:
    assert hres["plan_universe_complete"] is True
    assert hres["plan_universe_state"] == "GENERATED"
    ev = hres["evaluation"]
    assert ev is not None and ev["partial"] is True
    ledger = ev["ledger"]
    for prow in ledger["per_plan_witness_ledger"]:
        statuses = [pr["certified_status"] for pr in prow["pairs"]]
        # Sound E/R quantifier checks
        if "VALID" in statuses:
            assert prow["E"] == "VALID"
        elif all(s == "INVALID" for s in statuses):
            assert prow["E"] == "INVALID"
        else:
            assert prow["E"] == "UNKNOWN"
        # At least unfinished pairs marked GENERATED_UNEVALUATED
        for pr in prow["pairs"]:
            if pr["certified_evaluation_phase"] == "GENERATED_UNEVALUATED":
                assert pr["certified_status"] == "UNKNOWN"
    return True


def test_os_memory_cap_enforcement_small_safe_allocation(tmp_path: Path) -> None:
    """Small safe synthetic allocation above low test threshold triggers hard MEMORY_CAP_EXCEEDED and exits cleanly."""
    spec = _reachable_spec(tmp_path)
    # 96 MiB cap vs 80 MiB safe synthetic allocation (total > 120 MiB > 96 MiB; never allocates 2 GiB!)
    res = run_anchor_041(
        spec,
        horizons=("2/5",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=10.0, peak_memory_cap_bytes=96 * 1024 * 1024, max_candidates=2),
        backend_mode="mock",
        selftest_fault={"point": "before_enum", "action": "allocate_bytes", "bytes": 80 * 1024 * 1024},
    )
    assert res["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert res["incomplete"] is True
    assert "MEMORY_CAP_EXCEEDED" in res["reason_codes"]
    assert res["observed_resources"]["job_active_processes_at_exit"] == 0
    assert res["horizons"]["2/5"]["plan_universe_complete"] is False


def test_shared_anchor_and_pilot_total_clock_never_resets(tmp_path: Path) -> None:
    """Multi-anchor pilot enforces aggregate total_walltime_cap_s without resetting clock or retrying."""
    spec1 = _reachable_spec(tmp_path / "a1")
    spec2 = _reachable_spec(tmp_path / "a2")
    spec3 = _reachable_spec(tmp_path / "a3")

    # Anchor 1 takes ~1.8s, total cap is 2.8s -> Anchor 2 hits TOTAL_WALLTIME_CAP_EXCEEDED (<5s per-anchor), Anchor 3 never starts
    pilot = run_pilot_041(
        [spec1, spec2, spec3],
        horizons=("2/5",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=5.0, total_walltime_cap_s=2.8, max_candidates=2),
        backend_mode="mock",
    )
    assert pilot["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert pilot["incomplete"] is True
    assert "TOTAL_WALLTIME_CAP_EXCEEDED" in pilot["incomplete_reasons"]
    assert len(pilot["anchors"]) == 3
    assert pilot["anchors"][0]["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    assert pilot["anchors"][1]["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert "TOTAL_WALLTIME_CAP_EXCEEDED" in pilot["anchors"][1]["reason_codes"]
    assert pilot["anchors"][2]["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert pilot["anchors"][2]["horizons"]["2/5"]["plan_universe_state"] == "NOT_YET_GENERATED"


def test_ipc_tamper_detection_ledger_and_worker(tmp_path: Path) -> None:
    """Parent CheckpointLedger rejects malformed/conflicting/out-of-order IPC fail-closed."""
    # 1. Direct CheckpointLedger tamper unit checks
    ledger = CheckpointLedger(allowed_horizons=("2/5",), max_candidates=4, max_line_bytes=4096, max_events=16)
    with pytest.raises(IpcTamperError):
        ledger.append_raw_line(b"{bad json", elapsed_s=0.01)
    with pytest.raises(IpcTamperError):
        ledger.append_event({"type": "unknown_type"})
    with pytest.raises(IpcTamperError):
        ledger.append_event(
            {"type": "pair_result", "horizon_s": "2/5", "plan_id": "p1", "world_id": "nominal", "status": "VALID"}
        )
    ledger.append_event(
        {
            "type": "plans_universe",
            "horizon_s": "2/5",
            "plans": [{"id": "p1", "pass_count": 1}],
        }
    )
    ledger.append_event(
        {"type": "pair_result", "horizon_s": "2/5", "plan_id": "p1", "world_id": "nominal", "status": "VALID"}
    )
    with pytest.raises(IpcTamperError):
        ledger.append_event(
            {"type": "pair_result", "horizon_s": "2/5", "plan_id": "p1", "world_id": "nominal", "status": "INVALID"}
        )
    with pytest.raises(IpcBudgetExceededError):
        ledger.append_raw_line(b"x" * 5000, elapsed_s=0.02)

    # 2. End-to-end spawned worker emitting tampered IPC -> watchdog kills & returns REJECTED_TAMPERED_IPC
    spec = _reachable_spec(tmp_path)
    res = run_anchor_041(
        spec,
        horizons=("2/5",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=10.0, max_candidates=2),
        backend_mode="mock",
        selftest_fault={"point": "before_enum", "action": "tamper_ipc", "tamper_kind": "pair_before_universe"},
    )
    assert res["status"] == "REJECTED_TAMPERED_IPC"
    assert res["admitted"] is False
    assert res["checkpoint_ledger"]["tamper_detected"] is True
    assert res["observed_resources"]["job_active_processes_at_exit"] == 0


def test_cli_run_041_fresh_output_and_no_overwrite(tmp_path: Path) -> None:
    """CLI run_041 executes cleanly with fresh output dir and refuses to overwrite non-empty output dir."""
    out_dir = tmp_path / "cli_out_fresh"
    cmd = [
        sys.executable,
        "-B",
        "-m",
        "v3.rton.empirical.phase1_041.runtime.run_041",
        "--mode",
        "legacy_r10c",
        "--scenario",
        "empty",
        "--horizons",
        "1/1",
        "--output-dir",
        str(out_dir),
    ]
    p1 = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, check=False)
    assert p1.returncode == 0, p1.stderr
    summary = json.loads(p1.stdout)
    assert summary["pilot_status"] == "PILOT_SYNTHETIC_RUN_COMPLETE"
    assert (out_dir / "report_041.json").is_file()
    assert (out_dir / "report_041.md").is_file()

    # Second run to same non-empty dir must refuse to overwrite
    p2 = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, check=False)
    assert p2.returncode != 0


def test_single_anchor_shared_deadline_across_three_horizons(tmp_path: Path) -> None:
    """Single anchor clock starts before storage and is shared across all 3 horizons without reset."""
    spec = _reachable_spec(tmp_path)
    # Startup+Stage1+H=2/5 completes (~2.1s); 0.45s delay before each horizon causes H=1/1 or H=2/1 to hit 2.8s anchor cap
    res = run_anchor_041(
        spec,
        horizons=("2/5", "1/1", "2/1"),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=2.8, max_candidates=2),
        backend_mode="mock",
        selftest_fault={"point": "before_enum", "action": "sleep", "seconds": 0.45, "ignore_checkpoint": False},
    )
    assert res["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert res["incomplete"] is True
    assert "PER_ANCHOR_WALLTIME_CAP_EXCEEDED" in res["reason_codes"]
    assert res["horizons"]["2/5"]["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    assert res["horizons"]["2/1"]["incomplete"] is True
    assert res["observed_resources"]["job_active_processes_at_exit"] == 0
    # Verify limits & input prefix digest preserved on partial anchor result
    assert res["limits"]["per_anchor_walltime_cap_s"] == 2.8
    assert res["prefix_summary"]["prefix_digest_sha256"] is not None


def test_optimized_mode_fails_closed_when_sibling_ready_absent() -> None:
    """Optimized mode fails closed when sibling READY_041.json markers are missing or unverified."""
    res = run_anchor_041(
        AnchorSpec(
            backend=BlockedRealDataAdapter(),
            match_id="synth_ready_check_01",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=100,
            prefix_cutoff_timestamp_s=Fraction(4, 1),
            prior_window_s=Fraction(7, 25),
        ),
        horizons=("1/1",),
        approval_context=_approval_ctx(),
        backend_mode="optimized",
    )
    # BlockedRealDataAdapter is caught at Stage 0 before sibling check
    assert res["status"] == "BLOCKED_EVALUATION"

    # With synthetic backend, missing sibling READY_041.json fails closed if not yet ready
    cand_ready = REPO_ROOT / "v3" / "rton" / "empirical" / "phase1_041" / "candidates" / "READY_041.json"
    eval_ready = REPO_ROOT / "v3" / "rton" / "empirical" / "phase1_041" / "evaluation" / "READY_041.json"
    if not (cand_ready.is_file() and eval_ready.is_file()):
        with pytest.raises(SiblingNotReadyError):
            verify_sibling_ready("candidates", repo_root=REPO_ROOT)

