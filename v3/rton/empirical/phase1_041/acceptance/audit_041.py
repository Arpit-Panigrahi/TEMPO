"""Bounded hash-only preservation & baseline audit for TEMPO V3 Phase 1 (041) acceptance.

Performs opaque SHA-256 byte-stream hashing bounded by 2 GiB per pass (no raw data parsing).
Covers:
- Git HEAD and porcelain status
- Original frozen oracle (6) and protected legacy (274) gate via ``run_acceptance --check-preservation --oracle-only``
- Scoped prior inventory from ``v3/rton/acceptance/final_037_v2/run1/pre.json`` and ``final_036_v2/inventory.json``
- All 28 R10-C dependencies and ``pipeline_040`` files
- Latest accepted source manifests
- Post-run A/B/C ``phase1_041/{evaluation,candidates,runtime}`` files
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Set

REPO_ROOT = Path(__file__).resolve().parents[5]
ACCEPTANCE_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = ACCEPTANCE_DIR / "evidence"
EXPECTED_GIT_HEAD = "45337adf42b6a40a453b9628059c8e3caf78fc55"
MAX_PASS_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB per pass


def _is_safe_path(path: Path) -> bool:
    try:
        resolved = path.resolve()
        if not resolved.is_relative_to(REPO_ROOT):
            return False
    except OSError:
        return False
    for p in (path, *path.parents):
        if p.exists():
            try:
                attrs = p.lstat().st_file_attributes
                if attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    return False
            except OSError:
                return False
        if p == REPO_ROOT:
            break
    return True


def _run_cmd(args: List[str]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    proc = subprocess.run(
        args,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    return {
        "command": args,
        "exit": proc.returncode,
        "seconds": time.perf_counter() - t0,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def _load_json(rel_path: str) -> Any:
    return json.loads((REPO_ROOT / rel_path).read_text(encoding="utf-8"))


def _collect_scoped_paths(include_abc: bool = False) -> Dict[str, Any]:
    prior_pre = _load_json("v3/rton/acceptance/final_037_v2/run1/pre.json")
    prior_hashes: Dict[str, str] = dict(prior_pre.get("hashes", {}))

    inv_036 = _load_json("v3/rton/acceptance/final_036_v2/inventory.json")
    groups_036: Dict[str, Dict[str, str]] = inv_036.get("expected", {})

    r10c_manifest = _load_json("v3/rton/empirical/pipeline_040/evidence_040/integrity_manifest.json")
    r10c_deps: Dict[str, str] = dict(r10c_manifest.get("dependencies_post_sha256", {}))
    r10c_owned: Dict[str, str] = dict(r10c_manifest.get("owned_files_sha256", {}))

    manifest_paths = [
        "v3/rton/integration/evidence_034/final-manifest.json",
        "v3/rton/baselines/MANIFEST_034.json",
        "v3/rton/quality_gate/MANIFEST_033.json",
        "v3/rton/kinematics/MANIFEST_033.json",
        "v3/rton/acceptance/MANIFEST_034.json",
        "v3/rton/empirical/acceptance/evidence_039/hashes_039.json",
        "v3/rton/empirical/eligibility/npz_bridge_evidence_040/integrity_manifest.json",
        "v3/rton/empirical/scenarios/candidate_evidence_040/owned-after.json",
        "v3/rton/empirical/pipeline_040/evidence_040/integrity_manifest.json",
    ]

    all_paths: Set[str] = set(prior_hashes.keys()) | set(r10c_deps.keys()) | set(r10c_owned.keys()) | set(manifest_paths)
    for grp in groups_036.values():
        all_paths.update(grp.keys())

    # Include any files in frozen core dirs and empirical R08-R10 source dirs
    for rel_dir in (
        "v3/rton/physics",
        "v3/rton/engine",
        "v3/rton/integration",
        "v3/rton/kinematics",
        "v3/rton/quality_gate",
        "v3/rton/baselines",
        "v3/rton/oracle",
        "v3/rton/empirical/storage",
        "v3/rton/empirical/eligibility",
        "v3/rton/empirical/scenarios",
        "v3/rton/empirical/acceptance",
        "v3/rton/empirical/pipeline_040",
    ):
        dpath = REPO_ROOT / rel_dir
        if dpath.is_dir():
            for fp in dpath.rglob("*"):
                if fp.is_file() and "__pycache__" not in fp.parts and not fp.name.startswith("_tmp_"):
                    if fp.suffix in (".py", ".json", ".md", ".txt"):
                        all_paths.add(fp.relative_to(REPO_ROOT).as_posix())

    abc_paths: Set[str] = set()
    if include_abc:
        for sub in ("evaluation", "candidates", "runtime"):
            sdir = REPO_ROOT / "v3/rton/empirical/phase1_041" / sub
            if sdir.is_dir():
                for fp in sdir.rglob("*"):
                    if fp.is_file() and "__pycache__" not in fp.parts:
                        rel = fp.relative_to(REPO_ROOT).as_posix()
                        abc_paths.add(rel)
                        all_paths.add(rel)

    return {
        "all_paths": sorted(all_paths),
        "prior_hashes": prior_hashes,
        "groups_036": groups_036,
        "r10c_deps": r10c_deps,
        "r10c_owned": r10c_owned,
        "abc_paths": sorted(abc_paths),
    }


def _bounded_hash_paths(paths: Iterable[str], priority_prefixes: Iterable[str]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    used_bytes = 0
    hashes: Dict[str, str] = {}
    skipped: List[Dict[str, Any]] = []
    priority_list = tuple(priority_prefixes)

    ordered = sorted(
        paths,
        key=lambda s: (not any(s.startswith(pref) for pref in priority_list), s),
    )
    for rel in ordered:
        p = REPO_ROOT / rel
        if ".env" in p.name.lower() or "secret" in rel.lower():
            skipped.append({"path": rel, "reason": "secret_excluded"})
            continue
        if not _is_safe_path(p):
            skipped.append({"path": rel, "reason": "unsafe_path_or_reparse"})
            continue
        if not p.is_file():
            skipped.append({"path": rel, "reason": "missing"})
            continue
        size = p.stat().st_size
        if used_bytes + size > MAX_PASS_BYTES:
            skipped.append({"path": rel, "size": size, "reason": "2GiB_pass_budget_exceeded"})
            continue
        h = hashlib.sha256()
        complete = True
        with p.open("rb") as fh:
            while True:
                if used_bytes >= MAX_PASS_BYTES:
                    complete = False
                    break
                chunk = fh.read(min(1024 * 1024, MAX_PASS_BYTES - used_bytes))
                if not chunk:
                    break
                h.update(chunk)
                used_bytes += len(chunk)
        if complete:
            hashes[rel] = h.hexdigest()
        else:
            skipped.append({"path": rel, "size": size, "reason": "stream_budget_exhausted"})

    return {
        "hashes": hashes,
        "hashed_count": len(hashes),
        "skipped": skipped,
        "skipped_count": len(skipped),
        "bytes_read": used_bytes,
        "max_pass_bytes": MAX_PASS_BYTES,
        "seconds": time.perf_counter() - t0,
    }


def _compare_expected(actual: Dict[str, str], expected: Dict[str, str]) -> Dict[str, Any]:
    mismatches = []
    missing = []
    matched = 0
    for rel, exp_hash in sorted(expected.items()):
        if rel not in actual:
            missing.append(rel)
        elif actual[rel] != exp_hash:
            mismatches.append({"path": rel, "expected": exp_hash, "actual": actual[rel]})
        else:
            matched += 1
    return {
        "expected_count": len(expected),
        "matched_count": matched,
        "mismatch_count": len(mismatches),
        "missing_count": len(missing),
        "mismatches": mismatches,
        "missing": missing,
    }


def run_pre_audit() -> Dict[str, Any]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    head_res = _run_cmd(["git", "rev-parse", "HEAD"])
    status_res = _run_cmd(["git", "status", "--porcelain=v1", "--untracked-files=all"])
    pres_cli = _run_cmd([sys.executable, "-B", "-m", "v3.rton.acceptance.run_acceptance", "--check-preservation", "--oracle-only"])

    scope = _collect_scoped_paths(include_abc=False)
    snap = _bounded_hash_paths(
        scope["all_paths"],
        priority_prefixes=("v3/rton/",),
    )

    prior_cmp = _compare_expected(snap["hashes"], scope["prior_hashes"])
    r10c_dep_cmp = _compare_expected(snap["hashes"], scope["r10c_deps"])
    r10c_own_cmp = _compare_expected(snap["hashes"], scope["r10c_owned"])
    group_cmps = {
        gname: _compare_expected(snap["hashes"], gmap)
        for gname, gmap in scope["groups_036"].items()
    }

    report = {
        "phase": "pre",
        "git_head": head_res["stdout"].strip(),
        "expected_git_head": EXPECTED_GIT_HEAD,
        "head_matches": head_res["stdout"].strip() == EXPECTED_GIT_HEAD,
        "git_status_line_count": len([ln for ln in status_res["stdout"].splitlines() if ln.strip()]),
        "git_status_stdout": status_res["stdout"],
        "oracle_preservation_cli": {
            "command": pres_cli["command"],
            "exit": pres_cli["exit"],
            "seconds": pres_cli["seconds"],
            "parsed_stdout": json.loads(pres_cli["stdout"]) if pres_cli["exit"] == 0 else None,
            "stderr": pres_cli["stderr"],
        },
        "snapshot": {
            "hashed_count": snap["hashed_count"],
            "skipped_count": snap["skipped_count"],
            "skipped": snap["skipped"],
            "bytes_read": snap["bytes_read"],
            "max_pass_bytes": snap["max_pass_bytes"],
            "seconds": snap["seconds"],
        },
        "comparisons": {
            "prior_final_037_v2_pre_5776": prior_cmp,
            "r10c_28_dependencies": r10c_dep_cmp,
            "r10c_owned_files": r10c_own_cmp,
            "final_036_v2_groups": group_cmps,
        },
        "hashes": snap["hashes"],
    }
    out_path = EVIDENCE_DIR / "pre_preservation_041.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    return report


def run_post_audit() -> Dict[str, Any]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    pre_path = EVIDENCE_DIR / "pre_preservation_041.json"
    if not pre_path.is_file():
        raise FileNotFoundError(f"Missing pre-run audit file: {pre_path}")
    pre_report = json.loads(pre_path.read_text(encoding="utf-8"))
    pre_hashes: Dict[str, str] = pre_report["hashes"]

    head_res = _run_cmd(["git", "rev-parse", "HEAD"])
    status_res = _run_cmd(["git", "status", "--porcelain=v1", "--untracked-files=all"])
    pres_cli = _run_cmd([sys.executable, "-B", "-m", "v3.rton.acceptance.run_acceptance", "--check-preservation", "--oracle-only"])

    scope = _collect_scoped_paths(include_abc=True)
    snap = _bounded_hash_paths(
        scope["all_paths"],
        priority_prefixes=("v3/rton/empirical/phase1_041/", "v3/rton/"),
    )

    prior_cmp = _compare_expected(snap["hashes"], scope["prior_hashes"])
    r10c_dep_cmp = _compare_expected(snap["hashes"], scope["r10c_deps"])
    r10c_own_cmp = _compare_expected(snap["hashes"], scope["r10c_owned"])
    group_cmps = {
        gname: _compare_expected(snap["hashes"], gmap)
        for gname, gmap in scope["groups_036"].items()
    }
    pre_vs_post_cmp = _compare_expected(snap["hashes"], pre_hashes)

    abc_hashes = {p: snap["hashes"][p] for p in scope["abc_paths"] if p in snap["hashes"]}

    # Verify sibling READY_041.json declared hashes if present
    marker_hash_checks: Dict[str, Any] = {}
    for sub in ("evaluation", "candidates", "runtime"):
        mpath = REPO_ROOT / "v3/rton/empirical/phase1_041" / sub / "READY_041.json"
        if not mpath.is_file():
            marker_hash_checks[sub] = {"present": False}
            continue
        mdata = json.loads(mpath.read_text(encoding="utf-8"))
        declared = mdata.get("file_hashes") or mdata.get("owned_files_sha256") or mdata.get("hashes") or {}
        if isinstance(declared, dict):
            # Normalize keys to repo-relative posix if needed
            norm_decl: Dict[str, str] = {}
            for k, v in declared.items():
                if isinstance(v, str):
                    kp = k.replace("\\", "/")
                    if not kp.startswith("v3/"):
                        kp = f"v3/rton/empirical/phase1_041/{sub}/{kp}"
                    norm_decl[kp] = v
            marker_hash_checks[sub] = {
                "present": True,
                "status": mdata.get("status"),
                "comparison": _compare_expected(snap["hashes"], norm_decl),
            }
        else:
            marker_hash_checks[sub] = {"present": True, "status": mdata.get("status"), "comparison": None}

    report = {
        "phase": "post",
        "git_head": head_res["stdout"].strip(),
        "expected_git_head": EXPECTED_GIT_HEAD,
        "head_matches": head_res["stdout"].strip() == EXPECTED_GIT_HEAD,
        "git_status_line_count": len([ln for ln in status_res["stdout"].splitlines() if ln.strip()]),
        "git_status_stdout": status_res["stdout"],
        "oracle_preservation_cli": {
            "command": pres_cli["command"],
            "exit": pres_cli["exit"],
            "seconds": pres_cli["seconds"],
            "parsed_stdout": json.loads(pres_cli["stdout"]) if pres_cli["exit"] == 0 else None,
            "stderr": pres_cli["stderr"],
        },
        "snapshot": {
            "hashed_count": snap["hashed_count"],
            "skipped_count": snap["skipped_count"],
            "skipped": snap["skipped"],
            "bytes_read": snap["bytes_read"],
            "max_pass_bytes": snap["max_pass_bytes"],
            "seconds": snap["seconds"],
        },
        "comparisons": {
            "pre_vs_post": pre_vs_post_cmp,
            "prior_final_037_v2_pre_5776": prior_cmp,
            "r10c_28_dependencies": r10c_dep_cmp,
            "r10c_owned_files": r10c_own_cmp,
            "final_036_v2_groups": group_cmps,
            "sibling_markers": marker_hash_checks,
        },
        "abc_hashes": abc_hashes,
        "hashes": snap["hashes"],
    }
    out_path = EVIDENCE_DIR / "post_preservation_041.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    return report


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bounded hash-only preservation audit for Phase 1 (041)")
    parser.add_argument("--phase", choices=("pre", "post"), required=True)
    args = parser.parse_args(argv)
    rep = run_pre_audit() if args.phase == "pre" else run_post_audit()
    summary = {k: v for k, v in rep.items() if k != "hashes" and k != "git_status_stdout"}
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
