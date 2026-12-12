"""Governance preflight and authorization for the currently admitted synthetic path."""
from pathlib import Path

from .dependencies_050 import HEX, ROOT
from .protocol_050 import Blocked, MATCH, strict_json

PHASE1_GATE = ROOT.parent / "phase1_043" / "acceptance" / "Phase1_GATE_043.json"


def require_real_admission():
    gate = strict_json(PHASE1_GATE.read_bytes())
    if gate["formal_phase1_verdict"] == "NO_GO_PENDING_OWNER_PRESERVATION_APPROVAL":
        raise Blocked("FORMAL_PHASE1_NO_GO_PENDING_EXPLICIT_GITIGNORE_APPROVAL;REAL_SOURCE_ADMISSION_BLOCKED")
    raise Blocked("REAL_SOURCE_ADMISSION_BLOCKED")


def validate_request(spec):
    if spec["mode"] == "real" or spec["match_id"] == MATCH:
        require_real_admission()
    if spec["mode"] != "synthetic":
        raise Blocked("INVALID_EXECUTION_MODE")
    for key in ("source_sha256", "index_sha256"):
        if not HEX.fullmatch(spec[key]):
            raise Blocked("INVALID_SOURCE_OR_INDEX_DIGEST")
    if not spec["match_id"].startswith("synthetic"):
        raise Blocked("EXPLICIT_SYNTHETIC_MATCH_ID_REQUIRED")
    if not Path(spec["source_root"]).is_absolute():
        raise Blocked("ABSOLUTE_SYNTHETIC_SOURCE_ROOT_REQUIRED")
