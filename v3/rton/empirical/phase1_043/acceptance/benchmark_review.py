"""Isolated 043 anchors and full offline frozen references for the three R12-B fixtures."""
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import tracemalloc

from v3.rton.empirical.phase1_042.acceptance import benchmark_042 as frozen
from v3.rton.empirical.phase1_043.runtime import benchmark_043 as runtime

HERE = Path(__file__).resolve().parent
PHASE = HERE.parent
WORKLOADS = {"reachable": ([1, 64, 64], 1161, 2160),
             "dense_far": ([40, 64, 64], 1512, 2664),
             "dense_close": ([40, 64, 64], 1512, 2655)}
OK = "EVALUATED_SYNTHETIC_SCENARIO_ONLY"


def write(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, sort_keys=True)


def digest(value):
    return runtime.compute_canonical_sha256(value)


# The bridge includes measured read_elapsed_ms in the prefix provenance digest.
# In fresh runs the dependent digests differ even for identical synthetic inputs.
PROVENANCE_FIELDS = {
    "raw_world_bundle": {"source_prefix_digest"},
    "normalized_world_bundle": {"source_prefix_digest_sha256"},
    "candidate_bundle": {"source_prefix_digest_sha256", "world_bundle_digest_sha256"},
    "config": set(),
}


def compare_semantics(name, expected, actual):
    expected, actual = copy.deepcopy((expected, actual))
    changed = {}
    for field in sorted(PROVENANCE_FIELDS[name]):
        want = expected["provenance"].pop(field)
        got = actual["provenance"].pop(field)
        if want != got:
            changed[field] = {"frozen": want, "runtime": got}
    return {"equal": digest(expected) == digest(actual), "provenance_digest_differences": changed}


def reference(spec, output, artifacts):
    started = time.monotonic()
    request = {k: v for k, v in vars(spec).items() if v is not None}
    backend = request.pop("backend")
    prefix = frozen.unfreeze_to_json_dict(frozen.build_npz_prefix_handoff(
        backend, **request)["prefix_handoff"])
    horizons = {}
    for hz in runtime.HORIZONS:
        horizon_started = time.monotonic()
        raw = frozen.build_worlds(prefix, horizon_s=hz)
        translated = frozen.translate_world_bundle_for_provenance_039(raw, prefix=prefix)
        normalized = translated["normalized_world_bundle"]
        cb = frozen.frozen_build_candidates(normalized, max_candidates=64)
        plans, worlds, config = cb["plans"], normalized["worlds"], normalized["config"]
        joint = frozen.frozen_evaluate_network(*copy.deepcopy((plans, worlds, config)))
        base = frozen.prod_to_json_safe(frozen.compare_production(
            *copy.deepcopy((plans, worlds, config)),
            max_pair_checks=config["max_pair_checks"], max_block_checks=1152))
        actual = json.loads((artifacts / f"horizon_{hz.replace('/', '_')}.json").read_bytes())
        actual_cb = actual["candidate_bundle"]
        expected_fields = (plans, cb["ledger"]["exclusion_stream_digest_sha256"], joint, base)
        actual_fields = (actual_cb["plans"], actual_cb["ledger"]["exclusion_stream_digest_sha256"],
                         actual["certified_output"], actual["baseline_output_json"])
        comparisons = {}
        for key, want, got in zip(("plans", "exclusion_stream", "joint", "baseline"),
                                  expected_fields, actual_fields):
            expect_sha = want if key == "exclusion_stream" else digest(want)
            actual_sha = got if key == "exclusion_stream" else digest(got)
            comparisons[key] = {"frozen_sha256": expect_sha, "runtime_sha256": actual_sha,
                                "match": expect_sha == actual_sha}
        semantics = {key: compare_semantics(key, want, got) for key, want, got in (
            ("raw_world_bundle", translated["raw_world_bundle"], actual["raw_world_bundle"]),
            ("normalized_world_bundle", normalized, actual["normalized_world_bundle"]),
            ("config", config, actual["config"]),
            ("candidate_bundle", cb, actual_cb),
        )}
        horizons[hz] = {"comparisons": comparisons, "semantics": semantics, "worlds": len(worlds),
                        "offline_seconds": time.monotonic() - horizon_started}
        write(output / f"frozen_{hz.replace('/', '_')}.json",
              {"candidate_bundle": cb, "certified_output": joint, "baseline_output_json": base,
               "normalized_world_bundle": normalized, "config": config})
        print(output.name, hz, horizons[hz], flush=True)
    return {"offline_seconds": time.monotonic() - started, "horizons": horizons}


def main():
    if sys.gettrace() or tracemalloc.is_tracing() or os.getenv("TEMPO_043_TRACE_MANIFEST"):
        raise RuntimeError("Run with tracing off")
    output = Path(tempfile.mkdtemp(dir=HERE, prefix="benchmark_"))
    scratch = Path(tempfile.mkdtemp(dir=runtime.OWNED_RUNTIME_DIR / "_worker_scratch",
                                   prefix="r13c_benchmark_"))
    print(output, scratch, flush=True)
    write(output / "scratch.json", {"path": str(scratch)})
    archive = json.loads(runtime.REFERENCE.read_bytes())
    specs = {}
    verdict = True
    for workload, (counts, pairs, blocks) in WORKLOADS.items():
        local = output / workload
        local.mkdir()
        scope = scratch / workload
        scope.mkdir()
        specs[workload] = runtime.build_spec(scope, workload)
        key = "optimized_components_no_tm" if workload == "dense_close" else "baseline_no_tm"
        report = runtime.run_successor(specs[workload], scope, archive[workload][key]["horizons"])
        report["archived_reference"] = key
        resources = report["observed_resources"]
        rows = list(report["horizons"].values())
        report["bounded_pass"] = (
            report["status"] == OK and report["outer_walltime_s"] <= 60
            and resources["anchor_walltime_s"] <= 60
            and 0 < resources["job_peak_memory_bytes"] <= 2**31
            and resources["job_active_processes_at_exit"] == 0
            and [row.get("retained") for row in rows] == counts
            and all(row["tracemalloc_peak_bytes"] is None for row in rows)
            and sum(row["pairs"] for row in rows) == sum(row["baseline_pairs"] for row in rows) == pairs
            and sum(row["blocks"] for row in rows) == blocks)
        verdict &= report["bounded_pass"]
        write(local / "runtime.json", report)
        print(workload, report["status"], report["outer_walltime_s"], flush=True)
    for workload, spec in specs.items():
        local = output / workload
        artifacts = scratch / workload / "artifacts"
        if not all((artifacts / f"horizon_{hz.replace('/', '_')}.json").is_file()
                   for hz in runtime.HORIZONS):
            verdict = False
            continue
        report = reference(spec, local, artifacts)
        report["pass"] = all(
            all(result["match"] for result in row["comparisons"].values())
            and all(check["equal"] for check in row["semantics"].values()) and row["worlds"] == 9
            for row in report["horizons"].values())
        verdict &= report["pass"]
        write(local / "reference.json", report)
    return 0 if verdict else 1


if __name__ == "__main__":
    raise SystemExit(main())


