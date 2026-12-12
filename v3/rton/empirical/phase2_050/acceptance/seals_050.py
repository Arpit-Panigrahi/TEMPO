"""Read-only verification of manifest files confined to their owner directory."""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
PHASE = Path(__file__).resolve().parents[1]


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    def unique(pairs):
        mapping = dict(pairs)
        if len(mapping) != len(pairs):
            raise ValueError("Duplicate JSON key")
        return mapping

    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def verify(marker):
    if not marker.is_file():
        return {"status": "BLOCKED", "reason": "MISSING_MARKER"}
    marker_hash = sha(marker)
    try:
        record = read(marker)
        files = record.get("files_sha256", record.get("owned_files_sha256", record.get("sha256")))
        if not isinstance(files, dict) or not files:
            raise ValueError("Empty or invalid SHA map")
        folder = marker.parent.resolve()
        scope = folder.parent if marker.name == "SHA256_MANIFEST_043.json" else folder
        checked = set()
        mismatches = []
        for name, expected in files.items():
            if not isinstance(expected, str) or not re.fullmatch("[a-f0-9]{64}", expected):
                raise ValueError("Invalid manifest digest")
            relative = Path(name)
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("Unsafe manifest path")
            root_relative = relative.parts[:1] == ("v3",)
            path = ((ROOT if root_relative else folder) / relative).resolve()
            if not path.is_relative_to(scope) or path in checked or path == marker.resolve():
                raise ValueError("Out-of-scope, self-referential or duplicate manifest path")
            checked.add(path)
            if not path.is_file() or sha(path) != expected:
                mismatches.append(name)
        if marker.name == "READY_050.json":
            local_sources = {path.resolve() for path in folder.glob("*.py")}
            if not local_sources or not local_sources.issubset(checked):
                raise ValueError("Manifest does not seal all owner Python modules")
        stable = sha(marker) == marker_hash
        return {
            "status": "PASS" if stable and not mismatches else "FAIL",
            "marker_status": record.get("status"),
            "marker_sha256": marker_hash,
            "files_checked": len(checked),
            "mismatches": mismatches,
            "stable": stable,
        }
    except (OSError, KeyError, ValueError, TypeError) as exc:
        return {"status": "FAIL", "marker_sha256": marker_hash, "reason": str(exc)}


def snapshots():
    empirical = PHASE.parent
    markers = [
        path for version in ("041", "042", "043")
        for path in sorted((empirical / f"phase1_{version}").glob(f"*/READY_{version}.json"))
    ]
    markers.append(empirical / "phase1_043/acceptance/SHA256_MANIFEST_043.json")
    markers.extend(PHASE / owner / "READY_050.json" for owner in ("source", "model", "pilot"))
    return {str(path.relative_to(ROOT).as_posix()): verify(path) for path in markers}


if __name__ == "__main__":
    print(json.dumps(snapshots(), indent=2))




