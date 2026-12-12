"""Executable pytest suite for the independent RTON-toy.1 reference oracle and fixtures."""

from __future__ import annotations

from fractions import Fraction
import json
import pytest

from v3.rton.oracle.fixtures import (
    boolean_coupling_oracle,
    build_all_quantifier_states_fixture,
    build_c1_fixture,
    build_c2_fixture,
    build_cv_consistency_fixture,
    build_duplicate_endpoint_and_cap_fixtures,
    build_dwell_and_hold_failure_fixtures,
    build_earlier_arrival_not_simultaneous_fixture,
    build_hidden_info_two_plans_fixture,
    build_immediate_release_fixture,
    build_latent_incompatibility_fixture,
    build_lead_reception_fixture,
    build_malformed_vs_unknown_fixtures,
    build_near_boundary_fixture,
    build_r03d_audit_rejection_fixtures,
    build_tangent_endpoint_zero_rel_vel_fixtures,
    transform_scenario,
)
from v3.rton.oracle.geometry import check_affine_segment_separation
from v3.rton.oracle.integration_spec import (
    assert_json_safe,
    verify_engine_against_oracle,
    verify_primitives_against_oracle,
)
from v3.rton.oracle.rational import (
    eval_path,
    incoming_velocity,
    is_constant_velocity_path,
    parse_path,
    parse_rational,
)
from v3.rton.oracle.reference import (
    oracle_check_control,
    oracle_check_flight,
    oracle_evaluate_execution,
    oracle_evaluate_independent_edges,
    oracle_evaluate_network,
)


def test_rational_parsing_accepts_exact_and_rejects_malformed() -> None:
    assert parse_rational(0) == Fraction(0)
    assert parse_rational(-7) == Fraction(-7)
    assert parse_rational("1/6") == Fraction(1, 6)
    assert parse_rational("16.25") == Fraction(65, 4)
    assert parse_rational("1e-3") == Fraction(1, 1000)
    assert parse_rational(Fraction(65, 48)) == Fraction(65, 48)

    for bad in [True, False, 0.0, 1.5, float("nan"), float("inf"), "NaN", "inf", "1/0", "1_0", "", "  ", None]:
        with pytest.raises(ValueError):
            parse_rational(bad)


def test_polynomial_segment_solver_branches() -> None:
    # Zero-duration point check
    res_pt_hit = check_affine_segment_separation((Fraction(1), Fraction(0)), (Fraction(1), Fraction(0)), Fraction(0), Fraction(0), Fraction(1))
    assert res_pt_hit["cleared"] is False
    assert res_pt_hit["contact_t"] == Fraction(0)

    res_pt_clr = check_affine_segment_separation((Fraction(2), Fraction(0)), (Fraction(2), Fraction(0)), Fraction(0), Fraction(0), Fraction(1))
    assert res_pt_clr["cleared"] is True
    assert res_pt_clr["min_dist_sq"] == Fraction(4)

    # Vertex outside right (monotonic decreasing, min at b)
    res_mono = check_affine_segment_separation((Fraction(5), Fraction(0)), (Fraction(2), Fraction(0)), Fraction(0), Fraction(1), Fraction(1))
    assert res_mono["cleared"] is True
    assert res_mono["min_dist_sq"] == Fraction(4)
    assert res_mono["argmin_t"] == Fraction(1)
    assert res_mono["polynomial"]["vertex_inside"] is False  # type: ignore[index]


def test_c1_stationary_defender_at_2_ball_12t_exact_1_6() -> None:
    fix = build_c1_fixture()
    res = oracle_check_flight(**fix["primitive_flight"])  # type: ignore[arg-type]
    assert_json_safe(res)
    exp = fix["expected"]
    assert res["status"] == exp["status"]  # type: ignore[index]
    assert res["reason"] == exp["reason"]  # type: ignore[index]
    opp = res["evidence"]["opponents"]  # type: ignore[index]
    assert opp["global_argmin_t"] == "1/6"  # type: ignore[index]
    assert opp["contact_t"] == "1/6"  # type: ignore[index]
    assert opp["global_min_dist_sq"] == "0"  # type: ignore[index]


def test_c2_midpoint_16_25_exact_65_48() -> None:
    fix = build_c2_fixture()
    res = oracle_check_flight(**fix["primitive_flight"])  # type: ignore[arg-type]
    assert_json_safe(res)
    exp = fix["expected"]
    assert res["status"] == exp["status"]  # type: ignore[index]
    assert res["reason"] == exp["reason"]  # type: ignore[index]
    opp = res["evidence"]["opponents"]  # type: ignore[index]
    assert opp["global_argmin_t"] == "65/48"  # type: ignore[index]
    assert opp["contact_t"] == "65/48"  # type: ignore[index]
    assert opp["global_min_dist_sq"] == "0"  # type: ignore[index]


def test_tangent_endpoint_and_zero_relative_velocity() -> None:
    cases = build_tangent_endpoint_zero_rel_vel_fixtures()

    r_tan = oracle_check_flight(**cases["tangent_blocked"])  # type: ignore[arg-type]
    assert r_tan["status"] == "INVALID"
    assert r_tan["evidence"]["opponents"]["contact_t"] == "1"  # type: ignore[index]
    assert r_tan["evidence"]["opponents"]["global_min_dist_sq"] == "1"  # type: ignore[index]

    r_end = oracle_check_flight(**cases["endpoint_end_blocked"])  # type: ignore[arg-type]
    assert r_end["status"] == "INVALID"
    assert r_end["evidence"]["opponents"]["contact_t"] == "2"  # type: ignore[index]

    r_start = oracle_check_flight(**cases["endpoint_start_blocked"])  # type: ignore[arg-type]
    assert r_start["status"] == "INVALID"
    assert r_start["evidence"]["opponents"]["contact_t"] == "0"  # type: ignore[index]

    r_z_blk = oracle_check_flight(**cases["zero_rel_vel_blocked"])  # type: ignore[arg-type]
    assert r_z_blk["status"] == "INVALID"
    assert r_z_blk["evidence"]["opponents"]["global_min_dist_sq"] == "1"  # type: ignore[index]

    r_z_clr = oracle_check_flight(**cases["zero_rel_vel_clear"])  # type: ignore[arg-type]
    assert r_z_clr["status"] == "VALID"


def test_immediate_release_contact_under_1m() -> None:
    fix = build_immediate_release_fixture()
    res_blk = oracle_evaluate_execution(fix["plan"], fix["world_blocked"], fix["config"])
    assert_json_safe(res_blk)
    assert res_blk["status"] == "INVALID"
    assert res_blk["reason"] == "opponent_contact_in_control"
    assert res_blk["evidence"]["intervals"][0]["result"]["evidence"]["opponents"]["contact_t"] == "0"  # type: ignore[index]

    res_clr = oracle_evaluate_execution(fix["plan"], fix["world_clear"], fix["config"])
    assert res_clr["status"] == "VALID"


def test_earlier_arrival_not_simultaneous() -> None:
    fix = build_earlier_arrival_not_simultaneous_fixture()
    res = oracle_evaluate_execution(fix["plan"], fix["world"], fix["config"])
    assert_json_safe(res)
    assert res["status"] == "VALID"
    flight_ev = res["evidence"]["intervals"][1]["result"]["evidence"]["opponents"]  # type: ignore[index]
    assert flight_ev["global_min_dist_sq"] == fix["expected_min_dist_sq"]  # type: ignore[index]
    assert flight_ev["global_argmin_t"] == fix["expected_argmin_t"]  # type: ignore[index]


def test_lead_reception_exact_center_and_relative_velocity() -> None:
    fix = build_lead_reception_fixture()
    res_ok = oracle_evaluate_execution(fix["plan"], fix["world_valid"], fix["config"])
    assert res_ok["status"] == "VALID"
    f_ev = res_ok["evidence"]["intervals"][1]["result"]["evidence"]  # type: ignore[index]
    assert f_ev["relative_speed_sq"] == "25"  # type: ignore[index]

    res_miss = oracle_evaluate_execution(fix["plan"], fix["world_center_miss"], fix["config"])
    assert res_miss["status"] == "INVALID"
    assert res_miss["reason"] == "reception_position_mismatch"

    res_fast = oracle_evaluate_execution(fix["plan"], fix["world_valid"], fix["config_speed_tight"])
    assert res_fast["status"] == "INVALID"
    assert res_fast["reason"] == "capture_speed_exceeded"


def test_dwell_held_ball_drift_and_hold_contacts() -> None:
    fix = build_dwell_and_hold_failure_fixtures()
    cfg = fix["config"]
    w_clean = fix["world_clean"]

    assert oracle_evaluate_execution(fix["plan_valid_2pass"], w_clean, cfg)["status"] == "VALID"

    r_mid = oracle_evaluate_execution(fix["plan_insufficient_mid_dwell"], w_clean, cfg)
    assert r_mid["status"] == "INVALID"
    assert r_mid["reason"] == "insufficient_dwell"

    r_fin = oracle_evaluate_execution(fix["plan_insufficient_final_dwell"], w_clean, cfg)
    assert r_fin["status"] == "INVALID"
    assert r_fin["reason"] == "insufficient_final_dwell"

    r_drift = oracle_evaluate_execution(fix["plan_ball_drifts_in_hold"], w_clean, cfg)
    assert r_drift["status"] == "INVALID"
    assert r_drift["reason"] == "held_ball_mismatch"

    r_cdwell = oracle_evaluate_execution(fix["plan_valid_2pass"], fix["world_contact_during_dwell"], cfg)
    assert r_cdwell["status"] == "INVALID"
    assert r_cdwell["reason"] == "opponent_contact_in_control"

    r_cfinal = oracle_evaluate_execution(fix["plan_valid_2pass"], fix["world_contact_during_final_hold"], cfg)
    assert r_cfinal["status"] == "INVALID"
    assert r_cfinal["reason"] == "opponent_contact_in_control"


def test_fixed_plan_and_latent_incompatibility_coupled_vs_independent() -> None:
    fix = build_latent_incompatibility_fixture()
    net = oracle_evaluate_network([fix["plan"]], fix["worlds"], fix["config"])
    assert_json_safe(net)
    p_res = net["per_plan"]["p_latent_incompat"]  # type: ignore[index]
    assert p_res["world_statuses"] == {"World_L": "INVALID", "World_R": "INVALID"}  # type: ignore[index]
    assert p_res["E_status"] == "INVALID"  # type: ignore[index]
    assert p_res["R_status"] == "INVALID"  # type: ignore[index]

    ind = oracle_evaluate_independent_edges([fix["plan"]], fix["worlds"], fix["config"])
    ind_p = ind["per_plan"]["p_latent_incompat"]  # type: ignore[index]
    assert ind_p["edge0_world_statuses"] == ["VALID", "INVALID"]  # type: ignore[index]
    assert ind_p["edge1_world_statuses"] == ["INVALID", "VALID"]  # type: ignore[index]
    assert ind_p["E_independent_edge"] == "VALID"  # type: ignore[index]
    assert ind_p["R_independent_edge"] == "INVALID"  # type: ignore[index]

    # Standalone Boolean coupling oracle check
    b_gap = boolean_coupling_oracle([(True, False), (False, True)])
    assert b_gap == {"independent_E": True, "coupled_E": False, "coupled_R": False}


def test_hidden_info_two_plans_no_universal_and_worldwise_separation() -> None:
    fix = build_hidden_info_two_plans_fixture()
    net = oracle_evaluate_network(fix["plans"], fix["worlds"], fix["config"])
    assert_json_safe(net)

    assert net["per_plan"]["plan_north"]["E_status"] == "VALID"  # type: ignore[index]
    assert net["per_plan"]["plan_north"]["R_status"] == "INVALID"  # type: ignore[index]
    assert net["per_plan"]["plan_south"]["E_status"] == "VALID"  # type: ignore[index]
    assert net["per_plan"]["plan_south"]["R_status"] == "INVALID"  # type: ignore[index]

    bounds_map = net["first_action_bounds"]  # type: ignore[assignment]
    assert len(bounds_map) == 1  # Both plans share the same canonical first-action key!
    grp = next(iter(bounds_map.values()))  # type: ignore[arg-type]
    assert grp["E_certified_in_count"] == 2
    assert grp["E_non_excluded_count"] == 2
    assert grp["R_certified_in_count"] == 0
    assert grp["R_non_excluded_count"] == 0
    # Simultaneous choices per single world = 1, NOT union 2!
    assert grp["worldwise"]["W_north_clear"]["certified_in_count"] == 1
    assert grp["worldwise"]["W_south_clear"]["certified_in_count"] == 1


def test_malformed_raises_value_error_while_incomplete_returns_unknown() -> None:
    fix = build_malformed_vs_unknown_fixtures()
    cfg = fix["config"]
    for bad_plan in fix["malformed_plans"]:  # type: ignore[attr-defined]
        with pytest.raises(ValueError):
            oracle_evaluate_execution(bad_plan, fix["valid_world"], cfg)

    for unk_world in fix["unknown_worlds"]:  # type: ignore[attr-defined]
        res = oracle_evaluate_execution(fix["valid_plan"], unk_world, cfg)
        assert_json_safe(res)
        assert res["status"] == "UNKNOWN"

    # Malformed config checks
    bad_cfg = dict(cfg)  # type: ignore[arg-type]
    bad_cfg["roster"] = {"a1": "A", "a2": "A"}  # Only 1 team
    with pytest.raises(ValueError):
        oracle_evaluate_execution(fix["valid_plan"], fix["valid_world"], bad_cfg)


def test_cv_consistency_and_piecewise_affine_handling() -> None:
    fix = build_cv_consistency_fixture()
    collinear_knots = parse_path(fix["world_collinear_cv"]["player_paths"]["a1"])  # type: ignore[index]
    assert is_constant_velocity_path(collinear_knots) is True

    bend_knots = parse_path(fix["world_piecewise_bend"]["player_paths"]["b1"])  # type: ignore[index]
    assert is_constant_velocity_path(bend_knots) is False

    # Collinear multi-knot CV accepted in strict CV mode
    res_cv = oracle_evaluate_execution(fix["plan"], fix["world_collinear_cv"], fix["config"])
    assert res_cv["status"] == "VALID"

    # Non-collinear piecewise-changing velocity -> UNKNOWN in strict CV mode, VALID in piecewise mode
    res_pw_strict = oracle_evaluate_execution(
        fix["plan"], fix["world_piecewise_bend"], fix["config"], require_cv_player_paths=True
    )
    assert res_pw_strict["status"] == "UNKNOWN"
    assert res_pw_strict["reason"] == "unsupported_piecewise_velocity"

    res_pw_general = oracle_evaluate_execution(
        fix["plan"], fix["world_piecewise_bend"], fix["config"], require_cv_player_paths=False
    )
    assert res_pw_general["status"] == "VALID"


def test_exact_near_boundary_no_epsilon() -> None:
    fix = build_near_boundary_fixture()
    r_eq = oracle_evaluate_execution(fix["plan"], fix["world_exact_tangent"], fix["config"])
    assert r_eq["status"] == "INVALID"
    r_gt = oracle_evaluate_execution(fix["plan"], fix["world_just_outside"], fix["config"])
    assert r_gt["status"] == "VALID"


def test_axis_reflection_axis_swap_and_team_swap_invariance() -> None:
    fix = build_lead_reception_fixture()
    base = oracle_evaluate_execution(fix["plan"], fix["world_valid"], fix["config"])
    assert base["status"] == "VALID"

    symmetries = [
        ("reflect_x", lambda x, y: (-Fraction(x), Fraction(y)), False),
        ("reflect_y", lambda x, y: (Fraction(x), -Fraction(y)), False),
        ("swap_xy", lambda x, y: (Fraction(y), Fraction(x)), False),
        ("swap_xy_and_team", lambda x, y: (Fraction(y), Fraction(x)), True),
    ]
    base_rel_sq = base["evidence"]["intervals"][1]["result"]["evidence"]["relative_speed_sq"]  # type: ignore[index]
    base_min_sq = base["evidence"]["intervals"][1]["result"]["evidence"]["opponents"]["global_min_dist_sq"]  # type: ignore[index]
    base_argmin = base["evidence"]["intervals"][1]["result"]["evidence"]["opponents"]["global_argmin_t"]  # type: ignore[index]

    for _, fn, t_swap in symmetries:
        p_s, w_s, c_s = transform_scenario(
            fix["plan"], fix["world_valid"], fix["config"], coord_fn=fn, team_swap=t_swap  # type: ignore[arg-type]
        )
        res = oracle_evaluate_execution(p_s, w_s, c_s)
        assert res["status"] == base["status"]
        f_ev = res["evidence"]["intervals"][1]["result"]["evidence"]  # type: ignore[index]
        assert f_ev["relative_speed_sq"] == base_rel_sq
        assert f_ev["opponents"]["global_min_dist_sq"] == base_min_sq
        assert f_ev["opponents"]["global_argmin_t"] == base_argmin


def test_duplicate_endpoint_deduplication_and_deterministic_cap() -> None:
    fix = build_duplicate_endpoint_and_cap_fixtures()
    net = oracle_evaluate_network(fix["plans"], [fix["worlds"][0]], fix["config"])  # type: ignore[index]
    assert_json_safe(net)
    assert len(net["first_action_bounds"]) == 1  # type: ignore[arg-type]
    grp = next(iter(net["first_action_bounds"].values()))  # type: ignore[union-attr]
    # 3 distinct plans all terminate at (20, 5) -> deduplicated count == 1!
    assert len(grp["plan_ids"]) == 3
    assert grp["E_certified_in_count"] == 1
    assert grp["E_certified_in_coords"] == [["20", "5"]]
    assert grp["R_certified_in_count"] == 1

    # Cap = 3 over 3 plans x 2 worlds = 6 pairs:
    # Pair 0 (dup_p1, w0)=VALID, Pair 1 (dup_p1, w1)=VALID -> E=VALID, R=VALID
    # Pair 2 (dup_p2, w0)=VALID, Pair 3 (dup_p2, w1)=CAPPED(UNKNOWN) -> E=VALID, R=UNKNOWN
    # Pair 4,5 (dup_p3, *)=CAPPED(UNKNOWN) -> E=UNKNOWN, R=UNKNOWN
    net_cap = oracle_evaluate_network(fix["plans"], fix["worlds"], fix["config_capped_3"])
    assert net_cap["pair_checks_used"] == 3
    assert net_cap["capped_pairs"] == 3
    assert net_cap["per_plan"]["dup_p1"]["E_status"] == "VALID"  # type: ignore[index]
    assert net_cap["per_plan"]["dup_p1"]["R_status"] == "VALID"  # type: ignore[index]
    assert net_cap["per_plan"]["dup_p2_timing"]["E_status"] == "VALID"  # type: ignore[index]
    assert net_cap["per_plan"]["dup_p2_timing"]["R_status"] == "UNKNOWN"  # type: ignore[index]
    assert net_cap["per_plan"]["dup_p3_receiver"]["E_status"] == "UNKNOWN"  # type: ignore[index]
    assert net_cap["per_plan"]["dup_p3_receiver"]["R_status"] == "UNKNOWN"  # type: ignore[index]

    # Bounds monotonicity: R_cert <= E_cert <= E_non_excl and R_cert <= R_non_excl <= E_non_excl
    grp_cap = next(iter(net_cap["first_action_bounds"].values()))  # type: ignore[union-attr]
    assert grp_cap["R_certified_in_count"] <= grp_cap["E_certified_in_count"] <= grp_cap["E_non_excluded_count"]
    assert grp_cap["R_certified_in_count"] <= grp_cap["R_non_excluded_count"] <= grp_cap["E_non_excluded_count"]


def test_all_three_valued_quantifiers() -> None:
    fix = build_all_quantifier_states_fixture()
    cfg = fix["config"]
    p10 = fix["plans"]["p10"]  # type: ignore[index]
    p30 = fix["plans"]["p30"]  # type: ignore[index]
    w10 = fix["worlds"]["W_pos10"]  # type: ignore[index]
    w20 = fix["worlds"]["W_pos20"]  # type: ignore[index]
    w_unk = fix["worlds"]["W_unk"]  # type: ignore[index]

    n1 = oracle_evaluate_network([p10], [w10], cfg)["per_plan"]["p10"]  # type: ignore[index]
    assert (n1["E_status"], n1["R_status"]) == ("VALID", "VALID")  # type: ignore[index]

    n2 = oracle_evaluate_network([p10], [w10, w20], cfg)["per_plan"]["p10"]  # type: ignore[index]
    assert (n2["E_status"], n2["R_status"]) == ("VALID", "INVALID")  # type: ignore[index]

    n3 = oracle_evaluate_network([p10], [w10, w_unk], cfg)["per_plan"]["p10"]  # type: ignore[index]
    assert (n3["E_status"], n3["R_status"]) == ("VALID", "UNKNOWN")  # type: ignore[index]

    n4 = oracle_evaluate_network([p30], [w10, w20], cfg)["per_plan"]["p30"]  # type: ignore[index]
    assert (n4["E_status"], n4["R_status"]) == ("INVALID", "INVALID")  # type: ignore[index]

    n5 = oracle_evaluate_network([p10], [w20, w_unk], cfg)["per_plan"]["p10"]  # type: ignore[index]
    assert (n5["E_status"], n5["R_status"]) == ("UNKNOWN", "INVALID")  # type: ignore[index]

    n6 = oracle_evaluate_network([p10], [w_unk], cfg)["per_plan"]["p10"]  # type: ignore[index]
    assert (n6["E_status"], n6["R_status"]) == ("UNKNOWN", "UNKNOWN")  # type: ignore[index]


def test_r03d_recomputed_f03_and_f04b_rejected() -> None:
    fix = build_r03d_audit_rejection_fixtures()
    r_f03 = oracle_evaluate_execution(fix["f03"]["plan"], fix["f03"]["world"], fix["config"])  # type: ignore[index]
    assert r_f03["status"] == "INVALID"
    assert r_f03["reason"] == "opponent_contact_in_control"

    r_f04b = oracle_evaluate_execution(fix["f04b"]["plan"], fix["f04b"]["world"], fix["config"])  # type: ignore[index]
    assert r_f04b["status"] == "INVALID"
    assert r_f04b["reason"] == "opponent_contact_in_flight"
    assert r_f04b["evidence"]["intervals"][1]["result"]["evidence"]["opponents"]["contact_t"] == "3/2"  # type: ignore[index]


def test_flight_collinear_and_zero_displacement_and_control_rules() -> None:
    # Collinear interior knot in ball flight is allowed (same slope).
    res_col = oracle_check_flight(
        ball_path=[[0, 0, 0], [1, 5, 0], [2, 10, 0]],
        receiver_path=[[0, 10, 0], [2, 10, 0]],
        opponent_paths={},
        release=0,
        receive=2,
        contact_radius=1,
        capture_speed_limit=10,
    )
    assert res_col["status"] == "VALID"

    # Non-collinear bend inside flight interval -> INVALID.
    res_bend = oracle_check_flight(
        ball_path=[[0, 0, 0], [1, 5, 1], [2, 10, 0]],
        receiver_path=[[0, 10, 0], [2, 10, 0]],
        opponent_paths={},
        release=0,
        receive=2,
        contact_radius=1,
        capture_speed_limit=10,
    )
    assert res_bend["status"] == "INVALID"
    assert res_bend["reason"] == "non_affine_ball_flight"

    # Zero-displacement flight -> INVALID.
    res_zero = oracle_check_flight(
        ball_path=[[0, 5, 0], [2, 5, 0]],
        receiver_path=[[0, 5, 0], [2, 5, 0]],
        opponent_paths={},
        release=0,
        receive=2,
        contact_radius=1,
        capture_speed_limit=10,
    )
    assert res_zero["status"] == "INVALID"
    assert res_zero["reason"] == "zero_displacement_flight"

    # Initial holder mismatch & cross-team pass -> INVALID.
    cfg = {
        "horizon": 4,
        "roster": {"a1": "A", "a2": "A", "b1": "B"},
        "contact_radius": 1,
        "capture_speed_limit": 15,
        "min_dwell": "1/2",
        "max_pair_checks": 10,
    }
    world = {
        "id": "w",
        "complete": True,
        "quality_ok": True,
        "player_paths": {
            "a1": [[0, 0, 0], [4, 0, 0]],
            "a2": [[0, 10, 0], [4, 10, 0]],
            "b1": [[0, 30, 30], [4, 30, 30]],
        },
    }
    p_holder = {
        "id": "p_holder_mismatch",
        "initial_holder": "a2",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], [4, 10, 0]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 2}],
    }
    r_holder = oracle_evaluate_execution(p_holder, world, cfg)
    assert r_holder["status"] == "INVALID"
    assert r_holder["reason"] == "initial_holder_mismatch"

    p_cross = {
        "id": "p_cross_team",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 30, 30], [4, 30, 30]],
        "passes": [{"passer": "a1", "receiver": "b1", "release": 1, "receive": 2}],
    }
    r_cross = oracle_evaluate_execution(p_cross, world, cfg)
    assert r_cross["status"] == "INVALID"
    assert r_cross["reason"] == "cross_team_pass"


def test_integration_spec_self_check_with_oracle_callables() -> None:
    prim = verify_primitives_against_oracle(oracle_check_flight, oracle_check_control)
    assert prim["passed"] >= 10
    eng = verify_engine_against_oracle(
        oracle_evaluate_execution,
        oracle_evaluate_network,
        flight_check=oracle_check_flight,
        control_check=oracle_check_control,
    )
    assert eng["passed"] >= 25
    assert json.loads(json.dumps({"prim": prim, "eng": eng}, allow_nan=False))["prim"]["passed"] == prim["passed"]
