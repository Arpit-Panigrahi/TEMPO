"""Strict dependency-free manual schema validation for R07-B and R08-B contracts.

Implements validation for:
1. ``rton.bounded_window.v1`` (aligned with R07-B ``bounded_window_reader.schema.json``)
2. ``rton.empirical_prep.eligibility.v1`` (aligned with R07-B ``eligibility_ledger.schema.json``)
3. ``rton.empirical.prefix.v1`` (R08 shared internal synthetic handoff contract)

Because ``jsonschema`` is not installed in this environment (and package installs
are prohibited), validation is performed by a strict deterministic manual
Draft 2020-12 subset validator documented in ``MANUAL_SCHEMA_SUBSET_DOC``.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from v3.rton.empirical.eligibility.rationals import is_canonical_rational_str

MANUAL_SCHEMA_SUBSET_DOC: Dict[str, Any] = {
    "validator_kind": "manual_json_schema_subset_no_external_deps",
    "jsonschema_installed": False,
    "supported_keywords": [
        "$ref (local '#/$defs/...' only)",
        "type (string, integer, number, boolean, array, object, null, and type lists)",
        "const",
        "enum",
        "required",
        "additionalProperties (bool or subschema)",
        "properties",
        "minLength",
        "pattern (ASCII regex)",
        "minimum / exclusiveMinimum / maximum",
        "minItems / maxItems / prefixItems / items",
        "allOf with if / then",
    ],
    "unsupported_full_draft_2020_12_features": [
        "External/remote $ref URI resolution",
        "$dynamicRef / $dynamicAnchor",
        "unevaluatedProperties / unevaluatedItems",
        "dependentSchemas / dependentRequired",
        "anyOf / oneOf / not (not used in target R07-B schemas)",
        "JSON Schema 'format' semantic validators",
    ],
    "extra_python_safety_enforcements": [
        "Rejects Python bool whenever integer or number is required",
        "Rejects NaN and +/-Infinity in number fields",
        "Enforces canonical reduced 'n/d' rational strings in rton.empirical.prefix.v1",
    ],
}

_R07_ELIGIBILITY_DIR = Path(__file__).resolve().parents[2] / "empirical_prep" / "eligibility"
BOUNDED_WINDOW_SCHEMA_PATH = _R07_ELIGIBILITY_DIR / "bounded_window_reader.schema.json"
ELIGIBILITY_LEDGER_SCHEMA_PATH = _R07_ELIGIBILITY_DIR / "eligibility_ledger.schema.json"

PREFIX_HANDOFF_SCHEMA_VERSION = "rton.empirical.prefix.v1"

COHORT_VALUES = frozenset(
    {
        "strict_context_confirmed",
        "assumption_conditional_context_unknown",
        "excluded_ineligible",
    }
)
ELIGIBILITY_STATUS_VALUES = frozenset({"ELIGIBLE", "EXCLUDED", "BLOCKED"})


class SchemaValidationError(ValueError):
    """Raised when a payload violates its schema contract."""

    def __init__(self, errors: Sequence[str]):
        self.errors = tuple(errors)
        super().__init__("; ".join(self.errors[:8]))


def _is_int(v: Any) -> bool:
    return type(v) is int


def _is_number(v: Any) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return True
    if isinstance(v, float):
        return math.isfinite(v)
    return False


def _matches_type(value: Any, expected_type: Any) -> bool:
    types = expected_type if isinstance(expected_type, list) else [expected_type]
    for t in types:
        if t == "null" and value is None:
            return True
        if t == "boolean" and type(value) is bool:
            return True
        if t == "integer" and _is_int(value):
            return True
        if t == "number" and _is_number(value):
            return True
        if t == "string" and isinstance(value, str):
            return True
        if t == "array" and isinstance(value, (list, tuple)):
            return True
        if t == "object" and isinstance(value, Mapping):
            return True
    return False


def _resolve_ref(ref: str, root_schema: Mapping[str, Any]) -> Mapping[str, Any]:
    if not ref.startswith("#/$defs/"):
        raise ValueError(f"Unsupported $ref outside local #/$defs/: {ref!r}")
    name = ref[len("#/$defs/") :]
    defs = root_schema.get("$defs", {})
    if name not in defs:
        raise ValueError(f"Unresolved $ref {ref!r}")
    return defs[name]


def _validate_node(
    value: Any,
    schema: Mapping[str, Any],
    root_schema: Mapping[str, Any],
    path: str,
    errors: List[str],
    *,
    allow_synthetic_match_id: bool = False,
) -> None:
    if "$ref" in schema:
        target = _resolve_ref(schema["$ref"], root_schema)
        _validate_node(
            value,
            target,
            root_schema,
            path,
            errors,
            allow_synthetic_match_id=allow_synthetic_match_id,
        )
        return

    if "const" in schema:
        expected = schema["const"]
        if type(value) is not type(expected) or value != expected:
            # Allow int/float numeric equality only when neither is bool and expected is float
            if not (
                isinstance(expected, float)
                and _is_number(value)
                and float(value) == expected
            ):
                errors.append(f"{path}: expected const {expected!r}, got {value!r}")
                return

    if "enum" in schema:
        allowed = schema["enum"]
        matched = any(
            (v is None and value is None)
            or (type(v) is type(value) and v == value)
            for v in allowed
        )
        if (
            not matched
            and allow_synthetic_match_id
            and path.endswith(".match_id")
            and isinstance(value, str)
            and value.startswith("synth_")
        ):
            matched = True
        if not matched:
            errors.append(f"{path}: value {value!r} not in enum {allowed!r}")

    if "type" in schema:
        if not _matches_type(value, schema["type"]):
            errors.append(f"{path}: expected type {schema['type']!r}, got {type(value).__name__}")
            return

    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: string length {len(value)} < minLength {schema['minLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value, re.ASCII):
            errors.append(f"{path}: string {value!r} does not match pattern {schema['pattern']!r}")

    if _is_number(value):
        num_val = float(value)
        if "minimum" in schema and num_val < float(schema["minimum"]):
            errors.append(f"{path}: {value!r} < minimum {schema['minimum']!r}")
        if "exclusiveMinimum" in schema and num_val <= float(schema["exclusiveMinimum"]):
            errors.append(f"{path}: {value!r} <= exclusiveMinimum {schema['exclusiveMinimum']!r}")
        if "maximum" in schema and num_val > float(schema["maximum"]):
            errors.append(f"{path}: {value!r} > maximum {schema['maximum']!r}")

    if isinstance(value, (list, tuple)):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: array len {len(value)} < minItems {schema['minItems']}")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: array len {len(value)} > maxItems {schema['maxItems']}")
        prefix_items = schema.get("prefixItems")
        if isinstance(prefix_items, list):
            for idx, subschema in enumerate(prefix_items):
                if idx < len(value):
                    _validate_node(
                        value[idx],
                        subschema,
                        root_schema,
                        f"{path}[{idx}]",
                        errors,
                        allow_synthetic_match_id=allow_synthetic_match_id,
                    )
        items_schema = schema.get("items")
        if isinstance(items_schema, Mapping):
            start_idx = len(prefix_items) if isinstance(prefix_items, list) else 0
            for idx in range(start_idx, len(value)):
                _validate_node(
                    value[idx],
                    items_schema,
                    root_schema,
                    f"{path}[{idx}]",
                    errors,
                    allow_synthetic_match_id=allow_synthetic_match_id,
                )

    if isinstance(value, Mapping):
        for req_key in schema.get("required", ()):
            if req_key not in value:
                errors.append(f"{path}: missing required key {req_key!r}")
        props = schema.get("properties", {})
        addl = schema.get("additionalProperties", True)
        for k, v in value.items():
            if not isinstance(k, str):
                errors.append(f"{path}: non-string object key {k!r}")
                continue
            if k in props:
                _validate_node(
                    v,
                    props[k],
                    root_schema,
                    f"{path}.{k}",
                    errors,
                    allow_synthetic_match_id=allow_synthetic_match_id,
                )
            elif addl is False:
                errors.append(f"{path}: unexpected additional property {k!r}")
            elif isinstance(addl, Mapping):
                _validate_node(
                    v,
                    addl,
                    root_schema,
                    f"{path}.{k}",
                    errors,
                    allow_synthetic_match_id=allow_synthetic_match_id,
                )

    if "allOf" in schema:
        for branch in schema["allOf"]:
            if "if" in branch and "then" in branch:
                cond_errors: List[str] = []
                _validate_node(
                    value,
                    branch["if"],
                    root_schema,
                    path,
                    cond_errors,
                    allow_synthetic_match_id=allow_synthetic_match_id,
                )
                if not cond_errors:
                    _validate_node(
                        value,
                        branch["then"],
                        root_schema,
                        path,
                        errors,
                        allow_synthetic_match_id=allow_synthetic_match_id,
                    )


def load_r07_schema(path: Path) -> Dict[str, Any]:
    """Load an R07 draft JSON schema read-only."""
    return json.loads(path.read_text(encoding="utf-8"))


def validate_against_r07_schema(
    payload: Mapping[str, Any],
    schema_path: Path,
    *,
    allow_synthetic_match_id: bool = True,
) -> None:
    """Validate ``payload`` against a local R07 JSON schema using the manual subset."""
    schema = load_r07_schema(schema_path)
    errors: List[str] = []
    _validate_node(
        payload,
        schema,
        schema,
        "$",
        errors,
        allow_synthetic_match_id=allow_synthetic_match_id,
    )
    if errors:
        raise SchemaValidationError(errors)


def validate_bounded_window_payload(
    payload: Mapping[str, Any],
    *,
    allow_synthetic_match_id: bool = True,
) -> None:
    """Validate a ``{schema_version, request, response}`` payload against ``rton.bounded_window.v1``."""
    validate_against_r07_schema(
        payload,
        BOUNDED_WINDOW_SCHEMA_PATH,
        allow_synthetic_match_id=allow_synthetic_match_id,
    )


def validate_eligibility_ledger_payload(
    payload: Mapping[str, Any],
    *,
    allow_synthetic_match_id: bool = True,
) -> None:
    """Validate an eligibility ledger payload against ``rton.empirical_prep.eligibility.v1``."""
    validate_against_r07_schema(
        payload,
        ELIGIBILITY_LEDGER_SCHEMA_PATH,
        allow_synthetic_match_id=allow_synthetic_match_id,
    )


def validate_prefix_handoff_payload(payload: Mapping[str, Any]) -> None:
    """Validate an ``rton.empirical.prefix.v1`` shared internal synthetic handoff mapping."""
    errors: List[str] = []
    if not isinstance(payload, Mapping):
        raise SchemaValidationError([f"payload must be Mapping, got {type(payload).__name__}"])

    required_keys = (
        "schema_version",
        "source_kind",
        "match_id",
        "period",
        "source_frame_id",
        "cutoff_s",
        "roster",
        "holder_id",
        "cohort",
        "eligibility",
        "context",
        "frames",
        "source_provenance",
        "reason_codes",
    )
    for k in required_keys:
        if k not in payload:
            errors.append(f"$.{k}: missing required field")

    if payload.get("schema_version") != PREFIX_HANDOFF_SCHEMA_VERSION:
        errors.append(f"$.schema_version: expected {PREFIX_HANDOFF_SCHEMA_VERSION!r}")
    if payload.get("source_kind") != "synthetic_fixture":
        errors.append("$.source_kind: must be 'synthetic_fixture'")

    for str_key in ("match_id", "period", "source_frame_id"):
        val = payload.get(str_key)
        if not isinstance(val, str) or not val:
            errors.append(f"$.{str_key}: must be non-empty str")

    cutoff_s = payload.get("cutoff_s")
    if not is_canonical_rational_str(cutoff_s):
        errors.append(f"$.cutoff_s: must be canonical reduced rational str, got {cutoff_s!r}")

    roster = payload.get("roster")
    if not isinstance(roster, Mapping):
        errors.append("$.roster: must be mapping")
        roster_keys: set[str] = set()
    else:
        roster_keys = set()
        for pid, tid in roster.items():
            if not isinstance(pid, str) or not pid or not isinstance(tid, str) or not tid:
                errors.append(f"$.roster[{pid!r}]: invalid player_id/team_id")
            else:
                roster_keys.add(pid)

    holder_id = payload.get("holder_id")
    if holder_id is not None and (not isinstance(holder_id, str) or not holder_id):
        errors.append("$.holder_id: must be non-empty str or None")
    elif isinstance(holder_id, str) and roster_keys and holder_id not in roster_keys:
        errors.append(f"$.holder_id: {holder_id!r} not in roster")

    cohort = payload.get("cohort")
    if cohort not in COHORT_VALUES:
        errors.append(f"$.cohort: invalid value {cohort!r}")

    eligibility = payload.get("eligibility")
    if eligibility not in ELIGIBILITY_STATUS_VALUES:
        errors.append(f"$.eligibility: invalid value {eligibility!r}")
    elif eligibility == "ELIGIBLE" and cohort == "excluded_ineligible":
        errors.append("$.eligibility: ELIGIBLE cannot have cohort 'excluded_ineligible'")
    elif eligibility in ("EXCLUDED", "BLOCKED") and cohort != "excluded_ineligible":
        errors.append("$.eligibility: EXCLUDED/BLOCKED must have cohort 'excluded_ineligible'")

    if not isinstance(payload.get("context"), Mapping):
        errors.append("$.context: must be mapping")
    if not isinstance(payload.get("source_provenance"), Mapping):
        errors.append("$.source_provenance: must be mapping")

    reason_codes = payload.get("reason_codes")
    if (
        not isinstance(reason_codes, (list, tuple))
        or len(reason_codes) == 0
        or any(not isinstance(rc, str) or not rc for rc in reason_codes)
    ):
        errors.append("$.reason_codes: must be non-empty sequence of non-empty strings")

    frames = payload.get("frames")
    if not isinstance(frames, (list, tuple)):
        errors.append("$.frames: must be sequence")
    else:
        from fractions import Fraction

        cutoff_q = Fraction(cutoff_s) if is_canonical_rational_str(cutoff_s) else None
        prev_t: Optional[Fraction] = None
        prev_fid: Optional[int] = None
        for idx, frame in enumerate(frames):
            fpath = f"$.frames[{idx}]"
            if not isinstance(frame, Mapping):
                errors.append(f"{fpath}: must be mapping")
                continue
            for fk in ("source_frame_id", "period", "t_s", "players", "ball"):
                if fk not in frame:
                    errors.append(f"{fpath}.{fk}: missing required field")
            if frame.get("period") != payload.get("period"):
                errors.append(f"{fpath}.period: must match anchor period {payload.get('period')!r}")
            fid_str = frame.get("source_frame_id")
            if not isinstance(fid_str, str) or not fid_str:
                errors.append(f"{fpath}.source_frame_id: must be non-empty str")
            else:
                try:
                    fid_int = int(fid_str)
                    if prev_fid is not None and fid_int <= prev_fid:
                        errors.append(f"{fpath}.source_frame_id: non-increasing frame id")
                    prev_fid = fid_int
                except ValueError:
                    pass

            t_s = frame.get("t_s")
            if not is_canonical_rational_str(t_s):
                errors.append(f"{fpath}.t_s: must be canonical rational str, got {t_s!r}")
            else:
                t_q = Fraction(t_s)
                if cutoff_q is not None and t_q > cutoff_q:
                    errors.append(f"{fpath}.t_s: exceeds cutoff_s ({t_s} > {cutoff_s})")
                if prev_t is not None and t_q <= prev_t:
                    errors.append(f"{fpath}.t_s: non-chronological frame timestamp")
                prev_t = t_q

            fplayers = frame.get("players")
            if not isinstance(fplayers, Mapping):
                errors.append(f"{fpath}.players: must be mapping")
            else:
                if eligibility == "ELIGIBLE" and roster_keys and set(fplayers.keys()) != roster_keys:
                    errors.append(f"{fpath}.players: omitted or extra roster member in ELIGIBLE handoff")
                for pid, pobs in fplayers.items():
                    if not isinstance(pobs, Mapping):
                        errors.append(f"{fpath}.players[{pid!r}]: must be mapping")
                        continue
                    xy_valid = pobs.get("xy_valid")
                    if type(xy_valid) is not bool:
                        errors.append(f"{fpath}.players[{pid!r}].xy_valid: must be strict bool")
                    elif xy_valid:
                        if not is_canonical_rational_str(pobs.get("x_m")):
                            errors.append(f"{fpath}.players[{pid!r}].x_m: must be canonical rational str")
                        if not is_canonical_rational_str(pobs.get("y_m")):
                            errors.append(f"{fpath}.players[{pid!r}].y_m: must be canonical rational str")
                    else:
                        if pobs.get("x_m") is not None or pobs.get("y_m") is not None:
                            errors.append(f"{fpath}.players[{pid!r}]: invalid xy must have null x_m/y_m (no zero-fill)")

            ball = frame.get("ball")
            if not isinstance(ball, Mapping):
                errors.append(f"{fpath}.ball: must be mapping")
            else:
                b_valid = ball.get("xy_valid")
                if type(b_valid) is not bool:
                    errors.append(f"{fpath}.ball.xy_valid: must be strict bool")
                elif b_valid:
                    if not is_canonical_rational_str(ball.get("x_m")):
                        errors.append(f"{fpath}.ball.x_m: must be canonical rational str")
                    if not is_canonical_rational_str(ball.get("y_m")):
                        errors.append(f"{fpath}.ball.y_m: must be canonical rational str")
                else:
                    if ball.get("x_m") is not None or ball.get("y_m") is not None:
                        errors.append(f"{fpath}.ball: invalid ball xy must have null x_m/y_m")

    if errors:
        raise SchemaValidationError(errors)
