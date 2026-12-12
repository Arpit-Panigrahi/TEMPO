"""Timing-isolated uninstrumented 3-horizon benchmark for Phase 1 (042) acceptance.

Runs each measurement in a fresh child subprocess (uninstrumented, tracemalloc OFF by default):
1. Representative reachable 11v11 (1 / 64 / 64 retained; 1161 pairs/method, 2160 blocks):
   - Prior frozen baseline (R10-C/frozen modules, no tracemalloc)
   - Prior optimized components (041 A+B, no tracemalloc)
   - Integrated R12-A runtime (run_anchor_042, default tracemalloc OFF)
2. Dense reachable 11v11 (40 / 64 / 64 retained; 1512 pairs/method):
   - Prior frozen baseline (no tracemalloc)
   - Integrated R12-A runtime (run_anchor_042, default tracemalloc OFF)

Verifies exact 12/12 digest parity (plans, exclusion_stream, joint, baseline) across all horizons
and both workloads, using identical inputs and a single 60s clock per integrated anchor run.
"""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
import time
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List

from v3.rton.baselines.production_adapter import compare_production, to_json_safe as prod_to_json_safe
from v3.rton.empirical.acceptance.provenance_039 import compute_canonical_sha256
from v3.rton.empirical.eligibility.ledger import ContextDeclaration, unfreeze_to_json_dict
from v3.rton.empirical.eligibility.npz_bridge_040 import build_npz_prefix_handoff
from v3.rton.empirical.phase1_042.acceptance.fixtures_042 import (
    build_independent_dense_reachable_11v11_npz,
    build_independent_reachable_11v11_npz,
)
from v3.rton.empirical.pipeline_040.metrics_040 import measure_process_memory
from v3.rton.empirical.pipeline_040.translation_040 import translate_world_bundle_for_provenance_039
from v3.rton.empirical.scenarios.candidates_040 import build_candidates as frozen_build_candidates
from v3.rton.empirical.scenarios.trajectories_039 import build_worlds
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend
from v3.rton.integration.certified_v1_1 import evaluate_network as frozen_evaluate_network

ACCEPTANCE_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = ACCEPTANCE_DIR / "evidence"
BENCH_FIXTURE_DIR = EVIDENCE_DIR / "bench_fixture_042"
EXPECTED_GIT_HEAD = "45337adf42b6a40a453b9628059c8e3caf78fc55"
HORIZONS = ("2/5", "1/1", "2/1")


def _prepare_fixtures() -> Dict[str, Any]:
    BENCH_FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    rep = build_independent_reachable_11v11_npz(
        BENCH_FIXTURE_DIR / "reachable",
        fixture_name="bench042_reachable_11v11",
        match_id="synth_042_bench_reachable_01",
        allowed_roots=(BENCH_FIXTURE_DIR,),
    )
    den_far = build_independent_dense_reachable_11v11_npz(
        BENCH_FIXTURE_DIR / "dense_far",
        fixture_name="bench042_dense_far_11v11",
        match_id="synth_042_bench_dense_far_01",
        close_defender=False,
        allowed_roots=(BENCH_FIXTURE_DIR,),
    )
    den_close = build_independent_dense_reachable_11v11_npz(
        BENCH_FIXTURE_DIR / "dense_close",
        fixture_name="bench042_dense_close_11v11",
        match_id="synth_042_bench_dense_close_01",
        close_defender=True,
        allowed_roots=(BENCH_FIXTURE_DIR,),
    )
    meta = {
        "reachable": {
            "index_path": str(rep.index_path),
            "match_id": rep.match_id,
            "match_fingerprint_sha256": rep.match_fingerprint_sha256,
        },
        "dense_far": {
            "index_path": str(den_far.index_path),
            "match_id": den_far.match_id,
            "match_fingerprint_sha256": den_far.match_fingerprint_sha256,
        },
        "dense_close": {
            "index_path": str(den_close.index_path),
            "match_id": den_close.match_id,
            "match_fingerprint_sha256": den_close.match_fingerprint_sha256,
        },
    }
    (BENCH_FIXTURE_DIR / "fixture_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def _run_component_worker(workload: str, mode: str) -> Dict[str, Any]:
    meta = json.loads((BENCH_FIXTURE_DIR / "fixture_meta.json").read_text(encoding="utf-8"))[workload]
    if mode == "baseline":
        cand_fn = frozen_build_candidates
        eval_mode = "frozen"
    else:
        from v3.rton.empirical.phase1_041.candidates.optimized_041 import build_candidates as opt_cand_fn
        from v3.rton.empirical.phase1_041.evaluation.optimized_041 import evaluate_matched

        cand_fn = opt_cand_fn
        eval_mode = "optimized"

    t_total_0 = time.perf_counter()
    be = SyntheticNpzIndexedBackend(Path(meta["index_path"]), allowed_roots=(BENCH_FIXTURE_DIR,))
    t_io_0 = time.perf_counter()
    br = build_npz_prefix_handoff(
        be,
        match_id=meta["match_id"],
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        context_decl=ContextDeclaration(),
        expected_match_fingerprint_sha256=meta["match_fingerprint_sha256"],
    )
    prefix = unfreeze_to_json_dict(br["prefix_handoff"])
    io_s = time.perf_counter() - t_io_0

    per_horizon: Dict[str, Any] = {}
    for hz in HORIZONS:
        t_w0 = time.perf_counter()
        raw_wb = build_worlds(prefix, horizon_s=hz)
        norm_wb = translate_world_bundle_for_provenance_039(raw_wb, prefix=prefix)["normalized_world_bundle"]
        worlds_s = time.perf_counter() - t_w0

        t_c0 = time.perf_counter()
        cb = cand_fn(norm_wb, max_candidates=64)
        cands_s = time.perf_counter() - t_c0

        plans = copy.deepcopy(cb["plans"])
        worlds = copy.deepcopy(norm_wb["worlds"])
        config = copy.deepcopy(norm_wb["config"])

        t_e0 = time.perf_counter()
        if eval_mode == "frozen":
            joint = frozen_evaluate_network(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(config))
            base = compare_production(
                copy.deepcopy(plans),
                copy.deepcopy(worlds),
                copy.deepcopy(config),
                max_pair_checks=config["max_pair_checks"],
                max_block_checks=1152,
            )
            base_safe = prod_to_json_safe(base)
        else:
            res = evaluate_matched(
                plans,
                worlds,
                config,
                max_pair_checks=config["max_pair_checks"],
                max_block_checks=1152,
            )
            joint = res["joint"]
            base_safe = prod_to_json_safe(res["baseline"])
        eval_s = time.perf_counter() - t_e0

        per_horizon[hz] = {
            "considered": cb["ledger"]["considered"],
            "eligible": cb["ledger"]["eligible"],
            "retained_count": cb["ledger"]["retained_count"],
            "cap_omissions": cb["ledger"]["cap_omissions"],
            "pairs_checked": joint["pairs_checked"],
            "blocks_attempted": base_safe["blocks_attempted"],
            "worlds_and_translation_s": worlds_s,
            "candidates_s": cands_s,
            "evaluation_s": eval_s,
            "horizon_total_s": worlds_s + cands_s + eval_s,
            "plans_digest_sha256": compute_canonical_sha256(cb["plans"]),
            "exclusion_stream_digest_sha256": cb["ledger"]["exclusion_stream_digest_sha256"],
            "joint_digest_sha256": compute_canonical_sha256(joint),
            "baseline_digest_sha256": compute_canonical_sha256(base_safe),
        }

    total_s = time.perf_counter() - t_total_0
    mem = measure_process_memory()
    return {
        "workload": workload,
        "mode": f"{mode}_no_tm",
        "tracemalloc_enabled": False,
        "io_and_prefix_s": io_s,
        "total_walltime_s": total_s,
        "meets_60s": total_s <= 60.0,
        "memory": mem,
        "horizons": per_horizon,
    }


def _run_integrated_worker(workload: str) -> Dict[str, Any]:
    from v3.rton.empirical.phase1_042.runtime.orchestrator_042 import (
        AnchorSpec,
        SyntheticApprovalContext,
        run_anchor_042,
    )
    from v3.rton.empirical.phase1_041.runtime.policy_041 import RuntimeLimits

    meta = json.loads((BENCH_FIXTURE_DIR / "fixture_meta.json").read_text(encoding="utf-8"))[workload]
    be = SyntheticNpzIndexedBackend(Path(meta["index_path"]), allowed_roots=(BENCH_FIXTURE_DIR,))
    spec = AnchorSpec(
        backend=be,
        match_id=meta["match_id"],
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=meta["match_fingerprint_sha256"],
    )
    ctx = SyntheticApprovalContext(
        approved_by="phase1_042_acceptance_benchmark",
        approved_git_head=EXPECTED_GIT_HEAD,
        issued_utc="2026-12-10T00:00:00Z",
        expires_utc="2026-12-11T00:00:00Z",
        evaluation_utc="2026-12-10T11:30:00Z",
        assumption_conditional=True,
    )
    t0 = time.perf_counter()
    res = run_anchor_042(
        spec,
        horizons=HORIZONS,
        approval_context=ctx,
        limits=RuntimeLimits(),
        backend_mode="optimized",
        keep_artifacts=False,
    )
    wall_s = time.perf_counter() - t0
    mem = measure_process_memory()

    per_horizon: Dict[str, Any] = {}
    for hz in HORIZONS:
        hres = res["horizons"][hz]
        if hres["status"] != "EVALUATED_SYNTHETIC_SCENARIO_ONLY":
            ev_part = (hres.get("evaluation") or {}).get("ledger", {}).get("matrix_parity", {})
            cl = hres.get("candidate_ledger") or {}
            per_horizon[hz] = {
                "status": hres["status"],
                "evaluation_state": hres.get("evaluation_state"),
                "considered": cl.get("considered"),
                "eligible": cl.get("eligible"),
                "retained_count": cl.get("retained_count"),
                "pairs_checked": ev_part.get("certified_pairs_checked"),
                "blocks_attempted": ev_part.get("baseline_blocks_attempted"),
                "stage_timings_s": hres.get("stage_timings_s"),
                "tracemalloc_peak_bytes": None,
            }
            continue
        cb = hres["candidate_bundle"]
        ev = hres["evaluation"]
        per_horizon[hz] = {
            "status": hres["status"],
            "considered": cb["ledger"]["considered"],
            "eligible": cb["ledger"]["eligible"],
            "retained_count": cb["ledger"]["retained_count"],
            "cap_omissions": cb["ledger"]["cap_omissions"],
            "pairs_checked": ev["ledger"]["matrix_parity"]["certified_pairs_checked"],
            "blocks_attempted": ev["ledger"]["matrix_parity"]["baseline_blocks_attempted"],
            "stage_timings_s": hres.get("stage_timings_s"),
            "tracemalloc_peak_bytes": hres["worker_memory"]["tracemalloc_peak_bytes"],
            "plans_digest_sha256": compute_canonical_sha256(cb["plans"]),
            "exclusion_stream_digest_sha256": cb["ledger"]["exclusion_stream_digest_sha256"],
            "joint_digest_sha256": compute_canonical_sha256(ev["certified_output"]),
            "baseline_digest_sha256": compute_canonical_sha256(ev["baseline_output_json"]),
        }

    return {
        "workload": workload,
        "mode": "integrated_run_anchor_042_default",
        "status": res["status"],
        "admitted": res["admitted"],
        "incomplete": res["incomplete"],
        "outer_walltime_s": wall_s,
        "observed_resources": res["observed_resources"],
        "meets_60s": res["observed_resources"]["anchor_walltime_s"] <= 60.0 and wall_s <= 60.0,
        "parent_memory": mem,
        "horizons": per_horizon,
    }


def _invoke_subprocess(workload: str, worker_arg: str) -> Dict[str, Any]:
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "v3.rton.empirical.phase1_042.acceptance.benchmark_042",
            "--workload",
            workload,
            "--worker",
            worker_arg,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return json.loads(proc.stdout)


def _compare_digests(refs: List[Dict[str, Any]]) -> Dict[str, Any]:
    parity_checks: Dict[str, Any] = {}
    all_ok = True
    for hz in HORIZONS:
        if any("plans_digest_sha256" not in r["horizons"][hz] for r in refs):
            parity_checks[hz] = {"all_equal": False, "incomplete": True}
            all_ok = False
            continue
        p_ok = len({r["horizons"][hz]["plans_digest_sha256"] for r in refs}) == 1
        e_ok = len({r["horizons"][hz]["exclusion_stream_digest_sha256"] for r in refs}) == 1
        j_ok = len({r["horizons"][hz]["joint_digest_sha256"] for r in refs}) == 1
        bs_ok = len({r["horizons"][hz]["baseline_digest_sha256"] for r in refs}) == 1
        h_ok = p_ok and e_ok and j_ok and bs_ok
        all_ok = all_ok and h_ok
        parity_checks[hz] = {
            "plans_equal": p_ok,
            "exclusion_stream_equal": e_ok,
            "joint_equal": j_ok,
            "baseline_equal": bs_ok,
            "all_equal": h_ok,
        }
    return {"per_horizon": parity_checks, "all_equal": all_ok}


def run_all_benchmarks() -> Dict[str, Any]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    meta = _prepare_fixtures()

    rep_base = _invoke_subprocess("reachable", "baseline_no_tm")
    rep_opt = _invoke_subprocess("reachable", "optimized_no_tm")
    rep_int = _invoke_subprocess("reachable", "integrated_042")

    df_base = _invoke_subprocess("dense_far", "baseline_no_tm")
    df_opt = _invoke_subprocess("dense_far", "optimized_no_tm")
    df_int = _invoke_subprocess("dense_far", "integrated_042")

    dc_opt = _invoke_subprocess("dense_close", "optimized_no_tm")
    dc_int = _invoke_subprocess("dense_close", "integrated_042")

    rep_parity = _compare_digests([rep_base, rep_opt, rep_int])
    df_parity = _compare_digests([df_base, df_opt, df_int])

    report = {
        "schema_version": "rton.empirical.phase1_042.benchmark.v1",
        "fixtures": meta,
        "horizons": list(HORIZONS),
        "reachable": {
            "retained": [rep_int["horizons"][hz]["retained_count"] for hz in HORIZONS],
            "total_pairs_per_method": sum(rep_int["horizons"][hz]["pairs_checked"] for hz in HORIZONS),
            "total_blocks_baseline": sum(rep_int["horizons"][hz]["blocks_attempted"] for hz in HORIZONS),
            "baseline_no_tm": rep_base,
            "optimized_components_no_tm": rep_opt,
            "integrated_run_anchor_042": rep_int,
            "parity": rep_parity,
            "speedup_integrated_vs_baseline": round(rep_base["total_walltime_s"] / rep_int["outer_walltime_s"], 3),
            "speedup_components_vs_baseline": round(rep_base["total_walltime_s"] / rep_opt["total_walltime_s"], 3),
        },
        "dense_far": {
            "structural_max_note": (
                "At H=2/5 (2/5 s), 1/20 s grid has n=8 ticks and min_dwell=1/5 s (4 ticks). "
                "1-pass requires 8-i>=4 -> i in {1,2,3,4} across 10 teammates = max 40 schedules; "
                "2-pass requires i>=1, j>=i+4>=5, k>=j+1>=6 > 4 (0 possible). Thus 40 is the true structural maximum."
            ),
            "retained": [df_int["horizons"][hz].get("retained_count") for hz in HORIZONS],
            "eligible": [df_int["horizons"][hz].get("eligible") for hz in HORIZONS],
            "total_pairs_per_method": sum(df_int["horizons"][hz].get("pairs_checked") or 0 for hz in HORIZONS),
            "total_blocks_baseline": sum(df_int["horizons"][hz].get("blocks_attempted") or 0 for hz in HORIZONS),
            "baseline_no_tm": df_base,
            "optimized_components_no_tm": df_opt,
            "integrated_run_anchor_042": df_int,
            "parity": df_parity,
            "speedup_integrated_vs_baseline": round(df_base["total_walltime_s"] / df_int["outer_walltime_s"], 3),
        },
        "dense_close": {
            "note": "Identical dense 40/64/64 geometry with close defender away_01 at (20.55, 20.50); tests 60s headroom under R12-A per-event deepcopy+fsync+ack checkpointing.",
            "optimized_components_no_tm": dc_opt,
            "integrated_run_anchor_042": dc_int,
            "checkpoint_overhead_s": round(dc_int["outer_walltime_s"] - dc_opt["total_walltime_s"], 3),
        },
        "all_parity_ok": rep_parity["all_equal"] and df_parity["all_equal"],
        "reachable_and_dense_far_meet_60s": rep_int["meets_60s"] and df_int["meets_60s"],
        "dense_close_meets_60s": dc_int["meets_60s"],
    }
    out_path = EVIDENCE_DIR / "benchmark_report_042.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    return report


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 1 (042) timing-isolated uninstrumented benchmark")
    parser.add_argument("--workload", choices=("reachable", "dense_far", "dense_close"), default="reachable")
    parser.add_argument(
        "--worker",
        choices=("baseline_no_tm", "optimized_no_tm", "integrated_042"),
        default=None,
    )
    args = parser.parse_args(argv)
    if args.worker == "baseline_no_tm":
        print(json.dumps(_run_component_worker(args.workload, "baseline")))
        return 0
    if args.worker == "optimized_no_tm":
        print(json.dumps(_run_component_worker(args.workload, "optimized")))
        return 0
    if args.worker == "integrated_042":
        print(json.dumps(_run_integrated_worker(args.workload)))
        return 0

    rep = run_all_benchmarks()
    summary = {
        "reachable_baseline_s": rep["reachable"]["baseline_no_tm"]["total_walltime_s"],
        "reachable_opt_components_s": rep["reachable"]["optimized_components_no_tm"]["total_walltime_s"],
        "reachable_integrated_042_s": rep["reachable"]["integrated_run_anchor_042"]["outer_walltime_s"],
        "reachable_job_peak_bytes": rep["reachable"]["integrated_run_anchor_042"]["observed_resources"]["job_peak_memory_bytes"],
        "reachable_speedup": rep["reachable"]["speedup_integrated_vs_baseline"],
        "dense_far_retained": rep["dense_far"]["retained"],
        "dense_far_pairs": rep["dense_far"]["total_pairs_per_method"],
        "dense_far_blocks": rep["dense_far"]["total_blocks_baseline"],
        "dense_far_baseline_s": rep["dense_far"]["baseline_no_tm"]["total_walltime_s"],
        "dense_far_opt_components_s": rep["dense_far"]["optimized_components_no_tm"]["total_walltime_s"],
        "dense_far_integrated_042_s": rep["dense_far"]["integrated_run_anchor_042"]["outer_walltime_s"],
        "dense_far_job_peak_bytes": rep["dense_far"]["integrated_run_anchor_042"]["observed_resources"]["job_peak_memory_bytes"],
        "dense_far_speedup": rep["dense_far"]["speedup_integrated_vs_baseline"],
        "dense_close_opt_components_s": rep["dense_close"]["optimized_components_no_tm"]["total_walltime_s"],
        "dense_close_integrated_042_s": rep["dense_close"]["integrated_run_anchor_042"]["outer_walltime_s"],
        "dense_close_status": rep["dense_close"]["integrated_run_anchor_042"]["status"],
        "all_parity_ok": rep["all_parity_ok"],
        "reachable_and_dense_far_meet_60s": rep["reachable_and_dense_far_meet_60s"],
        "dense_close_meets_60s": rep["dense_close_meets_60s"],
    }
    print(json.dumps(summary, indent=2))
    return 0 if (rep["all_parity_ok"] and rep["reachable_and_dense_far_meet_60s"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
