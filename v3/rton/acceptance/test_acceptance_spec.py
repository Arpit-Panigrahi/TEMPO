"""Standalone RTON-toy.1 acceptance test specifications.

Prep-safe by default: imports ONLY v3.rton.oracle and v3.rton.acceptance modules.
Candidate parity tests activate only when RTON_RUN_CANDIDATE_PARITY=1 is set
after all concurrent writers complete.
"""

from __future__ import annotations

from fractions import Fraction
import os
import pytest

from v3.rton.acceptance.analytic_cases import (
    build_adversarial_network_cases,
    build_analytic_edge_cases,
    generate_seeded_exact_cases,
    independent_canonical_first_action_key,
    independent_check_control,
    independent_check_flight,
    independent_evaluate_execution,
    independent_evaluate_network,
    verify_contact_witness_and_minimum,
)
from v3.rton.acceptance.harness import (
    MathDisagreementError,
    SchemaMismatchError,
    adapt_network_output,
    adapt_primitive_output,
    compare_network_semantics,
    load_candidate_callables,
    run_candidate_parity_gate,
    run_oracle_validity_gate,
)
from v3.rton.oracle import fixtures, reference


def test_oracle_validity_gate_end_to_end() -> None:
    report = run_oracle_validity_gate()
    assert report["status"] == "PASS"
    assert report["oracle_selfcheck_primitives"] >= 15
    assert report["oracle_selfcheck_engine"] >= 37
    assert report["seeded_cases"] == 32


def test_analytic_oblique_dwell_and_collinear_equivalence() -> None:
    cases = build_analytic_edge_cases()

    ob = cases["oblique_clear"]
    res_ob = reference.oracle_evaluate_execution(ob["plan"], ob["world"], ob["config"])
    assert res_ob["status"] == "VALID"
    opp = res_ob["evidence"]["intervals"][1]["result"]["evidence"]["opponents"]  # type: ignore[index]
    assert opp["global_min_dist_sq"] == "2"  # type: ignore[index]
    assert opp["global_argmin_t"] == "13/4"  # type: ignore[index]
    verify_contact_witness_and_minimum(
        ob["plan"]["ball_path"],
        {"b1": ob["world"]["player_paths"]["b1"]},
        1,
        4,
        ob["config"]["contact_radius"],
        opp,  # type: ignore[arg-type]
    )

    assert (
        reference.oracle_evaluate_execution(
            cases["dwell_boundary_valid"]["plan"],
            cases["dwell_boundary_valid"]["world"],
            cases["dwell_boundary_valid"]["config"],
        )["status"]
        == "VALID"
    )
    assert (
        reference.oracle_evaluate_execution(
            cases["dwell_mid_just_short"]["plan"],
            cases["dwell_mid_just_short"]["world"],
            cases["dwell_mid_just_short"]["config"],
        )["status"]
        == "INVALID"
    )
    assert (
        reference.oracle_evaluate_execution(
            cases["dwell_final_just_short"]["plan"],
            cases["dwell_final_just_short"]["world"],
            cases["dwell_final_just_short"]["config"],
        )["status"]
        == "INVALID"
    )

    col = cases["collinear_equiv"]
    assert (
        reference.oracle_evaluate_execution(col["plan"], col["world"], col["config"])["status"]
        == "VALID"
    )
    assert (
        reference.canonical_first_action_key(col["plan"], col["config"])["key_id"]
        == reference.canonical_first_action_key(col["base_plan"], col["config"])["key_id"]
    )


def test_exact_tangent_vs_1e_minus_12_and_parallel_flight() -> None:
    # Exact tangent ||d||^2 == R^2 -> INVALID; R^2 + 10^-24 -> VALID
    r_tan = reference.oracle_check_flight(
        ball_path=[[0, 0, 0], [2, 10, 0]],
        receiver_path=[[0, 10, 0], [2, 10, 0]],
        opponent_paths={"b1": [[0, 5, 1], [2, 5, 1]]},
        release=0,
        receive=2,
        contact_radius=1,
        capture_speed_limit=10,
    )
    assert r_tan["status"] == "INVALID"
    verify_contact_witness_and_minimum(
        [[0, 0, 0], [2, 10, 0]],
        {"b1": [[0, 5, 1], [2, 5, 1]]},
        0,
        2,
        1,
        r_tan["evidence"]["opponents"],  # type: ignore[arg-type,index]
    )

    r_out = reference.oracle_check_flight(
        ball_path=[[0, 0, 0], [2, 10, 0]],
        receiver_path=[[0, 10, 0], [2, 10, 0]],
        opponent_paths={"b1": [[0, 5, "1.000000000001"], [2, 5, "1.000000000001"]]},
        release=0,
        receive=2,
        contact_radius=1,
        capture_speed_limit=10,
    )
    assert r_out["status"] == "VALID"

    # Parallel equal-velocity A == 0
    r_par = independent_check_flight(
        ball_path=[[0, 0, 0], [2, 10, 0]],
        receiver_path=[[0, 10, 0], [2, 10, 0]],
        opponent_paths={"b1": [[0, 0, 1], [2, 10, 1]]},
        release=0,
        receive=2,
        contact_radius="1/2",
        capture_speed_limit=10,
    )
    assert r_par["status"] == "VALID"


def test_adversarial_keys_permutations_dedup_and_cap() -> None:
    adv = build_adversarial_network_cases()
    m = adv["mixed_1_2_pass_and_perm"]
    base_ora = reference.oracle_evaluate_network(m["plans"], m["worlds"], m["config"])
    base_norm = adapt_network_output(base_ora, m["plans"], m["worlds"], m["config"])

    # Expect 2 first-action keys: one shared by 1-pass + two 2-pass plans, one distinct
    assert len(base_norm["first_action_bounds"]) == 2
    shared_key = independent_canonical_first_action_key(m["plans"][0], m["config"])
    grp = base_norm["first_action_bounds"][shared_key]
    assert grp["plan_ids"] == ["p_one_pass_shared_fa", "p_two_pass_a", "p_two_pass_col_dup"]
    # 1-pass plan contributes no second endpoint; p_two_pass_a and p_two_pass_col_dup share (20, 6) -> dedup count 1
    assert grp["E_certified_in_coords"] == [["20", "6"]]
    assert grp["R_certified_in_coords"] == []
    assert grp["worldwise"]["w_a3_valid"]["certified_in_coords"] == [["20", "6"]]
    assert grp["worldwise"]["w_a4_valid"]["certified_in_coords"] == [["20", "6"]]
    assert grp["worldwise"]["w_unknown"]["certified_in_coords"] == []
    assert grp["worldwise"]["w_unknown"]["non_excluded_coords"] == [["20", "6"]]

    # Uncapped permutation invariance (reverse plans & worlds)
    perm_plans = list(reversed(m["plans"]))
    perm_worlds = list(reversed(m["worlds"]))
    perm_ora = reference.oracle_evaluate_network(perm_plans, perm_worlds, m["config"])
    perm_norm = adapt_network_output(perm_ora, perm_plans, perm_worlds, m["config"])
    assert perm_norm["first_action_bounds"][shared_key]["E_certified_in_coords"] == grp["E_certified_in_coords"]
    assert perm_norm["first_action_bounds"][shared_key]["R_certified_in_coords"] == grp["R_certified_in_coords"]

    # Deterministic cap = 5 across 4 plans x 3 worlds = 12 pairs:
    # Plan 0 gets 3 checks (pair 0,1,2), Plan 1 gets 2 checks (pair 3,4; pair 5 capped -> UNKNOWN), Plans 2,3 all UNKNOWN
    cap = adv["capped_5"]
    cap_ora = reference.oracle_evaluate_network(cap["plans"], cap["worlds"], cap["config"])
    assert cap_ora["pair_checks_used"] == 5
    assert cap_ora["capped_pairs"] == 7
    assert cap_ora["per_plan"]["p_two_pass_a"]["world_statuses"]["w_unknown"] == "UNKNOWN"  # type: ignore[index]
    assert cap_ora["per_plan"]["p_two_pass_a"]["E_status"] == "VALID"  # type: ignore[index]
    assert cap_ora["per_plan"]["p_two_pass_col_dup"]["E_status"] == "UNKNOWN"  # type: ignore[index]


def test_malformed_inputs_vs_unknown_worlds_and_early_unknown_later_invalid() -> None:
    mvu = fixtures.build_malformed_vs_unknown_fixtures()
    cfg = mvu["config"]
    valid_p = mvu["valid_plan"]
    valid_w = mvu["valid_world"]

    extra_malformed_plans = [
        *mvu["malformed_plans"],  # type: ignore[list-item]
        {**valid_p, "id": "m_nan", "ball_path": [[0, "NaN", 0], [4, 10, 0]]},  # type: ignore[dict-item]
        {**valid_p, "id": "m_div0", "ball_path": [[0, "1/0", 0], [4, 10, 0]]},  # type: ignore[dict-item]
        {**valid_p, "id": "m_short_horizon", "ball_path": [[0, 0, 0], [3, 10, 0]]},  # type: ignore[dict-item]
        {
            **valid_p,  # type: ignore[dict-item]
            "id": "m_overlap_pass",
            "passes": [
                {"passer": "a1", "receiver": "a2", "release": 1, "receive": 2},
                {"passer": "a2", "receiver": "a1", "release": "3/2", "receive": 3},
            ],
        },
        {
            **valid_p,  # type: ignore[dict-item]
            "id": "m_three_passes",
            "passes": [
                {"passer": "a1", "receiver": "a2", "release": 0, "receive": 1},
                {"passer": "a2", "receiver": "a1", "release": 2, "receive": 3},
                {"passer": "a1", "receiver": "a2", "release": 3, "receive": "7/2"},
            ],
        },
    ]
    for mp in extra_malformed_plans:
        with pytest.raises(ValueError):
            reference.oracle_evaluate_execution(mp, valid_w, cfg)
        with pytest.raises(ValueError):
            independent_evaluate_execution(mp, valid_w, cfg)  # type: ignore[arg-type]

    for uw in mvu["unknown_worlds"]:  # type: ignore[attr-defined]
        assert reference.oracle_evaluate_execution(valid_p, uw, cfg)["status"] == "UNKNOWN"
        assert independent_evaluate_execution(valid_p, uw, cfg)["status"] == "UNKNOWN"  # type: ignore[arg-type]

    # Early UNKNOWN + later INVALID under Kleene 3-valued conjunction (independent evaluator)
    dh = fixtures.build_dwell_and_hold_failure_fixtures()
    res_unk_inv = independent_evaluate_execution(
        dh["plan_valid_2pass"],  # type: ignore[arg-type]
        dh["world_contact_during_final_hold"],  # type: ignore[arg-type]
        dh["config"],  # type: ignore[arg-type]
        flight_check=lambda *a, **kw: (
            {"status": "UNKNOWN"} if Fraction(a[3]) == 1 else independent_check_flight(*a, **kw)
        ),
        control_check=independent_check_control,
    )
    assert res_unk_inv["status"] == "INVALID"


def test_seeded_randomized_exact_cases_against_oracle() -> None:
    for sc in generate_seeded_exact_cases(seed=20261208, count=32):
        ora = reference.oracle_evaluate_network(sc["plans"], sc["worlds"], sc["config"])
        norm = adapt_network_output(ora, sc["plans"], sc["worlds"], sc["config"], label=sc["name"])
        compare_network_semantics(sc["expected"], norm, label=sc["name"])


def test_schema_adapter_distinguishes_schema_mismatch_from_math_disagreement() -> None:
    adv = build_adversarial_network_cases()["mixed_1_2_pass_and_perm"]
    exp = independent_evaluate_network(adv["plans"], adv["worlds"], adv["config"])

    # Synthetic candidate conforming to engine/DELIVERY.md schema
    fa_keys = {
        p["id"]: independent_canonical_first_action_key(p, adv["config"]) for p in adv["plans"]
    }
    import json

    eb_list = []
    for key_id, b in exp["first_action_bounds"].items():
        eb_list.append({
            "first_action": json.loads(key_id),
            "plan_ids": b["plan_ids"],
            "E": {"lower": b["E_certified_in_coords"], "upper": b["E_non_excluded_coords"]},
            "R": {"lower": b["R_certified_in_coords"], "upper": b["R_non_excluded_coords"]},
            "worldwise": {
                wid: {
                    "lower": wb["certified_in_coords"],
                    "upper": wb["non_excluded_coords"],
                }
                for wid, wb in b["worldwise"].items()
            },
        })
    mock_cand = {
        "world_order": exp["world_ids"],
        "pairs_checked": exp["pair_checks_used"],
        "plans": [
            {
                "id": pid,
                "E": p["E_status"],
                "R": p["R_status"],
                "pairs": p["world_statuses"],
                "witness": None,
                "counterexample": None,
            }
            for pid, p in exp["per_plan"].items()
        ],
        "endpoint_bounds": eb_list,
    }
    adapted = adapt_network_output(mock_cand, adv["plans"], adv["worlds"], adv["config"])
    compare_network_semantics(exp, adapted, label="mock_candidate")

    # Missing required field -> SchemaMismatchError (not MathDisagreementError)
    with pytest.raises(SchemaMismatchError):
        adapt_network_output({"plans": []}, adv["plans"], adv["worlds"], adv["config"])

    # Float leak -> MathDisagreementError
    with pytest.raises(MathDisagreementError):
        adapt_primitive_output({"status": "VALID", "evidence": {"opponents": {}}, "bad": 1.5})

    # Wrong quantifier -> MathDisagreementError
    bad_math = dict(mock_cand)
    bad_math["plans"] = [dict(mock_cand["plans"][0], E="INVALID"), *mock_cand["plans"][1:]]
    bad_adapted = adapt_network_output(bad_math, adv["plans"], adv["worlds"], adv["config"])
    with pytest.raises(MathDisagreementError):
        compare_network_semantics(exp, bad_adapted, label="bad_math")


def test_baseline_coupled_vs_independent_edge_gap() -> None:
    li = fixtures.build_latent_incompatibility_fixture()
    coupled = reference.oracle_evaluate_network([li["plan"]], li["worlds"], li["config"])
    indep = reference.oracle_evaluate_independent_edges([li["plan"]], li["worlds"], li["config"])
    assert coupled["per_plan"]["p_latent_incompat"]["E_status"] == "INVALID"  # type: ignore[index]
    assert indep["per_plan"]["p_latent_incompat"]["E_independent_edge"] == "VALID"  # type: ignore[index]


@pytest.mark.skipif(
    os.environ.get("RTON_RUN_CANDIDATE_PARITY") != "1",
    reason="Candidate parity gate is dormant until concurrent writers complete (set RTON_RUN_CANDIDATE_PARITY=1).",
)
def test_candidate_parity_gate_when_enabled() -> None:
    callables = load_candidate_callables()
    report = run_candidate_parity_gate(
        flight_check=callables["flight_check"],
        control_check=callables["control_check"],
        evaluate_execution=callables["evaluate_execution"],
        evaluate_network=callables["evaluate_network"],
    )
    assert report["status"] == "PASS"
