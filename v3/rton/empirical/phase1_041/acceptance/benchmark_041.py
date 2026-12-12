"""Timing-isolated full reachable 11v11 benchmark for TEMPO V3 Phase 1 (041) acceptance.

Runs each measurement in a fresh child subprocess:
1. Baseline (R10-C/frozen modules) WITHOUT tracemalloc
2. Optimized components (A + B) WITHOUT tracemalloc
3. Optimized components (A + B) WITH tracemalloc (to quantify tracemalloc overhead & heap)
4. Integrated supervised session (C: run_anchor_041 across H=2/5, 1/1, 2/1, max64, 9 worlds)

Verifies exact digest parity across baseline, optimized components, and integrated run_anchor_041.
"""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
import time
import tracemalloc
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List

from v3.rton.baselines.production_adapter import compare_production, to_json_safe as prod_to_json_safe
from v3.rton.empirical.acceptance.provenance_039 import compute_canonical_sha256
from v3.rton.empirical.eligibility.ledger import ContextDeclaration, unfreeze_to_json_dict
from v3.rton.empirical.eligibility.npz_bridge_040 import build_npz_prefix_handoff
from v3.rton.empirical.phase1_041.acceptance.fixtures_041 import build_independent_reachable_11v11_npz
from v3.rton.empirical.pipeline_040.metrics_040 import measure_process_memory
from v3.rton.empirical.pipeline_040.translation_040 import translate_world_bundle_for_provenance_039
from v3.rton.empirical.scenarios.candidates_040 import build_candidates as frozen_build_candidates
from v3.rton.empirical.scenarios.trajectories_039 import build_worlds
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend
from v3.rton.integration.certified_v1_1 import evaluate_network as frozen_evaluate_network

ACCEPTANCE_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = ACCEPTANCE_DIR / "evidence"
BENCH_FIXTURE_DIR = EVIDENCE_DIR / "bench_fixture"
EXPECTED_GIT_HEAD = "45337adf42b6a40a453b9628059c8e3caf78fc55"
HORIZONS = ("2/5", "1/1", "2/1")


def _prepare_fixture() -> Dict[str, Any]:
    BENCH_FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    b = build_independent_reachable_11v11_npz(
        BENCH_FIXTURE_DIR,
        fixture_name="bench_reachable_11v11",
        match_id="synth_041_bench_reachable_01",
        allowed_roots=(BENCH_FIXTURE_DIR,),
    )
    meta = {
        "index_path": str(b.index_path),
        "match_id": b.match_id,
        "match_fingerprint_sha256": b.match_fingerprint_sha256,
    }
    (BENCH_FIXTURE_DIR / "fixture_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def _run_component_worker(mode: str, *, use_tracemalloc: bool) -> Dict[str, Any]:
    meta = json.loads((BENCH_FIXTURE_DIR / "fixture_meta.json").read_text(encoding="utf-8"))
    if use_tracemalloc:
        tracemalloc.start()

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
    if use_tracemalloc:
        tracemalloc.stop()

    return {
        "mode": f"{mode}_{'with_tm' if use_tracemalloc else 'no_tm'}",
        "tracemalloc_enabled": use_tracemalloc,
        "io_and_prefix_s": io_s,
        "total_walltime_s": total_s,
        "meets_60s": total_s <= 60.0,
        "memory": mem,
        "horizons": per_horizon,
    }


def _run_integrated_worker() -> Dict[str, Any]:
    from v3.rton.empirical.phase1_041.runtime.orchestrator_041 import (
        AnchorSpec,
        SyntheticApprovalContext,
        run_anchor_041,
    )
    from v3.rton.empirical.phase1_041.runtime.policy_041 import RuntimeLimits

    meta = json.loads((BENCH_FIXTURE_DIR / "fixture_meta.json").read_text(encoding="utf-8"))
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
        approved_by="phase1_041_benchmark",
        approved_git_head=EXPECTED_GIT_HEAD,
        issued_utc="2026-12-10T00:00:00Z",
        expires_utc="2026-12-11T00:00:00Z",
        evaluation_utc="2026-12-10T11:00:00Z",
        assumption_conditional=True,
    )
    t0 = time.perf_counter()
    res = run_anchor_041(
        spec,
        horizons=HORIZONS,
        approval_context=ctx,
        limits=RuntimeLimits(),
        backend_mode="optimized",
    )
    wall_s = time.perf_counter() - t0
    mem = measure_process_memory()

    per_horizon: Dict[str, Any] = {}
    for hz in HORIZONS:
        hres = res["horizons"][hz]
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
            "plans_digest_sha256": compute_canonical_sha256(cb["plans"]),
            "exclusion_stream_digest_sha256": cb["ledger"]["exclusion_stream_digest_sha256"],
            "joint_digest_sha256": compute_canonical_sha256(ev["certified_output"]),
            "baseline_digest_sha256": compute_canonical_sha256(ev["baseline_output_json"]),
        }

    return {
        "mode": "integrated_run_anchor_041",
        "status": res["status"],
        "admitted": res["admitted"],
        "incomplete": res["incomplete"],
        "outer_walltime_s": wall_s,
        "observed_resources": res["observed_resources"],
        "meets_60s": res["observed_resources"]["anchor_walltime_s"] <= 60.0 and wall_s <= 60.0,
        "parent_memory": mem,
        "horizons": per_horizon,
    }


def _invoke_subprocess(worker_arg: str) -> Dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "v3.rton.empirical.phase1_041.acceptance.benchmark_041", "--worker", worker_arg],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return json.loads(proc.stdout)


def run_all_benchmarks() -> Dict[str, Any]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    meta = _prepare_fixture()

    base_no_tm = _invoke_subprocess("baseline_no_tm")
    opt_no_tm = _invoke_subprocess("optimized_no_tm")
    opt_with_tm = _invoke_subprocess("optimized_with_tm")
    integrated = _invoke_subprocess("integrated_run_anchor_041")

    parity_checks: Dict[str, Any] = {}
    all_parity_ok = True
    for hz in HORIZONS:
        b_h = base_no_tm["horizons"][hz]
        o_h = opt_no_tm["horizons"][hz]
        i_h = integrated["horizons"][hz]
        p_ok = b_h["plans_digest_sha256"] == o_h["plans_digest_sha256"] == i_h["plans_digest_sha256"]
        e_ok = b_h["exclusion_stream_digest_sha256"] == o_h["exclusion_stream_digest_sha256"] == i_h["exclusion_stream_digest_sha256"]
        j_ok = b_h["joint_digest_sha256"] == o_h["joint_digest_sha256"] == i_h["joint_digest_sha256"]
        bs_ok = b_h["baseline_digest_sha256"] == o_h["baseline_digest_sha256"] == i_h["baseline_digest_sha256"]
        h_ok = p_ok and e_ok and j_ok and bs_ok
        all_parity_ok = all_parity_ok and h_ok
        parity_checks[hz] = {
            "plans_equal": p_ok,
            "exclusion_stream_equal": e_ok,
            "joint_equal": j_ok,
            "baseline_equal": bs_ok,
            "all_equal": h_ok,
        }

    total_pairs_cert = sum(integrated["horizons"][hz]["pairs_checked"] for hz in HORIZONS)
    total_blocks_base = sum(integrated["horizons"][hz]["blocks_attempted"] for hz in HORIZONS)

    report = {
        "schema_version": "rton.empirical.phase1_041.benchmark.v1",
        "fixture": meta,
        "horizons": list(HORIZONS),
        "total_pairs_per_method": total_pairs_cert,
        "total_blocks_baseline": total_blocks_base,
        "baseline_no_tracemalloc": base_no_tm,
        "optimized_components_no_tracemalloc": opt_no_tm,
        "optimized_components_with_tracemalloc": opt_with_tm,
        "integrated_run_anchor_041": integrated,
        "speedups": {
            "components_no_tm_vs_baseline": round(
                base_no_tm["total_walltime_s"] / opt_no_tm["total_walltime_s"], 3
            ),
            "integrated_vs_baseline": round(
                base_no_tm["total_walltime_s"] / integrated["outer_walltime_s"], 3
            ),
            "tracemalloc_slowdown_on_optimized_components": round(
                opt_with_tm["total_walltime_s"] / opt_no_tm["total_walltime_s"], 3
            ),
        },
        "parity_checks": parity_checks,
        "all_parity_ok": all_parity_ok,
        "integrated_meets_60s": integrated["meets_60s"],
    }
    out_path = EVIDENCE_DIR / "benchmark_report_041.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    return report


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 1 (041) timing-isolated benchmark")
    parser.add_argument(
        "--worker",
        choices=("baseline_no_tm", "optimized_no_tm", "optimized_with_tm", "integrated_run_anchor_041"),
        default=None,
    )
    args = parser.parse_args(argv)
    if args.worker == "baseline_no_tm":
        print(json.dumps(_run_component_worker("baseline", use_tracemalloc=False)))
        return 0
    if args.worker == "optimized_no_tm":
        print(json.dumps(_run_component_worker("optimized", use_tracemalloc=False)))
        return 0
    if args.worker == "optimized_with_tm":
        print(json.dumps(_run_component_worker("optimized", use_tracemalloc=True)))
        return 0
    if args.worker == "integrated_run_anchor_041":
        print(json.dumps(_run_integrated_worker()))
        return 0

    rep = run_all_benchmarks()
    print(
        json.dumps(
            {
                "baseline_no_tm_s": rep["baseline_no_tracemalloc"]["total_walltime_s"],
                "optimized_no_tm_s": rep["optimized_components_no_tracemalloc"]["total_walltime_s"],
                "optimized_with_tm_s": rep["optimized_components_with_tracemalloc"]["total_walltime_s"],
                "integrated_run_anchor_041_s": rep["integrated_run_anchor_041"]["outer_walltime_s"],
                "speedups": rep["speedups"],
                "all_parity_ok": rep["all_parity_ok"],
                "integrated_meets_60s": rep["integrated_meets_60s"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
