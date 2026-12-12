"""One-command runnable R10-C synthetic pipeline sample runner and report generator."""

from __future__ import annotations

import hashlib
import json
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Dict, List

from v3.rton.empirical.eligibility.backend import BlockedRealDataAdapter
from v3.rton.empirical.eligibility.ledger import ContextDeclaration
from v3.rton.empirical.pipeline_040.fixtures_040 import (
    OWNED_PIPELINE_DIR,
    build_empty_candidate_11v11_npz_fixture,
    build_joint_vs_relaxed_witness_11v11_npz_fixture,
    build_reachable_11v11_npz_fixture,
)
from v3.rton.empirical.pipeline_040.metrics_040 import ResourceLimits
from v3.rton.empirical.pipeline_040.pipeline_040 import (
    AnchorSpec,
    SyntheticApprovalContext,
    build_pipeline_report,
    format_markdown_report,
    run_anchor_horizon,
    run_synthetic_pilot,
)
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend

DEPENDENCY_FILES: List[str] = [
    "v3/rton/empirical/eligibility/npz_bridge_040.py",
    "v3/rton/empirical/eligibility/backend.py",
    "v3/rton/empirical/eligibility/ledger.py",
    "v3/rton/empirical/eligibility/rationals.py",
    "v3/rton/empirical/eligibility/reader.py",
    "v3/rton/empirical/eligibility/schemas.py",
    "v3/rton/empirical/eligibility/fixtures.py",
    "v3/rton/empirical/storage/backend.py",
    "v3/rton/empirical/storage/errors.py",
    "v3/rton/empirical/storage/fixtures.py",
    "v3/rton/empirical/storage/io_tracker.py",
    "v3/rton/empirical/storage/npy_slice.py",
    "v3/rton/empirical/storage/zip_stored.py",
    "v3/rton/empirical/scenarios/trajectories_039.py",
    "v3/rton/empirical/scenarios/candidates_039.py",
    "v3/rton/empirical/scenarios/candidates_040.py",
    "v3/rton/empirical/acceptance/provenance_039.py",
    "v3/rton/kinematics/quality.py",
    "v3/rton/quality_gate/adapter.py",
    "v3/rton/physics/primitives.py",
    "v3/rton/physics/exact_v1_1.py",
    "v3/rton/physics/certified_v1_1.py",
    "v3/rton/engine/sequence.py",
    "v3/rton/engine/contract_v1_1.py",
    "v3/rton/engine/network_v1_1.py",
    "v3/rton/integration/certified_v1_1.py",
    "v3/rton/baselines/comparator.py",
    "v3/rton/baselines/production_adapter.py",
]


def compute_dependency_hashes(repo_root: Path) -> Dict[str, str]:
    return {
        rel: hashlib.sha256((repo_root / rel).read_bytes()).hexdigest()
        for rel in DEPENDENCY_FILES
    }


def _read_git_head(repo_root: Path) -> str:
    res = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def main() -> int:
    repo_root = OWNED_PIPELINE_DIR.parents[3]
    git_head = _read_git_head(repo_root)
    dep_hashes = compute_dependency_hashes(repo_root)

    fixture_root = OWNED_PIPELINE_DIR / "_sample_fixtures"
    evidence_dir = OWNED_PIPELINE_DIR / "evidence_040"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    roots = (OWNED_PIPELINE_DIR,)

    reach_b = build_reachable_11v11_npz_fixture(fixture_root / "reachable", allowed_roots=roots)
    wit_b = build_joint_vs_relaxed_witness_11v11_npz_fixture(fixture_root / "witness", allowed_roots=roots)
    empty_b = build_empty_candidate_11v11_npz_fixture(fixture_root / "empty", allowed_roots=roots)

    approval_ctx = SyntheticApprovalContext(
        approved_by="r10c_synthetic_sample_runner",
        approved_git_head=git_head,
        issued_utc="2026-12-10T00:00:00Z",
        expires_utc="2026-12-11T00:00:00Z",
        evaluation_utc="2026-12-10T10:00:00Z",
        assumption_conditional=True,
    )

    reach_spec = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(reach_b.index_path, allowed_roots=roots),
        match_id=reach_b.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,  # k=15 -> t=15/25=3/5
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        context_decl=ContextDeclaration(),
        expected_match_fingerprint_sha256=reach_b.match_fingerprint_sha256,
    )

    wit_spec = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(wit_b.index_path, allowed_roots=roots),
        match_id=wit_b.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        context_decl=ContextDeclaration(),
        expected_match_fingerprint_sha256=wit_b.match_fingerprint_sha256,
    )

    empty_spec = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(empty_b.index_path, allowed_roots=roots),
        match_id=empty_b.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1050,  # k=25 -> t=100/1
        prefix_cutoff_timestamp_s=Fraction(100, 1),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1050,
        anchor_timestamp_s=Fraction(100, 1),
        context_decl=ContextDeclaration(),
        expected_match_fingerprint_sha256=empty_b.match_fingerprint_sha256,
    )

    pilot_res = run_synthetic_pilot(
        [reach_spec],
        horizons=("2/5", "1/1", "2/1"),
        approval_context=approval_ctx,
        limits=ResourceLimits(),
    )

    wit_run = run_anchor_horizon(
        wit_spec,
        horizon_s="1/1",
        approval_context=approval_ctx,
        limits=ResourceLimits(),
    )
    empty_run = run_anchor_horizon(
        empty_spec,
        horizon_s="1/1",
        approval_context=approval_ctx,
        limits=ResourceLimits(),
    )
    real_blocked_run = run_anchor_horizon(
        AnchorSpec(
            backend=BlockedRealDataAdapter(),
            match_id="DFL-MAT-J03WMX",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=100,
            prefix_cutoff_timestamp_s=Fraction(4, 1),
            prior_window_s=Fraction(7, 25),
        ),
        horizon_s="1/1",
        approval_context=approval_ctx,
        limits=ResourceLimits(),
    )

    combined = dict(pilot_res)
    combined["runs"] = [*pilot_res["runs"], wit_run, empty_run, real_blocked_run]

    report = build_pipeline_report(combined, git_head=git_head, dependency_hashes=dep_hashes)
    md_text = format_markdown_report(report)

    json_path = evidence_dir / "sample_pipeline_report.json"
    md_path = evidence_dir / "sample_pipeline_report.md"
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    md_path.write_text(md_text, encoding="utf-8")

    summary = {
        "git_head": git_head,
        "pilot_status": pilot_res["status"],
        "report_digest_sha256": report["report_digest_sha256"],
        "run_statuses": [
            {
                "anchor_key": r["anchor_key"],
                "horizon_s": r["horizon_s"],
                "status": r["status"],
                "retained": (r.get("candidate_counts") or {}).get("retained_count"),
                "joint_vs_relaxed_diffs": len(r.get("joint_vs_relaxed_diff_plan_ids") or []),
            }
            for r in report["runs"]
        ],
        "report_json": str(json_path),
        "report_md": str(md_path),
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
