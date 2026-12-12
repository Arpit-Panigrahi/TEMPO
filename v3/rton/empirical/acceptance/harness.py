"""Callable / lazy acceptance harness for RTON empirical prep & frozen RTON-toy.1.1.

Design boundaries:
- Zero eager imports of concurrent/moving R08-B or R08-C modules.
- Accepts explicit Python callables or lazy ``'module:attr'`` target strings
  resolved only when ``run_cross_module_acceptance`` is invoked post-freeze.
- Self-test mode exercises independent hand-math, mocks, the synthetic fixture
  bank, and frozen production APIs only on honest synthetic declarations.
- Never counts synthetic self-check as candidate parity or empirical validation.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib
import json
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from v3.rton.empirical.acceptance import ACCEPTANCE_CONTRACT_VERSION
from v3.rton.empirical.acceptance.fixtures import (
    build_canonical_key_and_endpoint_dedup_plans,
    build_capture_speed_boundary_cases,
    build_closed_tangent_contact_case,
    build_dwell_boundary_cases,
    build_focal_perturbation_collapse_cases,
    build_hand_derived_two_pass_case,
    build_matched_schedule_and_cap_case,
    build_return_pass_c_equals_a_case,
    build_synth_idsse_conditional_11v11,
    build_synth_strict_confirmed_11v11,
    get_adversarial_prefix_cases,
)
from v3.rton.empirical.acceptance.validators import (
    canonicalize_json,
    compute_anchor_rank_sha256,
    compute_canonical_plan_id,
    compute_plan_rank_sha256,
    enumerate_two_pass_timing_grid,
    handoff_to_quality_prefix,
    independent_check_control,
    independent_check_flight,
    quantize_lattice,
    validate_cv_sample_selection,
    validate_pilot_ceilings,
    validate_prefix_handoff_v1,
    validate_proposal_admission_boundary,
    validate_sensitivity_worlds,
)

LazyCallable = Union[Callable[..., Any], str]


def resolve_lazy_callable(target: LazyCallable) -> Callable[..., Any]:
    """Resolve a callable or 'module.path:attr' reference lazily."""
    if callable(target):
        return target
    if not isinstance(target, str) or ":" not in target:
        raise ValueError(f"Expected callable or 'module:attr', got {target!r}")
    mod_name, attr_name = target.split(":", 1)
    mod = importlib.import_module(mod_name.strip())
    fn = getattr(mod, attr_name.strip())
    if not callable(fn):
        raise TypeError(f"Resolved attribute {target!r} is not callable")
    return fn


def _snapshot_digest(obj: Any) -> str:
    """Compute stable SHA-256 digest of arbitrary Python input structure."""
    def _norm(val: Any) -> Any:
        if isinstance(val, Fraction):
            return {"__fraction__": f"{val.numerator}/{val.denominator}"}
        if isinstance(val, dict):
            return {repr(k): _norm(v) for k, v in sorted(val.items(), key=lambda kv: repr(kv[0]))}
        if isinstance(val, (list, tuple)):
            return [_norm(x) for x in val]
        if isinstance(val, set):
            return sorted(_norm(x) for x in val)
        return val

    encoded = json.dumps(_norm(obj), sort_keys=True, separators=(",", ":"), default=repr)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def invoke_immutable_check(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Tuple[Any, bool]:
    """Invoke ``fn(*args, **kwargs)`` and assert zero mutation of caller inputs."""
    pre_args = _snapshot_digest(args)
    pre_kwargs = _snapshot_digest(kwargs)
    result = fn(*args, **kwargs)
    post_args = _snapshot_digest(args)
    post_kwargs = _snapshot_digest(kwargs)
    return result, (pre_args == post_args and pre_kwargs == post_kwargs)


def verify_bounded_reader_io_proof(
    reader_fn: LazyCallable,
    *,
    clean_request: Mapping[str, Any],
    future_mutated_request: Mapping[str, Any],
    unsupported_storage_request: Optional[Mapping[str, Any]] = None,
    max_bytes_window: int = 5 * 1024 * 1024,
    max_rss_bytes: int = 2 * 1024**3,
) -> Dict[str, Any]:
    """Verify bounded reader I/O invariants on synthetic multi-frame fixtures."""
    fn = resolve_lazy_callable(reader_fn)
    clean_res, imm_1 = invoke_immutable_check(fn, copy.deepcopy(clean_request))
    mut_res, imm_2 = invoke_immutable_check(fn, copy.deepcopy(future_mutated_request))

    io_bounds = clean_res.get("io_bounds", {})
    checks = {
        "inputs_immutable": imm_1 and imm_2,
        "whole_match_not_loaded": io_bounds.get("whole_match_loaded") is False,
        "future_frames_not_exposed": io_bounds.get("future_frames_exposed") is False,
        "events_not_exposed": io_bounds.get("events_exposed") is False,
        "bytes_within_bound": isinstance(io_bounds.get("bytes_read_window"), int)
        and io_bounds["bytes_read_window"] <= max_bytes_window,
        "rss_within_2gib": isinstance(io_bounds.get("peak_rss_bytes"), int)
        and io_bounds["peak_rss_bytes"] < max_rss_bytes,
        "future_mutation_bit_identical": canonicalize_json(
            {
                "frames": clean_res.get("frames"),
                "roster": clean_res.get("roster"),
                "eligibility": clean_res.get("eligibility"),
                "selection_rank_sha256": clean_res.get("selection_rank_sha256"),
            }
        )
        == canonicalize_json(
            {
                "frames": mut_res.get("frames"),
                "roster": mut_res.get("roster"),
                "eligibility": mut_res.get("eligibility"),
                "selection_rank_sha256": mut_res.get("selection_rank_sha256"),
            }
        ),
    }

    if unsupported_storage_request is not None:
        try:
            unsup_res = fn(copy.deepcopy(unsupported_storage_request))
            status = unsup_res.get("status") or unsup_res.get("eligibility")
            reasons = unsup_res.get("reason_codes", [])
            checks["unsupported_storage_blocked"] = (
                status in ("BLOCKED", "BLOCKED_EVALUATION", "BLOCKED_UNSUPPORTED_STORAGE", "IO_BUDGET_EXCEEDED")
                or any("BLOCKED" in str(r) or "UNSUPPORTED" in str(r) for r in reasons)
            )
        except Exception:
            checks["unsupported_storage_blocked"] = True

    return {
        "passed": all(checks.values()),
        "checks": checks,
    }


def run_synthetic_acceptance_suite(*, include_frozen_production: bool = True) -> Dict[str, Any]:
    """Run full synthetic acceptance self-test suite using fixtures & frozen V3 APIs."""
    results: Dict[str, Dict[str, Any]] = {}

    # 1. Valid rton.empirical.prefix.v1 handoff + 11v11 full roster
    synth_cond = build_synth_idsse_conditional_11v11()
    synth_strict = build_synth_strict_confirmed_11v11()
    ok_c, errs_c = validate_prefix_handoff_v1(synth_cond, require_full_11v11=True)
    ok_s, errs_s = validate_prefix_handoff_v1(synth_strict, require_full_11v11=True)
    results["prefix_valid_11v11"] = {
        "passed": ok_c and ok_s,
        "cond_errors": errs_c,
        "strict_errors": errs_s,
    }

    # 2. Adversarial prefix cases fail closed
    adv = get_adversarial_prefix_cases()
    adv_outcomes: Dict[str, bool] = {}
    for name, case in adv.items():
        if name == "gross_spike":
            # Prefix structure valid, kinematics quality fails
            ok_struct, _ = validate_prefix_handoff_v1(case, require_full_11v11=True)
            adv_outcomes[name] = ok_struct
        else:
            ok_struct, errs = validate_prefix_handoff_v1(case, require_full_11v11=True)
            adv_outcomes[name] = (not ok_struct) and len(errs) > 0
    results["adversarial_prefix_fail_closed"] = {
        "passed": all(adv_outcomes.values()),
        "cases": adv_outcomes,
    }

    # 3. Deterministic Seed 3504 ranking & permutation invariance
    anchors_a = [("DFL-MAT-J03WMX", "1", "1250"), ("DFL-MAT-J03WMX", "1", "1375"), ("DFL-MAT-J03WMX", "2", "100")]
    anchors_b = list(reversed(anchors_a))
    ranked_a = sorted(
        [(compute_anchor_rank_sha256(*a)[1], a) for a in anchors_a],
        key=lambda item: (item[0], item[1][1], item[1][2]),
    )
    ranked_b = sorted(
        [(compute_anchor_rank_sha256(*a)[1], a) for a in anchors_b],
        key=lambda item: (item[0], item[1][1], item[1][2]),
    )
    results["seed3504_anchor_ranking"] = {
        "passed": ranked_a == ranked_b and ranked_a[0][1][2] in {"1250", "1375", "100"},
    }

    # 4. Lattice ties-to-even + CV sample selection
    gp = Fraction(1, 100)
    ties_ok = (
        quantize_lattice(Fraction(5, 1000), gp) == Fraction(0, 1)
        and quantize_lattice(Fraction(15, 1000), gp) == Fraction(1, 50)
        and quantize_lattice(Fraction(-15, 1000), gp) == Fraction(-1, 50)
        and quantize_lattice(Fraction(-5, 1000), gp) == Fraction(0, 1)
    )
    cv_ok, cv_pair, cv_errs = validate_cv_sample_selection(
        [Fraction(1243, 25) + Fraction(i, 25) for i in range(8)],
        Fraction(50, 1),
    )
    results["lattice_ties_and_cv_selection"] = {
        "passed": ties_ok and cv_ok and cv_pair == (Fraction(249, 5), Fraction(50, 1)),
        "cv_errs": cv_errs,
    }

    # 5. H = 2/5 (0.4 s) zero two-pass proof
    grid_04 = enumerate_two_pass_timing_grid(Fraction(2, 5))
    grid_10 = enumerate_two_pass_timing_grid(Fraction(1, 1))
    results["horizon_04_zero_twopass"] = {
        "passed": len(grid_04) == 0 and len(grid_10) > 0,
        "count_04": len(grid_04),
        "count_10": len(grid_10),
    }

    # 6. 9-world sensitivity sharing + provenance boundary + narrower IDSSE ceiling
    two_pass = build_hand_derived_two_pass_case()
    w9_ok, w9_errs = validate_sensitivity_worlds(
        two_pass["worlds"],
        roster=two_pass["roster"],
        focal_team="home",
        horizon=Fraction(1, 1),
    )
    meas_ok, meas_status, _ = validate_proposal_admission_boundary(
        {"source_kind": "synthetic_fixture", "proposal_origin": "prefix_measurement_derived", "admission_status": "PENDING"},
        path_origin_passed_to_frozen_gate="explicit_rational_declaration",
    )
    real_ok, real_status, _ = validate_proposal_admission_boundary(
        {"source_kind": "real_idsse_xml", "proposal_origin": "prefix_measurement_derived", "admission_status": "BLOCKED_EVALUATION"},
    )
    ceil_ok, ceil_errs = validate_pilot_ceilings(
        {
            "match_id": "DFL-MAT-J03WMX",
            "anchors_count": 10,
            "scheduled_pairs_per_method": 17280,
            "scheduled_baseline_blocks": 34560,
            "workers": 1,
            "peak_ram_gib": 1.2,
            "max_anchor_seconds": 12.0,
            "total_minutes": 5.0,
        }
    )
    results["worlds_provenance_ceilings"] = {
        "passed": w9_ok and (not meas_ok) and meas_status == "REJECTED_PROVENANCE_RELABEL" and (not real_ok) and real_status == "BLOCKED_EVALUATION" and ceil_ok,
        "w9_errs": w9_errs,
        "ceil_errs": ceil_errs,
    }

    # 7. Independent hand-math geometry verification
    ctrl_ok = independent_check_control(
        two_pass["plan"]["ball_path"],
        two_pass["worlds"][0]["player_paths"]["H02"],
        {"A01": two_pass["worlds"][0]["player_paths"]["A01"]},
        "2/5",
        "2/5",
        "1/2",
    )
    flt_ok = independent_check_flight(
        two_pass["plan"]["ball_path"],
        two_pass["worlds"][0]["player_paths"]["H02"],
        {"A01": two_pass["worlds"][0]["player_paths"]["A01"]},
        "0/1",
        "1/5",
        "1/2",
        "12/1",
    )
    tangent = build_closed_tangent_contact_case()
    flt_tangent = independent_check_flight(
        tangent["plan"]["ball_path"],
        tangent["world"]["player_paths"]["H02"],
        {"A01": tangent["world"]["player_paths"]["A01"]},
        "0/1",
        "1/5",
        "1/2",
        "12/1",
    )
    results["independent_hand_math"] = {
        "passed": ctrl_ok["status"] == "VALID" and flt_ok["status"] == "VALID" and flt_tangent["status"] == "INVALID",
    }

    # 8. Honest frozen V3 production APIs on synthetic declared scenarios
    if include_frozen_production:
        from v3.rton.baselines.production_adapter import compare_production
        from v3.rton.integration.certified_v1_1 import evaluate_network
        from v3.rton.quality_gate.adapter import (
            GATE_REASON_INFERRED_PATH_FORBIDDEN,
            admit_toy_world,
        )

        # 8a. Prefix quality positive control + gross spike negative control + no-relabel
        prefix_clean = handoff_to_quality_prefix(synth_cond)
        prefix_spike = handoff_to_quality_prefix(adv["gross_spike"])
        nom_paths_11v11 = {
            pid: [
                ["0/1", synth_cond["frames"][-1]["players"][pid]["x_m"], synth_cond["frames"][-1]["players"][pid]["y_m"]],
                ["1/1", synth_cond["frames"][-1]["players"][pid]["x_m"], synth_cond["frames"][-1]["players"][pid]["y_m"]],
            ]
            for pid in synth_cond["roster"]
        }
        scen_world = {"id": "synth_declared_w0", "player_paths": nom_paths_11v11}
        adm_clean, imm_clean = invoke_immutable_check(
            admit_toy_world,
            observed_prefix=prefix_clean,
            scenario_world=scen_world,
            roster=synth_cond["roster"],
            horizon="1/1",
            prefix_cutoff_sec=Fraction(50, 1),
            path_origin="explicit_rational_declaration",
        )
        adm_spike = admit_toy_world(
            observed_prefix=prefix_spike,
            scenario_world=scen_world,
            roster=synth_cond["roster"],
            horizon="1/1",
            prefix_cutoff_sec=Fraction(50, 1),
            path_origin="explicit_rational_declaration",
        )
        adm_relabel = admit_toy_world(
            observed_prefix=prefix_clean,
            scenario_world=scen_world,
            roster=synth_cond["roster"],
            horizon="1/1",
            prefix_cutoff_sec=Fraction(50, 1),
            path_origin="prefix_measurement_derived",
        )

        # 8b. 9-world 2-pass + C=A + collapse + dedup + matched schedule
        net_2p = evaluate_network([two_pass["plan"]], two_pass["worlds"], two_pass["config"])
        ret = build_return_pass_c_equals_a_case()
        net_ret = evaluate_network([ret["plan"]], ret["worlds"], ret["config"])
        collapse = build_focal_perturbation_collapse_cases()
        net_col = evaluate_network([collapse["plan"]], collapse["collapse_worlds"], collapse["config"])
        net_nuance = evaluate_network([collapse["plan"]], collapse["r07d_nuance_vel_worlds"], collapse["config"])

        dedup = build_canonical_key_and_endpoint_dedup_plans()
        net_dedup = evaluate_network(
            [dedup["plan_a"], dedup["plan_collinear"], dedup["plan_same_endpoint"]],
            dedup["worlds"][:1],
            dedup["config"],
        )
        # Note: plan_a and plan_collinear share the exact same ball geometry, so let's verify first_action_key_id
        pid_a = dedup["plan_a"]["id"]
        pid_b = dedup["plan_collinear"]["id"]
        pid_c = dedup["plan_same_endpoint"]["id"]
        fak_a = net_dedup["per_plan"][pid_a]["first_action_key_id"]
        fak_b = net_dedup["per_plan"][pid_b]["first_action_key_id"]
        fak_c = net_dedup["per_plan"][pid_c]["first_action_key_id"]

        matched = build_matched_schedule_and_cap_case()
        net_cap = evaluate_network(matched["plans"], matched["worlds"], {**matched["config"], "max_pair_checks": 10})
        cmp_cap = compare_production(matched["plans"], matched["worlds"], matched["config"], max_pair_checks=10, max_block_checks=20)
        cmp_block_cap = compare_production(matched["plans"], matched["worlds"], matched["config"], max_pair_checks=10, max_block_checks=10)

        results["frozen_production_synthetic"] = {
            "passed": (
                imm_clean
                and adm_clean["admitted"] is True
                and adm_clean["provenance"]["inferred_from_measurements"] is False
                and adm_spike["admitted"] is False
                and adm_relabel["admitted"] is False
                and GATE_REASON_INFERRED_PATH_FORBIDDEN in adm_relabel["reasons"]
                and net_2p["per_plan"][two_pass["plan"]["id"]]["R_status"] == "VALID"
                and net_ret["per_plan"][ret["plan"]["id"]]["R_status"] == "VALID"
                and net_col["per_plan"][collapse["plan"]["id"]]["E_status"] == "VALID"
                and net_col["per_plan"][collapse["plan"]["id"]]["R_status"] == "INVALID"
                and net_nuance["per_plan"][collapse["plan"]["id"]]["R_status"] == "VALID"
                and fak_a == fak_b == fak_c
                and net_dedup["first_action_bounds"][fak_a]["E_certified_in_count"] == 1
                and len(net_dedup["per_plan"]) == 3
                and net_cap["pairs_checked"] == 10
                and cmp_cap["pairs_attempted"] == 10
                and cmp_cap["blocks_attempted"] == 11
                and cmp_block_cap["blocks_attempted"] == 10
            ),
        }

    overall = all(item["passed"] for item in results.values())
    return {
        "acceptance_contract_version": ACCEPTANCE_CONTRACT_VERSION,
        "synthetic_only": True,
        "candidate_parity_claimed": False,
        "overall_passed": overall,
        "results": results,
    }


def run_cross_module_acceptance(
    *,
    prefix_builder: Optional[LazyCallable] = None,
    proposal_builder: Optional[LazyCallable] = None,
    scenario_runner: Optional[LazyCallable] = None,
    reader_io_probe: Optional[LazyCallable] = None,
    synthetic_only: bool = True,
) -> Dict[str, Any]:
    """Post-freeze lazy cross-module acceptance runner (callable binding)."""
    if not synthetic_only:
        return {
            "acceptance_contract_version": ACCEPTANCE_CONTRACT_VERSION,
            "status": "BLOCKED_EVALUATION",
            "reason": "Real-source cross-module execution blocked pending BL-1..BL-5 owner approval",
        }

    report = run_synthetic_acceptance_suite(include_frozen_production=True)
    bound_checks: Dict[str, Any] = {}

    if prefix_builder is not None:
        fn = resolve_lazy_callable(prefix_builder)
        sample_in = build_synth_idsse_conditional_11v11()
        out, imm = invoke_immutable_check(fn, copy.deepcopy(sample_in))
        ok, errs = validate_prefix_handoff_v1(out)
        bound_checks["prefix_builder"] = {"passed": imm and ok, "immutable": imm, "errors": errs}

    if proposal_builder is not None:
        fn = resolve_lazy_callable(proposal_builder)
        sample_in = build_synth_idsse_conditional_11v11()
        out, imm = invoke_immutable_check(fn, copy.deepcopy(sample_in))
        bound_checks["proposal_builder"] = {"passed": imm and isinstance(out, Mapping), "immutable": imm}

    if scenario_runner is not None:
        fn = resolve_lazy_callable(scenario_runner)
        case = build_hand_derived_two_pass_case()
        out, imm = invoke_immutable_check(fn, case["plan"], case["worlds"], case["config"])
        bound_checks["scenario_runner"] = {"passed": imm and isinstance(out, Mapping), "immutable": imm}

    if reader_io_probe is not None:
        sample_req = {"match_id": "synth_io_probe", "period": "1", "cutoff_s": "50/1"}
        mut_req = {**sample_req, "future_mutated": True}
        bound_checks["reader_io_probe"] = verify_bounded_reader_io_proof(
            reader_io_probe,
            clean_request=sample_req,
            future_mutated_request=mut_req,
        )

    report["bound_checks"] = bound_checks
    if bound_checks:
        report["overall_passed"] = report["overall_passed"] and all(v["passed"] for v in bound_checks.values())
    return report


def run_cross_module_acceptance_cli(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint for post-freeze cross-module acceptance."""
    parser = argparse.ArgumentParser(description="RTON Empirical Cross-Module Acceptance Harness")
    parser.add_argument("--prefix-builder", default=None)
    parser.add_argument("--proposal-builder", default=None)
    parser.add_argument("--scenario-runner", default=None)
    parser.add_argument("--reader-io-probe", default=None)
    parser.add_argument("--report-dir", default=None)
    args = parser.parse_args(argv)

    result = run_cross_module_acceptance(
        prefix_builder=args.prefix_builder,
        proposal_builder=args.proposal_builder,
        scenario_runner=args.scenario_runner,
        reader_io_probe=args.reader_io_probe,
        synthetic_only=True,
    )
    if args.report_dir:
        out_dir = Path(args.report_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / "cross_module_acceptance_report.json"
        if out_file.exists():
            raise FileExistsError(f"Refusing to overwrite existing report: {out_file}")
        out_file.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if result.get("overall_passed") else 1
