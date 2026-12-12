"""Check a malformed second source in an actual worker batch and pre-open denial."""
from dataclasses import replace
import json

from v3.rton.empirical.eligibility.backend import BlockedRealDataAdapter
from v3.rton.empirical.phase1_041.runtime.policy_041 import RuntimeLimits
from v3.rton.empirical.phase1_043.runtime import ledger_043, orchestrator_043
from v3.rton.empirical.phase1_043.runtime.benchmark_043 import APPROVAL, build_spec


def test_actual_worker_mid_batch_rejection_is_atomic(tmp_path, monkeypatch):
    spec = build_spec(tmp_path, "dense_close")
    path = tmp_path / "artifacts"
    original = ledger_043.CheckpointLedger.append_raw_line
    injection = {}

    def corrupt_second_source(self, raw_line, **kwargs):
        frame = json.loads(raw_line)
        if (not injection and frame.get("type") == "evaluation_batch"
                and len(frame["sources"]) >= 2):
            injection.update(first=frame["first"], durable_before=self.head_sha256)
            frame["sources"][1]["event_type"] = "INVALID_SYNTHETIC_SOURCE"
            raw_line = json.dumps(frame, separators=(",", ":")).encode()
        return original(self, raw_line, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(ledger_043.CheckpointLedger, "append_raw_line", corrupt_second_source)
        result = orchestrator_043.run_anchor_043(
            spec, horizons=("2/5",), limits=RuntimeLimits(max_candidates=2),
            approval_context=APPROVAL, artifact_dir=path,
        )
    assert injection
    assert result["status"] == "REJECTED_TAMPERED_IPC", result["reason_codes"]
    assert result["observed_resources"]["job_active_processes_at_exit"] == 0
    checkpoint = result["checkpoint_ledger"]
    replay, sources = ledger_043.replay_journal(
        checkpoint["durable_journal_path"], checkpoint["durable_journal_sha256"],
        allowed_horizons=("2/5",),
    )
    assert len(sources["2/5"]) == injection["first"] - 1
    assert replay.head_sha256 == checkpoint["head_sha256"] == injection["durable_before"]
    assert not replay.horizons_state["2/5"]["horizon_complete_payload"]
    assert not list(path.glob("horizon_*.json"))


def test_real_source_gate_observes_zero_open_attempts(tmp_path, monkeypatch):
    spec = build_spec(tmp_path, "reachable")
    requested_opens = []

    def trap(*args, **kwargs):
        requested_opens.append(1)
        raise AssertionError("Real source opening attempted")

    monkeypatch.setattr(BlockedRealDataAdapter, "open_real_source", trap)
    report = orchestrator_043.run_anchor_043(
        replace(spec, backend=BlockedRealDataAdapter()), allow_real_data=True,
        approval_context=APPROVAL,
    )
    assert report["status"] == "BLOCKED_EVALUATION"
    assert not report["observed_resources"]["worker_spawned"]
    assert not requested_opens
