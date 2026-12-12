"""Bind the independently reviewed 057 source release to the R21/058 continuation pilot."""
from pathlib import Path

from ...phase2_050.pilot.protocol_050 import Blocked, read_seal
from ...phase2_051.pilot.admission_051 import (
    SCHEMA as PRIOR_SCHEMA, hex_digest, marker, validate_admission, verify_governance,
)
from ...phase2_051.source.positions_051 import file_digest
from ...phase2_052.pilot.admission_052 import GOVERNANCE, pinned_json
from ...phase2_057.source.offline_057 import INDEX as INDEX_NAME, REPAIR_CODE
from ...phase2_057.source.pins_057 import CODE, HOME

SCHEMA = "rton.empirical.source_admission.v058"


def verify_admission(request):
    """Verify the sealed 058 admission and pinned 057 source release without opening raw data."""
    if not request.get("admission") or not hex_digest(request.get("admission_sha256")):
        raise Blocked("D_ADMISSION_REQUIRED")
    approval, index = Path(request["admission"]), Path(request["index"])
    if not approval.is_absolute() or approval.suffix.lower() != ".json" or not index.is_absolute():
        raise Blocked("ABSOLUTE_ADMISSION_AND_INDEX_PATHS_REQUIRED")
    admission, _ = read_seal(approval, request["admission_sha256"])
    if not isinstance(admission, dict) or admission.get("schema") != SCHEMA:
        raise Blocked("D_ADMISSION_SCHEMA")
    validate_admission({**admission, "schema": PRIOR_SCHEMA}, index)
    if index.resolve() != HOME / INDEX_NAME:
        raise Blocked("INDEX_OUTSIDE_A_SCOPE")
    path = HOME / "READY_057.json"
    if not path.is_file():
        raise Blocked("DEPENDENCY_NOT_READY:source_057")
    source = pinned_json(path, admission["source_marker_sha256"])
    if source["status"] != "READY":
        raise Blocked("DEPENDENCY_BLOCKED:source_057")
    if (admission["governance_sha256"], admission["checksum_resolution"], admission["checksum_resolution_sha256"]) != (
            GOVERNANCE, "authorized_policy_resolution", source["policy_sha256"]):
        raise Blocked("D_CONDITIONAL_POLICY_REQUIRED")
    verify_governance(marker("governance", GOVERNANCE), admission)
    manifest_sha = admission["manifest_sha256"]
    binding = admission["source_binding"]
    if (source["index_manifest_sha256"] != manifest_sha
            or source["files_sha256"][INDEX_NAME + "/manifest.json"] != manifest_sha
            or source["tracking_sha256"] != binding["tracking_sha256"]
            or source["index_source_bytes"] != admission["index_source_bytes"]
            or source["index_wall_s"] != admission["index_wall_s"]):
        raise Blocked("SOURCE_RELEASE_ADMISSION_MISMATCH")
    if any(file_digest(HOME / name) != source["files_sha256"].get(name) for name in CODE + REPAIR_CODE):
        raise Blocked("SOURCE_RELEASE_CODE_PIN")
    return admission
