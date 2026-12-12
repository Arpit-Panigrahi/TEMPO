"""Exercise real Windows watchdog, replay, memory enforcement and child trace."""

import json
from dataclasses import replace

import pytest

from v3.rton.baselines.production_adapter import compare_production
from v3.rton.empirical.phase1_041.evaluation.optimized_041 import reconstruct_partial_results
from v3.rton.empirical.phase1_041.runtime.policy_041 import RuntimeLimits
from v3.rton.empirical.phase1_042.acceptance.parity_042 import verify_partial_ledger_against_frozen
from v3.rton.empirical.phase1_042.runtime.test_runtime_042 import _is_pid_alive_win32
from v3.rton.empirical.phase1_043.runtime.benchmark_043 import APPROVAL, build_spec
from v3.rton.empirical.phase1_043.runtime.ledger_043 import replay_journal
from v3.rton.empirical.phase1_043.runtime.orchestrator_043 import run_anchor_043
from v3.rton.empirical.phase1_043.runtime.trace_043 import merge_line_hits
from v3.rton.integration.certified_v1_1 import evaluate_network

HORIZON = "1/1"
STOP = "PER_ANCHOR_WALLTIME_CAP_EXCEEDED"


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory):
    root = tmp_path_factory.mktemp("synthetic")
    return build_spec(root, "reachable")


@pytest.fixture(scope="module")
def full(tmp_path_factory, synthetic):
    root = tmp_path_factory.mktemp("full")
    trace = root / "child.json"
    result = run_anchor_043(
        synthetic, horizons=(HORIZON,), approval_context=APPROVAL,
        limits=RuntimeLimits(max_candidates=2), artifact_dir=root / "artifacts",
        worker_line_trace_path=trace, diagnostic_tracemalloc=True,
    )
    assert result["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY", result["reason_codes"]
    report = json.loads(trace.read_text())
    assert report["pid"] == result["observed_resources"]["worker_pid"]
    merged = merge_line_hits({(__file__, 1): 1}, [trace], repo_root=".")
    assert len(merged["v3/rton/empirical/phase1_043/runtime/_worker_043.py"]) > 100
    assert result["horizons"][HORIZON]["worker_memory"]["tracemalloc_peak_bytes"] > 0
    journal = result["checkpoint_ledger"]
    replay, sources = replay_journal(
        journal["durable_journal_path"], journal["durable_journal_sha256"], allowed_horizons=(HORIZON,),
    )
    assert replay.mappers[HORIZON].done
    assert sources[HORIZON][-1]["event_type"] == "matrix_completed"
    assert replay.horizons_state[HORIZON]["horizon_complete_payload"]
    return result["horizons"][HORIZON]


@pytest.fixture(scope="module")
def frozen(full):
    plans = full["candidate_bundle"]["plans"]
    worlds = full["normalized_world_bundle"]["worlds"]
    config = full["evaluation"]["config"]
    return plans, worlds, config, evaluate_network(plans, worlds, config), compare_production(
        plans, worlds, config, max_pair_checks=576, max_block_checks=1152,
    )


@pytest.mark.parametrize(("ack", "pending", "sequence", "pairs", "blocks"), [
    (2, None, 2, 0, 1), (5, None, 5, 2, 2), (None, 2, 1, 0, 0), (1, None, 1, 0, 0),
])
def test_windows_watchdog_exact_replay(tmp_path, synthetic, frozen, ack, pending, sequence, pairs, blocks):
    root = tmp_path / "interrupted"
    result = run_anchor_043(
        synthetic, horizons=(HORIZON,), approval_context=APPROVAL,
        limits=RuntimeLimits(max_candidates=2, per_anchor_walltime_cap_s=6),
        artifact_dir=root, test_pause_after_ack=ack, test_pause_pending=pending,
    )
    resources = result["observed_resources"]
    assert resources["terminated_by_watchdog"] and resources["job_active_processes_at_exit"] == 0
    assert not _is_pid_alive_win32(resources["worker_pid"])
    assert result["reason_codes"] == [STOP], result["reason_codes"]
    assert result["status"] == "INCOMPLETE_RESOURCE_CAP"
    summary = result["checkpoint_ledger"]
    replay, sources = replay_journal(
        summary["durable_journal_path"], summary["durable_journal_sha256"], allowed_horizons=(HORIZON,),
    )
    events = sources[HORIZON]
    assert replay.head_sha256 == summary["head_sha256"]
    assert summary["durable_evaluation_events"][HORIZON] == len(events) == sequence
    actual = result["horizons"][HORIZON]["evaluation"]
    assert replay.materialize_partial_evaluation(HORIZON, stop_reason=STOP) == actual
    plans, worlds, config, frozen_joint, frozen_baseline = frozen
    check = verify_partial_ledger_against_frozen(
        actual, plans=plans, worlds=worlds, frozen_joint=frozen_joint, frozen_baseline=frozen_baseline,
        stop_reason=STOP,
    )
    assert (check["evaluated_pairs"], check["evaluated_blocks"]) == (pairs, blocks)
    rebuilt = reconstruct_partial_results(events, plans, worlds, config)
    assert (rebuilt["completed_pairs"], rebuilt["completed_blocks"]) == (pairs, blocks)
    assert not (root / "horizon_1_1.json").exists()


def test_windows_safe_os_memory_cap(tmp_path, synthetic):
    result = run_anchor_043(
        synthetic, horizons=("2/5",), approval_context=APPROVAL, backend_mode="legacy_r10c",
        limits=RuntimeLimits(peak_memory_cap_bytes=96 * 1024 * 1024, per_anchor_walltime_cap_s=12),
        selftest_fault={"point": "before_enum", "action": "allocate_bytes", "bytes": 80 * 1024 * 1024},
        artifact_dir=tmp_path / "memory",
    )
    resources = result["observed_resources"]
    assert "MEMORY_CAP_EXCEEDED" in result["reason_codes"], result["reason_codes"]
    assert resources["job_peak_memory_bytes"] <= 96 * 1024 * 1024
    assert resources["job_active_processes_at_exit"] == 0
    assert not _is_pid_alive_win32(resources["worker_pid"])


def test_real_source_blocked_before_worker_or_artifact(tmp_path, synthetic):
    path = tmp_path / "should_not_exist"
    result = run_anchor_043(replace(synthetic, backend=None), allow_real_data=True, artifact_dir=path)
    assert result["status"] == "BLOCKED_EVALUATION"
    assert result["observed_resources"]["worker_spawned"] is False
    assert not path.exists()
