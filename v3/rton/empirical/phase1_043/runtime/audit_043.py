"""Preservation snapshot over named, source-safe entries from the prior audit."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

base = Path("v3/rton/empirical/phase1_042")
prior = json.loads((base / "acceptance/evidence/post_preservation_042.json").read_text(encoding="utf-8-sig"))
marker = json.loads((base / "runtime/READY_042.json").read_text(encoding="utf-8-sig"))
safe = {".gitignore", "AGENTS.md"}
for name in prior["hashes"]:
    path = Path(name)
    if path.parts[0] in ("v2", "v3") and path.suffix == ".py" and not any(
        part.lower() in ("raw", "cache", "caches", "__pycache__", "secrets") or part.startswith(".env")
        for part in path.parts
    ):
        safe.add(path.as_posix())
for name in marker["files_sha256"]:
    path = Path(name)
    safe.add((path if path.parts[0] == "v3" else base / "runtime" / path).as_posix())
safe.update(p.as_posix() for p in (base / "acceptance").glob("*.py"))
safe.update(p.as_posix() for p in (base / "acceptance").glob("*.md"))
safe.update(p.as_posix() for p in (base / "acceptance/evidence").glob("*.json"))
safe.add((base / "acceptance/Phase1_GATE_042.json").as_posix())
approved = "45337adf42b6a40a453b9628059c8e3caf78fc55"
head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
result = {
    "approved": approved,
    "head": head,
    "parent": subprocess.check_output(["git", "rev-parse", "HEAD^"], text=True).strip(),
    "gitignore_blob_approved": subprocess.check_output(["git", "rev-parse", approved + ":.gitignore"], text=True).strip(),
    "gitignore_blob_head": subprocess.check_output(["git", "rev-parse", "HEAD:.gitignore"], text=True).strip(),
    "gitignore_diff": subprocess.check_output(
        ["git", "diff", "--no-ext-diff", "--no-color", "--full-index", approved, head, "--", ".gitignore"], text=True
    ),
    "hashes": {name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in sorted(safe)},
}
with Path(sys.argv[1]).open("x", encoding="utf-8") as stream:
    json.dump(result, stream, indent=2, sort_keys=True)
