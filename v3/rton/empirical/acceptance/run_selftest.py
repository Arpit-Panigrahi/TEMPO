"""Standalone synthetic self-test runner for v3/rton/empirical/acceptance.

Records pre/post git HEAD, pre/post SHA-256 hashes of frozen V3 modules and R07
specs, executes the synthetic acceptance harness and pytest suite with
``-p no:cacheprovider`` and a unique owned ``--basetemp``, and writes a fresh
evidence bundle without overwriting existing reports or logs.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

from v3.rton.empirical.acceptance.harness import run_synthetic_acceptance_suite

REPO_ROOT = Path(__file__).resolve().parents[4]
ACCEPTANCE_DIR = Path(__file__).resolve().parent

TRACKED_GLOBS = (
    "v3/rton/physics/*.py",
    "v3/rton/engine/*.py",
    "v3/rton/integration/*.py",
    "v3/rton/kinematics/*.py",
    "v3/rton/quality_gate/*.py",
    "v3/rton/baselines/*.py",
    "v3/rton/oracle/*.py",
    "v3/rton/empirical_prep/eligibility/*",
    "v3/rton/empirical_prep/scenarios/*",
    "v3/rton/empirical_prep/review/*",
    "v3/rton/acceptance/final_035_math/candidate_report.json",
    "v3/rton/empirical/acceptance/*.py",
    "v3/rton/empirical/acceptance/*.md",
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _collect_hashes() -> Dict[str, str]:
    hashes: Dict[str, str] = {}
    for pattern in TRACKED_GLOBS:
        for p in sorted(REPO_ROOT.glob(pattern)):
            if p.is_file():
                rel = p.relative_to(REPO_ROOT).as_posix()
                hashes[rel] = _sha256_file(p)
    return hashes


def _git_head() -> str:
    res = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _find_pycache() -> List[str]:
    found: List[str] = []
    for p in (REPO_ROOT / "v3" / "rton").rglob("__pycache__"):
        found.append(p.relative_to(REPO_ROOT).as_posix())
    return sorted(found)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run RTON empirical acceptance synthetic self-test")
    parser.add_argument("--basetemp", default=None, help="Unique owned pytest basetemp directory")
    parser.add_argument("--run-id", default=None, help="Unique evidence run ID")
    args = parser.parse_args(argv)

    run_id = args.run_id or dt.datetime.now(dt.timezone.utc).strftime("run_%Y%m%dT%H%M%SZ")
    evidence_dir = ACCEPTANCE_DIR / "evidence" / run_id
    if evidence_dir.exists():
        raise FileExistsError(f"Refusing to overwrite existing evidence directory: {evidence_dir}")
    evidence_dir.mkdir(parents=True, exist_ok=False)

    basetemp = args.basetemp or tempfile.mkdtemp(prefix=f"r08_d_{run_id}_")

    head_pre = _git_head()
    hashes_pre = _collect_hashes()

    suite_result = run_synthetic_acceptance_suite(include_frozen_production=True)

    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    pytest_cmd = [
        sys.executable,
        "-B",
        "-m",
        "pytest",
        "-p",
        "no:cacheprovider",
        "-v",
        "--basetemp",
        str(basetemp),
        "v3/rton/empirical/acceptance/test_acceptance_harness.py",
    ]
    proc = subprocess.run(
        pytest_cmd,
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )

    head_post = _git_head()
    hashes_post = _collect_hashes()
    drifted = [k for k in hashes_pre if hashes_post.get(k) != hashes_pre[k]]
    pycache_dirs = _find_pycache()

    (evidence_dir / "pytest_output.txt").write_text(
        proc.stdout + ("\n--- STDERR ---\n" + proc.stderr if proc.stderr else ""),
        encoding="utf-8",
    )
    (evidence_dir / "pytest_exit.txt").write_text(f"{proc.returncode}\n", encoding="utf-8")
    (evidence_dir / "selftest_report.json").write_text(
        json.dumps(suite_result, indent=2) + "\n",
        encoding="utf-8",
    )

    manifest = {
        "run_id": run_id,
        "head_pre": head_pre,
        "head_post": head_post,
        "head_unchanged": head_pre == head_post,
        "pytest_command": pytest_cmd,
        "pytest_returncode": proc.returncode,
        "basetemp": str(basetemp),
        "suite_overall_passed": suite_result["overall_passed"],
        "drifted_files": drifted,
        "pycache_dirs_under_v3_rton": pycache_dirs,
        "hashes_pre": hashes_pre,
        "hashes_post": hashes_post,
    }
    (evidence_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )

    print(
        json.dumps(
            {
                "run_id": run_id,
                "evidence_dir": str(evidence_dir),
                "head_post": head_post,
                "suite_overall_passed": suite_result["overall_passed"],
                "pytest_returncode": proc.returncode,
                "drifted_files": drifted,
                "pycache_dirs_under_v3_rton": pycache_dirs,
            },
            indent=2,
        )
    )
    return 0 if (suite_result["overall_passed"] and proc.returncode == 0 and not drifted) else 1


if __name__ == "__main__":
    raise SystemExit(main())
