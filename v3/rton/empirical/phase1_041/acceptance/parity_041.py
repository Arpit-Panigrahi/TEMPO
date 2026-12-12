"""Strict exact-equality semantic parity comparators for Phase 1 (041) acceptance.

No floating tolerances, no subset-only checks, no silent coercions.
Verifies complete structural, witness, reason-code, key, bound, and digest parity.
"""

from __future__ import annotations

import json
from fractions import Fraction
from typing import Any, Dict, List, Mapping, Optional, Tuple

from v3.rton.baselines.production_adapter import to_json_safe as production_to_json_safe
from v3.rton.empirical.acceptance.provenance_039 import compute_canonical_sha256


def assert_no_floats(obj: Any, path: str = "$") -> None:
    """Recursively fail if any float appears anywhere in an exact output structure."""
    if type(obj) is float:
        raise AssertionError(f"Float forbidden at {path}: {obj!r}")
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            assert_no_floats(v, f"{path}.{k!r}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            assert_no_floats(item, f"{path}[{idx}]")


def _normalize_exact(obj: Any) -> Any:
    """Normalize tuples/Fraction deterministically while preserving exact types/values."""
    if obj is None or type(obj) in (bool, int, str):
        return obj
    if type(obj) is float:
        raise AssertionError(f"Float forbidden in exact output: {obj!r}")
    if isinstance(obj, Fraction):
        return f"Fraction({obj.numerator}/{obj.denominator})"
    if isinstance(obj, Mapping):
        return {k: _normalize_exact(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_normalize_exact(v) for v in obj]
    if isinstance(obj, tuple):
        return [_normalize_exact(v) for v in obj]
    raise AssertionError(f"Unsupported type in exact output: {type(obj).__name__}")


def _first_diff(
    a: Any,
    b: Any,
    path: str = "$",
    *,
    ordered_dict_paths: Tuple[str, ...] = ("baseline.plans", "baseline_raw.plans"),
) -> Optional[str]:
    if type(a) is not type(b):
        return f"{path}: type mismatch {type(a).__name__} != {type(b).__name__} ({a!r} vs {b!r})"
    if isinstance(a, Mapping):
        if set(a.keys()) != set(b.keys()):
            missing_b = sorted(set(a.keys()) - set(b.keys()), key=str)
            missing_a = sorted(set(b.keys()) - set(a.keys()), key=str)
            return f"{path}: key set mismatch only_expected={missing_b} only_actual={missing_a}"
        check_order = path in ordered_dict_paths or path.endswith(".worlds")
        if check_order and list(a.keys()) != list(b.keys()):
            return f"{path}: key order mismatch {list(a.keys())!r} != {list(b.keys())!r}"
        for k in a.keys():
            diff = _first_diff(a[k], b[k], f"{path}.{k}", ordered_dict_paths=ordered_dict_paths)
            if diff is not None:
                return diff
        return None
    if isinstance(a, (list, tuple)):
        if len(a) != len(b):
            return f"{path}: length mismatch {len(a)} != {len(b)}"
        for i, (va, vb) in enumerate(zip(a, b)):
            diff = _first_diff(va, vb, f"{path}[{i}]", ordered_dict_paths=ordered_dict_paths)
            if diff is not None:
                return diff
        return None
    if a != b:
        return f"{path}: value mismatch {a!r} != {b!r}"
    return None


def assert_joint_parity(expected_joint: Mapping[str, Any], actual_joint: Mapping[str, Any]) -> Dict[str, Any]:
    """Verify exact equality between frozen ``evaluate_network`` and optimized ``joint``."""
    assert_no_floats(expected_joint, "expected_joint")
    assert_no_floats(actual_joint, "actual_joint")

    exp_norm = _normalize_exact(expected_joint)
    act_norm = _normalize_exact(actual_joint)
    diff = _first_diff(exp_norm, act_norm, "joint")
    if diff is not None:
        raise AssertionError(f"Joint evaluation parity failure: {diff}")

    exp_digest = compute_canonical_sha256(exp_norm)
    act_digest = compute_canonical_sha256(act_norm)
    assert exp_digest == act_digest, f"Joint canonical digest mismatch: {exp_digest} != {act_digest}"
    return {
        "joint_parity": True,
        "joint_digest_sha256": act_digest,
        "plans_count": len(expected_joint.get("plans", [])),
        "pairs_checked": expected_joint.get("pairs_checked"),
    }


def assert_baseline_parity(expected_baseline: Mapping[str, Any], actual_baseline: Mapping[str, Any]) -> Dict[str, Any]:
    """Verify exact equality between frozen ``compare_production`` and optimized ``baseline``."""
    assert_no_floats(expected_baseline, "expected_baseline")
    assert_no_floats(actual_baseline, "actual_baseline")

    actual_is_json_safe = bool(actual_baseline.get("plans")) and all(
        isinstance(row.get("worlds"), list) for row in actual_baseline.get("plans", {}).values()
    )
    exp_safe = production_to_json_safe(dict(expected_baseline))
    act_safe = actual_baseline if actual_is_json_safe else production_to_json_safe(dict(actual_baseline))

    # JSON-persisted baseline_output_json (e.g., from run_anchor_041 artifacts) uses sort_keys=True
    ordered_paths: Tuple[str, ...] = () if actual_is_json_safe else ("baseline.plans", "baseline_raw.plans")
    diff = _first_diff(exp_safe, act_safe, "baseline", ordered_dict_paths=ordered_paths)
    if diff is not None:
        raise AssertionError(f"Baseline evaluation parity failure: {diff}")

    # Also verify tuple-keyed / raw structure if actual returned raw compare_production shape
    if all(isinstance(row.get("worlds"), Mapping) for row in actual_baseline.get("plans", {}).values()):
        raw_diff = _first_diff(_normalize_exact(expected_baseline), _normalize_exact(actual_baseline), "baseline_raw")
        if raw_diff is not None:
            raise AssertionError(f"Baseline raw structure parity failure: {raw_diff}")

    exp_digest = compute_canonical_sha256(exp_safe)
    act_digest = compute_canonical_sha256(act_safe)
    assert exp_digest == act_digest, f"Baseline canonical digest mismatch: {exp_digest} != {act_digest}"
    return {
        "baseline_parity": True,
        "baseline_digest_sha256": act_digest,
        "pairs_attempted": expected_baseline.get("pairs_attempted"),
        "blocks_attempted": expected_baseline.get("blocks_attempted"),
    }


def assert_candidate_parity(
    expected_bundle: Mapping[str, Any],
    actual_bundle: Mapping[str, Any],
    *,
    expected_sink: Optional[List[Dict[str, Any]]] = None,
    actual_sink: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Verify exact semantic equality between ``candidates_040`` and ``candidates.optimized_041``."""
    assert_no_floats(expected_bundle, "expected_candidates")
    assert_no_floats(actual_bundle, "actual_candidates")

    exp_norm = _normalize_exact(expected_bundle)
    act_norm = _normalize_exact(actual_bundle)
    diff = _first_diff(exp_norm, act_norm, "candidates")
    if diff is not None:
        raise AssertionError(f"Candidate parity failure: {diff}")

    exp_digest = compute_canonical_sha256(exp_norm)
    act_digest = compute_canonical_sha256(act_norm)
    assert exp_digest == act_digest, f"Candidate bundle digest mismatch: {exp_digest} != {act_digest}"

    if expected_sink is not None or actual_sink is not None:
        assert expected_sink is not None and actual_sink is not None
        assert len(expected_sink) == len(actual_sink), (
            f"Exclusion sink length mismatch: {len(expected_sink)} != {len(actual_sink)}"
        )
        sink_diff = _first_diff(expected_sink, actual_sink, "exclusion_sink")
        if sink_diff is not None:
            raise AssertionError(f"Exclusion sink parity failure: {sink_diff}")

    ledger = expected_bundle.get("ledger", {})
    return {
        "candidate_parity": True,
        "candidate_bundle_digest_sha256": act_digest,
        "considered": ledger.get("considered"),
        "eligible": ledger.get("eligible"),
        "retained_count": ledger.get("retained_count"),
        "exclusion_stream_digest_sha256": ledger.get("exclusion_stream_digest_sha256"),
    }


__all__ = [
    "assert_baseline_parity",
    "assert_candidate_parity",
    "assert_joint_parity",
    "assert_no_floats",
]
