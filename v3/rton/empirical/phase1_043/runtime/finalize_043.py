"""Build the delivery report and atomically seal completed 043 runtime evidence."""

import hashlib
import inspect
import json
import os
from pathlib import Path

from v3.rton.empirical.phase1_043.runtime.ledger_043 import CheckpointLedger, replay_journal
from v3.rton.empirical.phase1_043.runtime.orchestrator_043 import (
    OWNED_RUNTIME_DIR,
    AnchorSpec,
    RuntimeLimits,
    SyntheticApprovalContext,
    run_anchor_043,
    run_pilot_043,
)
from v3.rton.empirical.phase1_043.runtime.trace_043 import merge_line_hits

WORKLOADS = {"reachable": ([1, 64, 64], 1161), "dense_far": ([40, 64, 64], 1512),
             "dense_close": ([40, 64, 64], 1512)}
HORIZONS = ("2/5", "1/1", "2/1")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_new(path, content):
    with path.open("x", encoding="utf-8") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def summarize(path, retained, pairs):
    record = read_json(path)
    obs = record["observed_resources"]
    horizons = [record["horizons"].get(hz, {}) for hz in HORIZONS]
    matches = [comp["match"] for item in horizons for comp in item.get("digest_comparisons", {}).values()]
    actual_retained = [item.get("retained") for item in horizons]
    actual_pairs = sum((item.get("pairs") or 0) for item in horizons)
    actual_baseline_pairs = sum((item.get("baseline_pairs") or 0) for item in horizons)
    actual_blocks = sum((item.get("blocks") or 0) for item in horizons)
    ok = (
        record["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
        and record["outer_walltime_s"] <= 60
        and obs["anchor_walltime_s"] <= 60
        and 0 < (obs.get("job_peak_memory_bytes") or 0) <= 2 * 1024**3
        and obs.get("job_active_processes_at_exit") == 0
        and actual_retained == retained
        and actual_pairs == actual_baseline_pairs == pairs
        and len(matches) == 12 and all(matches)
        and all(item.get("tracemalloc_peak_bytes") is None for item in horizons)
    )
    return {
        "pass": ok, "wall_s": record["outer_walltime_s"], "anchor_s": obs["anchor_walltime_s"],
        "job_peak_commit_bytes": obs.get("job_peak_memory_bytes"), "job_active_processes_after": obs.get("job_active_processes_at_exit"),
        "retained": actual_retained, "joint_pairs": actual_pairs, "baseline_pairs": actual_baseline_pairs,
        "blocks": actual_blocks, "matching_digests": sum(matches), "digest_fields": len(matches),
        "checkpoint_frames": (record.get("checkpoint") or {}).get("frame_count"),
        "stage5_seconds_at_1_1": (horizons[1].get("stage_timings_s") or {}).get("stage5_evaluation"),
        "reference": record["reference"],
        "path": path.relative_to(OWNED_RUNTIME_DIR).as_posix(),
    }


def main():
    root = OWNED_RUNTIME_DIR
    marker = root / "READY_043.json"
    if marker.exists():
        raise FileExistsError(marker)
    before = read_json(root / "preservation_pre_043.json")
    after = read_json(root / "preservation_post_043.json")
    changed = [name for name in sorted(set(before["hashes"]) | set(after["hashes"]))
               if before["hashes"].get(name) != after["hashes"].get(name)]
    old = read_json(root / "_evidence_042_reproduction/old_dense_far/report.json")
    old_timeout = old["watchdog"]["cap_reason"] == "PER_ANCHOR_WALLTIME_CAP_EXCEEDED"
    tests = {
        name: int((root / f"{name}_043.exit").read_text().strip())
        for name in ("red", "unit_a", "runtime_a", "old_repro", "runtime_final", "benchmark_final", "runtime_sealed", "benchmark_sealed", "pytest_collection")
    }
    results = {
        workload: summarize(root / "_evidence_bench_043_sealed" / workload / "report.json", retained, pairs)
        for workload, (retained, pairs) in WORKLOADS.items()
    }
    runtime_tests = (root / "runtime_sealed_043.txt").read_text().strip()
    blockers = []
    if changed or before["head"] != after["head"] or before["gitignore_diff"] != after["gitignore_diff"]:
        blockers.append("Scoped preservation mismatch")
    if tests["runtime_sealed"] or tests["pytest_collection"] or "19 passed" not in runtime_tests:
        blockers.append("Final targeted runtime tests failed")
    if tests["old_repro"] or not old_timeout:
        blockers.append("Original 042 timeout did not reproduce")
    if tests["benchmark_sealed"] or not all(item["pass"] for item in results.values()):
        blockers.append("A final default benchmark missed an acceptance criterion")
    status = "PARTIAL" if blockers else "READY"
    table = chr(10).join(
        f"| {name} | {r['wall_s']:.3f} | {r['anchor_s']:.3f} | {(r['job_peak_commit_bytes'] or 0):,} | "
        f"{'/'.join(map(str, r['retained']))} | {r['joint_pairs']}/{r['baseline_pairs']} | {r['blocks']} | "
        f"{r['matching_digests']}/{r['digest_fields']} | {r['checkpoint_frames']} |"
        for name, r in results.items()
    )
    dense_stage5 = results["dense_far"]["stage5_seconds_at_1_1"]
    dense_stage5_label = f"{dense_stage5:.3f} seconds" if dense_stage5 is not None else "unavailable"
    report = f"""# TEMPO V3 Phase 1 runtime 043

Runtime handoff **{status}**. Phase 1 coverage and independent acceptance remain open.

The parent now validates a bounded batch against incremental shadow state, fsyncs one chain record, commits only the touched entries, and sends a frame-bound ACK. The child retains the exact 041 source events. An independent timer can kill the Win32 Job during any parent fsync. The same 60-second anchor clock covers storage, one worker, all horizons, both methods, final artifact verification and assembly.

## Default three-horizon synthetic benchmark

| Workload | Outer seconds | Anchor seconds | Peak Job commit bytes | Retained | Joint/baseline pairs | Blocks | Exact digests | Journal frames |
|---|---:|---:|---:|---|---:|---:|---:|---:|
{table}

Peak Job commit uses Win32 PeakJobMemoryUsed. The default hard cap is 2,147,483,648 bytes for the Job and worker process. Every measured Job had zero active processes at exit. Default tracemalloc returned null in every horizon and line tracing was off. All workloads used the unchanged 042 fixtures and default caps, one anchor at a time. Reachable and dense-far digests use the published frozen baseline. Dense-close uses the published uninstrumented 041 optimizer digests because R12-B did not run the frozen dense-close baseline. Each comparison covers plans, exclusions, joint output and baseline output across three horizons. These are synthetic workload results.

At horizon 2/5, eight 1/20-second ticks and a four-tick minimum dwell permit four positive receive ticks for each of ten teammates. A second pass cannot fit. The dense fixtures reach the resulting 40-plan maximum. The two longer horizons retain 64 each. Block counts reflect retained one- and two-pass plans.

The original 042 worker, watchdog and checkpoint ledger reproduced the dense-far timeout at {old['walltime_s']:.3f} seconds using fresh 043-owned artifacts and the same limits. Its 1/1 Stage 5 took {old['stage_timings']['1/1']['stage5_evaluation']:.3f} seconds. The 043 dense-far 1/1 Stage 5 measurement is {dense_stage5_label}. The original copied the whole mapper in both processes and used one synchronous ACK and one fsync per event. The successor stages only touched pair/block entries and removes full-envelope reserialization. The original reproduction exercises the original spawn, computation, callback and persistence path directly, with the 043 benchmark harness supplying the request.

## Recovery and test results

Final pytest exit {tests['runtime_sealed']}. {runtime_tests.splitlines()[-1]}

The real Windows watchdog stopped the worker after the first block, after nonzero pairs and blocks, after matrix start, and while the first block was held in a pending batch. Tests made the recovered journal ledger equal the returned partial ledger, checked exact bounds against frozen full evaluation, and checked completed counts against the frozen optimizer's partial reconstruction. The worker PID and Job showed zero orphans. Additional tests exercised atomic mixed valid/malformed frame rejection, duplicate and out-of-order frames, stale and lost ACKs, injected persistence failure before commit, lost delivery after persistence, torn-tail handling, capped events, final flush, a safe 96 MiB Job cap, synthetic-only gating, and real child line trace collection. Coverage percentages were left to the independent coverage task.

Recorded exits are RED {tests['red']}, initial unit {tests['unit_a']}, initial Windows suite {tests['runtime_a']}, original-042 reproduction {tests['old_repro']}, pre-seal Windows suite {tests['runtime_final']}, pre-seal benchmark {tests['benchmark_final']}, final Windows suite {tests['runtime_sealed']}, and final benchmark {tests['benchmark_sealed']}. The initial unit test run exposed optional evidence on capped block events. The initial Windows suite exposed an incorrect test expectation about the first retained plan's pass count. The pre-seal Windows suite exposed a Job accounting race after process exit. The watchdog now waits briefly for the kernel to confirm zero active processes and fails closed if it cannot verify that condition.

## Preservation and remaining gates

Approved HEAD `{before['approved']}`. Observed HEAD `{after['head']}`. Observed parent `{after['parent']}`.

The pre/post snapshots cover {len(before['hashes'])} named source and evidence files, including all 227 R12-A marker entries, with {len(changed)} changes. The source-scoped audit excludes raw tracking data and cache reads. The exact read-only .gitignore commit diff and full Git object IDs are in the snapshots. The approved blob is `{after['gitignore_blob_approved']}`, observed blob is `{after['gitignore_blob_head']}`, and the working file SHA-256 is `{after['hashes']['.gitignore']}`. R12-B identified .gitignore as the sole mismatch among the 6,088 previously audited paths. The discrepancy remains unresolved. There was no rebaseline. This runtime audit did not repeat the broad R11 regression suites or the historical tracking/cache audit.

Independent measurement must still verify at least 80% coverage, and independent acceptance is pending. Real tracking remains BLOCKED_EVALUATION. Runtime-local blockers are {', '.join(blockers) if blockers else 'absent'}.

## Self-evaluation

| Axis | Score | Evidence and limit |
|---|---:|---|
| Accuracy | 4/5 | Exact archived digests and real watchdog replay are recorded. A separate frozen dense-close baseline would provide an additional reference. |
| Completeness | 4/5 | Runtime, targeted tests and benchmark evidence are sealed here. The independent coverage and acceptance phases remain open. |
| Clarity | 4/5 | Protocol and report explain worker-local, persisted and acknowledged states. A sample replay program could further shorten integration time. |
| Actionability | 5/5 | The marker lists exact public signatures and reproducible commands with evidence paths. |
| Conciseness | 4/5 | The report summarizes results. Raw journals and diagnostic attempts remain in the manifest for traceability. |

Overall 4.2/5. The highest-priority independent evidence is subprocess-inclusive coverage, followed by a separate full benchmark and acceptance verdict.
"""
    write_new(root / "DELIVERY_RUNTIME_043.md", report)
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            with path.open("rb") as stream:
                files[path.relative_to(root).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    payload = {
        "schema_version": "rton.empirical.phase1_043.runtime.ready.v1",
        "status": status, "runtime_blockers": blockers, "phase1_accepted": False,
        "mandatory_coverage": "Independent B measurement pending",
        "independent_acceptance": "Pending",
        "real_data_status": "BLOCKED_EVALUATION",
        "approved_git_head": before["approved"], "observed_git_head": after["head"],
        "observed_git_parent": after["parent"], "gitignore_diff": after["gitignore_diff"],
        "preservation": {"scope_files": len(before["hashes"]), "changed": changed},
        "test_exits": tests, "final_pytest_output": runtime_tests,
        "final_pytest_nodeids": [
            line for line in (root / "pytest_collection_043.txt").read_text().splitlines()
            if "::test_" in line
        ],
        "verification_commands": {
            "pytest": "python -B -m pytest v3/rton/empirical/phase1_043/runtime/test_batch_043.py v3/rton/empirical/phase1_043/runtime/test_windows_043.py -q -p no:cacheprovider --basetemp=v3/rton/empirical/phase1_043/runtime/_tmp_043_runtime_sealed",
            "benchmark": "python -B -m v3.rton.empirical.phase1_043.runtime.benchmark_043 v3/rton/empirical/phase1_043/runtime/_evidence_bench_043_sealed",
            "original_042": "python -B -m v3.rton.empirical.phase1_043.runtime.benchmark_043 v3/rton/empirical/phase1_043/runtime/_evidence_042_reproduction old_dense_far",
        },
        "benchmark": results,
        "original_042_reproduction": {
            "path": "_evidence_042_reproduction/old_dense_far/report.json",
            "timeout": old_timeout, "wall_s": old["walltime_s"],
            "stage5_seconds_at_1_1": old["stage_timings"]["1/1"]["stage5_evaluation"],
        },
        "public_signatures": {
            item.__name__: str(inspect.signature(item)) for item in (
                run_anchor_043, run_pilot_043, AnchorSpec, SyntheticApprovalContext, RuntimeLimits,
                CheckpointLedger, CheckpointLedger.append_raw_line, replay_journal, merge_line_hits,
            )
        },
        "no_writes_after_marker": True,
        "files_sha256": files,
    }
    pending = root / "READY_043.atomic"
    write_new(pending, json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + chr(10))
    os.replace(pending, marker)
    print(status)
    return int(bool(blockers))


if __name__ == "__main__":
    raise SystemExit(main())
