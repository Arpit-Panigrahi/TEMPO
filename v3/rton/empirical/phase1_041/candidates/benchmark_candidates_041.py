"""Representative before/after benchmark & profiling for Phase 1 R11/041 candidates.

Measures strictly separately:
1. Uninstrumented walltime (``tracemalloc`` off, ``cProfile`` off, single worker, sequential)
2. Isolated-process OS working set without ``tracemalloc`` (``win32_K32GetProcessMemoryInfo``)
3. Isolated-process ``tracemalloc`` heap peak + ``tracemalloc`` walltime overhead factor
4. Representative 11v11 H=2 ``cProfile`` top hotspot breakdown (real work vs ``tracemalloc``)

Limitations:
- Measures candidate enumeration (``candidates_040.build_candidates`` vs
  ``optimized_041.build_candidates``) on synthetic 11v11 bundles ONLY.
- Not a final end-to-end multi-stage pipeline benchmark (does not include NPZ I/O,
  ``trajectories_039``, ``certified_v1_1``, or ``production_adapter``).
"""

from __future__ import annotations

import argparse
import cProfile
import io
import json
import os
import pstats
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path
from typing import Any, Dict, List

from v3.rton.empirical.phase1_041.candidates import optimized_041
from v3.rton.empirical.phase1_041.candidates.test_optimized_041 import (
    _empty_11v11_bundle,
    _reachable_11v11_bundle,
    _witness_11v11_bundle,
)
from v3.rton.empirical.pipeline_040.metrics_040 import measure_process_memory
from v3.rton.empirical.scenarios import candidates_040
from v3.rton.empirical.scenarios.test_candidates_040 import _small_11v11_bundle

OWNED_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = OWNED_DIR / "evidence_041"


def _build_fixture(case_id: str) -> Dict[str, Any]:
    if case_id == "reachable_h04":
        return _reachable_11v11_bundle("2/5")
    if case_id == "reachable_h1":
        return _reachable_11v11_bundle("1/1")
    if case_id == "reachable_h2":
        return _reachable_11v11_bundle("2/1")
    if case_id == "empty_h2":
        return _empty_11v11_bundle("2/1")
    if case_id == "witness_h1":
        return _witness_11v11_bundle("1/1")
    if case_id == "dense_h2":
        return _small_11v11_bundle("2/1")
    raise ValueError(f"Unknown case_id: {case_id}")


def _run_memory_worker(impl: str, case_id: str, use_tracemalloc: bool) -> Dict[str, Any]:
    wb = _build_fixture(case_id)
    fn = candidates_040.build_candidates if impl == "040" else optimized_041.build_candidates
    pre_mem = measure_process_memory()
    if use_tracemalloc:
        tracemalloc.start()
    t0 = time.perf_counter()
    res = fn(wb, max_candidates=64)
    elapsed_s = time.perf_counter() - t0
    post_mem = measure_process_memory()
    if use_tracemalloc:
        tracemalloc.stop()
    return {
        "impl": impl,
        "case_id": case_id,
        "tracemalloc_enabled": use_tracemalloc,
        "elapsed_s": elapsed_s,
        "status": res["status"],
        "considered": res["ledger"]["considered"],
        "eligible": res["ledger"]["eligible"],
        "retained_count": res["ledger"]["retained_count"],
        "pre_memory": pre_mem,
        "post_memory": post_mem,
    }


def _invoke_memory_worker(impl: str, case_id: str, use_tracemalloc: bool) -> Dict[str, Any]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    cmd = [
        sys.executable,
        "-B",
        "-m",
        "v3.rton.empirical.phase1_041.candidates.benchmark_candidates_041",
        "--memory-worker",
        "--impl",
        impl,
        "--case",
        case_id,
    ]
    if use_tracemalloc:
        cmd.append("--tracemalloc")
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True, env=env)
    return json.loads(proc.stdout)


def _profile_h2_top(impl: str, case_id: str, limit: int = 10) -> Dict[str, Any]:
    wb = _build_fixture(case_id)
    fn = candidates_040.build_candidates if impl == "040" else optimized_041.build_candidates
    pr = cProfile.Profile()
    pr.enable()
    t0 = time.perf_counter()
    res = fn(wb, max_candidates=64)
    elapsed_s = time.perf_counter() - t0
    pr.disable()
    s = io.StringIO()
    ps = pstats.Stats(pr, stream=s).sort_stats("tottime")
    ps.print_stats(limit)
    return {
        "impl": impl,
        "case_id": case_id,
        "cprofile_elapsed_s": elapsed_s,
        "considered": res["ledger"]["considered"],
        "eligible": res["ledger"]["eligible"],
        "top_tottime_text": s.getvalue(),
    }


def run_benchmark() -> Dict[str, Any]:
    cases = [
        ("reachable_h04", 3, 3),
        ("reachable_h1", 3, 3),
        ("reachable_h2", 2, 3),
        ("empty_h2", 2, 3),
        ("witness_h1", 3, 3),
        ("dense_h2", 1, 3),
    ]

    timing_results: List[Dict[str, Any]] = []
    assert not tracemalloc.is_tracing(), "Uninstrumented timing must run with tracemalloc disabled"

    for case_id, reps_040, reps_041 in cases:
        wb = _build_fixture(case_id)

        # Warmup + parity check (not counted in uninstrumented timing)
        r40_w = candidates_040.build_candidates(wb, max_candidates=64)
        r41_w = optimized_041.build_candidates(wb, max_candidates=64)
        if candidates_040.canonical(r40_w) != optimized_041.canonical(r41_w):
            raise AssertionError(f"Canonical parity mismatch on {case_id}")

        samples_040: List[float] = []
        for _ in range(reps_040):
            t0 = time.perf_counter()
            candidates_040.build_candidates(wb, max_candidates=64)
            samples_040.append(time.perf_counter() - t0)

        samples_041: List[float] = []
        for _ in range(reps_041):
            t0 = time.perf_counter()
            optimized_041.build_candidates(wb, max_candidates=64)
            samples_041.append(time.perf_counter() - t0)

        min_040 = min(samples_040)
        min_041 = min(samples_041)
        mean_040 = sum(samples_040) / len(samples_040)
        mean_041 = sum(samples_041) / len(samples_041)
        timing_results.append(
            {
                "case_id": case_id,
                "horizon_s": wb["horizon_s"],
                "considered": r41_w["ledger"]["considered"],
                "eligible": r41_w["ledger"]["eligible"],
                "excluded_count": r41_w["ledger"]["excluded_count"],
                "retained_count": r41_w["ledger"]["retained_count"],
                "canonical_bytewise_parity": True,
                "before_040_samples_s": samples_040,
                "after_041_samples_s": samples_041,
                "before_040_min_s": min_040,
                "after_041_min_s": min_041,
                "before_040_mean_s": mean_040,
                "after_041_mean_s": mean_041,
                "speedup_min": min_040 / min_041,
                "speedup_mean": mean_040 / mean_041,
            }
        )

    # Sum across 3-horizon reachable anchor (H=2/5 + 1/1 + 2/1)
    by_case = {row["case_id"]: row for row in timing_results}
    reach_3h_before_s = sum(by_case[k]["before_040_mean_s"] for k in ("reachable_h04", "reachable_h1", "reachable_h2"))
    reach_3h_after_s = sum(by_case[k]["after_041_mean_s"] for k in ("reachable_h04", "reachable_h1", "reachable_h2"))

    # Separate isolated-process memory & tracemalloc-overhead measurements on H=2 cases
    memory_results: List[Dict[str, Any]] = []
    for case_id in ("reachable_h2", "dense_h2"):
        for impl in ("040", "041"):
            no_tm = _invoke_memory_worker(impl, case_id, use_tracemalloc=False)
            with_tm = _invoke_memory_worker(impl, case_id, use_tracemalloc=True)
            memory_results.append(
                {
                    "case_id": case_id,
                    "impl": impl,
                    "uninstrumented_subprocess_elapsed_s": no_tm["elapsed_s"],
                    "tracemalloc_subprocess_elapsed_s": with_tm["elapsed_s"],
                    "tracemalloc_slowdown_factor": with_tm["elapsed_s"] / no_tm["elapsed_s"],
                    "os_peak_working_set_no_tm_bytes": no_tm["post_memory"]["peak_working_set_bytes"],
                    "os_working_set_no_tm_bytes": no_tm["post_memory"]["working_set_bytes"],
                    "os_peak_working_set_with_tm_bytes": with_tm["post_memory"]["peak_working_set_bytes"],
                    "tracemalloc_peak_bytes": with_tm["post_memory"]["tracemalloc_peak_bytes"],
                    "tracemalloc_current_bytes": with_tm["post_memory"]["tracemalloc_current_bytes"],
                }
            )

    profiles = [
        _profile_h2_top("040", "reachable_h2", limit=10),
        _profile_h2_top("041", "reachable_h2", limit=10),
        _profile_h2_top("040", "dense_h2", limit=10),
        _profile_h2_top("041", "dense_h2", limit=10),
    ]

    return {
        "schema_version": "rton.empirical.candidate_benchmark.041.v1",
        "python_version": sys.version,
        "platform": sys.platform,
        "uninstrumented_timings": timing_results,
        "reachable_11v11_3horizon_candidate_summary": {
            "before_040_mean_sum_s": reach_3h_before_s,
            "after_041_mean_sum_s": reach_3h_after_s,
            "speedup": reach_3h_before_s / reach_3h_after_s,
        },
        "isolated_memory_and_tracemalloc_overhead": memory_results,
        "cprofile_summaries": profiles,
        "limitations": [
            "Measures candidate generation only (candidates_040 vs optimized_041) on synthetic 11v11 bundles.",
            "Not a final end-to-end multi-stage pipeline benchmark under concurrent workers.",
            "Uninstrumented timings were collected sequentially with tracemalloc and cProfile disabled.",
            "Memory and tracemalloc overhead were measured in separate isolated subprocesses.",
        ],
    }


def format_markdown(report: Dict[str, Any]) -> str:
    lines = [
        "# Phase 1 R11/041 Candidate Enumeration Benchmark & Profile",
        "",
        f"- **Schema:** `{report['schema_version']}`",
        f"- **Python:** `{report['python_version'].splitlines()[0]}`",
        "",
        "## 1. Uninstrumented Walltime (Before `040` vs After `041`, Bytewise Canonical Parity Verified)",
        "",
        "| Case | H | Considered | Eligible | Before 040 Mean (s) | After 041 Mean (s) | Speedup (Mean) | Parity |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for r in report["uninstrumented_timings"]:
        lines.append(
            f"| `{r['case_id']}` | `{r['horizon_s']}` | {r['considered']} | {r['eligible']} | "
            f"{r['before_040_mean_s']:.4f} | {r['after_041_mean_s']:.4f} | {r['speedup_mean']:.2f}x | PASS |"
        )
    s3 = report["reachable_11v11_3horizon_candidate_summary"]
    lines.extend(
        [
            "",
            f"- **3-Horizon Reachable 11v11 Candidate Sum (`H=2/5 + 1/1 + 2/1`):** "
            f"`{s3['before_040_mean_sum_s']:.4f}s` -> `{s3['after_041_mean_sum_s']:.4f}s` (`{s3['speedup']:.2f}x`)",
            "",
            "## 2. Isolated Subprocess Memory & `tracemalloc` Overhead (H=2/1)",
            "",
            "| Case | Impl | Uninst (s) | Tracemalloc (s) | TM Slowdown | OS Peak WS No-TM (MiB) | OS Peak WS With-TM (MiB) | TM Peak Heap (MiB) |",
            "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    mib = 1024 * 1024
    for m in report["isolated_memory_and_tracemalloc_overhead"]:
        ws_no = (m["os_peak_working_set_no_tm_bytes"] or 0) / mib
        ws_tm = (m["os_peak_working_set_with_tm_bytes"] or 0) / mib
        tm_pk = (m["tracemalloc_peak_bytes"] or 0) / mib
        lines.append(
            f"| `{m['case_id']}` | `{m['impl']}` | {m['uninstrumented_subprocess_elapsed_s']:.4f} | "
            f"{m['tracemalloc_subprocess_elapsed_s']:.4f} | {m['tracemalloc_slowdown_factor']:.2f}x | "
            f"{ws_no:.2f} | {ws_tm:.2f} | {tm_pk:.2f} |"
        )
    lines.extend(["", "## 3. Limitations", ""])
    for lim in report["limitations"]:
        lines.append(f"- {lim}")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--memory-worker", action="store_true")
    parser.add_argument("--impl", choices=("040", "041"), default="041")
    parser.add_argument("--case", default="reachable_h2")
    parser.add_argument("--tracemalloc", action="store_true")
    args = parser.parse_args()

    if args.memory_worker:
        print(json.dumps(_run_memory_worker(args.impl, args.case, args.tracemalloc)))
        return

    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    report = run_benchmark()
    (EVIDENCE_DIR / "benchmark_report_041.json").write_text(
        json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
    )
    (EVIDENCE_DIR / "benchmark_report_041.md").write_text(
        format_markdown(report), encoding="utf-8"
    )
    print(format_markdown(report))


if __name__ == "__main__":
    main()
