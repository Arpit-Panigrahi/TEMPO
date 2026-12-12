"""Explicit versioned checked translation for world_bundle provenance (trajectories_039 -> provenance_039).

Resolves the schema conflict between:
- ``trajectories_039.build_worlds`` emitting ``provenance.diagnostics.world_complete``,
  ``provenance.diagnostics.world_quality_ok``, and ``provenance.source_prefix_digest``
- ``provenance_039.validate_world_bundle_provenance`` expecting
  ``provenance.diagnostics.complete``, ``provenance.diagnostics.quality_ok``,
  and ``provenance.source_prefix_digest_sha256``.

Rejects disagreement, duplicate aliases, missing evidence, forced flags, and
recasting of measurement-derived paths as independent declarations. Preserves
both raw original and normalized bundles and their SHA-256 digests alongside a
transformation manifest.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from typing import Any, Dict, List, Optional

from v3.rton.empirical.acceptance.provenance_039 import (
    PROPOSAL_ORIGIN_MEASUREMENT_DERIVED,
    WORLD_BUNDLE_SCHEMA_VERSION,
    compute_canonical_sha256,
)
from v3.rton.empirical.scenarios.trajectories_039 import compute_prefix_digest

WORLD_PROVENANCE_TRANSLATION_SCHEMA_VERSION = "rton.empirical.world_provenance_translation.040.v1"
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
_FORBIDDEN_INDEPENDENT_ORIGINS = frozenset(
    {"explicit_rational_declaration", "independent_synthetic_fixture"}
)


class WorldProvenanceTranslationError(ValueError):
    """Fail-closed exception raised when world provenance translation detects invalid or conflicting state."""

    def __init__(self, reason_codes: List[str], message: str = "") -> None:
        self.reason_codes = list(reason_codes)
        super().__init__(message or "; ".join(self.reason_codes))


def _contains_events_key(obj: Any) -> bool:
    if isinstance(obj, Mapping):
        if "events" in obj:
            return True
        return any(_contains_events_key(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(_contains_events_key(item) for item in obj)
    return False


def _to_native_copy(obj: Any) -> Any:
    if obj is None or type(obj) in (bool, int, str, float):
        return obj
    if isinstance(obj, Mapping):
        return {k: _to_native_copy(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_native_copy(item) for item in obj]
    return copy.deepcopy(obj)


def verify_prefix_digest_compatibility(prefix: Mapping[str, Any]) -> Dict[str, Any]:
    """Verify ``trajectories_039.compute_prefix_digest`` and ``provenance_039.compute_canonical_sha256`` agree."""
    if not isinstance(prefix, Mapping):
        raise WorldProvenanceTranslationError(["PREFIX_NOT_MAPPING"], "prefix must be a Mapping")
    try:
        traj_digest = compute_prefix_digest(prefix)
    except Exception as exc:
        raise WorldProvenanceTranslationError(
            ["TRAJECTORIES_PREFIX_DIGEST_FAILED"],
            f"trajectories_039.compute_prefix_digest failed: {exc}",
        ) from exc
    try:
        prov_digest = compute_canonical_sha256(prefix)
    except Exception as exc:
        raise WorldProvenanceTranslationError(
            ["PROVENANCE_PREFIX_DIGEST_FAILED"],
            f"provenance_039.compute_canonical_sha256 failed: {exc}",
        ) from exc

    if not _HEX64_RE.fullmatch(traj_digest) or not _HEX64_RE.fullmatch(prov_digest):
        raise WorldProvenanceTranslationError(["INVALID_PREFIX_DIGEST_FORMAT"])
    if traj_digest != prov_digest:
        raise WorldProvenanceTranslationError(
            ["PREFIX_DIGEST_ALGORITHM_DISAGREEMENT"],
            f"trajectories_039 ({traj_digest}) != provenance_039 ({prov_digest})",
        )
    return {
        "trajectories_039_compute_prefix_digest": traj_digest,
        "provenance_039_compute_canonical_sha256": prov_digest,
        "equal": True,
    }


def _append_unique(reasons: List[str], code: str) -> None:
    if code not in reasons:
        reasons.append(code)


def translate_world_bundle_for_provenance_039(
    raw_world_bundle: Mapping[str, Any],
    *,
    prefix: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Checked, non-mutating translation of ``trajectories_039`` world_bundle provenance for ``provenance_039``.

    Preserves the raw bundle & SHA-256, validates all aliases/evidence/flags without
    forcing any booleans, verifies prefix digest compatibility, and emits a normalized
    bundle plus transformation manifest.
    """
    if not isinstance(raw_world_bundle, Mapping):
        raise WorldProvenanceTranslationError(["WORLD_BUNDLE_NOT_MAPPING"])

    raw_copy = _to_native_copy(raw_world_bundle)
    reasons: List[str] = []

    if _contains_events_key(raw_copy):
        _append_unique(reasons, "EVENT_LEAKAGE_FORBIDDEN")

    if raw_copy.get("schema_version") != WORLD_BUNDLE_SCHEMA_VERSION:
        _append_unique(reasons, f"UNSUPPORTED_WORLD_BUNDLE_SCHEMA:{raw_copy.get('schema_version')!r}")

    status = raw_copy.get("status")
    if status == "BLOCKED_EVALUATION":
        _append_unique(reasons, "BLOCKED_EVALUATION")
        raise WorldProvenanceTranslationError(reasons, "Cannot translate BLOCKED_EVALUATION world_bundle")
    if status != "PROPOSALS_READY":
        _append_unique(reasons, f"INVALID_WORLD_BUNDLE_STATUS:{status!r}")

    prov = raw_copy.get("provenance")
    if not isinstance(prov, dict):
        _append_unique(reasons, "MISSING_WORLD_BUNDLE_PROVENANCE")
        raise WorldProvenanceTranslationError(reasons)

    # Reject recasting as independent observations or real-source leaks
    if prov.get("source_kind") != "synthetic_fixture" or prov.get("derived_from_real_match") is True:
        _append_unique(reasons, "REAL_SOURCE_OR_UNSUPPORTED_PROVENANCE")
    if prov.get("real_data_certified") is True:
        _append_unique(reasons, "REAL_DATA_CERTIFIED_FORBIDDEN")
    if prov.get("future_information_used") is True:
        _append_unique(reasons, "FUTURE_INFORMATION_USED_FORBIDDEN")
    if prov.get("events_exposed") is True:
        _append_unique(reasons, "EVENT_LEAKAGE_FORBIDDEN")
    for origin_key in ("path_origin", "origin", "proposal_origin"):
        if prov.get(origin_key) in _FORBIDDEN_INDEPENDENT_ORIGINS:
            _append_unique(reasons, "FORBIDDEN_RELABELING_MEASUREMENT_AS_INDEPENDENT")
    if (prov.get("proposal_origin") or prov.get("origin")) != PROPOSAL_ORIGIN_MEASUREMENT_DERIVED:
        _append_unique(reasons, "UNSUPPORTED_PROPOSAL_ORIGIN")
    if prov.get("inferred_from_measurements") is not True:
        _append_unique(reasons, "INFERRED_FROM_MEASUREMENTS_MUST_BE_TRUE")
    if prov.get("measurement_exact") is not False:
        _append_unique(reasons, "MEASUREMENT_EXACT_MUST_BE_FALSE")

    # Anchor & horizon agreement
    anchor_key = raw_copy.get("anchor_key")
    if prov.get("anchor_key") != anchor_key:
        _append_unique(reasons, "ANCHOR_KEY_DISAGREEMENT_BETWEEN_BUNDLE_AND_PROVENANCE")

    config = raw_copy.get("config")
    if not isinstance(config, dict):
        _append_unique(reasons, "MISSING_OR_INVALID_CONFIG")
    elif config.get("horizon") != raw_copy.get("horizon_s"):
        _append_unique(reasons, "HORIZON_DISAGREEMENT_BETWEEN_BUNDLE_AND_CONFIG")

    # Source prefix digest alias & value checks
    alias_keys = ("source_prefix_digest", "source_prefix_digest_sha256", "prefix_digest_sha256")
    present_prefix_keys = [k for k in alias_keys if k in prov]
    if len(present_prefix_keys) > 1:
        distinct_vals = {prov[k] for k in present_prefix_keys}
        if len(distinct_vals) > 1:
            _append_unique(reasons, "DISAGREEING_SOURCE_PREFIX_DIGEST_ALIASES")
        _append_unique(reasons, f"DUPLICATE_SOURCE_PREFIX_DIGEST_ALIASES:{present_prefix_keys}")
    if "source_prefix_digest" not in prov:
        _append_unique(reasons, "MISSING_SOURCE_PREFIX_DIGEST")
        source_prefix_digest = None
    else:
        source_prefix_digest = prov["source_prefix_digest"]
        if type(source_prefix_digest) is not str or not _HEX64_RE.fullmatch(source_prefix_digest):
            _append_unique(reasons, "INVALID_SOURCE_PREFIX_DIGEST")

    # Diagnostics schema, alias, and no-forced-flags checks
    diag = prov.get("diagnostics")
    if not isinstance(diag, dict):
        _append_unique(reasons, "MISSING_PROVENANCE_DIAGNOSTICS")
        raise WorldProvenanceTranslationError(reasons)

    if "complete" in diag:
        if "world_complete" in diag and diag["complete"] != diag["world_complete"]:
            _append_unique(reasons, "DISAGREEING_DIAGNOSTICS_COMPLETE_ALIAS")
        _append_unique(reasons, "DUPLICATE_DIAGNOSTICS_ALIAS:complete")
    if "quality_ok" in diag:
        if "world_quality_ok" in diag and diag["world_quality_ok"] != diag["world_quality_ok"]:
            _append_unique(reasons, "DISAGREEING_DIAGNOSTICS_QUALITY_OK_ALIAS")
        _append_unique(reasons, "DUPLICATE_DIAGNOSTICS_ALIAS:quality_ok")

    if "world_complete" not in diag:
        _append_unique(reasons, "MISSING_DIAGNOSTICS_EVIDENCE:world_complete")
    else:
        wc = diag["world_complete"]
        if type(wc) is not bool:
            _append_unique(reasons, "CORRUPT_DIAGNOSTICS_FLAG:world_complete")
        elif wc is not True:
            _append_unique(reasons, "DIAGNOSTICS_WORLD_COMPLETE_FALSE")

    if "world_quality_ok" not in diag:
        _append_unique(reasons, "MISSING_DIAGNOSTICS_EVIDENCE:world_quality_ok")
    else:
        wq = diag["world_quality_ok"]
        if type(wq) is not bool:
            _append_unique(reasons, "CORRUPT_DIAGNOSTICS_FLAG:world_quality_ok")
        elif wq is not True:
            _append_unique(reasons, "DIAGNOSTICS_WORLD_QUALITY_OK_FALSE")

    if diag.get("diagnostic_only") is not True or diag.get("certified_trajectory") is not False:
        _append_unique(reasons, "DIAGNOSTICS_MUST_BE_NON_CERTIFYING")
    if diag.get("gross_step_flagged") is not False:
        _append_unique(reasons, "DIAGNOSTICS_GROSS_STEP_FLAGGED")

    # Consistency between diagnostics and worlds list
    worlds = raw_copy.get("worlds")
    if not isinstance(worlds, list) or len(worlds) != 9:
        _append_unique(reasons, "INVALID_OR_INCOMPLETE_WORLDS")
    else:
        for idx, world in enumerate(worlds):
            if not isinstance(world, dict):
                _append_unique(reasons, f"WORLD_{idx}_NOT_MAPPING")
                continue
            if world.get("complete") is not True or world.get("quality_ok") is not True:
                _append_unique(reasons, f"WORLD_{idx}_DISAGREES_WITH_DIAGNOSTICS")

    if not isinstance(raw_copy.get("nominal_states"), dict):
        _append_unique(reasons, "MISSING_OR_INVALID_NOMINAL_STATES")

    # Prefix digest computation compatibility & agreement checks
    prefix_compat: Optional[Dict[str, Any]] = None
    if prefix is not None:
        prefix_compat = verify_prefix_digest_compatibility(prefix)
        expected_pref_digest = prefix_compat["provenance_039_compute_canonical_sha256"]
        if source_prefix_digest != expected_pref_digest:
            _append_unique(reasons, "SOURCE_PREFIX_DIGEST_MISMATCH_WITH_PREFIX")
        if prov.get("cutoff_s") != prefix.get("cutoff_s"):
            _append_unique(reasons, "CUTOFF_S_DISAGREEMENT_WITH_PREFIX")
        if prov.get("cohort") != prefix.get("cohort"):
            _append_unique(reasons, "COHORT_DISAGREEMENT_WITH_PREFIX")
        if raw_copy.get("holder_id") != prefix.get("holder_id"):
            _append_unique(reasons, "HOLDER_ID_DISAGREEMENT_WITH_PREFIX")
        if isinstance(config, dict) and isinstance(prefix.get("roster"), Mapping):
            if dict(config.get("roster", {})) != dict(prefix["roster"]):
                _append_unique(reasons, "ROSTER_DISAGREEMENT_WITH_PREFIX")

    if reasons:
        raise WorldProvenanceTranslationError(reasons)

    raw_digest = compute_canonical_sha256(raw_copy)
    config_digest = compute_canonical_sha256(raw_copy["config"])
    worlds_digest = compute_canonical_sha256(raw_copy["worlds"])
    nominal_states_digest = compute_canonical_sha256(raw_copy["nominal_states"])

    # Build normalized bundle without mutating raw_copy
    normalized = _to_native_copy(raw_copy)
    norm_prov = normalized["provenance"]
    norm_diag = norm_prov["diagnostics"]

    world_complete_val = bool(norm_diag.pop("world_complete"))
    world_quality_ok_val = bool(norm_diag.pop("world_quality_ok"))
    norm_diag["complete"] = world_complete_val
    norm_diag["quality_ok"] = world_quality_ok_val

    prefix_digest_val = norm_prov.pop("source_prefix_digest")
    norm_prov["source_prefix_digest_sha256"] = prefix_digest_val

    norm_digest = compute_canonical_sha256(normalized)

    manifest = {
        "schema_version": WORLD_PROVENANCE_TRANSLATION_SCHEMA_VERSION,
        "source_schema": "trajectories_039.world_bundle.v1",
        "target_schema": "provenance_039.world_bundle.v1",
        "anchor_key": anchor_key,
        "horizon_s": raw_copy["horizon_s"],
        "raw_world_bundle_digest_sha256": raw_digest,
        "normalized_world_bundle_digest_sha256": norm_digest,
        "source_prefix_digest_sha256": prefix_digest_val,
        "prefix_digest_compatibility": prefix_compat,
        "field_translations": [
            {
                "from": "provenance.diagnostics.world_complete",
                "to": "provenance.diagnostics.complete",
                "value": world_complete_val,
            },
            {
                "from": "provenance.diagnostics.world_quality_ok",
                "to": "provenance.diagnostics.quality_ok",
                "value": world_quality_ok_val,
            },
            {
                "from": "provenance.source_prefix_digest",
                "to": "provenance.source_prefix_digest_sha256",
                "value": prefix_digest_val,
            },
        ],
        "preserved_invariants": {
            "config_digest_sha256": config_digest,
            "worlds_digest_sha256": worlds_digest,
            "nominal_states_digest_sha256": nominal_states_digest,
            "config_unchanged": compute_canonical_sha256(normalized["config"]) == config_digest,
            "worlds_unchanged": compute_canonical_sha256(normalized["worlds"]) == worlds_digest,
            "nominal_states_unchanged": compute_canonical_sha256(normalized["nominal_states"]) == nominal_states_digest,
            "forced_flags": False,
            "recast_as_independent": False,
            "proposal_origin": PROPOSAL_ORIGIN_MEASUREMENT_DERIVED,
            "inferred_from_measurements": True,
        },
    }

    return {
        "raw_world_bundle": raw_copy,
        "raw_world_bundle_digest_sha256": raw_digest,
        "normalized_world_bundle": normalized,
        "normalized_world_bundle_digest_sha256": norm_digest,
        "transformation_manifest": manifest,
    }


__all__ = [
    "WORLD_PROVENANCE_TRANSLATION_SCHEMA_VERSION",
    "WorldProvenanceTranslationError",
    "translate_world_bundle_for_provenance_039",
    "verify_prefix_digest_compatibility",
]
