"""Seal Phase2_GATE_058.json and READY_058.json from verified 058 execution receipts."""
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from v3.rton.empirical.phase2_050.pilot.protocol_050 import digest, read_seal, seal, strict_json
from v3.rton.empirical.phase2_057.source.pins_057 import HOME as HOME_057

REPO = Path(__file__).resolve().parents[5]
PHASE2_057 = REPO / "v3" / "rton" / "empirical" / "phase2_057"
PHASE2_058 = Path(__file__).resolve().parent.parent
ACC_058 = PHASE2_058 / "acceptance"
PILOT_RUN_058 = ACC_058 / "pilot_run_058"


def _file_sha(path):
    return digest(path.read_bytes())


def main():
    pres = json.loads(subprocess.check_output(
        [sys.executable, "-B", str(REPO / "v3/rton/empirical/phase2_050/acceptance/preservation_050.py")],
        cwd=str(REPO),
    ).decode("utf-8"))
    if pres["historical_code_protocol_missing"] or pres["historical_code_protocol_mismatches"]:
        raise RuntimeError("Historical code/protocol mismatch")

    gate_057, _ = read_seal(
        PHASE2_057 / "acceptance" / "Phase2_GATE_057.json",
        "8cdfbffd7050d5467a846c29c3904f2b3f40acfd24f15d22d60d6fb23e72bc26",
    )
    ready_057_src_sha = _file_sha(HOME_057 / "READY_057.json")
    ready_057_acc_sha = _file_sha(PHASE2_057 / "acceptance" / "READY_057.json")
    index_rel_sha = _file_sha(PHASE2_057 / "acceptance" / "INDEX_RELEASE_057.json")

    verification = strict_json((ACC_058 / "verification_058.json").read_bytes())
    online_rep = strict_json((PILOT_RUN_058 / "online_report.json").read_bytes())
    online_freeze, _ = read_seal(PILOT_RUN_058 / "online_freeze.json", online_rep["online_sha256"])
    posthoc_st = strict_json((PILOT_RUN_058 / "posthoc_status.json").read_bytes())
    posthoc_res, _ = read_seal(PILOT_RUN_058 / "posthoc.json", posthoc_st["posthoc_sha256"])
    prop_rev = strict_json((ACC_058 / "proposal_review_058.json").read_bytes())
    tactics_exit = strict_json((ACC_058 / "tactics_exit_058.json").read_bytes())
    posthoc_exit = strict_json((ACC_058 / "posthoc_exit_058.json").read_bytes())

    status_totals = {"E": Counter(), "R": Counter(), "joint_E": Counter(), "relaxed_E": Counter()}
    strict_witnesses = 0
    equality_degeneracy_flags = 0
    anchor_wall_max_s = 0.0
    anchor_peak_job_mem = 0
    nonempty_by_horizon = Counter()
    all_three_nonempty = 0
    for item in online_freeze["anchors"]:
        dec = strict_json((PILOT_RUN_058 / item["rank_sha256"] / "decision.json").read_bytes())
        rt = dec["runtime"]
        anchor_wall_max_s = max(anchor_wall_max_s, float(rt.get("wall_s") or 0.0))
        anchor_peak_job_mem = max(anchor_peak_job_mem, int((rt.get("job_stats") or {}).get("peak_job_memory_bytes") or 0))
        if all(hdata.get("complete") for hdata in dec["horizons"].values()) and all(
            hdata.get("nonempty_universe") for hdata in dec["horizons"].values()
        ):
            all_three_nonempty += 1
        for h, hdata in dec["horizons"].items():
            if hdata.get("nonempty_universe"):
                nonempty_by_horizon[h] += 1
            sc = hdata.get("status_counts") or {}
            for key in status_totals:
                for label, count in (sc.get(key) or {}).items():
                    status_totals[key][f"{h}:{label}"] += count
            strict_witnesses += len(hdata.get("strict_witnesses") or [])
            equality_degeneracy_flags += int(bool(hdata.get("equality_degeneracy_over_95_percent")))

    code_hashes = {}
    for sub in ("runtime", "pilot"):
        for path in sorted((PHASE2_058 / sub).glob("*.py")):
            code_hashes[f"../{sub}/{path.name}"] = _file_sha(path)

    evidence_hashes = {}
    for name in (
        "CONTINUATION_PROTOCOL_058.md",
        "CONTINUATION_PROTOCOL_058.json",
        "SOURCE_ADMISSION_058.json",
        "ACCESS_TACTICS_058.json",
        "POSTHOC_DECISION_058.json",
        "ACCESS_POSTHOC_058.json",
        "DELIVERY_PHASE2_058.md",
        "verification_058.json",
        "proposal_review_058.json",
        "responder_058.log",
        "tactics_058.stdout",
        "tactics_058.stderr",
        "tactics_exit_058.json",
        "posthoc_058.stdout",
        "posthoc_058.stderr",
        "posthoc_exit_058.json",
        "run_pilot_058.py",
        "run_posthoc_058.py",
        "verify_058.py",
        "pilot_run_058/selection.json",
        "pilot_run_058/online.jsonl",
        "pilot_run_058/online_freeze.json",
        "pilot_run_058/online_report.json",
        "pilot_run_058/posthoc.jsonl",
        "pilot_run_058/posthoc.json",
        "pilot_run_058/posthoc.journal",
        "pilot_run_058/posthoc_status.json",
    ):
        evidence_hashes[name] = _file_sha(ACC_058 / name)

    gate = {
        "schema": "rton.empirical.phase2_gate.v058",
        "status": "PASS",
        "acceptance_scope": "exploratory_single_match_with_disclosed_continuation_protocol_deviation",
        "git_head": pres["head"],
        "phase1_formal_status": "PASS",
        "phase1_gate_sha256": pres["phase1_gate_sha256"],
        "historical_code_protocol_expected": pres["historical_code_protocol_expected"],
        "historical_code_protocol_mismatches": pres["historical_code_protocol_mismatches"],
        "prior_r20_seals_sha256": {
            "Phase2_GATE_057.json": "8cdfbffd7050d5467a846c29c3904f2b3f40acfd24f15d22d60d6fb23e72bc26",
            "acceptance_READY_057.json": ready_057_acc_sha,
            "source_READY_057.json": ready_057_src_sha,
            "INDEX_RELEASE_057.json": index_rel_sha,
            "index_manifest_sha256": gate_057["index_manifest_sha256"],
            "selection_sha256": online_rep["selection_sha256"],
            "r20_rank0_journal_sha256": "62aa676760a5a089c3e14372a8b72ec3cf4ea22de526a45f5b842a2351fae653",
            "r20_rank0_integrity_failure_sha256": "1dce0e6e2bc01700f577f7c76b803127ea69cb4c3a406e9ccdc12baa76a16bdf",
        },
        "source_status": "READY",
        "index_released": True,
        "event_xml_opens": 0,
        "static_metadata_opens": 0,
        "tracking_source_opens": 0,
        "selection_status": "SELECTION_FROZEN",
        "protocol_deviation": True,
        "protocol_sha256": online_rep["protocol_sha256"],
        "tactics_status": online_rep["status"],
        "online_sha256": online_rep["online_sha256"],
        "posthoc_status": posthoc_st["status"],
        "posthoc_sha256": posthoc_st["posthoc_sha256"],
        "denominators": {
            "planned_primaries": online_rep["planned_primaries"],
            "prior_failed_primaries": online_rep["prior_failed_primaries"],
            "continuation_attempted_primaries": online_rep["continuation_attempted_primaries"],
            "unstarted_primaries": online_rep["unstarted_primaries"],
            "complete_primaries": online_rep["complete_anchors"],
            "complete_nonempty_three_horizon_primaries": online_rep["complete_nonempty_anchors"],
            "nonempty_definition": "all_3_horizons_complete_and_at_least_1_horizon_nonempty_per_runner_051",
            "complete_all_three_horizons_nonempty_simultaneously": all_three_nonempty,
            "nonempty_anchors_by_horizon": {h: nonempty_by_horizon.get(h, 0) for h in ("2/5", "1/1", "2/1")},
            "sealed_reserves": gate_057["denominators"]["sealed_reserves"],
            "retries": 0,
            "reserve_promotions": 0,
            "approved_proposals_058": prop_rev["approved"],
            "rejected_proposals_058": prop_rev["rejected"],
            "posthoc_expected_windows": posthoc_res["expected_windows"],
            "posthoc_observed_windows": len(posthoc_res["windows"]),
        },
        "pending_horizon_policy": "R20 rank 0 uncomputed horizons (1/1, 2/1) remain permanently UNKNOWN.",
        "aggregate_comparisons": online_rep["aggregate_comparisons"],
        "tactical_status_totals": {k: dict(v) for k, v in status_totals.items()},
        "strict_witnesses": strict_witnesses,
        "equality_degeneracy_flags": equality_degeneracy_flags,
        "budgets": {
            "prior_source_prep_wall_s": strict_json((HOME_057 / "READY_057.json").read_bytes())["index_wall_s"],
            "prior_offline_review_wall_s": 18.79578369995579,
            "prior_selection_wall_s": 21.14065620000474,
            "prior_r20_rank0_wall_s": online_rep["prior_online_wall_s"],
            "continuation_online_wall_s": online_rep["wall_s"],
            "continuation_cli_wall_s": tactics_exit["wall_s"],
            "combined_online_wall_s": online_rep["prior_online_wall_s"] + online_rep["wall_s"],
            "max_anchor_wall_s": anchor_wall_max_s,
            "max_anchor_peak_job_memory_bytes": anchor_peak_job_mem,
            "posthoc_cli_wall_s": posthoc_exit["wall_s"],
            "posthoc_worker_wall_s": posthoc_st["runtime"]["wall_s"],
            "posthoc_peak_job_memory_bytes": posthoc_st["runtime"]["job_stats"]["peak_job_memory_bytes"],
            "memory_limit_bytes": 2147483648,
        },
        "forecast_missingness": {
            "missing_time_slots": sum(w.get("missing_time_slots", 0) for w in posthoc_res["windows"]),
            "missing_player_time_slots": sum(w.get("missing_player_time_slots", 0) for w in posthoc_res["windows"]),
            "windows_with_missing_forecast_state": sum("missingness" in w for w in posthoc_res["windows"]),
        },
        "forecast_metrics": posthoc_res["paired_anchor_distributions"],
        "verification_coverage": verification,
        "code_sha256": code_hashes,
        "acceptance_evidence_sha256": evidence_hashes,
        "match_scope": "single reused IDSSE match DFL-MAT-J03WMX",
        "local_provenance": "conditional",
        "publisher_checksum_verified": False,
        "r18_disclosure": "R18 reviewer saw published summary outcomes; excluded from R20/R21 inputs.",
        "rights": gate_057["rights"],
    }
    gate_path = ACC_058 / "Phase2_GATE_058.json"
    if gate_path.exists():
        gate_path.unlink()
    gate_sha = seal(gate_path, gate)

    ready = {
        "schema": "rton.empirical.acceptance_ready.v058",
        "status": "READY",
        "phase2_gate_status": "PASS",
        "planned_primaries": 10,
        "complete_primaries": online_rep["complete_anchors"],
        "complete_nonempty_three_horizon_primaries": online_rep["complete_nonempty_anchors"],
        "files_sha256": {
            "DELIVERY_PHASE2_058.md": evidence_hashes["DELIVERY_PHASE2_058.md"],
            "Phase2_GATE_058.json": gate_sha,
        },
        "prior_r20_gate_sha256": "8cdfbffd7050d5467a846c29c3904f2b3f40acfd24f15d22d60d6fb23e72bc26",
    }
    ready_path = ACC_058 / "READY_058.json"
    if ready_path.exists():
        ready_path.unlink()
    ready_sha = seal(ready_path, ready)
    print(json.dumps({"gate_sha256": gate_sha, "ready_sha256": ready_sha}))


if __name__ == "__main__":
    main()
