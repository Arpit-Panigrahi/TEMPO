"""Bounded hash-only preservation, prior-marker, and READY_042 audit for Phase 1 (042) acceptance.

Performs opaque SHA-256 byte-stream hashing bounded by 2 GiB per pass (no raw data parsing).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set

REPO_ROOT = Path(__file__).resolve().parents[5]
ACCEPTANCE_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = ACCEPTANCE_DIR / "evidence"
EXPECTED_GIT_HEAD = "45337adf42b6a40a453b9628059c8e3caf78fc55"
MAX_PASS_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB per pass
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)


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


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _collect_scoped_paths(*, include_041: bool = False, include_042_non_acc: bool = False) -> Dict[str, Any]:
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

    p041_paths: Set[str] = set()
    if include_041:
        for sub in ("evaluation", "candidates", "runtime"):
            sdir = REPO_ROOT / "v3/rton/empirical/phase1_041" / sub
            if sdir.is_dir():
                for fp in sdir.rglob("*"):
                    if fp.is_file() and "__pycache__" not in fp.parts:
                        rel = fp.relative_to(REPO_ROOT).as_posix()
                        p041_paths.add(rel)
                        all_paths.add(rel)

    p042_paths: Set[str] = set()
    if include_042_non_acc:
        d042 = REPO_ROOT / "v3/rton/empirical/phase1_042"
        if d042.is_dir():
            for fp in d042.rglob("*"):
                if fp.is_file() and "__pycache__" not in fp.parts:
                    rel = fp.relative_to(REPO_ROOT).as_posix()
                    if not rel.startswith("v3/rton/empirical/phase1_042/acceptance/"):
                        p042_paths.add(rel)
                        all_paths.add(rel)

    return {
        "all_paths": sorted(all_paths),
        "prior_hashes": prior_hashes,
        "groups_036": groups_036,
        "r10c_deps": r10c_deps,
        "r10c_owned": r10c_owned,
        "p041_paths": sorted(p041_paths),
        "p042_paths": sorted(p042_paths),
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


def verify_ready_marker(marker_rel: str, *, base_sub_rel: Optional[str] = None) -> Dict[str, Any]:
    """Verify a READY_*.json marker atomically: status=='READY' and all declared file SHA-256 hashes match."""
    mpath = (REPO_ROOT / marker_rel).resolve()
    if not mpath.is_file():
        return {"present": False, "ready": False, "path": marker_rel}
    raw = mpath.read_bytes()
    marker_sha = hashlib.sha256(raw).hexdigest()
    try:
        mdata = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        return {"present": True, "ready": False, "path": marker_rel, "parse_error": str(exc)}

    status = mdata.get("status")
    declared = (
        mdata.get("files_sha256")
        or mdata.get("file_hashes")
        or mdata.get("owned_files_sha256")
        or mdata.get("hashes")
        or {}
    )
    norm_decl: Dict[str, str] = {}
    invalid_entries: List[str] = []
    if isinstance(declared, Mapping):
        for k, v in declared.items():
            sha_val = v.get("sha256") if isinstance(v, Mapping) else v
            if type(k) is not str or type(sha_val) is not str or not _HEX64_RE.fullmatch(sha_val):
                invalid_entries.append(str(k))
                continue
            kp = k.replace("\\", "/")
            if not kp.startswith("v3/") and base_sub_rel:
                kp = f"{base_sub_rel.rstrip('/')}/{kp}"
            norm_decl[kp] = sha_val

    actual_hashes: Dict[str, str] = {}
    for rel in norm_decl:
        fp = (REPO_ROOT / rel).resolve()
        if fp.is_file() and _is_safe_path(fp):
            actual_hashes[rel] = _sha256_file(fp)

    cmp_res = _compare_expected(actual_hashes, norm_decl)
    dep_check: Optional[Dict[str, Any]] = None
    deps = mdata.get("dependencies_sha256")
    if isinstance(deps, Mapping) and deps:
        dep_norm = {str(k).replace("\\", "/"): str(v) for k, v in deps.items()}
        dep_actual = {
            rel: _sha256_file((REPO_ROOT / rel).resolve())
            for rel in dep_norm
            if (REPO_ROOT / rel).is_file()
        }
        dep_check = _compare_expected(dep_actual, dep_norm)

    is_ready = (
        status == "READY"
        and len(norm_decl) > 0
        and not invalid_entries
        and cmp_res["mismatch_count"] == 0
        and cmp_res["missing_count"] == 0
        and (dep_check is None or (dep_check["mismatch_count"] == 0 and dep_check["missing_count"] == 0))
    )
    return {
        "present": True,
        "ready": is_ready,
        "status": status,
        "path": marker_rel,
        "marker_sha256": marker_sha,
        "invalid_entries": invalid_entries,
        "comparison": cmp_res,
        "dependencies_comparison": dep_check,
        "raw": mdata,
    }


def find_ready_042_marker() -> Optional[Path]:
    """Locate READY_042.json under v3/rton/empirical/phase1_042/ (excluding acceptance)."""
    base = REPO_ROOT / "v3/rton/empirical/phase1_042"
    if not base.is_dir():
        return None
    candidates = [
        p
        for p in sorted(base.rglob("READY_042.json"))
        if "acceptance" not in p.relative_to(base).parts
    ]
    return candidates[0] if candidates else None


def run_pre_audit() -> Dict[str, Any]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    head_res = _run_cmd(["git", "rev-parse", "HEAD"])
    status_res = _run_cmd(["git", "status", "--porcelain=v1", "--untracked-files=all"])
    pres_cli = _run_cmd([sys.executable, "-B", "-m", "v3.rton.acceptance.run_acceptance", "--check-preservation", "--oracle-only"])

    scope = _collect_scoped_paths(include_041=True, include_042_non_acc=False)
    snap = _bounded_hash_paths(scope["all_paths"], priority_prefixes=("v3/rton/",))

    prior_cmp = _compare_expected(snap["hashes"], scope["prior_hashes"])
    r10c_dep_cmp = _compare_expected(snap["hashes"], scope["r10c_deps"])
    r10c_own_cmp = _compare_expected(snap["hashes"], scope["r10c_owned"])
    group_cmps = {gname: _compare_expected(snap["hashes"], gmap) for gname, gmap in scope["groups_036"].items()}

    r11_markers = {
        sub: verify_ready_marker(
            f"v3/rton/empirical/phase1_041/{sub}/READY_041.json",
            base_sub_rel=f"v3/rton/empirical/phase1_041/{sub}",
        )
        for sub in ("evaluation", "candidates", "runtime")
    }
    for v in r11_markers.values():
        v.pop("raw", None)

    report = {
        "phase": "pre",
        "git_head": head_res["stdout"].strip(),
        "expected_git_head": EXPECTED_GIT_HEAD,
        "head_matches": head_res["stdout"].strip() == EXPECTED_GIT_HEAD,
        "git_status_line_count": len([ln for ln in status_res["stdout"].splitlines() if ln.strip()]),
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
            "r11_markers": r11_markers,
        },
        "hashes": snap["hashes"],
    }
    out_path = EVIDENCE_DIR / "pre_preservation_042.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    return report


def run_post_audit() -> Dict[str, Any]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    pre_path = EVIDENCE_DIR / "pre_preservation_042.json"
    if not pre_path.is_file():
        raise FileNotFoundError(f"Missing pre-run audit file: {pre_path}")
    pre_report = json.loads(pre_path.read_text(encoding="utf-8"))
    pre_hashes: Dict[str, str] = pre_report["hashes"]

    head_res = _run_cmd(["git", "rev-parse", "HEAD"])
    status_res = _run_cmd(["git", "status", "--porcelain=v1", "--untracked-files=all"])
    pres_cli = _run_cmd([sys.executable, "-B", "-m", "v3.rton.acceptance.run_acceptance", "--check-preservation", "--oracle-only"])

    scope = _collect_scoped_paths(include_041=True, include_042_non_acc=True)
    snap = _bounded_hash_paths(
        scope["all_paths"],
        priority_prefixes=("v3/rton/empirical/phase1_042/", "v3/rton/empirical/phase1_041/", "v3/rton/"),
    )

    prior_cmp = _compare_expected(snap["hashes"], scope["prior_hashes"])
    r10c_dep_cmp = _compare_expected(snap["hashes"], scope["r10c_deps"])
    r10c_own_cmp = _compare_expected(snap["hashes"], scope["r10c_owned"])
    group_cmps = {gname: _compare_expected(snap["hashes"], gmap) for gname, gmap in scope["groups_036"].items()}
    pre_vs_post_cmp = _compare_expected(snap["hashes"], pre_hashes)

    r11_markers = {
        sub: verify_ready_marker(
            f"v3/rton/empirical/phase1_041/{sub}/READY_041.json",
            base_sub_rel=f"v3/rton/empirical/phase1_041/{sub}",
        )
        for sub in ("evaluation", "candidates", "runtime")
    }
    for v in r11_markers.values():
        v.pop("raw", None)

    m042_path = find_ready_042_marker()
    r12_marker: Optional[Dict[str, Any]] = None
    if m042_path is not None:
        rel_m042 = m042_path.relative_to(REPO_ROOT).as_posix()
        rel_base = m042_path.parent.relative_to(REPO_ROOT).as_posix()
        r12_marker = verify_ready_marker(rel_m042, base_sub_rel=rel_base)
        r12_marker.pop("raw", None)

    report = {
        "phase": "post",
        "git_head": head_res["stdout"].strip(),
        "expected_git_head": EXPECTED_GIT_HEAD,
        "head_matches": head_res["stdout"].strip() == EXPECTED_GIT_HEAD,
        "git_status_line_count": len([ln for ln in status_res["stdout"].splitlines() if ln.strip()]),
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
            "r11_markers": r11_markers,
            "r12_marker": r12_marker,
        },
        "hashes": snap["hashes"],
    }
    out_path = EVIDENCE_DIR / "post_preservation_042.json"
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    return report


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bounded preservation & READY audit for Phase 1 (042)")
    parser.add_argument("--phase", choices=("pre", "verify-ready", "post"), required=True)
    args = parser.parse_args(argv)

    if args.phase == "verify-ready":
        m042 = find_ready_042_marker()
        if m042 is None:
            print(json.dumps({"present": False, "ready": False}, indent=2))
            return 2
        rel = m042.relative_to(REPO_ROOT).as_posix()
        res = verify_ready_marker(rel, base_sub_rel=m042.parent.relative_to(REPO_ROOT).as_posix())
        res.pop("raw", None)
        print(json.dumps(res, indent=2, sort_keys=True))
        return 0 if res["ready"] else 1

    rep = run_pre_audit() if args.phase == "pre" else run_post_audit()
    summary = {k: v for k, v in rep.items() if k != "hashes"}
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
