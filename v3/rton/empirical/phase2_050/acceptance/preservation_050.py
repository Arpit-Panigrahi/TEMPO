"""Verify earlier code and protocol hashes without opening raw or cache artifacts."""
import hashlib
import json
import os
import subprocess

from seals_050 import PHASE, ROOT, read, sha

HANDOFF = "45337adf42b6a40a453b9628059c8e3caf78fc55"
OBSERVED = "0d60361e9eec379898cbb2bb67270901d7c1c41c"


def git(*args):
    return subprocess.check_output(["git", "--no-optional-locks", *args], cwd=ROOT,
                                   env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})


def main():
    inventory = read(ROOT / "v3/rton/acceptance/final_036_v2/inventory.json")["expected"]
    scope = {}
    for group in ("protected", "historical", "oracle"):
        for name, value in inventory[group].items():
            parts = name.split("/")
            code_or_protocol = name.endswith((".py", ".md")) and parts[0] in {"v2", "v3", "src", "app"}
            if code_or_protocol and not {"data", "cache", ".git", "__pycache__"}.intersection(parts[:-1]):
                scope[name] = value
    current = {}
    for name in sorted(scope):
        path = ROOT / name
        if path.is_file() and path.resolve().is_relative_to(ROOT) and path.resolve() == path:
            current[name] = sha(path)
    first = PHASE.parent / "phase1_043/acceptance/Phase1_GATE_043.json"
    report = {
        "head": git("rev-parse", "HEAD").decode().strip(),
        "expected_head": OBSERVED,
        "status": git("status", "--short").decode().splitlines(),
        "tracked_worktree_or_index_diff": git("diff", "HEAD", "--name-only", "--no-ext-diff").decode().splitlines(),
        "phase1_gate_sha256": sha(first),
        "gitignore": {
            "handoff_sha256": hashlib.sha256(git("show", f"{HANDOFF}:.gitignore")).hexdigest(),
            "head_sha256": hashlib.sha256(git("show", "HEAD:.gitignore")).hexdigest(),
            "worktree_sha256": sha(ROOT / ".gitignore"),
        },
        "historical_code_protocol_expected": len(scope),
        "historical_code_protocol_current": current,
        "historical_code_protocol_missing": sorted(scope.keys() - current.keys()),
        "historical_code_protocol_mismatches": sorted(name for name in current if current[name] != scope[name]),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
