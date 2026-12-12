"""Check completed anchor journals, input provenance, and whole exclusion streams."""
import hashlib
import json
from pathlib import Path
import sys

from v3.rton.empirical.phase1_041.candidates.optimized_041 import build_candidates as optimized
from v3.rton.empirical.phase1_042.runtime.test_runtime_042 import _is_pid_alive_win32
from v3.rton.empirical.phase1_043.acceptance.benchmark_review import (
    WORKLOADS, compare_semantics, digest, frozen, runtime, write,
)
from v3.rton.empirical.phase1_043.runtime.ledger_043 import replay_journal
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend


def read(path):
    return json.loads(path.read_bytes())


def stream_candidates(func, bundle):
    sha = hashlib.sha256()
    count = 0

    def sink(record):
        nonlocal count
        sha.update(json.dumps(record, sort_keys=True, separators=(",", ":"),
                              ensure_ascii=False, allow_nan=False).encode() + b"\n")
        count += 1

    output = func(bundle, max_candidates=64, exclusion_sink=sink)
    return output, {"sha256": sha.hexdigest(), "records": count}


def links(raw, norm, candidate):
    return (raw["provenance"]["source_prefix_digest"]
            == norm["provenance"]["source_prefix_digest_sha256"]
            == candidate["provenance"]["source_prefix_digest_sha256"]
            and candidate["provenance"]["world_bundle_digest_sha256"] == digest(norm))


def main():
    output = Path(sys.argv[1]).resolve()
    scratch = Path(read(output / "scratch.json")["path"])
    reports = {}
    for workload in WORKLOADS:
        run = read(output / workload / "runtime.json")
        journal = run["checkpoint"]
        artifact_root = scratch / workload / "artifacts"
        fixture = next((scratch / workload / "fixture").glob("*_index.json"))
        sealed_fixture = next((runtime.OWNED_RUNTIME_DIR / "_evidence_bench_043_sealed"
                               / workload / "fixture").glob("*_index.json"))
        # Stamps and fingerprints here are from the R12-B fixture recipe shared by both runs.
        index = read(fixture)
        sealed_index = read(sealed_fixture)
        spec = {"backend": SyntheticNpzIndexedBackend(fixture, allowed_roots=(scratch / workload,)),
                "match_id": f"synth_042_bench_{workload}_01", "period": 1, "prefix_cutoff_period": 1,
                "prefix_cutoff_source_frame_id": 1030, "prefix_cutoff_timestamp_s": "3/5",
                "prior_window_s": "7/25", "anchor_source_frame_id": 1030,
                "anchor_timestamp_s": "3/5", "request_id": "req-phase1-041"}
        prefix = frozen.unfreeze_to_json_dict(frozen.build_npz_prefix_handoff(
            **spec)["prefix_handoff"])
        replay, sources = replay_journal(
            journal["durable_journal_path"], journal["durable_journal_sha256"],
            allowed_horizons=runtime.HORIZONS, expected_caps=(576, 1152),
        )
        rows = {}
        for hz in runtime.HORIZONS:
            suffix = hz.replace("/", "_")
            actual = read(artifact_root / f"horizon_{suffix}.json")
            raw = frozen.build_worlds(prefix, horizon_s=hz)
            built = frozen.translate_world_bundle_for_provenance_039(raw, prefix=prefix)
            expected, old_stream = stream_candidates(
                frozen.frozen_build_candidates, actual["normalized_world_bundle"])
            accelerated, new_stream = stream_candidates(optimized, actual["normalized_world_bundle"])
            comparison = {
                "raw_world_bundle": compare_semantics("raw_world_bundle", built["raw_world_bundle"],
                                                        actual["raw_world_bundle"]),
                "normalized_world_bundle": compare_semantics("normalized_world_bundle",
                   built["normalized_world_bundle"], actual["normalized_world_bundle"]),
                "candidate_bundle": compare_semantics("candidate_bundle", expected,
                                                        actual["candidate_bundle"]),
            }
            same_candidate = digest(expected) == digest(accelerated) == digest(actual["candidate_bundle"])
            final_events = (sources[hz][-1]["event_type"] == "matrix_completed"
                            and replay.mappers[hz].done
                            and replay.horizons_state[hz]["horizon_complete_payload"] is not None)
            stream_ok = (old_stream == new_stream
                         and old_stream["records"] == expected["ledger"]["excluded_count"]
                         and expected["ledger"]["exclusion_stream_digest_sha256"]
                         == new_stream["sha256"]
                         == actual["candidate_bundle"]["ledger"]["exclusion_stream_digest_sha256"])
            provenance_ok = links(actual["raw_world_bundle"], actual["normalized_world_bundle"],
                                  actual["candidate_bundle"])
            rows[hz] = {"semantic_comparisons": comparison, "frozen_exclusion_stream": old_stream,
                        "optimized_exclusion_stream": new_stream, "pass": bool(
                            same_candidate and final_events and stream_ok and provenance_ok
                            and all(item["equal"] for item in comparison.values())),
                        "equal_candidate_on_exact_world_bundle": same_candidate,
                        "complete_replay": final_events, "stream_equal": stream_ok,
                        "provenance_links_valid": provenance_ok}
            print(workload, hz, rows[hz], flush=True)
        pid_alive = _is_pid_alive_win32(run["observed_resources"]["worker_pid"])
        reports[workload] = {
            "pass": not pid_alive and index == sealed_index and all(row["pass"] for row in rows.values())
                    and replay.head_sha256 == journal["head_sha256"],
            "horizons": rows, "fixture_index_equals_sealed": index == sealed_index,
            "journal_head_equal": replay.head_sha256 == journal["head_sha256"],
            "worker_pid_alive_at_review": pid_alive,
        }
    write(output / "raw_semantics_and_streams.json", reports)
    return 0 if all(report["pass"] for report in reports.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())

