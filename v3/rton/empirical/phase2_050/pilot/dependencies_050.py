"""Verify finalized sibling artifacts before importing their entry points."""
import importlib
import re
from pathlib import Path, PurePosixPath

from .protocol_050 import Blocked, digest, strict_json

ROOT = Path(__file__).resolve().parent.parent
MODULES = {"source": "adapter_050", "model": "model_050"}
HEX = re.compile(r"[0-9a-f]{64}")


def verify_manifest(directory, module, expected_marker=None):
    marker = directory / "READY_050.json"
    if not marker.is_file():
        raise Blocked(f"DEPENDENCY_NOT_READY:{directory.name}")
    raw = marker.read_bytes()
    actual = digest(raw)
    if expected_marker is not None and actual != expected_marker:
        raise Blocked(f"DEPENDENCY_MARKER_CHANGED:{directory.name}")
    data = strict_json(raw)
    maps = [data.get(key) for key in ("sha256", "files_sha256", "artifact_sha256",
                                     "owned_files_sha256", "artifacts", "files", "sha256_map")]
    hashes = next((value for value in maps if isinstance(value, dict)), {})
    for name, expected in hashes.items():
        rel = PurePosixPath(name)
        if rel.is_absolute() or ".." in rel.parts or ":" in name or "\\" in name:
            raise Blocked("INVALID_DEPENDENCY_MANIFEST_PATH")
        path = directory.joinpath(*rel.parts)
        if (not path.resolve().is_relative_to(directory.resolve()) or
                not isinstance(expected, str) or not HEX.fullmatch(expected) or
                not path.is_file() or digest(path.read_bytes()) != expected):
            raise Blocked(f"DEPENDENCY_ARTIFACT_MISMATCH:{directory.name}")
    local_python = {path.relative_to(directory).as_posix() for path in directory.rglob("*.py")}
    if f"{module}.py" not in hashes or not local_python.issubset(hashes) or marker.read_bytes() != raw:
        raise Blocked(f"DEPENDENCY_MANIFEST_INCOMPLETE:{directory.name}")
    return actual


def verify_dependencies(expected=None):
    return {key: verify_manifest(ROOT / key, module, None if expected is None else expected[key])
            for key, module in MODULES.items()}


def load_dependencies(expected):
    verify_dependencies(expected)
    return tuple(importlib.import_module(f"v3.rton.empirical.phase2_050.{key}.{module}")
                 for key, module in MODULES.items())
