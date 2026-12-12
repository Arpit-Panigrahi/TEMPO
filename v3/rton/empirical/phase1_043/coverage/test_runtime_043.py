"""Independent R13 correctness suite, enabled only after release verification."""

from dataclasses import asdict, replace
from fractions import Fraction
from importlib import import_module
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

from v3.rton.baselines.production_adapter import compare_production
from v3.rton.empirical.eligibility.backend import BlockedRealDataAdapter
from v3.rton.empirical.phase1_041.runtime.policy_041 import RuntimeLimits
from v3.rton.empirical.phase1_042.acceptance.parity_042 import assert_baseline_parity, assert_joint_parity
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend
from v3.rton.integration.certified_v1_1 import evaluate_network

from v3.rton.empirical.phase1_043.coverage.measure_043 import release
from v3.rton.empirical.phase1_043.coverage.test_oracle_042 import reference


PREFIX = "v3.rton.empirical.phase1_043.runtime."
OBSERVED_HEAD = "0d60361e9eec379898cbb2bb67270901d7c1c41c"


@pytest.fixture(scope="session")
def verified_release():
    return release()


@pytest.fixture
def runtime(verified_release):
    return import_module(PREFIX + "orchestrator_043")


@pytest.fixture
def batch(verified_release):
    return import_module(PREFIX + "batch_043")


@pytest.fixture
def approval(runtime):
    return runtime.SyntheticApprovalContext(
        approved_by="R13 independent synthetic correctness",
        approved_git_head=OBSERVED_HEAD,
        issued_utc="2026-12-10T00:00:00Z",
        expires_utc="2026-12-11T00:00:00Z",
        evaluation_utc="2026-12-10T11:00:00Z",
        assumption_conditional=True,
    )


def make_spec(runtime, root, scenario):
    fixtures = import_module("v3.rton.empirical.phase1_042.acceptance.fixtures_042")
    builder = getattr(fixtures, f"build_independent_{scenario}_11v11_npz")
    bundle = builder(root / "fixture", allowed_roots=(root,))
    frame, stamp = 1030, Fraction(3, 5)
    return runtime.AnchorSpec(
        backend=SyntheticNpzIndexedBackend(bundle.index_path, allowed_roots=(root,)),
        match_id=bundle.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=frame,
        prefix_cutoff_timestamp_s=stamp,
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=frame,
        anchor_timestamp_s=stamp,
        expected_match_fingerprint_sha256=bundle.match_fingerprint_sha256,
    )


@pytest.mark.parametrize("scenario", ["empty", "reachable", "witness"])
def test_small_real_worker_completion(runtime, approval, tmp_path, scenario):
    spec = make_spec(runtime, tmp_path, scenario)
    options = {"diagnostic_tracemalloc": True} if scenario == "empty" else {}
    result = runtime.run_anchor_043(
        spec, horizons=("2/5",), approval_context=approval,
        limits=RuntimeLimits(per_anchor_walltime_cap_s=25, max_candidates=2),
        keep_artifacts=scenario == "reachable", **options,
    )
    assert result["observed_resources"]["worker_spawned"] is True
    assert result["observed_resources"]["job_active_processes_at_exit"] == 0
    assert result["incomplete"] is False
    horizon = result["horizons"]["2/5"]
    assert horizon["plan_universe_complete"] is True
    assert horizon["evaluation_state"] == "COMPLETE"
    peak = horizon["worker_memory"]["tracemalloc_peak_bytes"]
    if scenario == "empty":
        assert peak > 0
    else:
        assert peak is None
    if scenario == "reachable":
        evaluation = horizon["evaluation"]
        assert evaluation["ledger"]["matrix_parity"]["certified_pairs_checked"] > 0
        plans = horizon["candidate_bundle"]["plans"]
        worlds = horizon["normalized_world_bundle"]["worlds"]
        config = evaluation["config"]
        assert_joint_parity(evaluate_network(plans, worlds, config), evaluation["certified_output"])
        assert_baseline_parity(
            compare_production(plans, worlds, config), evaluation["baseline_output_json"],
        )
        summary = result["checkpoint_ledger"]
        replayed, sources = import_module(PREFIX + "ledger_043").replay_journal(
            Path(summary["durable_journal_path"]), summary["durable_journal_sha256"],
            allowed_horizons=("2/5",),
        )
        assert sources["2/5"][-1]["event_type"] == "matrix_completed"
        assert replayed.horizons_state["2/5"]["horizon_complete_payload"]


def test_real_source_gate_before_spawn(runtime, approval):
    request = runtime.AnchorSpec(
        backend=BlockedRealDataAdapter(), match_id="synthetic-blocked-adapter",
        period=1, prefix_cutoff_period=1, prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5), prior_window_s=Fraction(7, 25),
    )
    result = runtime.run_anchor_043(request, horizons=("2/5",), approval_context=approval)
    assert result["status"] == "BLOCKED_EVALUATION"
    assert result["observed_resources"]["worker_spawned"] is False
    assert result["horizons"]["2/5"]["evaluation"] is None


def test_expired_and_missing_approval(runtime, approval, tmp_path):
    spec = make_spec(runtime, tmp_path, "empty")
    for context, status in [
        (replace(approval, evaluation_utc="2026-12-12T00:00:00Z"), "REJECTED_STALE_APPROVAL"),
        (None, "BLOCKED_EVALUATION"),
    ]:
        result = runtime.run_anchor_043(
            spec, horizons=("2/5",), approval_context=context,
            keep_artifacts=False,
        )
        assert result["status"] == status
        assert result["admitted"] is False
        assert result["horizons"]["2/5"]["evaluation"] is None


@pytest.mark.parametrize("mutation", ["order", "identity", "duplicate", "type"])
def test_invalid_batch_leaves_machine_replayable(batch, reference, mutation):
    (plans, worlds, _), source_events, _ = reference
    events = json.loads(json.dumps(source_events))
    mapper = batch.EventMapper(plans, [world["id"] for world in worlds])
    wrong = {
        "order": {**events[1], "block_index": 99},
        "identity": {**events[1], "plan_id": "incorrect-plan"},
        "duplicate": events[0],
        "type": {**events[1], "event_type": "unregistered"},
    }[mutation]
    with pytest.raises(ValueError):
        mapper.preview([events[0], wrong])
    assert mapper.sequence == 0 and not mapper.started
    trial, mapped = mapper.preview(events)
    assert mapper.sequence == 0 and not mapper.done
    assert trial.done and [row["source"] for row in mapped] == events


@pytest.mark.parametrize("raw", [b"", b"{", b"[]", b'{"ack":1}', b'{"ack":1,"ack":1}'])
def test_incomplete_or_unbound_ack_is_rejected(batch, raw):
    frame = batch.encode_batch("1/1", 1, [b"{}"])
    with pytest.raises(ValueError):
        batch.parse_ack(raw, frame, 1)


@pytest.mark.parametrize("pause,expected", [
    ({"test_pause_pending": 2}, 0),
    ({"test_pause_after_ack": 2}, 1),
])
def test_real_watchdog_preserves_only_durable_progress(runtime, approval, tmp_path, pause, expected):
    spec = make_spec(runtime, tmp_path, "reachable")
    result = runtime.run_anchor_043(
        spec, horizons=("2/5",), approval_context=approval,
        limits=RuntimeLimits(per_anchor_walltime_cap_s=7, max_candidates=2), **pause,
    )
    resources = result["observed_resources"]
    assert resources["terminated_by_watchdog"] is True
    assert resources["job_active_processes_at_exit"] == 0
    assert resources["cap_reason"] == "PER_ANCHOR_WALLTIME_CAP_EXCEEDED"
    horizon = result["horizons"]["2/5"]
    assert horizon["plan_universe_complete"] is True and horizon["incomplete"] is True
    assert horizon["evaluation"]["ledger"]["matrix_parity"]["baseline_blocks_attempted"] == expected
    assert horizon["evaluation"]["ledger"]["matrix_parity"]["certified_pairs_checked"] == 0
    snapshot = result["checkpoint_ledger"]
    ledger = import_module(PREFIX + "ledger_043")
    _, sources = ledger.replay_journal(
        Path(snapshot["durable_journal_path"]), snapshot["durable_journal_sha256"],
        allowed_horizons=("2/5",),
    )
    assert [source["event_type"] for source in sources["2/5"]] == (
        ["matrix_started", "block_completed"] if expected else ["matrix_started"]
    )


def test_actual_job_rejects_memory_pressure(runtime, approval, tmp_path):
    spec = make_spec(runtime, tmp_path, "empty")
    result = runtime.run_anchor_043(
        spec, horizons=("2/5",), approval_context=approval, backend_mode="legacy_r10c",
        limits=RuntimeLimits(per_anchor_walltime_cap_s=15, peak_memory_cap_bytes=96 * 1024**2),
        selftest_fault={"point": "before_enum", "action": "allocate_bytes", "bytes": 80 * 1024**2},
        keep_artifacts=False,
    )
    assert result["observed_resources"]["job_active_processes_at_exit"] == 0
    assert result["incomplete"] and "MEMORY_CAP_EXCEEDED" in result["reason_codes"]


def test_watchdog_rejects_malformed_live_worker_frame(runtime, approval, tmp_path):
    spec = make_spec(runtime, tmp_path, "empty")
    result = runtime.run_anchor_043(
        spec, horizons=("2/5",), approval_context=approval, backend_mode="legacy_r10c",
        limits=RuntimeLimits(per_anchor_walltime_cap_s=15, max_candidates=2),
        selftest_fault={"point": "before_enum", "action": "tamper_ipc", "tamper_kind": "malformed_json"},
        keep_artifacts=False,
    )
    assert result["status"] == "REJECTED_TAMPERED_IPC"
    assert "TAMPERED_OR_INVALID_IPC" in result["reason_codes"]
    assert result["observed_resources"]["job_active_processes_at_exit"] == 0
    assert result["horizons"]["2/5"]["evaluation"] is None


def test_pilot_deadline_precedes_spawn(verified_release):
    watchdog = import_module(PREFIX + "watchdog_043")
    ledger = import_module(PREFIX + "ledger_043").CheckpointLedger(
        journal_path=None, allowed_horizons=("2/5",),
    )
    instant = time.monotonic()
    result = watchdog.run_worker_subprocess(
        worker_request={}, ledger=ledger, limits=RuntimeLimits(),
        anchor_start_monotonic=instant - 1, anchor_deadline_monotonic=instant + 60,
        total_deadline_monotonic=instant - 0.01,
    )
    assert result["worker_spawned"] is False
    assert result["cap_reason"] == "TOTAL_WALLTIME_CAP_EXCEEDED"
    assert result["job_stats"]["active_processes"] == 0


def test_native_trace_cli_executes_worker_empty_request(verified_release, tmp_path):
    path = tmp_path / "native_worker.json"
    process = subprocess.run(
        [sys.executable, "-B", "-m", PREFIX + "trace_043", str(path)],
        input=b"", capture_output=True, check=False, timeout=15,
    )
    assert process.returncode == 2, process.stderr.decode(errors="replace")
    assert json.loads(process.stdout)["reason_code"] == "EMPTY_WORKER_REQUEST"
    merged = import_module(PREFIX + "trace_043").merge_line_hits(
        {}, [path], repo_root=Path.cwd(),
    )
    assert merged["v3/rton/empirical/phase1_043/runtime/_worker_043.py"]


def test_benchmark_cli_denies_output_outside_runtime(verified_release, tmp_path):
    destination = tmp_path / "would-have-been-a-benchmark"
    process = subprocess.run(
        [sys.executable, "-B", "-m", PREFIX + "benchmark_043", str(destination), "reachable"],
        capture_output=True, check=False, timeout=15,
    )
    assert process.returncode != 0
    assert b"Evidence directory must be under 043 runtime" in process.stderr
    assert not destination.exists()


def test_runtime_refuses_missing_optimized_siblings(runtime, approval, tmp_path):
    spec = make_spec(runtime, tmp_path, "empty")
    result = runtime.run_anchor_043(
        spec, horizons=("2/5",), approval_context=approval, repo_root=tmp_path,
    )
    assert result["status"] == "BLOCKED_SIBLING_NOT_READY"
    assert result["observed_resources"]["worker_spawned"] is False


def test_pilot_stops_before_second_anchor_after_shared_deadline(runtime, approval, tmp_path):
    spec = make_spec(runtime, tmp_path, "empty")
    result = runtime.run_pilot_043(
        (spec, spec), horizons=("2/5",), approval_context=approval,
        limits=RuntimeLimits(per_anchor_walltime_cap_s=10, total_walltime_cap_s=0.5),
        backend_mode="legacy_r10c",
        selftest_fault={"point": "before_enum", "action": "sleep", "seconds": 8,
                        "ignore_checkpoint": True},
    )
    assert result["status"] == "INCOMPLETE_RESOURCE_CAP"
    first, second = result["anchors"]
    assert first["observed_resources"]["job_active_processes_at_exit"] == 0
    assert "TOTAL_WALLTIME_CAP_EXCEEDED" in first["reason_codes"]
    assert second["horizons"]["2/5"]["evaluation_state"] == "NOT_STARTED"
    assert second["horizons"]["2/5"]["evaluation"] is None


@pytest.mark.parametrize("child_request", ["ack_eof", "blocked"])
def test_real_worker_refuses_lost_ack_or_blocked_source(runtime, approval, tmp_path, child_request):
    spec = make_spec(runtime, tmp_path, "reachable")
    blocked = child_request == "blocked"
    if blocked:
        spec = replace(spec, backend=BlockedRealDataAdapter())
    watchdog = import_module(PREFIX + "watchdog_043")
    limits = RuntimeLimits(per_anchor_walltime_cap_s=15, max_candidates=2)
    deadline = time.monotonic() + limits.per_anchor_walltime_cap_s
    artifact_dir = tmp_path / "ack-loss"
    request = {
        "anchor_spec": runtime._serialize_anchor_spec(spec),
        "anchor_remaining_s": limits.per_anchor_walltime_cap_s,
        "deadline_monotonic": deadline,
        "artifact_dir": str(artifact_dir),
        "horizons": ["2/5"], "limits": limits.to_dict(), "backend_mode": "optimized",
        "require_full_11v11": True, "allow_real_data": blocked,
        "approval_context": asdict(approval),
    }
    job = watchdog.Win32JobObject(limits.peak_memory_cap_bytes)
    worker = None
    try:
        worker = watchdog._spawn(Path.cwd(), None)
        job.assign_process(int(worker._handle))
        stdout, stderr = worker.communicate(
            (json.dumps(request) + "\n").encode(),
            timeout=max(0.01, deadline - time.monotonic()),
        )
        assert worker.returncode == (0 if blocked else 1), stderr.decode(errors="replace")
        assert watchdog._final_job_stats(job)["active_processes"] == 0
    finally:
        job.close()
        if worker is not None and worker.poll() is None:
            worker.kill()
            worker.wait(timeout=2)
    frames = [json.loads(line) for line in stdout.splitlines()]
    evaluations = [row for row in frames if row["type"] == "evaluation_batch"]
    if blocked:
        assert not evaluations
        assert frames[-1]["result"]["status"] == "BLOCKED_EVALUATION"
        assert "BLOCKED_REAL_DATA_ADAPTER" in frames[-1]["result"]["reason_codes"]
        assert "logical_bytes_read" not in frames[-1]
    else:
        assert len(evaluations) == 1
        assert evaluations[0]["first"] == 1
        assert [row["event_type"] for row in evaluations[0]["sources"]] == ["matrix_started"]
        assert frames[-1]["reason_code"] == "WORKER_EXCEPTION:ValueError"
        assert "acknowledgment" in frames[-1]["detail"]
    assert not list(artifact_dir.glob("horizon_*.json"))


def test_unproven_backend_rejected_before_a_worker(runtime, approval):
    request = runtime.AnchorSpec(
        backend=object(), match_id="synthetic-unproven-backend",
        period=1, prefix_cutoff_period=1, prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5), prior_window_s=Fraction(7, 25),
    )
    result = runtime.run_anchor_043(request, horizons=("2/5",), approval_context=approval)
    assert result["status"] == "BLOCKED_EVALUATION"
    assert "BLOCKED_STORAGE_ACCESS" in result["reason_codes"]
    assert any(reason.startswith("BLOCKED_UNPROVEN_BACKEND:") for reason in result["reason_codes"])
    assert result["observed_resources"]["worker_spawned"] is False


def test_public_limits_and_artifact_path_refuse_invalid_requests(runtime, approval, tmp_path):
    spec = make_spec(runtime, tmp_path, "empty")
    bad_output = tmp_path / "unowned-runtime-dir"
    with pytest.raises(ValueError, match="Artifacts must be inside"):
        runtime.run_anchor_043(
            spec, horizons=("2/5",), approval_context=approval, artifact_dir=bad_output,
        )
    assert not bad_output.exists()
    with pytest.raises(ValueError, match="1..3"):
        runtime.run_anchor_043(spec, horizons=(), approval_context=approval)
    with pytest.raises(ValueError, match="Unsupported backend_mode"):
        runtime.run_anchor_043(spec, horizons=("2/5",), backend_mode="unknown")
    with pytest.raises(ValueError, match="exceeds max_anchors"):
        runtime.run_pilot_043([spec] * 11, horizons=("2/5",), approval_context=approval)
    with pytest.raises(ValueError, match="Horizon count"):
        runtime.run_pilot_043([spec], horizons=("2/5", "1/1", "2/1", "3/1"), approval_context=approval)


@pytest.mark.parametrize("workload", ["reachable", "dense_far", "dense_close"])
def test_benchmark_selects_guarded_synthetic_fixture(verified_release, tmp_path, workload):
    benchmark = import_module(PREFIX + "benchmark_043")
    spec = benchmark.build_spec(tmp_path, workload)
    assert spec.match_id == f"synth_042_bench_{workload}_01"
    assert type(spec.backend) is SyntheticNpzIndexedBackend
    assert Path(spec.backend.index_path).is_relative_to(tmp_path)
    assert spec.expected_match_fingerprint_sha256 and len(spec.expected_match_fingerprint_sha256) == 64
    assert spec.anchor_timestamp_s == Fraction(3, 5)
