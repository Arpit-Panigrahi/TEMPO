"""Verify independently pinned evidence before importing or opening the index."""
from pathlib import Path
from time import time

from ...phase2_050.pilot.dependencies_050 import HEX, verify_manifest
from ...phase2_050.pilot.protocol_050 import Blocked, MATCH, read_seal, strict_json, verify_file_digest

BASE = Path(__file__).resolve().parent.parent
SCHEMA = "rton.empirical.source_admission.v051"
FIELDS = {"schema", "match_id", "kind", "index", "governance_sha256", "source_marker_sha256",
          "manifest_sha256", "source_binding", "index_wall_s", "index_source_bytes",
          "offline_verified", "offline_wall_s", "pitch_verified", "expires_at",
          "checksum_resolution", "checksum_resolution_sha256"}


def hex_digest(value):
    return isinstance(value, str) and HEX.fullmatch(value) is not None


def marker(component, sha):
    path = BASE / component / "READY_051.json"
    if not path.is_file():
        raise Blocked(f"DEPENDENCY_NOT_READY:{component}")
    verify_file_digest(path, sha, 2**20)
    payload = strict_json(path.read_bytes())
    if payload.get("status") != "READY":
        raise Blocked(f"DEPENDENCY_NOT_READY:{component}")
    return payload


def verify_admission(request):
    if not request.get("admission") or not hex_digest(request.get("admission_sha256")):
        raise Blocked("D_ADMISSION_REQUIRED")
    path = Path(request["admission"])
    if not path.is_absolute() or path.suffix.lower() != ".json" or not Path(request["index"]).is_absolute():
        raise Blocked("ABSOLUTE_ADMISSION_AND_INDEX_PATHS_REQUIRED")
    admission, _ = read_seal(path, request["admission_sha256"])
    validate_admission(admission, request["index"])
    verify_governance(marker("governance", admission["governance_sha256"]), admission)
    source = marker("source", admission["source_marker_sha256"])
    verify_source_code(source)
    if (source.get("governance_sha256") != admission["governance_sha256"]
            or source.get("index_manifest_sha256") != admission["manifest_sha256"]):
        raise Blocked("SOURCE_MARKER_ADMISSION_MISMATCH")
    if not Path(admission["index"]).is_relative_to((BASE / "source").resolve()):
        raise Blocked("INDEX_OUTSIDE_A_SCOPE")
    return admission


def validate_admission(admission, index):
    if not isinstance(admission, dict) or set(admission) != FIELDS:
        raise Blocked("D_ADMISSION_SCHEMA")
    if (admission["schema"], admission["match_id"], admission["kind"]) != (
        SCHEMA, MATCH, "idsse_tracking_measurement"
    ):
        raise Blocked("D_ADMISSION_IDENTITY")
    if admission["index"] != str(Path(index).resolve()):
        raise Blocked("D_ADMISSION_INDEX_PATH")
    binding = admission["source_binding"]
    required = {"kind", "match_id", "tracking_sha256", "index_sha256", "match_fingerprint_sha256"}
    if (not isinstance(binding, dict) or set(binding) != required
            or binding["kind"] != admission["kind"] or binding["match_id"] != MATCH
            or binding["index_sha256"] != admission["manifest_sha256"]):
        raise Blocked("D_ADMISSION_BINDING")
    if not all(hex_digest(value) for value in (
        admission["governance_sha256"], admission["source_marker_sha256"], admission["manifest_sha256"],
        binding["tracking_sha256"], binding["match_fingerprint_sha256"], admission["checksum_resolution_sha256"],
    )):
        raise Blocked("D_ADMISSION_DIGEST")
    if admission["checksum_resolution"] not in ("official_verified", "authorized_policy_resolution"):
        raise Blocked("D_BL2_CHECKSUM_UNRESOLVED")
    if (type(admission["expires_at"]) is not int or time() >= admission["expires_at"]
            or admission["offline_verified"] is not True or admission["pitch_verified"] is not True):
        raise Blocked("D_ADMISSION_VERIFICATION_OR_EXPIRY")
    if (type(admission["index_wall_s"]) not in (float, int)
            or not 0 < admission["index_wall_s"] <= 600
            or type(admission["offline_wall_s"]) not in (float, int)
            or not 0 <= admission["offline_wall_s"] < 1200 - admission["index_wall_s"]
            or type(admission["index_source_bytes"]) is not int
            or not 0 < admission["index_source_bytes"] <= 2**31):
        raise Blocked("D_ADMISSION_INDEX_BUDGET")


def verify_source_code(source):
    directory = BASE / "source"
    hashes = next((source[k] for k in ("sha256", "files_sha256", "artifacts", "sha256_map")
                   if isinstance(source.get(k), dict)), {})
    paths = tuple(directory.glob("*.py"))
    if not any(path.name == "index_051.py" for path in paths):
        raise Blocked("SOURCE_ENTRYPOINT_NOT_SEALED")
    for path in paths:
        if not hex_digest(hashes.get(path.name)) or path.resolve().parent != directory.resolve():
            raise Blocked("SOURCE_ENTRYPOINT_NOT_SEALED")
        verify_file_digest(path, hashes[path.name], 2**20)


def verify_model():
    return verify_manifest(BASE.parent / "phase2_050" / "model", "model_050",
                           "0cfa578a297df3e33425cb27320404da228658d2e024daed9f16bc4afb2b9d70")



def verify_governance(governance, admission):
    directory = BASE / "governance"
    if (governance.get("phase1_formal_status") != "PASS"
            or governance.get("real_index_status") != "AUTHORIZED_PENDING_A_VERIFICATION"):
        raise Blocked("GOVERNANCE_SCOPE_OR_CLOSURE")
    for name in ("INDEX_ALLOWLIST_051.json", "PHASE1_CLOSURE_051.json"):
        path = directory / name
        sha = governance["files_sha256"][name]
        verify_file_digest(path, sha, 2**20)
    closure = strict_json((directory / "PHASE1_CLOSURE_051.json").read_bytes())
    if closure.get("phase1_accepted") is not True:
        raise Blocked("GOVERNANCE_CLOSURE_MISSING")
    allowlist = strict_json((directory / "INDEX_ALLOWLIST_051.json").read_bytes())
    matches = allowlist["tracking_allowlist"]
    if (allowlist["match_id"] != MATCH or allowlist["scope"] != "A offline indexing only"
            or allowlist["deny_all_other_payload_paths"] is not True or len(matches) != 1
            or matches[0]["prior_local_sha256"] != admission["source_binding"]["tracking_sha256"]
            or matches[0]["stat_fingerprint"][2] != admission["index_source_bytes"]):
        raise Blocked("GOVERNANCE_TRACKING_SCOPE_MISMATCH")


