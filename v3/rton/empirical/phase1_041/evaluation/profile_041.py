"""Standalone profiler, tracemalloc-overhead analyzer, and uninstrumented benchmark (R11 / 041).

Run with:
    python -B -m v3.rton.empirical.phase1_041.evaluation.profile_041

Keeps uninstrumented walltime benchmarking, instrumented memory profiling, and
cProfile hotspot capture strictly separated so profiler/tracemalloc hooks never
contaminate uninstrumented runtime measurements.
"""

from __future__ import annotations

import cProfile
import io
import json
import pstats
import time
import tracemalloc
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Tuple

from v3.rton.baselines.production_adapter import compare_production
from v3.rton.empirical.eligibility.ledger import ContextDeclaration, unfreeze_to_json_dict
from v3.rton.empirical.eligibility.npz_bridge_040 import build_npz_prefix_handoff
from v3.rton.empirical.phase1_041.evaluation.optimized_041 import (
    evaluate_matched,
    normalize_for_parity,
)
from v3.rton.empirical.pipeline_040.fixtures_040 import OWNED_PIPELINE_DIR
from v3.rton.empirical.pipeline_040.metrics_040 import measure_process_memory
from v3.rton.empirical.pipeline_040.translation_040 import translate_world_bundle_for_provenance_039
from v3.rton.empirical.scenarios.candidates_040 import build_candidates
from v3.rton.empirical.scenarios.trajectories_039 import build_worlds
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend
from v3.rton.integration.certified_v1_1 import evaluate_network

OWNED_EVAL_DIR = Path(__file__).resolve().parent


def _load_reachable_prefix() -> Dict[str, Any]:
    """Read existing R10-C synthetic reachable 11v11 fixture read-only."""
    idx_path = OWNED_PIPELINE_DIR / "_sample_fixtures" / "reachable" / "reachable_11v11.npz_index.json"
    backend = SyntheticNpzIndexedBackend(idx_path, allowed_roots=(OWNED_PIPELINE_DIR,))
    bridge = build_npz_prefix_handoff(
        backend,
        match_id="synth_r10c_reachable_01",
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        context_decl=ContextDeclaration(),
    )
    return unfreeze_to_json_dict(bridge["prefix_handoff"])


def _prepare_horizon(prefix: Dict[str, Any], horizon_s: str, max_candidates: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    raw_wb = build_worlds(prefix, horizon_s=horizon_s)
    norm_wb = translate_world_bundle_for_provenance_039(raw_wb, prefix=prefix)["normalized_world_bundle"]
    cand = build_candidates(norm_wb, max_candidates=max_candidates)
    return cand["plans"], norm_wb["worlds"], norm_wb["config"]


def _top_cprofile_rows(pr: cProfile.Profile, limit: int = 15) -> List[Dict[str, Any]]:
    ps = pstats.Stats(pr)
    rows: List[Tuple[float, Any, Any]] = []
    for func, stat in ps.stats.items():
        cc, nc, tt, ct, _callers = stat
        rows.append((tt, func, (cc, nc, tt, ct)))
    rows.sort(key=lambda item: item[0], reverse=True)
    out: List[Dict[str, Any]] = []
    for _tt, (filename, lineno, funcname), (cc, nc, tt, ct) in rows[:limit]:
        out.append(
            {
                "function": f"{filename}:{lineno}:{funcname}",
                "primitive_calls": cc,
                "total_calls": nc,
                "tottime_s": round(tt, 6),
                "cumtime_s": round(ct, 6),
            }
        )
    return out


def run_profiling_and_benchmark() -> Dict[str, Any]:
    prefix = _load_reachable_prefix()

    # =========================================================================
    # Phase 1: UNINSTRUMENTED Timing Benchmark (no tracemalloc, no cProfile)
    # =========================================================================
    assert not tracemalloc.is_tracing(), "tracemalloc must be off during uninstrumented benchmark"

    plans_16, worlds_16, cfg_16 = _prepare_horizon(prefix, "1/1", max_candidates=16)

    t0 = time.perf_counter()
    frozen_j = evaluate_network(plans_16, worlds_16, cfg_16)
    t1 = time.perf_counter()
    frozen_b = compare_production(
        plans_16, worlds_16, cfg_16, max_pair_checks=cfg_16["max_pair_checks"], max_block_checks=1152
    )
    t2 = time.perf_counter()

    t3 = time.perf_counter()
    opt_16 = evaluate_matched(
        plans_16, worlds_16, cfg_16, max_pair_checks=cfg_16["max_pair_checks"], max_block_checks=1152
    )
    t4 = time.perf_counter()

    # Verify exact raw AND normalized parity on the benchmarked workload
    raw_joint_equal = opt_16["joint"] == frozen_j
    raw_baseline_equal = opt_16["baseline"] == frozen_b
    norm_equal = normalize_for_parity(opt_16) == normalize_for_parity({"joint": frozen_j, "baseline": frozen_b})
    if not (raw_joint_equal and raw_baseline_equal and norm_equal):
        raise AssertionError("Parity failure during benchmark!")

    frozen_16_total = t2 - t0
    opt_16_total = t4 - t3

    # Representative 11v11 3-horizon max_candidates=64 uninstrumented benchmark
    horizons_64: List[Dict[str, Any]] = []
    t_3h_start = time.perf_counter()
    for hz in ("2/5", "1/1", "2/1"):
        th0 = time.perf_counter()
        p64, w64, c64 = _prepare_horizon(prefix, hz, max_candidates=64)
        th1 = time.perf_counter()
        res64 = evaluate_matched(p64, w64, c64, max_pair_checks=576, max_block_checks=1152)
        th2 = time.perf_counter()
        m64 = res64["metrics"]
        horizons_64.append(
            {
                "horizon_s": hz,
                "plan_count": len(p64),
                "world_count": len(w64),
                "prep_worlds_and_candidates_s": round(th1 - th0, 6),
                "evaluate_matched_s": round(th2 - th1, 6),
                "horizon_total_s": round(th2 - th0, 6),
                "baseline_blocks_attempted": m64["baseline_blocks_attempted"],
                "unique_control_intervals": m64["unique_control_intervals_evaluated"],
                "control_cache_hits": m64["control_interval_cache_hits"],
                "unique_flight_intervals": m64["unique_flight_intervals_evaluated"],
                "flight_cache_hits": m64["flight_interval_cache_hits"],
            }
        )
    t_3h_total = time.perf_counter() - t_3h_start

    os_mem_uninstrumented = measure_process_memory()

    # =========================================================================
    # Phase 2: Separate Instrumented Memory & Tracemalloc Overhead Measurement
    # =========================================================================
    tracemalloc.start()
    try:
        tm_f0 = time.perf_counter()
        evaluate_network(plans_16, worlds_16, cfg_16)
        compare_production(
            plans_16, worlds_16, cfg_16, max_pair_checks=cfg_16["max_pair_checks"], max_block_checks=1152
        )
        tm_f1 = time.perf_counter()
        _cur_f, tm_peak_frozen = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    tracemalloc.start()
    try:
        tm_o0 = time.perf_counter()
        evaluate_matched(
            plans_16, worlds_16, cfg_16, max_pair_checks=cfg_16["max_pair_checks"], max_block_checks=1152
        )
        tm_o1 = time.perf_counter()
        _cur_o, tm_peak_opt = tracemalloc.get_traced_memory()
        mem_opt_instrumented = measure_process_memory()
    finally:
        tracemalloc.stop()

    # =========================================================================
    # Phase 3: Separate cProfile Hotspot Capture on Frozen Evaluators
    # =========================================================================
    pr = cProfile.Profile()
    pr.enable()
    evaluate_network(plans_16, worlds_16, cfg_16)
    compare_production(
        plans_16, worlds_16, cfg_16, max_pair_checks=cfg_16["max_pair_checks"], max_block_checks=1152
    )
    pr.disable()
    top_hotspots = _top_cprofile_rows(pr, limit=15)
    s_buf = io.StringIO()
    pstats.Stats(pr, stream=s_buf).sort_stats("tottime").print_stats(15)

    report = {
        "schema_version": "rton.empirical.phase1_evaluation_profile.041.v1",
        "workload_bounded": {
            "fixture": "synth_r10c_reachable_01",
            "horizon_s": "1/1",
            "max_candidates": 16,
            "plan_count": len(plans_16),
            "world_count": len(worlds_16),
            "pairs": len(plans_16) * len(worlds_16),
            "baseline_blocks": opt_16["baseline"]["blocks_attempted"],
        },
        "uninstrumented_benchmark_bounded": {
            "frozen_evaluate_network_s": round(t1 - t0, 6),
            "frozen_compare_production_s": round(t2 - t1, 6),
            "frozen_total_s": round(frozen_16_total, 6),
            "optimized_evaluate_matched_s": round(opt_16_total, 6),
            "speedup_vs_frozen": round(frozen_16_total / opt_16_total, 3) if opt_16_total > 0 else None,
            "parity_raw_joint_equal": raw_joint_equal,
            "parity_raw_baseline_equal": raw_baseline_equal,
            "parity_normalized_equal": norm_equal,
        },
        "uninstrumented_3horizon_max64_optimized": {
            "horizons": horizons_64,
            "total_3horizon_s": round(t_3h_total, 6),
            "eval_only_3horizon_s": round(sum(h["evaluate_matched_s"] for h in horizons_64), 6),
            "prep_only_3horizon_s": round(sum(h["prep_worlds_and_candidates_s"] for h in horizons_64), 6),
            "meets_60s_anchor_ceiling": t_3h_total <= 60.0,
            "os_memory_after_uninstrumented": os_mem_uninstrumented,
        },
        "instrumented_tracemalloc_overhead_bounded": {
            "frozen_with_tracemalloc_s": round(tm_f1 - tm_f0, 6),
            "frozen_tracemalloc_slowdown_x": round((tm_f1 - tm_f0) / frozen_16_total, 3) if frozen_16_total > 0 else None,
            "frozen_tracemalloc_peak_bytes": tm_peak_frozen,
            "optimized_with_tracemalloc_s": round(tm_o1 - tm_o0, 6),
            "optimized_tracemalloc_slowdown_x": round((tm_o1 - tm_o0) / opt_16_total, 3) if opt_16_total > 0 else None,
            "optimized_tracemalloc_peak_bytes": tm_peak_opt,
            "optimized_os_memory_instrumented": mem_opt_instrumented,
        },
        "frozen_cprofile_top_hotspots": top_hotspots,
        "frozen_cprofile_text_summary": s_buf.getvalue(),
    }
    return report


def main() -> int:
    evidence_dir = OWNED_EVAL_DIR / "evidence_041"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    report = run_profiling_and_benchmark()

    json_path = evidence_dir / "profile_and_benchmark_041.json"
    md_path = evidence_dir / "profile_and_benchmark_041.md"
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")

    ub = report["uninstrumented_benchmark_bounded"]
    tm = report["instrumented_tracemalloc_overhead_bounded"]
    h3 = report["uninstrumented_3horizon_max64_optimized"]
    md_lines = [
        "# R11 / 041 Evaluation Profiling & Uninstrumented Benchmark",
        "",
        "## 1. Uninstrumented Bounded Comparison (16 plans x 9 worlds, H=1/1)",
        "",
        f"- Frozen `evaluate_network`: `{ub['frozen_evaluate_network_s']:.4f} s`",
        f"- Frozen `compare_production`: `{ub['frozen_compare_production_s']:.4f} s`",
        f"- Frozen total: `{ub['frozen_total_s']:.4f} s`",
        f"- Optimized `evaluate_matched`: `{ub['optimized_evaluate_matched_s']:.4f} s`",
        f"- Speedup: `{ub['speedup_vs_frozen']}x`",
        f"- Exact Parity (raw joint, raw baseline, normalized): `{ub['parity_raw_joint_equal']}`, `{ub['parity_raw_baseline_equal']}`, `{ub['parity_normalized_equal']}`",
        "",
        "## 2. Uninstrumented Representative 11v11 3-Horizon max64 (`evaluate_matched`)",
        "",
        f"- Total (world+candidate prep + evaluation across H=2/5, 1/1, 2/1): `{h3['total_3horizon_s']:.4f} s` (`<= 60.0 s`: `{h3['meets_60s_anchor_ceiling']}`)",
        f"- Prep only: `{h3['prep_only_3horizon_s']:.4f} s`",
        f"- Evaluation only (`evaluate_matched`): `{h3['eval_only_3horizon_s']:.4f} s`",
        "",
        "| Horizon | Plans | Prep (s) | Eval (s) | Blocks | Unique Ctrl | Ctrl Hits | Unique Flt | Flt Hits |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in h3["horizons"]:
        md_lines.append(
            f"| `{row['horizon_s']}` | {row['plan_count']} | {row['prep_worlds_and_candidates_s']:.4f} | "
            f"{row['evaluate_matched_s']:.4f} | {row['baseline_blocks_attempted']} | "
            f"{row['unique_control_intervals']} | {row['control_cache_hits']} | "
            f"{row['unique_flight_intervals']} | {row['flight_cache_hits']} |"
        )
    md_lines.extend(
        [
            "",
            "## 3. Separate Instrumented Memory & `tracemalloc` Overhead (16 plans, H=1/1)",
            "",
            f"- Frozen with `tracemalloc`: `{tm['frozen_with_tracemalloc_s']:.4f} s` (`{tm['frozen_tracemalloc_slowdown_x']}x` slowdown vs uninstrumented)",
            f"- Frozen `tracemalloc` peak: `{tm['frozen_tracemalloc_peak_bytes']}` bytes",
            f"- Optimized with `tracemalloc`: `{tm['optimized_with_tracemalloc_s']:.4f} s` (`{tm['optimized_tracemalloc_slowdown_x']}x` slowdown vs uninstrumented)",
            f"- Optimized `tracemalloc` peak: `{tm['optimized_tracemalloc_peak_bytes']}` bytes",
            f"- OS Peak Working Set (instrumented): `{tm['optimized_os_memory_instrumented'].get('peak_working_set_bytes')}` bytes",
            "",
            "## 4. Top Frozen `cProfile` Hotspots",
            "",
            "| Function | Calls | `tottime` (s) | `cumtime` (s) |",
            "| :--- | ---: | ---: | ---: |",
        ]
    )
    for hs in report["frozen_cprofile_top_hotspots"][:10]:
        md_lines.append(
            f"| `{hs['function']}` | {hs['total_calls']} | {hs['tottime_s']:.4f} | {hs['cumtime_s']:.4f} |"
        )
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(json.dumps({
        "json_report": str(json_path),
        "md_report": str(md_path),
        "uninstrumented_benchmark_bounded": ub,
        "uninstrumented_3horizon_max64_total_s": h3["total_3horizon_s"],
        "tracemalloc_overhead": {
            "frozen_slowdown_x": tm["frozen_tracemalloc_slowdown_x"],
            "optimized_slowdown_x": tm["optimized_tracemalloc_slowdown_x"],
        },
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
