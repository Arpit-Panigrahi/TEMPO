"""Pinned Phase 052 conditional admission for the frozen Phase 051 pilot."""
from pathlib import Path

from ...phase2_050.pilot.protocol_050 import Blocked, MATCH, digest, read_seal, strict_json
from ...phase2_051.pilot.admission_051 import (
    SCHEMA as PRIOR_SCHEMA, hex_digest, marker, validate_admission, verify_governance,
)

ROOT = Path(__file__).resolve().parents[1]
GOVERNANCE = "7818831d266be586ec1d390f08ab12a26b4a2b9c2fcede62027a09cc5c3e0027"
EARLY_MARKER = "ed6f02e5f1b780f2ca22745b5675968bb2904e30eeb63cc6900fbc1e33c50bd8"
POLICY = "9ceab64930e7be0c931e9dad2e9aa572672e41c62629f32fdede4680401b6aed"
SCHEMA = "rton.empirical.source_admission.v052"


def pinned_json(path, expected):
    with path.open("rb") as stream:
        raw = stream.read(2**20 + 1)
    if len(raw) > 2**20 or digest(raw) != expected:
        raise Blocked("SEALED_ARTIFACT_DIGEST_MISMATCH")
    return strict_json(raw)


def verified_policy():
    directory = ROOT / "acceptance"
    marker = pinned_json(directory / "EARLY_POLICY_READY_052.json", EARLY_MARKER)
    name = "DIAGNOSTIC_INDEX_POLICY_052.json"
    if marker["status"] != "READY" or marker["files_sha256"] != {name: POLICY}:
        raise Blocked("D_POLICY_MAP")
    return pinned_json(directory / name, POLICY)


def verify_source_code(directory, hashes):
    files = {path.name: path for path in directory.glob("*.py")}
    if ("index_052.py" not in files or not isinstance(hashes, dict)
            or files.keys() != {name for name in hashes if "/" not in name and name.endswith(".py")}):
        raise Blocked("SOURCE_CODE_MAP")
    for name, path in files.items():
        if path.resolve().parent != directory.resolve() or not hex_digest(hashes[name]):
            raise Blocked("SOURCE_CODE_PATH_OR_DIGEST")
        with path.open("rb") as stream:
            raw = stream.read(2**20 + 1)
        if len(raw) > 2**20 or digest(raw) != hashes[name]:
            raise Blocked("SOURCE_CODE_DIGEST_MISMATCH")


def verify_admission(request):
    if not request.get("admission") or not hex_digest(request.get("admission_sha256")):
        raise Blocked("D_ADMISSION_REQUIRED")
    path, index = Path(request["admission"]), Path(request["index"])
    if not path.is_absolute() or path.suffix != ".json" or not index.is_absolute():
        raise Blocked("ABSOLUTE_ADMISSION_AND_INDEX_PATHS_REQUIRED")
    source_root = (ROOT / "source").resolve()
    if source_root not in index.resolve().parents:
        raise Blocked("INDEX_OUTSIDE_A_SCOPE")
    admission, _ = read_seal(path, request["admission_sha256"])
    if not isinstance(admission, dict) or admission.get("schema") != SCHEMA:
        raise Blocked("D_ADMISSION_SCHEMA")
    validate_admission({**admission, "schema": PRIOR_SCHEMA}, index)
    if (admission["governance_sha256"], admission["checksum_resolution"],
            admission["checksum_resolution_sha256"]) != (GOVERNANCE, "authorized_policy_resolution", POLICY):
        raise Blocked("D_CONDITIONAL_POLICY_REQUIRED")
    policy = verified_policy()
    verify_governance(marker("governance", GOVERNANCE), admission)
    allowed, = policy["tracking_allowlist"]
    if (policy["match_id"] != MATCH or allowed["prior_local_sha256"] != admission["source_binding"]["tracking_sha256"]
            or allowed["stat_fingerprint"][2] != admission["index_source_bytes"]):
        raise Blocked("D_POLICY_TRACKING_MISMATCH")
    a_marker = source_root / "READY_052.json"
    if not a_marker.is_file():
        raise Blocked("DEPENDENCY_NOT_READY:source_052")
    source = pinned_json(a_marker, admission["source_marker_sha256"])
    if source.get("status") != "READY":
        raise Blocked("DEPENDENCY_BLOCKED:source_052")
    validate_source_release(source, source_root, index, admission)
    return admission


def validate_source_release(source, source_root, index, admission):
    hashes = source["files_sha256"]
    rel = index.resolve().relative_to(source_root)
    manifest_name = (rel / "manifest.json").as_posix()
    if (source.get("governance_sha256") != GOVERNANCE
            or source.get("policy_sha256") != POLICY
            or source.get("index_manifest_sha256") != admission["manifest_sha256"]
            or hashes.get(manifest_name) != admission["manifest_sha256"]):
        raise Blocked("SOURCE_RELEASE_ADMISSION_MISMATCH")
    verify_source_code(source_root, hashes)


def stage_access(request, admission):
    from time import time
    from ...phase2_051.pilot.adapter_051 import access_spec

    raw = access_spec(request)
    token = strict_json(raw)
    task = request["task"]
    purposes, window_key, length = {
        "selection": ({"rank", "prefix"}, "prefix", 3),
        "tactics": ({"prefix"}, "prefix", 3),
        "posthoc": ({"posthoc"}, "posthoc", 4),
    }[task]
    fields = {"schema", "source", "issued_at", "expires_at", "purposes", "windows"}
    if task == "posthoc":
        fields.add("decision_sha256")
    if (not isinstance(token, dict) or token.keys() != fields
            or token["schema"] != "rton.empirical.source_access.v051"
            or token["source"] != admission["source_binding"]
            or type(token["issued_at"]) is not int or type(token["expires_at"]) is not int
            or not token["issued_at"] <= time() < token["expires_at"] <= admission["expires_at"]
            or not isinstance(token["purposes"], list) or len(token["purposes"]) != len(purposes)
            or set(token["purposes"]) != purposes
            or not isinstance(token["windows"], dict) or token["windows"].keys() != {window_key}):
        raise Blocked("ACCESS_STAGE_BINDING")
    windows = token["windows"][window_key]
    if (not isinstance(windows, list)
            or any(not isinstance(row, list) or len(row) != length
                   or any(type(value) is not int for value in row) for row in windows)
            or len({tuple(row) for row in windows}) != len(windows)):
        raise Blocked("ACCESS_WINDOW_SHAPE")
    if task == "posthoc" and (not hex_digest(token["decision_sha256"])
                              or token["decision_sha256"] != request["decision_sha256"]):
        raise Blocked("ACCESS_POSTHOC_DECISION")
    return raw
