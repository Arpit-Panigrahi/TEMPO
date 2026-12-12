"""Bounded read-only preservation snapshots for R13-C."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from v3.rton.empirical.phase1_042.acceptance.audit_042 import (
    REPO_ROOT, _bounded_hash_paths, _compare_expected,
)
from v3.rton.empirical.phase1_043.acceptance.benchmark_review import HERE, PHASE, write

EMP = PHASE.parent
OLD = "45337adf42b6a40a453b9628059c8e3caf78fc55"
HEAD = "0d60361e9eec379898cbb2bb67270901d7c1c41c"


def read(path):
    return json.loads(path.read_bytes())


def rel(path):
    return path.relative_to(REPO_ROOT).as_posix()


def git(*args):
    return subprocess.run(["git", "--no-pager", *args], cwd=REPO_ROOT,
                          env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
                          capture_output=True, check=True).stdout


def main():
    output, phase = Path(sys.argv[1]).resolve(), sys.argv[2]
    prior = EMP / "phase1_041/acceptance/evidence/post_preservation_041.json"
    old_acceptance = EMP / "phase1_042/acceptance"
    groups_index = REPO_ROOT / "v3/rton/acceptance/final_036_v2/inventory.json"
    prior_042 = old_acceptance / "evidence/post_preservation_042.json"
    scope = {"R11_6088": read(prior)["hashes"], "R12B_6327": read(prior_042)["hashes"],
             **read(groups_index)["expected"]}
    evidence_paths = {rel(p) for p in [prior, prior_042, groups_index]}
    evidence_paths.update(rel(p) for p in old_acceptance.rglob("*")
                          if p.is_file() and p.suffix in {".py", ".json", ".txt", ".exit", ".md"}
                          and not any(part.startswith("_tmp") for part in p.relative_to(old_acceptance).parts))
    for folder, label, version in ((PHASE / "runtime", "R13A", "043"),
                                   (PHASE / "coverage", "R13B", "043"),
                                   (EMP / "phase1_042/runtime", "R12A", "042")):
        marker = folder / f"READY_{version}.json"
        evidence_paths.add(rel(marker))
        scope[label] = {
            rel((REPO_ROOT / name if name.replace("\\", "/").startswith("v3/")
                 else folder / name).resolve()): sha
            for name, sha in read(marker)["files_sha256"].items()
        }
    runtime = PHASE / "runtime"
    for edge in ("pre", "post"):
        manifest = runtime / f"preservation_{edge}_043.json"
        evidence_paths.add(rel(manifest))
        scope[f"A_preservation_{edge}"] = read(manifest)["hashes"]
    regression_paths = [EMP / "phase1_041/acceptance/evidence" / name
                        for name in ("pytest_v2_041.txt", "pytest_v2_041.exit",
                                     "pytest_v3_core_041.txt", "pytest_v3_core_041.exit")]
    evidence_paths.update(rel(p) for p in regression_paths)
    paths = evidence_paths.union(*(set(files) for files in scope.values()))
    # The expressly requested historical preservation check is byte hashing only.
    priority = (".gitignore", "v3/")
    if phase == "post":
        required = {"R11_6088", "historical", "oracle", "protected", "R13A", "R13B"}
        priority = tuple(sorted(evidence_paths.union(*(scope[key].keys() for key in required))))
    snapshot = _bounded_hash_paths(paths, priority)
    hashes = snapshot["hashes"]
    comparisons = {key: _compare_expected(hashes, expected) for key, expected in scope.items()}
    old = git("show", f"{OLD}:.gitignore")
    new = git("show", "HEAD:.gitignore")
    git_record = {
        "approved": OLD, "head": git("rev-parse", "HEAD").decode().strip(),
        "parents": git("show", "-s", "--format=%P", "HEAD").decode().strip().split(),
        "expected_observed": HEAD,
        "subject": git("show", "-s", "--format=%s", "HEAD").decode().strip(),
        "old_blob_sha256": hashlib.sha256(old).hexdigest(),
        "new_blob_sha256": hashlib.sha256(new).hexdigest(),
        "worktree_sha256": hashes[".gitignore"],
        "diff": git("diff", "--no-ext-diff", "--no-textconv", OLD, "HEAD", "--", ".gitignore").decode(),
        "ancestor": git("merge-base", "--is-ancestor", OLD, "HEAD") == b"",
    }
    regression_evidence = {rel(p): {
        "head_blob_sha256": hashlib.sha256(git("show", f"HEAD:{rel(p)}")).hexdigest(),
        "worktree_sha256": hashes.get(rel(p)),
    } for p in regression_paths}
    scratch = runtime / "_worker_scratch"
    write(output / f"preservation_{phase}.json",
          {"snapshot": snapshot, "comparisons": comparisons, "git": git_record,
           "regression_evidence": regression_evidence,
           "scratch": sorted(rel(p) for p in scratch.rglob("*"))})
    print(phase, snapshot["hashed_count"], snapshot["bytes_read"], snapshot["skipped_count"], flush=True)
    print({key: (item["matched_count"], item["mismatch_count"], item["missing_count"])
           for key, item in comparisons.items()}, flush=True)


if __name__ == "__main__":
    main()


