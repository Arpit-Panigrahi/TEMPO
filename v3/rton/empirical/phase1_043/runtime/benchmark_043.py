"""Reproduce R12-B anchor workloads without writing to frozen fixture directories."""

import json
import sys
import time
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path

from v3.rton.empirical.acceptance.provenance_039 import compute_canonical_sha256
from v3.rton.empirical.phase1_041.runtime.policy_041 import REPO_ROOT, RuntimeLimits
from v3.rton.empirical.phase1_042.acceptance.fixtures_042 import (
    build_independent_dense_reachable_11v11_npz,
    build_independent_reachable_11v11_npz,
)
from v3.rton.empirical.phase1_042.runtime.ledger_042 import CheckpointLedger as Ledger042
from v3.rton.empirical.phase1_042.runtime.orchestrator_042 import _serialize_anchor_spec
from v3.rton.empirical.phase1_042.runtime.watchdog_042 import run_worker_subprocess as watchdog_042
from v3.rton.empirical.phase1_043.runtime.orchestrator_043 import (
    AnchorSpec,
    OWNED_RUNTIME_DIR,
    SyntheticApprovalContext,
    run_anchor_043,
)
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend

HORIZONS = ("2/5", "1/1", "2/1")
APPROVAL = SyntheticApprovalContext(
    approved_by="phase1_042_acceptance_benchmark",
    approved_git_head="45337adf42b6a40a453b9628059c8e3caf78fc55",
    issued_utc="2026-12-10T00:00:00Z",
    expires_utc="2026-12-11T00:00:00Z",
    evaluation_utc="2026-12-10T11:30:00Z",
)
REFERENCE = OWNED_RUNTIME_DIR.parents[1] / "phase1_042/acceptance/evidence/benchmark_report_042.json"


def build_spec(root, workload):
    fixture = {"fixture_name": f"bench042_{workload}_11v11",
               "match_id": f"synth_042_bench_{workload}_01", "allowed_roots": (root,)}
    if workload == "reachable":
        bundle = build_independent_reachable_11v11_npz(root / "fixture", **fixture)
    else:
        bundle = build_independent_dense_reachable_11v11_npz(
            root / "fixture", close_defender=workload == "dense_close", **fixture
        )
    return AnchorSpec(
        backend=SyntheticNpzIndexedBackend(bundle.index_path, allowed_roots=(root,)),
        match_id=bundle.match_id, period=1, prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030, prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25), anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=bundle.match_fingerprint_sha256,
    )


def reproduce_042(spec, root):
    # The original watchdog, old child and old ledger. Only the owned output path differs.
    start = time.monotonic()
    artifacts = root / "artifacts"
    artifacts.mkdir()
    ledger = Ledger042(journal_path=artifacts / "acknowledged_events.jsonl", allowed_horizons=HORIZONS)
    limits = RuntimeLimits()
    request = {
        "anchor_spec": _serialize_anchor_spec(spec), "horizons": list(HORIZONS),
        "limits": limits.to_dict(), "backend_mode": "optimized", "require_full_11v11": True,
        "allow_real_data": False, "repo_root": str(REPO_ROOT), "artifact_dir": str(artifacts),
        "approval_map": {}, "approval_context": asdict(APPROVAL), "selftest_fault": None,
    }
    result = watchdog_042(
        worker_request=request, ledger=ledger, limits=limits, anchor_start_monotonic=start,
        anchor_deadline_monotonic=start + 60, total_deadline_monotonic=start + 1800,
    )
    return {
        "walltime_s": time.monotonic() - start, "watchdog": result, "checkpoint": ledger.summary(),
        "stage_timings": {h: ledger.horizons_state[h]["stage_timings_s"] for h in HORIZONS},
        "horizon_complete": {h: ledger.horizons_state[h]["horizon_complete_payload"] is not None for h in HORIZONS},
    }


def run_successor(spec, root, reference):
    start = time.monotonic()
    result = run_anchor_043(spec, approval_context=APPROVAL, artifact_dir=root / "artifacts")
    elapsed = time.monotonic() - start
    per_horizon = {}
    for hz, horizon in result.get("horizons", {}).items():
        item = {"status": horizon["status"], "stage_timings_s": horizon.get("stage_timings_s")}
        if horizon["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY":
            evaluation = horizon["evaluation"]
            candidate = horizon["candidate_bundle"]
            item.update(
                retained=candidate["ledger"]["retained_count"],
                pairs=evaluation["ledger"]["matrix_parity"]["certified_pairs_checked"],
                baseline_pairs=evaluation["ledger"]["matrix_parity"]["baseline_pairs_attempted"],
                blocks=evaluation["ledger"]["matrix_parity"]["baseline_blocks_attempted"],
                tracemalloc_peak_bytes=horizon["worker_memory"]["tracemalloc_peak_bytes"],
            )
            digests = {
                "plans_digest_sha256": compute_canonical_sha256(candidate["plans"]),
                "exclusion_stream_digest_sha256": candidate["ledger"]["exclusion_stream_digest_sha256"],
                "joint_digest_sha256": compute_canonical_sha256(evaluation["certified_output"]),
                "baseline_digest_sha256": compute_canonical_sha256(evaluation["baseline_output_json"]),
            }
            item["digest_comparisons"] = {
                key: {"actual": value, "expected": reference[hz][key], "match": reference[hz][key] == value}
                for key, value in digests.items()
            }
        per_horizon[hz] = item
    return {
        "status": result["status"], "reason_codes": result["reason_codes"],
        "observed_resources": result["observed_resources"], "outer_walltime_s": elapsed,
        "checkpoint": result.get("checkpoint_ledger"), "horizons": per_horizon,
    }


def main():
    root = Path(sys.argv[1]).resolve()
    if not root.is_relative_to(OWNED_RUNTIME_DIR):
        raise ValueError("Evidence directory must be under 043 runtime")
    root.mkdir(parents=True, exist_ok=False)
    refs = json.loads(REFERENCE.read_text(encoding="utf-8"))
    workloads = sys.argv[2:] or ["reachable", "dense_far", "dense_close"]
    ok = True
    for name in workloads:
        workload = name.removeprefix("old_")
        scope = root / name
        scope.mkdir()
        spec = build_spec(scope, workload)
        if name.startswith("old_"):
            report = reproduce_042(spec, scope)
        else:
            entry = refs[workload]
            reference_key = "baseline_no_tm" if "baseline_no_tm" in entry else "optimized_components_no_tm"
            report = run_successor(spec, scope, entry[reference_key]["horizons"])
            report["reference"] = reference_key
            checks = [cmp["match"] for h in report["horizons"].values()
                      for cmp in h.get("digest_comparisons", {}).values()]
            ok &= len(checks) == 12 and all(checks) and report["outer_walltime_s"] <= 60
            ok &= report["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
        with (scope / "report.json").open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2)
        print(name, report.get("status", report.get("watchdog", {}).get("cap_reason")),
              report.get("outer_walltime_s", report.get("walltime_s")), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
