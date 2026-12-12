"""Unit and synthetic integration tests for the R21/058 continuation pilot."""
import io
import json
import sys
import types
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path
from time import monotonic, time

import pytest

from v3.rton.empirical.acceptance.provenance_039 import EXPECTED_WORLD_IDS
from v3.rton.empirical.phase1_043.runtime.ledger_043 import CheckpointLedger, replay_journal
from v3.rton.empirical.phase2_050.pilot.protocol_050 import (
    Anchor, Blocked, HZ, MATCH, digest, encode, rank_digest, read_seal, seal, strict_json,
)
from v3.rton.empirical.phase2_051.pilot.runner_051 import run_posthoc
from v3.rton.empirical.phase2_051.pilot.test_pilot_051 import fixture_adapter, fixture_index
from v3.rton.empirical.phase2_052.pilot.admission_052 import GOVERNANCE
from v3.rton.empirical.phase2_057.source.offline_057 import INDEX as INDEX_NAME
from v3.rton.empirical.phase2_057.source.pins_057 import HOME as HOME_057
from v3.rton.empirical.phase2_058.pilot import admission_058, cli_058, runner_058, worker_058

R20_PILOT_RUN = Path(__file__).resolve().parents[2] / "phase2_057" / "acceptance" / "pilot_run_057"
R20_RANK0 = "000edf7f4d6b7abc682d3733c77ed5580b6275c6b0d4dab61652f5fc7ab6e2bc"
R20_JOURNAL_SHA = "62aa676760a5a089c3e14372a8b72ec3cf4ea22de526a45f5b842a2351fae653"
R20_FAILURE_SHA = "1dce0e6e2bc01700f577f7c76b803127ea69cb4c3a406e9ccdc12baa76a16bdf"
R20_FORECAST_SHA = "390a78b00e7a258c527d93c27e55d24a66a72510325a0dae5b1ae3a75df8232a"
R20_ADMISSION_PATH = Path(__file__).resolve().parents[2] / "phase2_057" / "acceptance" / "SOURCE_ADMISSION_057.json"
R20_ADMISSION_SHA = "5d8790caed0beec016f8865725295f7a09f057bf5fa55cd292d206a7bfdc08fa"


def _make_058_admission_payload(index_path=None):
    ready_057 = strict_json((HOME_057 / "READY_057.json").read_bytes())
    ready_sha = digest((HOME_057 / "READY_057.json").read_bytes())
    manifest_sha = ready_057["index_manifest_sha256"]
    binding = {
        "kind": "idsse_tracking_measurement",
        "match_id": MATCH,
        "tracking_sha256": ready_057["tracking_sha256"],
        "index_sha256": manifest_sha,
        "match_fingerprint_sha256": "11bbe2b6b46dcf65afa1b2c6e6d832dcdd94b962d10e100fb28500d84cd920c9",
    }
    return {
        "schema": admission_058.SCHEMA,
        "match_id": MATCH,
        "kind": "idsse_tracking_measurement",
        "index": str(index_path or (HOME_057 / INDEX_NAME)),
        "governance_sha256": GOVERNANCE,
        "source_marker_sha256": ready_sha,
        "manifest_sha256": manifest_sha,
        "source_binding": binding,
        "index_wall_s": ready_057["index_wall_s"],
        "index_source_bytes": ready_057["index_source_bytes"],
        "offline_verified": True,
        "offline_wall_s": 18.79578369995579,
        "pitch_verified": True,
        "expires_at": int(time()) + 600,
        "checksum_resolution": "authorized_policy_resolution",
        "checksum_resolution_sha256": ready_057["policy_sha256"],
    }


def _copy_r20_selection(tmp_path):
    raw_bytes = (R20_PILOT_RUN / "selection.json").read_bytes()
    sel_path = tmp_path / "selection.json"
    sel_path.write_bytes(raw_bytes)
    return strict_json(raw_bytes), digest(raw_bytes)


def _write_protocol(tmp_path, *, selection, selection_sha, admission, prior_dir, **overrides):
    protocol = {
        "schema": "rton.empirical.continuation_protocol.v058",
        "planned_primaries": 10,
        "prior_failed_rank": selection["primary"][0],
        "continuation_ranks": selection["primary"][1:],
        "prior_online_wall_s": 1.8106153999688104,
        "selection_sha256": selection_sha,
        "index_manifest_sha256": admission["manifest_sha256"],
        "prior_admission_path": str(R20_ADMISSION_PATH),
        "prior_admission_sha256": R20_ADMISSION_SHA,
        "prior_dir": str(prior_dir),
        "prior_journal_sha256": R20_JOURNAL_SHA,
        "prior_failure_sha256": R20_FAILURE_SHA,
        "prior_forecast_sha256": R20_FORECAST_SHA,
        **overrides,
    }
    proto_path = tmp_path / "CONTINUATION_PROTOCOL_058.json"
    if proto_path.exists():
        proto_path.unlink()
    proto_sha = seal(proto_path, protocol)
    return proto_path, proto_sha, protocol


def _record_empty_complete_ledger(anchor_root, anchor, rank_sha, prefix_sha):
    ledger = CheckpointLedger(
        journal_path=anchor_root / "tactics.journal", allowed_horizons=HZ, expected_caps=(576, 1152),
    )
    ledger.append_event({"type": "worker_started", "task": "tactics"})
    forecast_sha = seal(anchor_root / "forecast_states.json", {"states": {}, "prefix_sha256": prefix_sha})
    ledger.append_event({
        "type": "stage",
        "stage": "stage1_prefix_bridge_and_eligibility",
        "status": "completed",
        "anchor_key": rank_sha,
        "prefix_summary": {"forecast": {"name": "forecast_states.json", "sha256": forecast_sha}},
        "logical_bytes_read": 1024,
        "storage_io_stats": {"events_exposed": False, "future_frames_exposed": False},
    })
    for h in HZ:
        ledger.append_event({"type": "stage", "stage": "stage3_candidates", "status": "started", "horizon_s": h})
        ledger.append_event({
            "type": "plans_universe",
            "horizon_s": h,
            "plans": [],
            "candidate_ledger": {
                "anchor_key": f"{MATCH}|{anchor[0]}|{anchor[2]}",
                "considered": 0,
                "eligible": 0,
                "excluded_count": 0,
                "cap_omissions": 0,
                "duplicates": 0,
            },
            "candidate_bundle_digest_sha256": "a" * 64,
        })
        ledger.append_event({"type": "stage", "stage": "stage3_candidates", "status": "completed", "horizon_s": h, "elapsed_s": 0.01})
        ledger.append_event({
            "type": "stage",
            "stage": "stage4_admission",
            "status": "completed",
            "horizon_s": h,
            "admitted": True,
            "admission": {"scope": "synthetic", "sha256": "b" * 64},
        })
        ledger.append_event({"type": "stage", "stage": "stage5_evaluation", "status": "started", "horizon_s": h})
        ledger.append_event({
            "type": "evaluation_batch",
            "horizon_s": h,
            "first": 1,
            "sources": [
                {
                    "event_type": "matrix_started",
                    "plan_count": 0,
                    "world_count": 9,
                    "max_pair_checks": 576,
                    "max_block_checks": 1152,
                    "plan_ids": [],
                    "world_ids": list(EXPECTED_WORLD_IDS),
                    "baseline_world_keys": [["id", w] for w in EXPECTED_WORLD_IDS],
                },
                {
                    "event_type": "matrix_completed",
                    "complete": True,
                    "plan_count": 0,
                    "world_count": 9,
                    "pairs_checked": 0,
                    "pairs_attempted": 0,
                    "blocks_attempted": 0,
                },
            ],
        })
        ledger.append_event({"type": "stage", "stage": "stage5_evaluation", "status": "completed", "horizon_s": h, "elapsed_s": 0.01})
        ledger.append_event({
            "type": "horizon_complete",
            "horizon_s": h,
            "result": {
                "matched_metrics": {
                    "joint_pairs_checked": 0,
                    "baseline_pairs_attempted": 0,
                    "baseline_blocks_attempted": 0,
                },
                "worker_cpu_s": 0.01,
            },
        })
    runtime = {
        "worker_spawned": True,
        "cap_reason": None,
        "exit_code": 0,
        "wall_s": 0.05,
        "checkpoint": ledger.summary(),
        "worker_error": None,
        "job_stats": {"active_processes": 0, "peak_job_memory_bytes": 1024},
    }
    return ledger, runtime


def test_admission_058_pins_and_denials(tmp_path, monkeypatch):
    with pytest.raises(Blocked, match="D_ADMISSION_REQUIRED"):
        admission_058.verify_admission({"index": str(HOME_057 / INDEX_NAME)})

    payload = _make_058_admission_payload()
    adm_path = tmp_path / "ADMISSION_058.json"
    adm_sha = seal(adm_path, payload)
    req = {"admission": str(adm_path), "admission_sha256": adm_sha, "index": str(HOME_057 / INDEX_NAME)}

    verified = admission_058.verify_admission(req)
    assert verified == payload

    with pytest.raises(Blocked, match="ABSOLUTE_ADMISSION_AND_INDEX_PATHS_REQUIRED"):
        admission_058.verify_admission({**req, "admission": "relative.json"})

    with pytest.raises(Blocked, match="SEALED_ARTIFACT_DIGEST_MISMATCH"):
        admission_058.verify_admission({**req, "admission_sha256": "0" * 64})

    bad_schema_path = tmp_path / "BAD_SCHEMA.json"
    bad_schema_sha = seal(bad_schema_path, {**payload, "schema": "rton.empirical.source_admission.v057"})
    with pytest.raises(Blocked, match="D_ADMISSION_SCHEMA"):
        admission_058.verify_admission({**req, "admission": str(bad_schema_path), "admission_sha256": bad_schema_sha})

    bad_idx_path = tmp_path / "BAD_IDX.json"
    wrong_idx = tmp_path / "wrong_index"
    bad_idx_sha = seal(bad_idx_path, {**payload, "index": str(wrong_idx)})
    with pytest.raises(Blocked, match="INDEX_OUTSIDE_A_SCOPE"):
        admission_058.verify_admission({"admission": str(bad_idx_path), "admission_sha256": bad_idx_sha, "index": str(wrong_idx)})

    monkeypatch.setattr(admission_058, "file_digest", lambda _p: "0" * 64)
    with pytest.raises(Blocked, match="SOURCE_RELEASE_CODE_PIN"):
        admission_058.verify_admission(req)


def test_materialize_prior_failed_rank_from_r20(tmp_path):
    selection = strict_json((R20_PILOT_RUN / "selection.json").read_bytes())
    row0 = next(r for r in selection["records"] if r["rank_sha256"] == R20_RANK0)
    out = tmp_path / "out"
    out.mkdir()
    prior_dir = R20_PILOT_RUN / R20_RANK0

    entry, report = runner_058.materialize_prior_failed_rank(
        out,
        R20_RANK0,
        row0,
        prior_dir,
        expected_journal_sha256=R20_JOURNAL_SHA,
        expected_failure_sha256=R20_FAILURE_SHA,
        expected_forecast_sha256=R20_FORECAST_SHA,
    )

    dest = out / R20_RANK0
    assert (dest / "tactics.journal").is_file()
    assert (dest / "integrity_failure.json").is_file()
    assert (dest / "forecast_states.json").is_file()
    assert (dest / "decision.json").is_file()
    assert digest((dest / "tactics.journal").read_bytes()) == R20_JOURNAL_SHA
    assert digest((dest / "integrity_failure.json").read_bytes()) == R20_FAILURE_SHA
    assert digest((dest / "forecast_states.json").read_bytes()) == R20_FORECAST_SHA

    assert report["prior_r20_failed"] is True
    assert report["retries"] == 0
    assert report["horizons"]["2/5"]["complete"] is True
    assert report["horizons"]["1/1"]["complete"] is False
    assert report["horizons"]["1/1"]["admitted"] is False
    assert report["horizons"]["1/1"]["universe_state"] == "GENERATED"
    assert report["horizons"]["2/1"]["complete"] is False
    assert report["horizons"]["2/1"]["admitted"] is False
    assert report["horizons"]["2/1"]["universe_state"] == "NOT_YET_GENERATED"
    assert report["horizons"]["2/1"]["evaluation"] is None

    assert entry["rank_sha256"] == R20_RANK0
    assert entry["journal_sha256"] == R20_JOURNAL_SHA
    assert entry["forecast_sha256"] == R20_FORECAST_SHA
    sealed_decision, _ = read_seal(dest / "decision.json", entry["decision_sha256"])
    assert sealed_decision["prior_r20_failed"] is True
    lines = (out / "online.jsonl").read_bytes().splitlines()
    assert len(lines) == 1
    assert strict_json(lines[0]) == entry


def test_materialize_prior_failed_rank_missing_or_tampered(tmp_path):
    selection = strict_json((R20_PILOT_RUN / "selection.json").read_bytes())
    row0 = next(r for r in selection["records"] if r["rank_sha256"] == R20_RANK0)
    prior_copy = tmp_path / "prior_copy"
    prior_copy.mkdir()
    (prior_copy / "tactics.journal").write_bytes((R20_PILOT_RUN / R20_RANK0 / "tactics.journal").read_bytes())
    (prior_copy / "integrity_failure.json").write_bytes((R20_PILOT_RUN / R20_RANK0 / "integrity_failure.json").read_bytes())

    # Journal without forecast permits expected_forecast_sha256=None cleanly.
    no_fc_dir = tmp_path / "no_fc_prior"
    no_fc_dir.mkdir()
    no_fc_ledger = CheckpointLedger(journal_path=no_fc_dir / "tactics.journal", allowed_horizons=HZ, expected_caps=(576, 1152))
    no_fc_ledger.append_event({"type": "worker_started", "task": "tactics"})
    no_fc_journal_sha = no_fc_ledger.summary()["durable_journal_sha256"]
    no_fc_fail_sha = seal(no_fc_dir / "integrity_failure.json", {
        "cap_reason": "WORKER_NONZERO_EXIT",
        "exit_code": 1,
        "checkpoint": no_fc_ledger.summary(),
    })
    out_no_forecast = tmp_path / "out_no_forecast"
    out_no_forecast.mkdir()
    entry, _ = runner_058.materialize_prior_failed_rank(
        out_no_forecast,
        R20_RANK0,
        row0,
        no_fc_dir,
        expected_journal_sha256=no_fc_journal_sha,
        expected_failure_sha256=no_fc_fail_sha,
        expected_forecast_sha256=None,
    )
    assert entry["forecast_sha256"] is None
    assert not (out_no_forecast / R20_RANK0 / "forecast_states.json").exists()

    # R20 journal has forecast committed; missing forecast_states.json must fail closed.
    with pytest.raises(Blocked, match="PRIOR_FORECAST_MISSING"):
        runner_058.materialize_prior_failed_rank(
            tmp_path / "out_missing_fc",
            R20_RANK0,
            row0,
            prior_copy,
            expected_journal_sha256=R20_JOURNAL_SHA,
            expected_failure_sha256=R20_FAILURE_SHA,
            expected_forecast_sha256=R20_FORECAST_SHA,
        )

    # Forecast digest mismatch against replayed journal fails closed.
    bad_fc_dir = tmp_path / "bad_fc"
    bad_fc_dir.mkdir()
    (bad_fc_dir / "tactics.journal").write_bytes((prior_copy / "tactics.journal").read_bytes())
    (bad_fc_dir / "integrity_failure.json").write_bytes((prior_copy / "integrity_failure.json").read_bytes())
    bad_fc_sha = seal(bad_fc_dir / "forecast_states.json", {"states": {}, "prefix_sha256": "f" * 64})
    with pytest.raises(Blocked, match="PRIOR_FORECAST_JOURNAL_MISMATCH"):
        runner_058.materialize_prior_failed_rank(
            tmp_path / "out_bad_fc",
            R20_RANK0,
            row0,
            bad_fc_dir,
            expected_journal_sha256=R20_JOURNAL_SHA,
            expected_failure_sha256=R20_FAILURE_SHA,
            expected_forecast_sha256=bad_fc_sha,
        )

    # Bad prefix_sha256 in forecast_states.json even when journal matches fails FORECAST_PREFIX_MISMATCH.
    bad_prefix_dir = tmp_path / "bad_prefix"
    bad_prefix_dir.mkdir()
    bp_ledger = CheckpointLedger(journal_path=bad_prefix_dir / "tactics.journal", allowed_horizons=HZ, expected_caps=(576, 1152))
    bp_ledger.append_event({"type": "worker_started", "task": "tactics"})
    bp_fc_sha = seal(bad_prefix_dir / "forecast_states.json", {"states": {}, "prefix_sha256": "f" * 64})
    bp_ledger.append_event({
        "type": "stage",
        "stage": "stage1_prefix_bridge_and_eligibility",
        "status": "completed",
        "anchor_key": R20_RANK0,
        "prefix_summary": {"forecast": {"name": "forecast_states.json", "sha256": bp_fc_sha}},
        "logical_bytes_read": 100,
        "storage_io_stats": {"events_exposed": False, "future_frames_exposed": False},
    })
    bp_j_sha = bp_ledger.summary()["durable_journal_sha256"]
    bp_f_sha = seal(bad_prefix_dir / "integrity_failure.json", {
        "cap_reason": "WORKER_NONZERO_EXIT",
        "exit_code": 1,
        "checkpoint": bp_ledger.summary(),
    })
    with pytest.raises(Blocked, match="FORECAST_PREFIX_MISMATCH"):
        runner_058.materialize_prior_failed_rank(
            tmp_path / "out_bad_prefix",
            R20_RANK0,
            row0,
            bad_prefix_dir,
            expected_journal_sha256=bp_j_sha,
            expected_failure_sha256=bp_f_sha,
            expected_forecast_sha256=bp_fc_sha,
        )

    # Tampered journal
    tampered_dir = tmp_path / "tampered"
    tampered_dir.mkdir()
    (tampered_dir / "tactics.journal").write_bytes((prior_copy / "tactics.journal").read_bytes() + b"x")
    (tampered_dir / "integrity_failure.json").write_bytes((prior_copy / "integrity_failure.json").read_bytes())
    with pytest.raises(Blocked, match="SEALED_ARTIFACT_DIGEST_MISMATCH"):
        runner_058.materialize_prior_failed_rank(
            tmp_path / "out_tampered",
            R20_RANK0,
            row0,
            tampered_dir,
            expected_journal_sha256=R20_JOURNAL_SHA,
            expected_failure_sha256=R20_FAILURE_SHA,
        )


def test_run_continuation_nine_ranks_and_denominator_ten(tmp_path):
    admission = _make_058_admission_payload()
    adm_path = tmp_path / "ADMISSION_058.json"
    adm_sha = seal(adm_path, admission)

    out = tmp_path / "out"
    out.mkdir()
    selection, sel_sha = _copy_r20_selection(out)
    proto_path, proto_sha, protocol = _write_protocol(
        tmp_path, selection=selection, selection_sha=sel_sha, admission=admission,
        prior_dir=R20_PILOT_RUN / R20_RANK0,
    )

    executed = []

    def mock_stage_runner(req, anchor_root, anchor_start, anchor_deadline, total_deadline):
        executed.append((req["rank_sha256"], anchor_deadline - anchor_start, total_deadline))
        return _record_empty_complete_ledger(anchor_root, req["anchor"], req["rank_sha256"], req["prefix_sha256"])

    request = {
        "task": "tactics",
        "admission": str(adm_path),
        "admission_sha256": adm_sha,
        "selection_sha256": sel_sha,
        "protocol": str(proto_path),
        "protocol_sha256": proto_sha,
    }
    start = monotonic()
    result = runner_058.run_continuation(request, out, admission, start, stage_runner=mock_stage_runner)

    # Rank 0 must NEVER be re-executed; only ranks 1..9 run, each with 60s cap and remaining total deadline.
    assert [rank for rank, _, _ in executed] == selection["primary"][1:]
    assert R20_RANK0 not in [rank for rank, _, _ in executed]
    assert all(abs(per_anchor - 60.0) < 1e-6 for _, per_anchor, _ in executed)
    expected_total_deadline = start + 1800.0 - protocol["prior_online_wall_s"]
    assert all(total_dl == pytest.approx(expected_total_deadline) for _, _, total_dl in executed)

    assert result["planned_primaries"] == 10
    assert result["prior_failed_primaries"] == 1
    assert result["continuation_attempted_primaries"] == 9
    assert result["complete_anchors"] == 9
    assert result["complete_nonempty_anchors"] == 0
    assert result["protocol_deviation"] is True
    assert result["protocol_sha256"] == proto_sha
    assert result["retries"] == 0
    assert result["reserve_promotions"] == 0
    assert len(result["cases"]) == 10

    online_freeze, _ = read_seal(out / "online_freeze.json", result["online_sha256"])
    assert [a["rank_sha256"] for a in online_freeze["anchors"]] == selection["primary"]
    assert online_freeze["primary"] == selection["primary"]
    assert online_freeze["online_decision_ledger_sha256"] == digest((out / "online.jsonl").read_bytes())

    sealed_report, _ = read_seal(out / "online_report.json", digest((out / "online_report.json").read_bytes()))
    assert sealed_report == result


def test_run_continuation_stops_on_integrity_failure_and_denies_protocol_mismatch(tmp_path):
    admission = _make_058_admission_payload()
    adm_path = tmp_path / "ADMISSION_058.json"
    adm_sha = seal(adm_path, admission)

    out = tmp_path / "out_fail"
    out.mkdir()
    selection, sel_sha = _copy_r20_selection(out)

    # Protocol mismatch denials
    for bad_fields, pattern in [
        ({"planned_primaries": 9}, "CONTINUATION_PROTOCOL_BINDING_MISMATCH"),
        ({"prior_failed_rank": selection["primary"][1]}, "CONTINUATION_PROTOCOL_BINDING_MISMATCH"),
        ({"continuation_ranks": selection["primary"][2:]}, "CONTINUATION_PROTOCOL_BINDING_MISMATCH"),
        ({"selection_sha256": "0" * 64}, "CONTINUATION_PROTOCOL_BINDING_MISMATCH"),
        ({"index_manifest_sha256": "0" * 64}, "CONTINUATION_PROTOCOL_BINDING_MISMATCH"),
        ({"prior_journal_sha256": "0" * 64}, "CONTINUATION_PROTOCOL_BINDING_MISMATCH"),
        ({"prior_failure_sha256": "0" * 64}, "CONTINUATION_PROTOCOL_BINDING_MISMATCH"),
        ({"prior_admission_sha256": "0" * 64}, "CONTINUATION_PROTOCOL_BINDING_MISMATCH"),
        ({"prior_online_wall_s": 1800.0}, "CONTINUATION_PROTOCOL_BINDING_MISMATCH"),
        ({"prior_dir": str(tmp_path)}, "PRIOR_DIR_REQUIRED"),
        ({"prior_admission_path": str(adm_path)}, "PRIOR_ADMISSION_PATH_REQUIRED"),
    ]:
        params = {"prior_dir": R20_PILOT_RUN / R20_RANK0, **bad_fields}
        p_path, p_sha, _ = _write_protocol(
            tmp_path, selection=selection, selection_sha=sel_sha, admission=admission, **params,
        )
        with pytest.raises(Blocked, match=pattern):
            runner_058.run_continuation(
                {"admission": str(adm_path), "admission_sha256": adm_sha,
                 "selection_sha256": sel_sha, "protocol": str(p_path), "protocol_sha256": p_sha},
                out, admission, 1000.0,
            )
    assert not (out / "online.jsonl").exists()

    # Total budget exhaustion mid-run leaves tail unstarted while keeping denominator 10.
    budget_out = tmp_path / "out_budget"
    budget_out.mkdir()
    _copy_r20_selection(budget_out)
    p_path, p_sha, protocol = _write_protocol(
        tmp_path, selection=selection, selection_sha=sel_sha, admission=admission,
        prior_dir=R20_PILOT_RUN / R20_RANK0,
    )
    budget_calls = []

    def budget_stage_runner(req, anchor_root, _start, _deadline, _total):
        budget_calls.append(req["rank_sha256"])
        if len(budget_calls) == 2:
            # Simulate total budget expiring right before rank 3.
            return _record_empty_complete_ledger(anchor_root, req["anchor"], req["rank_sha256"], req["prefix_sha256"])
        return _record_empty_complete_ledger(anchor_root, req["anchor"], req["rank_sha256"], req["prefix_sha256"])

    clock_ticks = iter([1000.0, 1001.0, 3000.0, 3000.0, 3000.0, 3000.0, 3000.0, 3000.0, 3000.0, 3000.0])
    import v3.rton.empirical.phase2_058.pilot.runner_058 as runner_mod
    orig_monotonic = runner_mod.monotonic
    runner_mod.monotonic = lambda: next(clock_ticks, 3000.0)
    try:
        budget_res = runner_058.run_continuation(
            {"admission": str(adm_path), "admission_sha256": adm_sha,
             "selection_sha256": sel_sha, "protocol": str(p_path), "protocol_sha256": p_sha},
            budget_out, admission, 1000.0, stage_runner=budget_stage_runner,
        )
    finally:
        runner_mod.monotonic = orig_monotonic
    assert len(budget_calls) == 2
    assert budget_res["planned_primaries"] == 10
    assert budget_res["prior_failed_primaries"] == 1
    assert budget_res["continuation_attempted_primaries"] == 2
    assert budget_res["unstarted_primaries"] == 7
    assert len(budget_res["cases"]) == 10
    assert budget_res["cases"][3]["forecast_sha256"] is None
    assert budget_res["cases"][3]["journal_sha256"] is None

    # Stop immediately on ONLINE_INTEGRITY_FAILURE without retrying
    p_path, p_sha, _ = _write_protocol(
        tmp_path, selection=selection, selection_sha=sel_sha, admission=admission,
        prior_dir=R20_PILOT_RUN / R20_RANK0,
    )
    calls = []

    def failing_stage_runner(req, anchor_root, _start, _deadline, _total):
        calls.append(req["rank_sha256"])
        if len(calls) == 2:
            ledger = CheckpointLedger(journal_path=anchor_root / "tactics.journal", allowed_horizons=HZ, expected_caps=(576, 1152))
            return ledger, {"worker_spawned": True, "cap_reason": "WORKER_NONZERO_EXIT", "exit_code": 1}
        return _record_empty_complete_ledger(anchor_root, req["anchor"], req["rank_sha256"], req["prefix_sha256"])

    with pytest.raises(Blocked, match="ONLINE_INTEGRITY_FAILURE"):
        runner_058.run_continuation(
            {"admission": str(adm_path), "admission_sha256": adm_sha,
             "selection_sha256": sel_sha, "protocol": str(p_path), "protocol_sha256": p_sha},
            out, admission, monotonic(), stage_runner=failing_stage_runner,
        )
    assert calls == selection["primary"][1:3]
    assert (out / selection["primary"][2] / "integrity_failure.json").is_file()
    assert not (out / "online_freeze.json").exists()


def test_worker_058_and_posthoc_integration(tmp_path, monkeypatch):
    from v3.rton.empirical.phase2_050.model import model_050 as model
    from v3.rton.empirical.phase2_051.source.index_051 import load_index

    index, manifest = fixture_index(tmp_path)
    source = load_index(index, trusted_manifest_sha256=manifest, trusted_access_sha256="0" * 64)
    binding = asdict(source.binding)
    issued = int(time())
    access_path = tmp_path / "access_tactics.json"
    anchor = [1, 5_000_000, 1125]
    prefix_keys = [1, 1125, 5_000_000]
    access_sha = seal(access_path, {
        "schema": "rton.empirical.source_access.v051",
        "source": binding,
        "issued_at": issued,
        "expires_at": issued + 200,
        "purposes": ["rank", "prefix"],
        "windows": {"prefix": [[1, 1000, 0], prefix_keys]},
    })
    out = tmp_path / "worker_out"
    out.mkdir()
    exchange_dir = tmp_path / "exchange"
    exchange_dir.mkdir()

    # Check both worker_058.exchange patching and runtime.approval_058 fallback import
    exchange_calls = []

    def fake_exchange(directory, out_dir, horizon, proposal, checkpoint):
        checkpoint()
        exchange_calls.append((Path(directory), out_dir, horizon, proposal["rank_sha256"]))
        checked = model.validate_prefix(proposal["prefix"], source.binding)
        bundle = model.build_bundle(checked, horizon)
        now = int(time())
        approval = model.approval_payload(bundle, issued_at=now, expires_at=now + 30)
        return approval, digest(approval.encode())

    fake_runtime_pkg = types.ModuleType("v3.rton.empirical.phase2_058.runtime")
    fake_approval_mod = types.ModuleType("v3.rton.empirical.phase2_058.runtime.approval_058")
    fake_approval_mod.exchange = fake_exchange
    monkeypatch.setitem(sys.modules, "v3.rton.empirical.phase2_058.runtime", fake_runtime_pkg)
    monkeypatch.setitem(sys.modules, "v3.rton.empirical.phase2_058.runtime.approval_058", fake_approval_mod)
    monkeypatch.setattr(worker_058, "exchange", None)

    # Verify worker_058 rejects selection before constructing the adapter
    sel_out = tmp_path / "sel_out"
    sel_out.mkdir()
    sel_req = {
        "task": "selection",
        "index": str(index),
        "manifest": manifest,
        "admission_sha256": "0" * 64,
        "access": str(access_path),
        "access_sha256": access_sha,
        "out": str(sel_out),
        "deadline_monotonic": 1e12,
        "deadline_reason": "TEST_TIMEOUT",
    }
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(encode(sel_req) + b"\n")))
    deny_stdout = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", types.SimpleNamespace(buffer=deny_stdout))
    adapter_called = []
    assert worker_058.main(lambda *_a: adapter_called.append(1)) == 1
    assert "TASK_FORBIDDEN_IN_058" in deny_stdout.getvalue().decode()
    assert not adapter_called

    # Build fixture selection using worker_051.main
    from v3.rton.empirical.phase2_051.pilot import worker_051

    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(encode(sel_req) + b"\n")))
    stdout_buf = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", types.SimpleNamespace(buffer=stdout_buf))
    assert worker_051.main(fixture_adapter) == 0, stdout_buf.getvalue().decode()
    selected = strict_json((sel_out / "selection.json").read_bytes())
    rank = selected["primary"][0]
    row = next(r for r in selected["records"] if r["rank_sha256"] == rank)

    # Run tactics_058 via worker_058.main with real CheckpointLedger ACK roundtrip
    rank_out = tmp_path / "rank_out"
    rank_out.mkdir()
    tac_req = {
        **sel_req,
        "task": "tactics",
        "out": str(rank_out),
        "anchor": row["anchor"],
        "rank_sha256": rank,
        "prefix_sha256": row["prefix_sha256"],
        "selection_sha256": digest((sel_out / "selection.json").read_bytes()),
        "run_id": "test_run",
        "exchange": str(exchange_dir),
    }
    tac_ledger = CheckpointLedger(
        journal_path=rank_out / "tactics.journal", allowed_horizons=HZ, expected_caps=(576, 1152),
    )
    ack_lines = [encode(tac_req) + b"\n"]
    tac_ledger.acknowledge = lambda payload: ack_lines.append(payload + b"\n")
    tac_stdout_buf = bytearray()

    class _OutBuffer:
        def __init__(self):
            self._buf = b""

        def write(self, data):
            tac_stdout_buf.extend(data)
            self._buf += data
            while b"\n" in self._buf:
                line, self._buf = self._buf.split(b"\n", 1)
                if line:
                    tac_ledger.append_raw_line(line)

        def flush(self):
            pass

    class _InBuffer:
        def readline(self, _limit=-1):
            return ack_lines.pop(0) if ack_lines else b""

    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(buffer=_InBuffer()))
    monkeypatch.setattr(sys, "stdout", types.SimpleNamespace(buffer=_OutBuffer()))
    assert worker_058.main(fixture_adapter) == 0, bytes(tac_stdout_buf).decode()
    assert [call[2] for call in exchange_calls] == list(HZ)
    assert (rank_out / "forecast_states.json").is_file()
    assert all(tac_ledger.horizons_state[h]["horizon_complete_payload"] is not None for h in HZ)
    replayed, _ = replay_journal(
        rank_out / "tactics.journal",
        tac_ledger.summary()["durable_journal_sha256"],
        allowed_horizons=HZ,
        expected_caps=(576, 1152),
    )
    assert all(replayed.horizons_state[h]["admitted"] for h in HZ)

    # Also verify worker_058.Adapter binds admission_058 and checks INDEX_ADMISSION_MISMATCH
    monkeypatch.setattr(worker_058, "verify_admission", lambda _req: {
        "manifest_sha256": manifest,
        "source_binding": binding,
        "index_source_bytes": source.manifest["source_bytes"] + 1,
        "expires_at": issued + 200,
    })
    with pytest.raises(Blocked, match="INDEX_ADMISSION_MISMATCH"):
        worker_058.Adapter(sel_req, lambda: None)

    # Now verify 10-primary continuation + real worker_058 posthoc integration (including retained rank-0 forecast!)
    cont_out = tmp_path / "cont_out"
    cont_out.mkdir()
    # Rank 0 uses the real fixture anchor [1, 5_000_000, 1125] with its computed forecast_states.json;
    # ranks 1..9 are ordered continuation anchors with empty forecast states (matching unstarted/empty).
    fake_records = [{
        "rank_sha256": rank,
        "anchor": row["anchor"],
        "reason": "eligible",
        "logical_bytes": 100,
        "prefix_sha256": row["prefix_sha256"],
        "eligible_rank": 1,
    }]
    for i in range(1, 10):
        a = Anchor(1, (i + 1) * 5_000_000, 1125 + i)
        fake_records.append({
            "rank_sha256": rank_digest(source.binding.match_id, a),
            "anchor": [a.period, a.cutoff_us, a.source_frame_id],
            "reason": "eligible",
            "logical_bytes": 100,
            "prefix_sha256": digest(f"prefix-{i}".encode()),
            "eligible_rank": i + 1,
        })
    fake_records.sort(key=lambda r: r["rank_sha256"])
    # Ensure anchor [1, 5_000_000, 1125] is placed at rank0 by sorting or using it as rank0 regardless of position:
    rank0_row = next(r for r in fake_records if r["rank_sha256"] == rank)
    ordered_records = [rank0_row, *(r for r in fake_records if r["rank_sha256"] != rank)]
    for idx_pos, rec in enumerate(ordered_records, 1):
        rec["eligible_rank"] = idx_pos
    fake_primaries = [r["rank_sha256"] for r in ordered_records]
    fake_sel = {
        **selected,
        "checked": 10,
        "candidate_count": 10,
        "eligible_checked": 10,
        "eligible": 10,
        "primary": fake_primaries,
        "reserve": [],
        "deficit": 0,
        "records": sorted(ordered_records, key=lambda r: r["rank_sha256"]),
        "admission_sha256": "0" * 64,
    }
    fake_sel_sha = seal(cont_out / "selection.json", fake_sel)

    prior_dir = tmp_path / "prior_rank0"
    prior_dir.mkdir()
    prior_ledger = CheckpointLedger(
        journal_path=prior_dir / "tactics.journal", allowed_horizons=HZ, expected_caps=(576, 1152),
    )
    prior_ledger.append_event({"type": "worker_started", "task": "tactics"})
    rank0_fc_raw = (rank_out / "forecast_states.json").read_bytes()
    (prior_dir / "forecast_states.json").write_bytes(rank0_fc_raw)
    rank0_fc_sha = digest(rank0_fc_raw)
    prior_ledger.append_event({
        "type": "stage",
        "stage": "stage1_prefix_bridge_and_eligibility",
        "status": "completed",
        "anchor_key": rank,
        "prefix_summary": {"forecast": {"name": "forecast_states.json", "sha256": rank0_fc_sha}},
        "logical_bytes_read": 100,
        "storage_io_stats": {"events_exposed": False, "future_frames_exposed": False},
    })
    prior_journal_sha = prior_ledger.summary()["durable_journal_sha256"]
    prior_fail_sha = seal(prior_dir / "integrity_failure.json", {
        "cap_reason": "WORKER_NONZERO_EXIT",
        "exit_code": 1,
        "checkpoint": prior_ledger.summary(),
    })

    admission = {
        "match_id": source.binding.match_id,
        "source_binding": binding,
        "manifest_sha256": manifest,
        "index_wall_s": 1,
        "offline_wall_s": 1,
        "index_source_bytes": source.manifest["source_bytes"],
    }
    adm_path = tmp_path / "adm.json"
    adm_sha = seal(adm_path, admission)
    prior_adm_path = tmp_path / "prior_adm.json"
    prior_adm_sha = seal(prior_adm_path, {**admission, "expires_at": issued - 10})
    fake_sel["admission_sha256"] = prior_adm_sha
    (cont_out / "selection.json").unlink()
    fake_sel_sha = seal(cont_out / "selection.json", fake_sel)

    # Temporarily bind runner_058 to this synthetic fixture's prior_dir/gate for end-to-end posthoc verification
    syn_gate_path = tmp_path / "SYN_GATE.json"
    syn_gate_sha = seal(syn_gate_path, {
        "index_manifest_sha256": manifest,
        "acceptance_evidence_sha256": {
            "pilot_run_057/selection.json": fake_sel_sha,
            "SOURCE_ADMISSION_057.json": prior_adm_sha,
        },
        "tactical_partial": {
            "journal_sha256": prior_journal_sha,
            "integrity_failure_sha256": prior_fail_sha,
            "wall_s": 1.5,
            "horizons": {
                h: {"admitted": False, "complete": False, "universe_state": "NOT_YET_GENERATED"}
                for h in HZ
            },
        },
    })
    monkeypatch.setattr(runner_058, "R20_PINS", {
        "gate_sha256": syn_gate_sha,
        "selection_sha256": fake_sel_sha,
        "admission_sha256": prior_adm_sha,
        "index_manifest_sha256": manifest,
        "rank0": rank,
        "journal_sha256": prior_journal_sha,
        "failure_sha256": prior_fail_sha,
        "forecast_sha256": rank0_fc_sha,
        "wall_s": 1.5,
    })
    monkeypatch.setattr(runner_058, "_verify_r20_evidence", lambda: (
        strict_json(syn_gate_path.read_bytes()),
        strict_json(syn_gate_path.read_bytes())["tactical_partial"]["horizons"],
    ))
    monkeypatch.setattr(runner_058, "PHASE2_057_DIR", tmp_path)
    # Create matching relative paths expected by _verify_protocol under tmp_path for this synthetic test
    (tmp_path / "acceptance" / "pilot_run_057").mkdir(parents=True)
    (tmp_path / "acceptance" / "SOURCE_ADMISSION_057.json").write_bytes(prior_adm_path.read_bytes())
    syn_prior_target = tmp_path / "acceptance" / "pilot_run_057" / rank
    syn_prior_target.mkdir()
    for fname in ("tactics.journal", "integrity_failure.json", "forecast_states.json"):
        (syn_prior_target / fname).write_bytes((prior_dir / fname).read_bytes())

    proto_path, proto_sha, _ = _write_protocol(
        tmp_path,
        selection=fake_sel,
        selection_sha=fake_sel_sha,
        admission=admission,
        prior_failed_rank=rank,
        continuation_ranks=fake_primaries[1:],
        prior_admission_path=str(tmp_path / "acceptance" / "SOURCE_ADMISSION_057.json"),
        prior_admission_sha256=prior_adm_sha,
        prior_dir=str(syn_prior_target),
        prior_journal_sha256=prior_journal_sha,
        prior_failure_sha256=prior_fail_sha,
        prior_forecast_sha256=rank0_fc_sha,
        prior_online_wall_s=1.5,
    )

    # Simulate ranks 1..9 hitting total walltime budget so rank 0 has forecast_states and ranks 1..9 have None
    ticks = iter([1000.0, 3000.0, 3000.0, 3000.0, 3000.0, 3000.0, 3000.0, 3000.0, 3000.0, 3000.0])
    monkeypatch.setattr(runner_058, "monotonic", lambda: next(ticks, 3000.0))
    cont_res = runner_058.run_continuation(
        {
            "task": "tactics",
            "admission": str(adm_path),
            "admission_sha256": adm_sha,
            "selection_sha256": fake_sel_sha,
            "protocol": str(proto_path),
            "protocol_sha256": proto_sha,
        },
        cont_out,
        admission,
        1000.0,
    )
    online_sha = cont_res["online_sha256"]

    # Real inherited worker_058.main("posthoc") verifies all 10 entries in online_freeze.json and scores rank 0!
    post_windows = [[item["anchor"][0], item["anchor"][2], item["anchor"][1], int(Fraction(h) * 1_000_000)]
                    for item in ordered_records for h in HZ]
    decision_path = tmp_path / "posthoc_decision.json"
    decision_sha = seal(decision_path, {
        "schema": "rton.empirical.source_posthoc_decision.v051",
        "source": binding,
        "online_sha256": online_sha,
        "windows": post_windows,
    })
    post_access_path = tmp_path / "access_posthoc.json"
    post_access_sha = seal(post_access_path, {
        "schema": "rton.empirical.source_access.v051",
        "source": binding,
        "issued_at": issued,
        "expires_at": issued + 200,
        "purposes": ["posthoc"],
        "windows": {"posthoc": post_windows},
        "decision_sha256": decision_sha,
    })

    def real_posthoc_runner(req, directory, _start, _deadline, _total):
        ledger = CheckpointLedger(journal_path=directory / "posthoc.journal", allowed_horizons=HZ, expected_caps=(576, 1152))
        post_req = {**req, "out": str(directory), "deadline_monotonic": 1e12, "deadline_reason": "TEST_TIMEOUT"}
        monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(encode(post_req) + b"\n")))
        buf = bytearray()

        class _PostOut:
            def __init__(self):
                self._buf = b""

            def write(self, data):
                buf.extend(data)
                self._buf += data
                while b"\n" in self._buf:
                    line, self._buf = self._buf.split(b"\n", 1)
                    if line:
                        ledger.append_raw_line(line)

            def flush(self):
                pass

        monkeypatch.setattr(sys, "stdout", types.SimpleNamespace(buffer=_PostOut()))
        rc = worker_058.main(fixture_adapter)
        assert rc == 0, bytes(buf).decode()
        return ledger, {"worker_spawned": True, "cap_reason": None, "exit_code": 0}

    post_res = run_posthoc(
        {
            "task": "posthoc",
            "index": str(index),
            "manifest": manifest,
            "access": str(post_access_path),
            "access_sha256": post_access_sha,
            "online_sha256": online_sha,
            "decision": str(decision_path),
            "decision_sha256": decision_sha,
        },
        cont_out,
        admission,
        1000.0,
        stage_runner=real_posthoc_runner,
    )
    assert post_res["status"] == "POSTHOC_SEALED"
    assert post_res["expected_windows"] == 30
    sealed_posthoc, _ = read_seal(cont_out / "posthoc.json", post_res["posthoc_sha256"])
    assert len(sealed_posthoc["windows"]) == 30
    assert all(w["ADE"]["paired_players"] == 22 and w["FDE"]["cv_m"] == 0 for w in sealed_posthoc["windows"][:3])
    assert all(w["missingness"] == "ONLINE_FORECAST_STATE_UNAVAILABLE" for w in sealed_posthoc["windows"][3:])


def test_cli_058_dispatch_and_denial(tmp_path, monkeypatch, capsys):
    assert cli_058.WORKER == "v3.rton.empirical.phase2_058.pilot.worker_058"

    index = tmp_path / "unopened_index"
    output = tmp_path / "cli_out"
    assert cli_058.main(["tactics", "--index", str(index), "--output", str(output)]) == 2
    assert "D_ADMISSION_REQUIRED" in capsys.readouterr().out
    assert not output.exists()

    admission = _make_058_admission_payload(index)
    monkeypatch.setattr(cli_058, "verify_admission", lambda _req: admission)
    monkeypatch.setattr(cli_058, "stage_access", lambda _req, _adm: b"{}")

    with pytest.raises(Blocked, match="D_APPROVAL_EXCHANGE_REQUIRED"):
        cli_058.run({"task": "tactics", "index": str(index)}, output)
    with pytest.raises(Blocked, match="D_APPROVAL_EXCHANGE_REQUIRED"):
        cli_058.run({"task": "tactics", "index": str(index), "exchange": "relative"}, output)

    exchange = tmp_path / "exchange"
    exchange.mkdir()
    seen = []

    def fake_cont(req, root, adm, start, *, stage_runner):
        seen.append(("tactics", req["protocol"], root, adm, stage_runner.keywords["worker_module"]))
        return {"status": "ONLINE_SEALED"}

    def fake_post(req, root, adm, start, *, stage_runner):
        seen.append(("posthoc", req["online_sha256"], root, adm, stage_runner.keywords["worker_module"]))
        return {"status": "POSTHOC_INCOMPLETE"}

    monkeypatch.setattr(cli_058, "run_continuation", fake_cont)
    monkeypatch.setattr(cli_058, "run_posthoc", fake_post)

    assert cli_058.main([
        "tactics", "--index", str(index), "--output", str(output),
        "--exchange", str(exchange), "--protocol", str(tmp_path / "p.json"),
        "--protocol-sha256", "a" * 64,
    ]) == 0
    assert "ONLINE_SEALED" in capsys.readouterr().out

    assert cli_058.main([
        "posthoc", "--index", str(index), "--output", str(output),
        "--online-sha256", "b" * 64,
    ]) == 3
    assert "POSTHOC_INCOMPLETE" in capsys.readouterr().out

    assert seen[0] == ("tactics", str(tmp_path / "p.json"), output.resolve(), admission, cli_058.WORKER)
    assert seen[1] == ("posthoc", "b" * 64, output.resolve(), admission, cli_058.WORKER)
