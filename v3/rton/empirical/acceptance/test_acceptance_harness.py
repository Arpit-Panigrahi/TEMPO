"""Synthetic-only acceptance test suite for RTON empirical prep & RTON-toy.1.1.

Uses independent mocks, hand-derived exact math, synthetic fixtures, and
frozen production APIs only on honest synthetic declarations. Zero imports from
concurrent R08-B/C modules; zero raw match reads; zero network/cache usage.
"""

from __future__ import annotations

import copy
from fractions import Fraction
import pytest

from v3.rton.baselines.production_adapter import compare_production, to_json_safe
from v3.rton.integration.certified_v1_1 import evaluate_execution, evaluate_network
from v3.rton.quality_gate.adapter import (
    GATE_REASON_EXISTING_FALSE_FLAG,
    GATE_REASON_EXTRA_STATE_FLAG,
    GATE_REASON_INFERRED_PATH_FORBIDDEN,
    admit_toy_world,
)
from v3.rton.empirical.acceptance.fixtures import (
    build_canonical_key_and_endpoint_dedup_plans,
    build_capture_speed_boundary_cases,
    build_closed_tangent_contact_case,
    build_dwell_boundary_cases,
    build_focal_perturbation_collapse_cases,
    build_hand_derived_two_pass_case,
    build_matched_schedule_and_cap_case,
    build_nine_sensitivity_worlds,
    build_provisional_toy_config,
    build_return_pass_c_equals_a_case,
    build_synth_idsse_conditional_11v11,
    build_synth_strict_confirmed_11v11,
    get_adversarial_prefix_cases,
    make_compact_roster,
)
from v3.rton.empirical.acceptance.harness import (
    invoke_immutable_check,
    run_cross_module_acceptance,
    run_synthetic_acceptance_suite,
    verify_bounded_reader_io_proof,
)
from v3.rton.empirical.acceptance.validators import (
    compute_anchor_rank_sha256,
    compute_canonical_plan_id,
    compute_plan_rank_sha256,
    enumerate_two_pass_timing_grid,
    handoff_to_quality_prefix,
    independent_check_control,
    independent_check_flight,
    is_canonical_rational_str,
    quantize_lattice,
    validate_cv_sample_selection,
    validate_pilot_ceilings,
    validate_prefix_handoff_v1,
    validate_proposal_admission_boundary,
    validate_sensitivity_worlds,
)


def test_valid_prefix_handoffs_and_source_frame_id_consistency() -> None:
    cond = build_synth_idsse_conditional_11v11()
    strict = build_synth_strict_confirmed_11v11()

    ok_c, errs_c = validate_prefix_handoff_v1(cond, require_full_11v11=True)
    ok_s, errs_s = validate_prefix_handoff_v1(strict, require_full_11v11=True)
    assert ok_c, errs_c
    assert ok_s, errs_s

    # source_frame_id must be distinct from array index (1243..1250 vs 0..7)
    assert cond["frames"][0]["source_frame_id"] == "1243"
    assert cond["frames"][-1]["source_frame_id"] == cond["source_frame_id"] == "1250"


def test_adversarial_prefix_malformed_future_cutoff_numeric_and_events() -> None:
    adv = get_adversarial_prefix_cases()
    for name in (
        "malformed_source",
        "future_frame",
        "dual_cutoff_mismatch",
        "float_coord",
        "unreduced_rational",
        "event_leak",
        "missing_player",
        "blocked_real",
    ):
        ok, errs = validate_prefix_handoff_v1(adv[name], require_full_11v11=True)
        assert not ok, f"{name} unexpectedly passed validation"
        assert len(errs) > 0

    assert is_canonical_rational_str("0/1")
    assert is_canonical_rational_str("-3/25")
    assert not is_canonical_rational_str("-0/1")
    assert not is_canonical_rational_str("2/4")
    assert not is_canonical_rational_str("10")


def test_prefix_quality_positive_control_and_gross_spike_rejection() -> None:
    cond = build_synth_idsse_conditional_11v11()
    adv = get_adversarial_prefix_cases()
    clean_prefix = handoff_to_quality_prefix(cond)
    spike_prefix = handoff_to_quality_prefix(adv["gross_spike"])

    scen_paths = {
        pid: [
            ["0/1", cond["frames"][-1]["players"][pid]["x_m"], cond["frames"][-1]["players"][pid]["y_m"]],
            ["1/1", cond["frames"][-1]["players"][pid]["x_m"], cond["frames"][-1]["players"][pid]["y_m"]],
        ]
        for pid in cond["roster"]
    }
    world_decl = {"id": "synth_w0", "player_paths": scen_paths}

    adm_ok, imm_ok = invoke_immutable_check(
        admit_toy_world,
        observed_prefix=clean_prefix,
        scenario_world=world_decl,
        roster=cond["roster"],
        horizon="1/1",
        prefix_cutoff_sec=Fraction(50, 1),
        path_origin="explicit_rational_declaration",
    )
    assert imm_ok
    assert adm_ok["admitted"] is True
    assert adm_ok["diagnostics"]["diagnostic_only"] is True
    assert adm_ok["diagnostics"]["certified_trajectory"] is False
    assert adm_ok["provenance"]["inferred_from_measurements"] is False

    adm_spike = admit_toy_world(
        observed_prefix=spike_prefix,
        scenario_world=world_decl,
        roster=cond["roster"],
        horizon="1/1",
        prefix_cutoff_sec=Fraction(50, 1),
        path_origin="explicit_rational_declaration",
    )
    assert adm_spike["admitted"] is False
    assert adm_spike["quality_ok"] is False


def test_no_false_inference_labels_or_flag_forcing_on_frozen_gate() -> None:
    cond = build_synth_idsse_conditional_11v11()
    clean_prefix = handoff_to_quality_prefix(cond)
    scen_paths = {
        pid: [["0/1", "0/1", "0/1"], ["1/1", "0/1", "0/1"]] for pid in cond["roster"]
    }

    # Measurement-derived path_origin must be rejected
    adm_meas = admit_toy_world(
        observed_prefix=clean_prefix,
        scenario_world={"id": "w_meas", "player_paths": scen_paths},
        roster=cond["roster"],
        horizon="1/1",
        prefix_cutoff_sec=Fraction(50, 1),
        path_origin="prefix_measurement_derived",
    )
    assert adm_meas["admitted"] is False
    assert GATE_REASON_INFERRED_PATH_FORBIDDEN in adm_meas["reasons"]

    # Extra wrapper metadata inside scenario_world must be rejected (no silent wrapper keys)
    adm_extra = admit_toy_world(
        observed_prefix=clean_prefix,
        scenario_world={
            "id": "w_extra",
            "player_paths": scen_paths,
            "proposal_origin": "prefix_measurement_derived",
        },
        roster=cond["roster"],
        horizon="1/1",
        prefix_cutoff_sec=Fraction(50, 1),
        path_origin="explicit_rational_declaration",
    )
    assert adm_extra["admitted"] is False
    assert GATE_REASON_EXTRA_STATE_FLAG in adm_extra["reasons"]

    # Existing False flag cannot be forced True
    adm_false = admit_toy_world(
        observed_prefix=clean_prefix,
        scenario_world={"id": "w_false", "complete": True, "quality_ok": False, "player_paths": scen_paths},
        roster=cond["roster"],
        horizon="1/1",
        prefix_cutoff_sec=Fraction(50, 1),
        path_origin="explicit_rational_declaration",
    )
    assert adm_false["admitted"] is False
    assert adm_false["quality_ok"] is False
    assert GATE_REASON_EXISTING_FALSE_FLAG in adm_false["reasons"]

    # Provenance boundary validator catches relabeling & enforces BLOCKED_EVALUATION on real sources
    ok_relabel, status_relabel, _ = validate_proposal_admission_boundary(
        {"source_kind": "synthetic_fixture", "proposal_origin": "prefix_measurement_derived", "admission_status": "PENDING"},
        path_origin_passed_to_frozen_gate="explicit_rational_declaration",
    )
    assert not ok_relabel and status_relabel == "REJECTED_PROVENANCE_RELABEL"

    ok_real, status_real, _ = validate_proposal_admission_boundary(
        {"source_kind": "real_idsse_xml", "proposal_origin": "prefix_measurement_derived", "admission_status": "BLOCKED_EVALUATION"},
    )
    assert not ok_real and status_real == "BLOCKED_EVALUATION"


def test_lattice_ties_even_and_cv_sample_selection() -> None:
    gp = Fraction(1, 100)
    assert quantize_lattice(Fraction(5, 1000), gp) == Fraction(0, 1)
    assert quantize_lattice(Fraction(15, 1000), gp) == Fraction(1, 50)
    assert quantize_lattice(Fraction(-15, 1000), gp) == Fraction(-1, 50)
    assert quantize_lattice(Fraction(-5, 1000), gp) == Fraction(0, 1)
    assert quantize_lattice(Fraction(25, 1000), gp) == Fraction(1, 50)

    # Unrounded source timestamps (e.g. 1/25 = 0.04 s spacing) with exact dt > 0
    times = [Fraction(1243, 25) + Fraction(i, 25) for i in range(8)]
    ok, pair, errs = validate_cv_sample_selection(times, Fraction(50, 1))
    assert ok and errs == []
    assert pair == (Fraction(249, 5), Fraction(50, 1))

    # Reject future interpolation
    ok_fut, _, errs_fut = validate_cv_sample_selection(times + [Fraction(1251, 25)], Fraction(50, 1))
    assert not ok_fut
    assert "FUTURE_SAMPLE_IN_ESTIMATOR_INPUT" in errs_fut


def test_deterministic_seed3504_ranking_and_permutations() -> None:
    items = [("DFL-MAT-J03WMX", "1", "1250"), ("DFL-MAT-J03WMX", "1", "1375"), ("DFL-MAT-J03WMX", "2", "100")]
    ranks_1 = sorted([(compute_anchor_rank_sha256(*x)[1], x) for x in items])
    ranks_2 = sorted([(compute_anchor_rank_sha256(*x)[1], x) for x in reversed(items)])
    assert ranks_1 == ranks_2

    p1_payload = {"initial_holder": "H01", "ball_path": [["0/1", "0/1", "0/1"], ["1/1", "1/1", "0/1"]], "passes": []}
    canon_a, id_a = compute_canonical_plan_id(p1_payload)
    canon_b, id_b = compute_canonical_plan_id({"passes": [], "ball_path": [["0/1", "0/1", "0/1"], ["1/1", "1/1", "0/1"]], "initial_holder": "H01"})
    assert canon_a == canon_b and id_a == id_b
    assert compute_plan_rank_sha256("DFL-MAT-J03WMX|1|1250", canon_a) == compute_plan_rank_sha256("DFL-MAT-J03WMX|1|1250", canon_b)


def test_nine_worlds_shared_focal_and_no_defender_dependent_universe() -> None:
    case = build_hand_derived_two_pass_case()
    ok, errs = validate_sensitivity_worlds(
        case["worlds"],
        roster=case["roster"],
        focal_team="home",
        horizon=Fraction(1, 1),
    )
    assert ok, errs

    # Moving opponents does not change focal paths or candidate plan ID/universe
    alt_cv = copy.deepcopy(case["nominal_cv"])
    alt_cv["A01"] = ((Fraction(10), Fraction(1)), (Fraction(-2), Fraction(0)))
    alt_worlds = build_nine_sensitivity_worlds(alt_cv, case["roster"], focal_team="home", horizon=Fraction(1, 1))
    ok_alt, errs_alt = validate_sensitivity_worlds(
        alt_worlds,
        roster=case["roster"],
        focal_team="home",
        horizon=Fraction(1, 1),
    )
    assert ok_alt, errs_alt
    assert all(w["player_paths"]["H01"] == case["worlds"][0]["player_paths"]["H01"] for w in alt_worlds)


def test_exact_physics_two_pass_c_equals_a_tangent_capture_and_dwell() -> None:
    two_pass = build_hand_derived_two_pass_case()
    net = evaluate_network([two_pass["plan"]], two_pass["worlds"], two_pass["config"])
    assert net["per_plan"][two_pass["plan"]["id"]]["R_status"] == "VALID"

    # C == A return pass
    ret = build_return_pass_c_equals_a_case()
    net_ret = evaluate_network([ret["plan"]], ret["worlds"], ret["config"])
    assert net_ret["per_plan"][ret["plan"]["id"]]["R_status"] == "VALID"

    # Closed tangent opponent contact (distance == 1/2 == contact_radius) -> INVALID
    tangent = build_closed_tangent_contact_case()
    res_tan = evaluate_execution(tangent["plan"], tangent["world"], tangent["config"])
    ind_tan = independent_check_flight(
        tangent["plan"]["ball_path"],
        tangent["world"]["player_paths"]["H02"],
        {"A01": tangent["world"]["player_paths"]["A01"], "A02": tangent["world"]["player_paths"]["A02"]},
        "0/1",
        "1/5",
        "1/2",
        "12/1",
    )
    assert res_tan["status"] == "INVALID" and ind_tan["status"] == "INVALID"

    # Capture speed limit boundary: 12 VALID vs 12 + 1/20 INVALID
    cap_cases = build_capture_speed_boundary_cases()
    c_valid = cap_cases["exact_12_valid"]
    c_bad = cap_cases["excess_12_plus_eps_invalid"]
    assert evaluate_execution(c_valid["plan"], c_valid["world"], c_valid["config"])["status"] == "VALID"
    assert evaluate_execution(c_bad["plan"], c_bad["world"], c_bad["config"])["status"] == "INVALID"
    assert independent_check_flight(
        c_bad["plan"]["ball_path"],
        c_bad["world"]["player_paths"]["H02"],
        {"A01": c_bad["world"]["player_paths"]["A01"]},
        "0/1",
        "1/5",
        "1/2",
        "12/1",
    )["status"] == "INVALID"

    # Mid & final dwell boundaries
    dwell = build_dwell_boundary_cases()
    assert evaluate_network([dwell["exact_dwell_valid"]["plan"]], dwell["exact_dwell_valid"]["worlds"], dwell["exact_dwell_valid"]["config"])["per_plan"][dwell["exact_dwell_valid"]["plan"]["id"]]["R_status"] == "VALID"
    assert evaluate_network([dwell["short_mid_dwell_invalid"]["plan"]], dwell["short_mid_dwell_invalid"]["worlds"], dwell["short_mid_dwell_invalid"]["config"])["per_plan"][dwell["short_mid_dwell_invalid"]["plan"]["id"]]["E_status"] == "INVALID"
    assert evaluate_network([dwell["short_final_dwell_invalid"]["plan"]], dwell["short_final_dwell_invalid"]["worlds"], dwell["short_final_dwell_invalid"]["config"])["per_plan"][dwell["short_final_dwell_invalid"]["plan"]["id"]]["E_status"] == "INVALID"


def test_horizon_04_zero_twopass_proof() -> None:
    assert enumerate_two_pass_timing_grid(Fraction(2, 5)) == []
    assert len(enumerate_two_pass_timing_grid(Fraction(1, 1))) > 0


def test_1cm_focal_perturbation_collapse_and_r07d_nuance_counterexample() -> None:
    cases = build_focal_perturbation_collapse_cases()
    pid = cases["plan"]["id"]

    # Positive-hold 1 cm perturbation on held receiver H02 collapses 8/9 perturbed worlds
    net_col = evaluate_network([cases["plan"]], cases["collapse_worlds"], cases["config"])
    assert net_col["per_plan"][pid]["E_status"] == "VALID"
    assert net_col["per_plan"][pid]["R_status"] == "INVALID"

    net_all_bad = evaluate_network([cases["plan"]], cases["all_bad_collapse_worlds"], cases["config"])
    assert net_all_bad["per_plan"][pid]["E_status"] == "INVALID"
    assert net_all_bad["per_plan"][pid]["R_status"] == "INVALID"

    # R07-D nuance counterexample: release_0 == 0 and only H01's velocity varies (H01(0)=(0,0) fixed)
    # -> all 9/9 worlds pass! Proves >=8/9 INVALID is NOT generic across all focal perturbations.
    net_nuance = evaluate_network([cases["plan"]], cases["r07d_nuance_vel_worlds"], cases["config"])
    assert net_nuance["per_plan"][pid]["E_status"] == "VALID"
    assert net_nuance["per_plan"][pid]["R_status"] == "VALID"


def test_canonical_key_collinear_and_endpoint_dedup() -> None:
    dedup = build_canonical_key_and_endpoint_dedup_plans()
    plans = [dedup["plan_a"], dedup["plan_collinear"], dedup["plan_same_endpoint"]]
    net = evaluate_network(plans, dedup["worlds"][:1], dedup["config"])

    fak_a = net["per_plan"][dedup["plan_a"]["id"]]["first_action_key_id"]
    fak_b = net["per_plan"][dedup["plan_collinear"]["id"]]["first_action_key_id"]
    fak_c = net["per_plan"][dedup["plan_same_endpoint"]["id"]]["first_action_key_id"]
    assert fak_a == fak_b == fak_c
    assert len(net["per_plan"]) == 3
    # Distinct schedules to same endpoint (2, 0) deduplicated to count == 1 in first_action_bounds
    assert net["first_action_bounds"][fak_a]["E_certified_in_count"] == 1
    assert net["first_action_bounds"][fak_a]["E_certified_in_coords"] == [["2", "0"]]


def test_matched_schedule_unknown_bounds_and_resource_ceilings() -> None:
    matched = build_matched_schedule_and_cap_case()
    net_cap = evaluate_network(matched["plans"], matched["worlds"], {**matched["config"], "max_pair_checks": 10})
    cmp_cap = compare_production(matched["plans"], matched["worlds"], matched["config"], max_pair_checks=10, max_block_checks=20)
    cmp_block_cap = compare_production(matched["plans"], matched["worlds"], matched["config"], max_pair_checks=10, max_block_checks=10)

    p2_id = matched["plans"][1]["id"]
    assert net_cap["pairs_checked"] == 10
    assert cmp_cap["pairs_attempted"] == 10
    # 9 pairs * 1 block (plan 1) + 1 pair * 2 blocks (plan 2) == 11 blocks
    assert cmp_cap["blocks_attempted"] == 11
    # Block cap 10 stops mid-pair on plan 2 world 0 block 1 -> UNKNOWN
    assert cmp_block_cap["blocks_attempted"] == 10
    w0_key = ("id", matched["worlds"][0]["id"])
    assert cmp_block_cap["plans"][p2_id]["worlds"][w0_key]["blocks"][0]["status"] == "VALID"
    assert cmp_block_cap["plans"][p2_id]["worlds"][w0_key]["blocks"][1]["status"] == "UNKNOWN"
    assert cmp_block_cap["plans"][p2_id]["worlds"][w0_key]["joint"] == "UNKNOWN"
    # Plan 2 only received 1 pair in net_cap (worlds 1..8 capped -> UNKNOWN) -> E=VALID, R=UNKNOWN
    assert net_cap["per_plan"][p2_id]["E_status"] == "VALID"
    assert net_cap["per_plan"][p2_id]["R_status"] == "UNKNOWN"
    safe_cmp = to_json_safe(cmp_cap)
    assert safe_cmp["plans"][p2_id]["joint_E"] == "VALID"

    ok_ceil, errs_ceil = validate_pilot_ceilings(
        {
            "match_id": "DFL-MAT-J03WMX",
            "anchors_count": 10,
            "scheduled_pairs_per_method": 17280,
            "scheduled_baseline_blocks": 34560,
            "workers": 1,
            "peak_ram_gib": 1.5,
            "max_anchor_seconds": 10.0,
            "total_minutes": 10.0,
        }
    )
    assert ok_ceil, errs_ceil

    bad_ceil, errs_bad = validate_pilot_ceilings(
        {
            "match_id": "metrica_game_1",
            "anchors_count": 11,
            "scheduled_pairs_per_method": 34560,
            "scheduled_baseline_blocks": 69120,
            "workers": 2,
            "peak_ram_gib": 2.5,
            "max_anchor_seconds": 61.0,
            "total_minutes": 31.0,
        }
    )
    assert not bad_ceil and len(errs_bad) == 8


def test_lazy_harness_and_mock_reader_io_proof() -> None:
    def _mock_bounded_reader(req: dict) -> dict:
        return {
            "frames": [{"source_frame_id": "1250", "t_s": "50/1"}],
            "roster": make_compact_roster(),
            "eligibility": "ELIGIBLE",
            "selection_rank_sha256": "a" * 64,
            "io_bounds": {
                "whole_match_loaded": False,
                "future_frames_exposed": False,
                "events_exposed": False,
                "bytes_read_window": 4096,
                "peak_rss_bytes": 64 * 1024 * 1024,
            },
        }

    def _mock_unsupported_reader(req: dict) -> dict:
        return {
            "status": "BLOCKED_UNSUPPORTED_STORAGE",
            "reason_codes": ["BLOCKED_UNSUPPORTED_STORAGE"],
        }

    io_proof = verify_bounded_reader_io_proof(
        _mock_bounded_reader,
        clean_request={"match_id": "synth", "period": "1", "cutoff_s": "50/1"},
        future_mutated_request={"match_id": "synth", "period": "1", "cutoff_s": "50/1", "future_bytes_mutated": True},
    )
    assert io_proof["passed"] is True

    unsup_proof = verify_bounded_reader_io_proof(
        _mock_unsupported_reader,
        clean_request={"match_id": "synth"},
        future_mutated_request={"match_id": "synth"},
        unsupported_storage_request={"storage": "compressed_npz"},
    )
    assert unsup_proof["checks"]["unsupported_storage_blocked"] is True
    assert unsup_proof["passed"] is False  # mock unsupported lacked io_bounds for clean read

    # Real-source cross-module execution remains BLOCKED_EVALUATION
    blocked = run_cross_module_acceptance(synthetic_only=False)
    assert blocked["status"] == "BLOCKED_EVALUATION"

    # Full built-in synthetic acceptance suite passes
    suite = run_synthetic_acceptance_suite(include_frozen_production=True)
    assert suite["overall_passed"] is True
    assert suite["synthetic_only"] is True
    assert suite["candidate_parity_claimed"] is False
