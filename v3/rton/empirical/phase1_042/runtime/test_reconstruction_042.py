import json
from pathlib import Path
import pytest
from v3.rton.empirical.phase1_042.runtime.test_runtime_042 import _make_spec, _approval_ctx, build_independent_reachable_11v11_npz
from v3.rton.empirical.phase1_042.runtime.orchestrator_042 import run_anchor_042, RuntimeLimits
from v3.rton.empirical.phase1_042.runtime.ledger_042 import CheckpointLedger
from v3.rton.empirical.phase1_041.runtime.ledger_041 import IpcTamperError
from v3.rton.empirical.phase1_041.evaluation.optimized_041 import reconstruct_partial_results


def test_no_final_before_matrix(tmp_path):
    ledger = CheckpointLedger(journal_path=tmp_path/"journal",allowed_horizons=("1/1",))
    with pytest.raises(IpcTamperError):
        ledger.append_event({"type":"horizon_complete","horizon_s":"1/1","result":{}})


def test_real_worker_partial_independent_reconstruction(tmp_path):
    b=build_independent_reachable_11v11_npz(tmp_path/"fx",allowed_roots=(tmp_path,))
    spec=_make_spec(b,tmp_path)
    full=run_anchor_042(spec,horizons=("1/1",),approval_context=_approval_ctx(),limits=RuntimeLimits(max_candidates=2))
    partial=run_anchor_042(spec,horizons=("1/1",),approval_context=_approval_ctx(),limits=RuntimeLimits(max_candidates=2,per_anchor_walltime_cap_s=4),test_pause_after_ack=5,artifact_dir=tmp_path/"partial")
    f=full["horizons"]["1/1"]
    p=partial["horizons"]["1/1"]
    events=[json.loads(line)["source"] for line in (tmp_path/"partial/acknowledged_events.jsonl").read_text().splitlines() if "source" in json.loads(line)]
    r=reconstruct_partial_results(events,f["candidate_bundle"]["plans"],f["normalized_world_bundle"]["worlds"],f["evaluation"]["config"])
    by_id={row["id"]:row for row in r["joint"]["plans"]}
    full_by_id={row["id"]:row for row in f["evaluation"]["certified_output"]["plans"]}
    for row in p["evaluation"]["ledger"]["per_plan_witness_ledger"]:
        reconstructed=by_id[row["plan_id"]]
        for key in ("E","R","witness","counterexample"):
            assert row[key] == reconstructed[key]
        pairs={pair["world_id"]:pair for pair in full_by_id[row["plan_id"]]["pairs"]}
        for pair in row["pairs"]:
            if pair["certified_evaluation_phase"] == "EVALUATED":
                assert pair["certified_status"] == pairs[pair["world_id"]]["status"]
            else:
                assert pair["certified_status"] == "UNKNOWN"
    assert r["completed_pairs"] == p["evaluation"]["ledger"]["matrix_parity"]["certified_pairs_checked"]
    assert r["completed_blocks"] == p["evaluation"]["ledger"]["matrix_parity"]["baseline_blocks_attempted"]
