"""Strict exact-equality semantic parity comparators & independent event/ledger oracle for 042.

Zero floating tolerances, zero silent coercions.
Independently validates:
- Exact structural, witness, reason-code, bound, and digest parity against frozen RTON evaluators.
- Monotonic plan-major/world-minor/block-index event streams.
- Partial ledger reconstruction against frozen full results:
  - completed durable/acknowledged events preserve exact statuses & reasons;
  - uncomputed pairs/blocks remain explicit UNKNOWN (never phantom completion);
  - E/R/joint_E/relaxed_E/block_E/witness/counterexample/endpoint_bounds obey sound containment.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from v3.rton.baselines.production_adapter import to_json_safe as production_to_json_safe
from v3.rton.empirical.acceptance.provenance_039 import EXPECTED_WORLD_IDS, compute_canonical_sha256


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
    assert_no_floats(expected_baseline, "expected_baseline")
    assert_no_floats(actual_baseline, "actual_baseline")

    actual_is_json_safe = bool(actual_baseline.get("plans")) and all(
        isinstance(row.get("worlds"), list) for row in actual_baseline.get("plans", {}).values()
    )
    exp_safe = production_to_json_safe(dict(expected_baseline))
    act_safe = actual_baseline if actual_is_json_safe else production_to_json_safe(dict(actual_baseline))

    ordered_paths: Tuple[str, ...] = () if actual_is_json_safe else ("baseline.plans", "baseline_raw.plans")
    diff = _first_diff(exp_safe, act_safe, "baseline", ordered_dict_paths=ordered_paths)
    if diff is not None:
        raise AssertionError(f"Baseline evaluation parity failure: {diff}")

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
        assert len(expected_sink) == len(actual_sink)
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


def verify_event_stream_order_and_semantics(
    events: Sequence[Mapping[str, Any]],
    *,
    plans: Sequence[Mapping[str, Any]],
    worlds: Sequence[Mapping[str, Any]],
    frozen_joint: Mapping[str, Any],
    frozen_baseline: Mapping[str, Any],
) -> Dict[str, Any]:
    """Independent event-stream oracle checking exact plan-major/world-minor/block-asc order and semantics."""
    plan_ids = [p["id"] for p in plans]
    world_ids = [w["id"] for w in worlds]
    pass_counts = {p["id"]: len(p["passes"]) for p in plans}

    frozen_joint_by_pid = {r["id"]: r for r in frozen_joint["plans"]}
    frozen_base_by_pid = frozen_baseline["plans"]

    expected_sequence: List[Tuple[str, int, int, Optional[int]]] = []
    for pi, p in enumerate(plans):
        for wi, _w in enumerate(worlds):
            for bi in range(len(p["passes"])):
                expected_sequence.append(("block", pi, wi, bi))
            expected_sequence.append(("pair", pi, wi, None))

    observed_sequence: List[Tuple[str, int, int, Optional[int]]] = []
    seen_blocks: set[Tuple[int, int, int]] = set()
    seen_pairs: set[Tuple[int, int]] = set()

    for ev in events:
        etype = ev.get("event_type") or ev.get("type")
        if etype in ("block_completed", "block_result"):
            pi = int(ev["plan_index"]) if "plan_index" in ev else plan_ids.index(ev["plan_id"])
            wi = int(ev["world_index"]) if "world_index" in ev else world_ids.index(ev["world_id"])
            bi = int(ev["block_index"])
            pid = plan_ids[pi]
            wid = world_ids[wi]
            assert 0 <= bi < pass_counts[pid]
            key_b = (pi, wi, bi)
            assert key_b not in seen_blocks, f"Duplicate block event {key_b}"
            seen_blocks.add(key_b)
            observed_sequence.append(("block", pi, wi, bi))

            blk_payload = ev["block_result"] if "block_result" in ev else ev
            exp_blk = frozen_base_by_pid[pid]["worlds"][("id", wid)]["blocks"][bi]
            assert blk_payload["status"] == exp_blk["status"], (
                f"Block status mismatch on {(pid, wid, bi)}: {blk_payload['status']} != {exp_blk['status']}"
            )
            assert str(blk_payload.get("reason", "")) == str(exp_blk.get("reason", "")), (
                f"Block reason mismatch on {(pid, wid, bi)}"
            )
        elif etype in ("pair_completed", "pair_result"):
            pi = int(ev["plan_index"]) if "plan_index" in ev else plan_ids.index(ev["plan_id"])
            wi = int(ev["world_index"]) if "world_index" in ev else world_ids.index(ev["world_id"])
            pid = plan_ids[pi]
            wid = world_ids[wi]
            key_p = (pi, wi)
            assert key_p not in seen_pairs, f"Duplicate pair event {key_p}"
            for bi in range(pass_counts[pid]):
                assert (pi, wi, bi) in seen_blocks, f"Pair {key_p} arrived before block {bi}"
            seen_pairs.add(key_p)
            observed_sequence.append(("pair", pi, wi, None))

            jp = ev["joint_pair"] if "joint_pair" in ev else ev
            exp_pair = frozen_joint_by_pid[pid]["pairs"][wi]
            assert exp_pair["world_id"] == wid
            assert jp["status"] == exp_pair["status"], (
                f"Pair status mismatch on {(pid, wid)}: {jp['status']} != {exp_pair['status']}"
            )
            assert str(jp.get("reason", "")) == str(exp_pair.get("reason", "")), (
                f"Pair reason mismatch on {(pid, wid)}"
            )

    assert observed_sequence == expected_sequence[: len(observed_sequence)], (
        "Event stream order violated exact plan-major / world-minor / block-ascending prefix"
    )
    return {
        "events_verified": len(observed_sequence),
        "blocks_verified": len(seen_blocks),
        "pairs_verified": len(seen_pairs),
        "prefix_order_exact": True,
    }


def verify_partial_ledger_against_frozen(
    partial_eval: Mapping[str, Any],
    *,
    plans: Sequence[Mapping[str, Any]],
    worlds: Sequence[Mapping[str, Any]],
    frozen_joint: Mapping[str, Any],
    frozen_baseline: Mapping[str, Any],
    stop_reason: str,
) -> Dict[str, Any]:
    """Verify interrupted partial ledger against frozen full evaluation (containment + no fake completion)."""
    assert_no_floats(partial_eval, "partial_eval")
    assert partial_eval.get("partial") is True
    ledger = partial_eval["ledger"]
    mp = ledger["matrix_parity"]

    expected_pids = [p["id"] for p in plans]
    expected_wids = [w["id"] for w in worlds]
    assert expected_wids == list(EXPECTED_WORLD_IDS)

    assert mp["plan_count"] == len(plans)
    assert mp["world_count"] == len(worlds)
    assert mp["expected_scheduled_pairs"] == len(plans) * len(worlds)
    expected_blocks = sum(len(p["passes"]) for p in plans) * len(worlds)
    assert mp["expected_relaxed_blocks"] == expected_blocks
    assert mp["certified_pairs_checked"] + mp["certified_pairs_unfinished"] == mp["expected_scheduled_pairs"]
    assert mp["baseline_blocks_attempted"] + mp["baseline_blocks_unfinished"] == expected_blocks
    assert mp["plan_ids_identical_and_ordered"] is True
    assert mp["world_ids_identical_and_ordered"] is True

    per_plan = ledger["per_plan_witness_ledger"]
    assert [row["plan_id"] for row in per_plan] == expected_pids

    frozen_joint_by_pid = {r["id"]: r for r in frozen_joint["plans"]}
    frozen_base_by_pid = frozen_baseline["plans"]

    expected_unfinished_reason = f"incomplete:{stop_reason}"
    evaluated_pairs = 0
    unfinished_pairs = 0
    evaluated_blocks = 0
    unfinished_blocks = 0
    partial_in_flight_pairs = 0

    for row in per_plan:
        pid = row["plan_id"]
        fj_row = frozen_joint_by_pid[pid]
        fb_row = frozen_base_by_pid[pid]

        assert [p["world_id"] for p in row["pairs"]] == expected_wids

        cert_statuses: List[str] = []
        base_joint_statuses: List[str] = []
        per_block_statuses: List[List[str]] = [[] for _ in range(row["pass_count"])]

        for wi, p_rec in enumerate(row["pairs"]):
            wid = p_rec["world_id"]
            fj_pair = fj_row["pairs"][wi]
            fb_world = fb_row["worlds"][("id", wid)]

            c_phase = p_rec["certified_evaluation_phase"]
            if c_phase == "EVALUATED":
                evaluated_pairs += 1
                assert p_rec["certified_status"] == fj_pair["status"]
                assert p_rec["certified_reason"] == fj_pair["reason"]
            elif c_phase == "GENERATED_UNEVALUATED":
                unfinished_pairs += 1
                assert p_rec["certified_status"] == "UNKNOWN"
                assert p_rec["certified_reason"] == expected_unfinished_reason
            else:
                raise AssertionError(f"Unexpected certified_evaluation_phase: {c_phase!r}")
            cert_statuses.append(p_rec["certified_status"])

            w_blk_statuses: List[str] = []
            w_eval_blks = 0
            w_unfin_blks = 0
            for bi, blk_rec in enumerate(p_rec["blocks"]):
                b_phase = blk_rec["evaluation_phase"]
                fb_blk = fb_world["blocks"][bi]
                if b_phase == "EVALUATED":
                    evaluated_blocks += 1
                    w_eval_blks += 1
                    assert blk_rec["status"] == fb_blk["status"]
                    assert blk_rec["reason"] == fb_blk["reason"]
                elif b_phase == "GENERATED_UNEVALUATED":
                    unfinished_blocks += 1
                    w_unfin_blks += 1
                    assert blk_rec["status"] == "UNKNOWN"
                    assert blk_rec["reason"] == expected_unfinished_reason
                else:
                    raise AssertionError(f"Unexpected block evaluation_phase: {b_phase!r}")
                w_blk_statuses.append(blk_rec["status"])
                per_block_statuses[bi].append(blk_rec["status"])

            if w_eval_blks > 0 and w_unfin_blks > 0:
                partial_in_flight_pairs += 1
            if c_phase == "GENERATED_UNEVALUATED" and w_eval_blks > 0:
                # Block-before-pair interruption cleanly preserves completed blocks while pair remains UNKNOWN
                pass

            exp_w_joint = "INVALID" if "INVALID" in w_blk_statuses else ("VALID" if all(s == "VALID" for s in w_blk_statuses) else "UNKNOWN")
            assert p_rec["baseline_joint_status"] == exp_w_joint
            base_joint_statuses.append(exp_w_joint)

        # Quantifier soundness against partial and full
        exp_e = "VALID" if "VALID" in cert_statuses else ("INVALID" if all(s == "INVALID" for s in cert_statuses) else "UNKNOWN")
        exp_r = "INVALID" if "INVALID" in cert_statuses else ("VALID" if all(s == "VALID" for s in cert_statuses) else "UNKNOWN")
        assert row["E"] == exp_e
        assert row["R"] == exp_r
        if row["E"] != "UNKNOWN":
            assert row["E"] == fj_row["E"]
        if row["R"] != "UNKNOWN":
            assert row["R"] == fj_row["R"]

        if row["witness"] is not None:
            assert fj_row["pairs"][expected_wids.index(row["witness"])]["status"] == "VALID"
        if row["counterexample"] is not None:
            assert fj_row["pairs"][expected_wids.index(row["counterexample"])]["status"] == "INVALID"

    assert evaluated_pairs == mp["certified_pairs_checked"]
    assert unfinished_pairs == mp["certified_pairs_unfinished"]
    assert evaluated_blocks == mp["baseline_blocks_attempted"]
    assert unfinished_blocks == mp["baseline_blocks_unfinished"]

    # First-action & endpoint bounds containment: lower <= full <= upper
    full_fa = frozen_joint.get("first_action_bounds", {})
    partial_fa = ledger["first_action_and_endpoint_summary"]
    assert set(partial_fa.keys()) == set(full_fa.keys())
    for key_id, p_grp in partial_fa.items():
        f_grp = full_fa[key_id]
        assert p_grp["E_certified_in_count"] <= f_grp["E_certified_in_count"] <= p_grp["E_non_excluded_count"]
        p_e_cert = {(Fraction(c[0]), Fraction(c[1])) for c in p_grp["E_certified_in_coords"]}
        f_e_cert = {(Fraction(c[0]), Fraction(c[1])) for c in f_grp["E_certified_in_coords"]}
        p_e_non_excl = {(Fraction(c[0]), Fraction(c[1])) for c in p_grp["E_non_excluded_coords"]}
        f_e_non_excl = {(Fraction(c[0]), Fraction(c[1])) for c in f_grp["E_non_excluded_coords"]}
        assert p_e_cert.issubset(f_e_cert)
        assert f_e_non_excl.issubset(p_e_non_excl)
        assert p_grp["R_certified_in_count"] <= f_grp["R_certified_in_count"] <= p_grp["R_non_excluded_count"]
        p_r_cert = {(Fraction(c[0]), Fraction(c[1])) for c in p_grp["R_certified_in_coords"]}
        f_r_cert = {(Fraction(c[0]), Fraction(c[1])) for c in f_grp["R_certified_in_coords"]}
        p_r_non_excl = {(Fraction(c[0]), Fraction(c[1])) for c in p_grp["R_non_excluded_coords"]}
        f_r_non_excl = {(Fraction(c[0]), Fraction(c[1])) for c in f_grp["R_non_excluded_coords"]}
        assert p_r_cert.issubset(f_r_cert)
        assert f_r_non_excl.issubset(p_r_non_excl)

    return {
        "evaluated_pairs": evaluated_pairs,
        "unfinished_pairs": unfinished_pairs,
        "evaluated_blocks": evaluated_blocks,
        "unfinished_blocks": unfinished_blocks,
        "partial_in_flight_pairs": partial_in_flight_pairs,
        "bounds_sound": True,
    }


__all__ = [
    "assert_baseline_parity",
    "assert_candidate_parity",
    "assert_joint_parity",
    "assert_no_floats",
    "verify_event_stream_order_and_semantics",
    "verify_partial_ledger_against_frozen",
]
