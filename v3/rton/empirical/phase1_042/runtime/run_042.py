"""One-command synthetic-only CLI entrypoint: python -B -m v3.rton.empirical.phase1_041.runtime.run_042."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from v3.rton.empirical.eligibility.backend import BlockedRealDataAdapter
from v3.rton.empirical.eligibility.ledger import ContextDeclaration
from v3.rton.empirical.phase1_042.runtime.fixtures_042 import (
    build_empty_candidate_11v11_npz_fixture,
    build_joint_vs_relaxed_witness_11v11_npz_fixture,
    build_reachable_11v11_npz_fixture,
)
from v3.rton.empirical.phase1_042.runtime.orchestrator_042 import (
    AnchorSpec,
    PILOT_DEFAULT_HORIZONS,
    SyntheticApprovalContext,
    run_anchor_042,
    run_pilot_042,
)
from v3.rton.empirical.phase1_041.runtime.policy_041 import (
    REPO_ROOT,
    RuntimeLimits,
)
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend


OWNED_RUNTIME_DIR = Path(__file__).resolve().parent

def _read_git_head(repo_root: Path) -> str:
    res = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _resolve_fresh_output_dir(raw_output_dir: Optional[str]) -> Path:
    if raw_output_dir:
        out = Path(raw_output_dir).resolve()
        try:
            out.relative_to(OWNED_RUNTIME_DIR)
        except ValueError as exc:
            raise ValueError(f"--output-dir {str(out)!r} must reside inside {str(OWNED_RUNTIME_DIR)!r}") from exc
        if out.exists() and any(out.iterdir()):
            raise FileExistsError(
                f"Refusing to overwrite non-empty output directory {str(out)!r}; supply a fresh path."
            )
        out.mkdir(parents=True, exist_ok=True)
        return out

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = OWNED_RUNTIME_DIR / "evidence_041" / f"cli_{stamp}_{os.getpid()}"
    idx = 0
    candidate = base
    while candidate.exists():
        idx += 1
        candidate = OWNED_RUNTIME_DIR / "evidence_041" / f"cli_{stamp}_{os.getpid()}_{idx}"
    candidate.mkdir(parents=True, exist_ok=False)
    return candidate


def _format_markdown(report: Dict[str, Any]) -> str:
    lines: List[str] = [
        "# TEMPO V3 Phase 1 (042) Synthetic Runtime Report",
        "",
        f"- **Git HEAD:** `{report['git_head']}`",
        f"- **Backend Mode:** `{report['backend_mode']}`",
        f"- **Scenario:** `{report['scenario']}`",
        f"- **Real-Data Status:** `BLOCKED_EVALUATION`",
        f"- **Pilot Status:** `{report['pilot_status']}`",
        "",
        "## Resource Policy & Ceilings",
        "",
        f"- Enforced memory metric: `{report['resource_policy']['memory_enforcement']['enforced_metric']}`",
        f"- Limitations: `{report['resource_policy']['memory_enforcement']['limitations']}`",
        "",
        "## Results",
        "",
    ]
    for r in report["anchor_runs"]:
        obs = r.get("observed_resources") or {}
        lines.append(
            f"- `{r.get('anchor_key')}`: status=`{r.get('status')}`, "
            f"walltime=`{obs.get('anchor_walltime_s', 0.0):.4f}s`, "
            f"job_peak_mem=`{obs.get('job_peak_memory_bytes')}`, "
            f"ws_peak=`{obs.get('worker_peak_working_set_bytes')}`, "
            f"active_procs_exit=`{obs.get('job_active_processes_at_exit')}`"
        )
        for hz, hres in (r.get("horizons") or {}).items():
            lines.append(
                f"  - H=`{hz}`: status=`{hres.get('status')}`, "
                f"plan_universe=`{hres.get('plan_universe_state')}`, "
                f"eval_state=`{hres.get('evaluation_state')}`"
            )
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -B -m v3.rton.empirical.phase1_041.runtime.run_042",
        description="TEMPO V3 Phase 1 (042) synthetic-only runtime composition CLI.",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Fresh output directory strictly inside v3/rton/empirical/phase1_042/runtime/",
    )
    parser.add_argument(
        "--mode",
        choices=("optimized", "legacy_r10c", "mock"),
        default="optimized",
        help="Evaluation/candidate backend mode (default: optimized; requires sibling READY_041.json).",
    )
    parser.add_argument(
        "--scenario",
        choices=("all", "reachable", "witness", "empty", "real_blocked"),
        default="all",
        help="Synthetic scenario set to execute.",
    )
    parser.add_argument(
        "--horizons",
        nargs="+",
        default=list(PILOT_DEFAULT_HORIZONS),
        help="1 to 3 rational horizons from {2/5, 1/1, 2/1}.",
    )
    parser.add_argument("--diagnostic-tracemalloc", action="store_true")
    parser.add_argument("--max-candidates", type=int, default=64)
    parser.add_argument("--per-anchor-walltime-s", type=float, default=60.0)
    parser.add_argument("--total-walltime-s", type=float, default=1800.0)
    parser.add_argument("--memory-cap-bytes", type=int, default=2 * 1024 * 1024 * 1024)
    parser.add_argument("--selftest-fault", default=None, help="JSON fault spec (selftest/mock/legacy only).")
    args = parser.parse_args(list(argv) if argv is not None else None)

    out_dir = _resolve_fresh_output_dir(args.output_dir)
    fix_dir = out_dir / "_fixtures"
    fix_dir.mkdir(parents=True, exist_ok=True)
    roots = (OWNED_RUNTIME_DIR,)

    limits = RuntimeLimits(
        per_anchor_walltime_cap_s=args.per_anchor_walltime_s,
        total_walltime_cap_s=args.total_walltime_s,
        peak_memory_cap_bytes=args.memory_cap_bytes,
        max_candidates=args.max_candidates,
    )
    fault = json.loads(args.selftest_fault) if args.selftest_fault else None
    git_head = _read_git_head(REPO_ROOT)

    approval_ctx = SyntheticApprovalContext(
        approved_by="phase1_041_runtime_cli",
        approved_git_head=git_head,
        issued_utc="2026-12-10T00:00:00Z",
        expires_utc="2026-12-11T00:00:00Z",
        evaluation_utc="2026-12-10T10:00:00Z",
        assumption_conditional=True,
    )

    specs: List[AnchorSpec] = []
    if args.scenario in ("all", "reachable"):
        rb = build_reachable_11v11_npz_fixture(fix_dir / "reachable", allowed_roots=roots)
        specs.append(
            AnchorSpec(
                backend=SyntheticNpzIndexedBackend(rb.index_path, allowed_roots=roots),
                match_id=rb.match_id,
                period=1,
                prefix_cutoff_period=1,
                prefix_cutoff_source_frame_id=1030,
                prefix_cutoff_timestamp_s=Fraction(3, 5),
                prior_window_s=Fraction(7, 25),
                anchor_source_frame_id=1030,
                anchor_timestamp_s=Fraction(3, 5),
                context_decl=ContextDeclaration(),
                expected_match_fingerprint_sha256=rb.match_fingerprint_sha256,
            )
        )
    if args.scenario in ("all", "witness"):
        wb = build_joint_vs_relaxed_witness_11v11_npz_fixture(fix_dir / "witness", allowed_roots=roots)
        specs.append(
            AnchorSpec(
                backend=SyntheticNpzIndexedBackend(wb.index_path, allowed_roots=roots),
                match_id=wb.match_id,
                period=1,
                prefix_cutoff_period=1,
                prefix_cutoff_source_frame_id=1030,
                prefix_cutoff_timestamp_s=Fraction(3, 5),
                prior_window_s=Fraction(7, 25),
                anchor_source_frame_id=1030,
                anchor_timestamp_s=Fraction(3, 5),
                context_decl=ContextDeclaration(),
                expected_match_fingerprint_sha256=wb.match_fingerprint_sha256,
            )
        )
    if args.scenario in ("all", "empty"):
        eb = build_empty_candidate_11v11_npz_fixture(fix_dir / "empty", allowed_roots=roots)
        specs.append(
            AnchorSpec(
                backend=SyntheticNpzIndexedBackend(eb.index_path, allowed_roots=roots),
                match_id=eb.match_id,
                period=1,
                prefix_cutoff_period=1,
                prefix_cutoff_source_frame_id=1050,
                prefix_cutoff_timestamp_s=Fraction(100, 1),
                prior_window_s=Fraction(7, 25),
                anchor_source_frame_id=1050,
                anchor_timestamp_s=Fraction(100, 1),
                context_decl=ContextDeclaration(),
                expected_match_fingerprint_sha256=eb.match_fingerprint_sha256,
            )
        )

    pilot_res: Optional[Dict[str, Any]] = None
    anchor_runs: List[Dict[str, Any]] = []
    if specs:
        pilot_res = run_pilot_042(
            specs,
            horizons=tuple(args.horizons),
            approval_context=approval_ctx,
            limits=limits,
            backend_mode=args.mode,
            diagnostic_tracemalloc=args.diagnostic_tracemalloc,
            selftest_fault=fault,
        )
        anchor_runs.extend(pilot_res["anchors"])

    if args.scenario in ("all", "real_blocked"):
        blocked_res = run_anchor_042(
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
            approval_context=approval_ctx,
            limits=limits,
            backend_mode=args.mode,
        )
        anchor_runs.append(blocked_res)

    report = {
        "schema_version": "rton.empirical.phase1_042.cli_report.v1",
        "git_head": git_head,
        "backend_mode": args.mode,
        "scenario": args.scenario,
        "real_data_status": "BLOCKED_EVALUATION",
        "pilot_status": pilot_res["status"] if pilot_res is not None else "BLOCKED_ONLY",
        "observed_vs_ceilings": pilot_res["observed_vs_ceilings"] if pilot_res is not None else None,
        "resource_policy": anchor_runs[0]["resource_policy"] if anchor_runs else None,
        "anchor_runs": anchor_runs,
    }
    report_json_path = out_dir / "report_042.json"
    report_md_path = out_dir / "report_042.md"
    report_json_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    report_md_path.write_text(_format_markdown(report), encoding="utf-8")

    summary = {
        "git_head": git_head,
        "backend_mode": args.mode,
        "pilot_status": report["pilot_status"],
        "output_dir": str(out_dir),
        "report_json": str(report_json_path),
        "report_md": str(report_md_path),
        "anchor_statuses": [
            {"anchor_key": r.get("anchor_key"), "status": r.get("status")} for r in anchor_runs
        ],
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
