"""Timing-isolated A-only benchmark (evaluate_matched vs frozen evaluate_network + compare_production).

Does NOT import Sibling B (candidates.optimized_041), which remains BLOCKED without READY_041.json.
Generates 3-horizon (2/5, 1/1, 2/1) max64 11v11 candidate bundles once via frozen candidates_040,
then benchmarks frozen evaluators vs A's evaluate_matched in clean child subprocesses
without tracemalloc, and separately with tracemalloc to quantify overhead.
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
BENCH_DATA_DIR = EVIDENCE_DIR / "bench_a_only_data"
HORIZONS = ("2/5", "1/1", "2/1")


def _prepare_workloads() -> Dict[str, Any]:
    BENCH_DATA_DIR.mkdir(parents=True, exist_ok=True)
    b = build_independent_reachable_11v11_npz(
        BENCH_DATA_DIR,
        fixture_name="bench_a_only_11v11",
        match_id="synth_041_bench_a_only_01",
        allowed_roots=(BENCH_DATA_DIR,),
    )
    be = SyntheticNpzIndexedBackend(b.index_path, allowed_roots=(BENCH_DATA_DIR,))
    br = build_npz_prefix_handoff(
        be,
        match_id=b.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        context_decl=ContextDeclaration(),
        expected_match_fingerprint_sha256=b.match_fingerprint_sha256,
    )
    prefix = unfreeze_to_json_dict(br["prefix_handoff"])

    workloads: Dict[str, Any] = {}
    for hz in HORIZONS:
        raw_wb = build_worlds(prefix, horizon_s=hz)
        norm_wb = translate_world_bundle_for_provenance_039(raw_wb, prefix=prefix)["normalized_world_bundle"]
        cb = frozen_build_candidates(norm_wb, max_candidates=64)
        workloads[hz] = {
            "plans": cb["plans"],
            "worlds": norm_wb["worlds"],
            "config": norm_wb["config"],
            "candidate_counts": {
                "considered": cb["ledger"]["considered"],
                "eligible": cb["ledger"]["eligible"],
                "retained_count": cb["ledger"]["retained_count"],
                "cap_omissions": cb["ledger"]["cap_omissions"],
            },
        }
    (BENCH_DATA_DIR / "workloads.json").write_text(json.dumps(workloads), encoding="utf-8")
    return {hz: workloads[hz]["candidate_counts"] for hz in HORIZONS}


def _run_eval_worker(mode: str, *, use_tracemalloc: bool) -> Dict[str, Any]:
    workloads = json.loads((BENCH_DATA_DIR / "workloads.json").read_text(encoding="utf-8"))
    if use_tracemalloc:
        tracemalloc.start()

    opt_eval_fn = None
    if mode == "optimized":
        from v3.rton.empirical.phase1_041.evaluation.optimized_041 import evaluate_matched

        opt_eval_fn = evaluate_matched

    t_all_0 = time.perf_counter()
    per_horizon: Dict[str, Any] = {}
    for hz in HORIZONS:
        wl = workloads[hz]
        plans = wl["plans"]
        worlds = wl["worlds"]
        config = wl["config"]

        t0 = time.perf_counter()
        if mode == "frozen":
            joint = frozen_evaluate_network(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(config))
            t_mid = time.perf_counter()
            base = compare_production(
                copy.deepcopy(plans),
                copy.deepcopy(worlds),
                copy.deepcopy(config),
                max_pair_checks=config["max_pair_checks"],
                max_block_checks=1152,
            )
            base_safe = prod_to_json_safe(base)
            t1 = time.perf_counter()
            extra = {"joint_s": t_mid - t0, "baseline_s": t1 - t_mid}
        else:
            assert opt_eval_fn is not None
            res = opt_eval_fn(
                plans,
                worlds,
                config,
                max_pair_checks=config["max_pair_checks"],
                max_block_checks=1152,
            )
            t1 = time.perf_counter()
            joint = res["joint"]
            base_safe = prod_to_json_safe(res["baseline"])
            extra = {"metrics": res["metrics"]}

        per_horizon[hz] = {
            "elapsed_s": t1 - t0,
            "plans_count": len(plans),
            "pairs_checked": joint["pairs_checked"],
            "blocks_attempted": base_safe["blocks_attempted"],
            "joint_digest_sha256": compute_canonical_sha256(joint),
            "baseline_digest_sha256": compute_canonical_sha256(base_safe),
            **extra,
        }

    total_s = time.perf_counter() - t_all_0
    mem = measure_process_memory()
    if use_tracemalloc:
        tracemalloc.stop()

    return {
        "mode": f"{mode}_{'with_tm' if use_tracemalloc else 'no_tm'}",
        "tracemalloc_enabled": use_tracemalloc,
        "total_eval_s": total_s,
        "memory": mem,
        "horizons": per_horizon,
    }


def _invoke(worker: str) -> Dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "v3.rton.empirical.phase1_041.acceptance.bench_a_only_041", "--worker", worker],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return json.loads(proc.stdout)


def run_benchmark() -> Dict[str, Any]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    counts = _prepare_workloads()
    frozen_no_tm = _invoke("frozen_no_tm")
    opt_no_tm = _invoke("optimized_no_tm")
    opt_with_tm = _invoke("optimized_with_tm")

    parity: Dict[str, Any] = {}
    all_parity = True
    for hz in HORIZONS:
        fh = frozen_no_tm["horizons"][hz]
        oh = opt_no_tm["horizons"][hz]
        j_ok = fh["joint_digest_sha256"] == oh["joint_digest_sha256"]
        b_ok = fh["baseline_digest_sha256"] == oh["baseline_digest_sha256"]
        parity[hz] = {"joint_equal": j_ok, "baseline_equal": b_ok, "equal": j_ok and b_ok}
        all_parity = all_parity and (j_ok and b_ok)

    report = {
        "schema_version": "rton.empirical.phase1_041.bench_a_only.v1",
        "note": "A-only evaluation benchmark (Sibling B candidates.optimized_041 BLOCKED without READY_041.json)",
        "candidate_counts": counts,
        "frozen_no_tracemalloc": frozen_no_tm,
        "optimized_a_no_tracemalloc": opt_no_tm,
        "optimized_a_with_tracemalloc": opt_with_tm,
        "speedup_a_vs_frozen_no_tm": round(frozen_no_tm["total_eval_s"] / opt_no_tm["total_eval_s"], 3),
        "tracemalloc_slowdown_on_a": round(opt_with_tm["total_eval_s"] / opt_no_tm["total_eval_s"], 3),
        "parity": parity,
        "all_parity_ok": all_parity,
    }
    (EVIDENCE_DIR / "bench_a_only_report_041.json").write_text(
        json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
    )
    return report


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", choices=("frozen_no_tm", "optimized_no_tm", "optimized_with_tm"), default=None)
    args = parser.parse_args(argv)
    if args.worker == "frozen_no_tm":
        print(json.dumps(_run_eval_worker("frozen", use_tracemalloc=False)))
        return 0
    if args.worker == "optimized_no_tm":
        print(json.dumps(_run_eval_worker("optimized", use_tracemalloc=False)))
        return 0
    if args.worker == "optimized_with_tm":
        print(json.dumps(_run_eval_worker("optimized", use_tracemalloc=True)))
        return 0
    rep = run_benchmark()
    print(
        json.dumps(
            {
                "frozen_no_tm_s": rep["frozen_no_tracemalloc"]["total_eval_s"],
                "optimized_a_no_tm_s": rep["optimized_a_no_tracemalloc"]["total_eval_s"],
                "optimized_a_with_tm_s": rep["optimized_a_with_tracemalloc"]["total_eval_s"],
                "speedup_a_vs_frozen_no_tm": rep["speedup_a_vs_frozen_no_tm"],
                "tracemalloc_slowdown_on_a": rep["tracemalloc_slowdown_on_a"],
                "all_parity_ok": rep["all_parity_ok"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
