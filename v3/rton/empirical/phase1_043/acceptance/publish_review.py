"""Assemble the independent verdict from captured evidence and seal fresh files."""
import hashlib
from pathlib import Path
import stat
import sys

from v3.rton.empirical.phase1_043.acceptance.preservation_review import HERE, REPO_ROOT, read, rel, write
from v3.rton.empirical.phase1_043.acceptance.sealed_review import log, nodeids


def file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def test_run(review, name):
    info, body = log(review / f"{name}.log")
    exit_info, code = log(review / f"{name}.exit")
    passed = nodeids("\n".join(line for line in body.splitlines() if " PASSED " in line))
    return {**info, "exit": int(code), "exit_sha256": exit_info["sha256"],
            "summary": body.strip().splitlines()[-1], "passed_nodeids": passed}


def assemble(review, bench):
    pre, post = (read(review / f"preservation_{phase}.json") for phase in ("pre", "post"))
    a, b = (read(review / name) for name in
            ("R13A_RECONCILIATION_043.json", "coverage_recomputed.json"))
    raw = read(bench / "raw_semantics_and_streams.json")
    benchmarks = {}
    for workload, semantics in raw.items():
        runtime = read(bench / workload / "runtime.json")
        frozen = read(bench / workload / "reference.json")
        fields = [comparison["match"] for row in frozen["horizons"].values()
                  for comparison in row["comparisons"].values()]
        resources = runtime["observed_resources"]
        benchmarks[workload] = {
            "pass": (runtime["bounded_pass"] and len(fields) == 12 and all(fields)
                     and all(row["worlds"] == 9 and row["semantics"]["config"]
                             for row in frozen["horizons"].values())
                     and semantics["pass"] and resources["worker_exit_code"] == 0
                     and not resources["terminated_by_watchdog"]),
            "bounded_outer_s": runtime["outer_walltime_s"],
            "bounded_anchor_s": resources["anchor_walltime_s"],
            "offline_frozen_s": frozen["offline_seconds"],
            "full_digest_fields": {"match": sum(fields), "total": len(fields)},
            "retained": [runtime["horizons"][hz]["retained"] for hz in ("2/5", "1/1", "2/1")],
            "pairs_per_method": sum(h["pairs"] for h in runtime["horizons"].values()),
            "baseline_blocks": sum(h["blocks"] for h in runtime["horizons"].values()),
            "peak_job_commit_bytes": resources["job_peak_memory_bytes"],
            "checkpoint_frames": runtime["checkpoint"]["frame_count"],
            "job_active_processes_at_exit": resources["job_active_processes_at_exit"],
            "raw_semantics_evidence": rel(bench / "raw_semantics_and_streams.json"),
            "runtime_evidence": rel(bench / workload / "runtime.json"),
            "frozen_evidence": rel(bench / workload / "reference.json"),
        }
    checks = {name: test_run(review, name) for name in ("targeted", "untraced_b")}
    _, collection = log(review / "collection.log")
    tests_ok = (all(run["exit"] == 0 for run in checks.values())
                and int(log(review / "collection.exit")[1]) == 0
                and len(checks["targeted"]["passed_nodeids"]) == 21
                and checks["untraced_b"]["passed_nodeids"] == b["runs"]["traced"]["passed_nodeids"]
                and set(nodeids(collection)) == set().union(
                    *(set(run["passed_nodeids"]) for run in checks.values())))
    pre_h, post_h = (data["snapshot"]["hashes"] for data in (pre, post))
    common = pre_h.keys() & post_h.keys()
    changed = sorted(path for path in common if pre_h[path] != post_h[path])
    release_scope = HERE.parent / "runtime"
    scope_pre, scope_post = (read(release_scope / f"preservation_{edge}_043.json")["hashes"]
                             for edge in ("pre", "post"))
    combined = {**pre_h, **post_h}
    a_scope_matches = sum(combined.get(key) == value for key, value in scope_pre.items())
    sealed_ok = all(
        data["comparisons"][key]["matched_count"] == expected
        for data in (pre, post) for key, expected in (("R13A", 160), ("R13B", 376)))
    expected = {"R11_6088": 6087, "historical": 5451, "oracle": 6, "protected": 273}
    prior_ok = all(post["comparisons"][k]["matched_count"] == v for k, v in expected.items())
    unexpected_mismatches = sorted({
        row["path"] for comparison in post["comparisons"].values()
        for row in comparison["mismatches"] if row["path"] != ".gitignore"})
    git = post["git"]
    known_drift = (git == pre["git"] and git["ancestor"] and git["head"] == git["expected_observed"]
                   and git["parents"] == [git["approved"]]
                   and git["worktree_sha256"] == git["new_blob_sha256"]
                   and post["comparisons"]["protected"]["mismatches"] == [{
                       "path": ".gitignore", "expected": git["old_blob_sha256"],
                       "actual": git["new_blob_sha256"]}])
    scratch = sorted(set(post["scratch"]) - set(pre["scratch"]))
    gates = {"A_reconciliation": a["pass"], "subprocess_coverage": b["pass"],
             "fresh_tests": tests_ok, "isolated_anchor_and_frozen_parity": all(
                 row["pass"] for row in benchmarks.values()),
             "seal_integrity": sealed_ok and scope_pre == scope_post and a_scope_matches == 416, "scoped_preservation": bool(
                 prior_ok and known_drift and not changed and not unexpected_mismatches)}
    technical = all(gates.values())
    return {
        "schema_version": "rton.empirical.phase1_043.independent_acceptance.v1",
        "review": "R13-C independent acceptance by Codex GPT-6.2 Sol",
        "engineering_verdict": ("ENGINEERING_TECHNICAL_PASS_PENDING_OWNER_PRESERVATION_APPROVAL"
                                if technical else "ENGINEERING_TECHNICAL_NO_GO"),
        "formal_phase1_verdict": "NO_GO_PENDING_OWNER_PRESERVATION_APPROVAL" if technical else "NO_GO",
        "phase1_accepted": False, "owner_preservation_approval": False,
        "real_tracking": "BLOCKED_EVALUATION",
        "gates": gates, "benchmarks": benchmarks,
        "fresh_tests": {"runs": checks, "distinct_collected": len(nodeids(collection)),
                        "counts_scope": "fresh node IDs only; no historical aggregate"},
        "coverage": {"executed": b["executed"], "executable": b["executable"],
                     "percent": b["percent"], "evidence": rel(review / "coverage_recomputed.json"),
                     "fresh_measurement": False, "independent_recomputation": True,
                     "parent_pids": b["parent_pids"], "final_worker_pids": b["final_worker_pids"]},
        "A_reconciliation": {"path": rel(review / "R13A_RECONCILIATION_043.json"),
                             "sha256": file_sha(review / "R13A_RECONCILIATION_043.json"),
                             "sealed_marker_sha256": a["marker_sha256"]},
        "preservation": {"git": git, "matched_pre_post_intersection": len(common) - len(changed),
                         "changed": changed, "A_preservation_union_matches": a_scope_matches, "pre_bytes": pre["snapshot"]["bytes_read"],
                         "post_bytes": post["snapshot"]["bytes_read"],
                         "pre_skips": pre["snapshot"]["skipped"], "post_skips": post["snapshot"]["skipped"],
                         "post_comparisons": post["comparisons"],
                         "pre_snapshot": rel(review / "preservation_pre.json"),
                         "post_snapshot": rel(review / "preservation_post.json"),
                         "additional_runtime_scratch": scratch,
                         "regression_evidence": post["regression_evidence"]},
        "reproduce": "& ./v3/rton/empirical/phase1_043/acceptance/run_review.ps1",
    }


def seal(gate):
    files = set(HERE.rglob("*"))
    files.update(REPO_ROOT / path for path in gate["preservation"]["additional_runtime_scratch"])
    skipped = []
    hashes = {}
    for path in sorted(files):
        if getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            skipped.append(rel(path))
        elif path.is_file():
            hashes[rel(path)] = file_sha(path)
    write(HERE / "SHA256_MANIFEST_043.json", {"review": gate["review"], "files_sha256": hashes,
                                           "unfollowed_reparse_points": skipped})


if __name__ == "__main__":
    if sys.argv[1] == "--seal":
        seal(read(HERE / "Phase1_GATE_043.json"))
    else:
        review, bench = (Path(arg).resolve() for arg in sys.argv[1:])
        write(HERE / "Phase1_GATE_043.json", assemble(review, bench))

