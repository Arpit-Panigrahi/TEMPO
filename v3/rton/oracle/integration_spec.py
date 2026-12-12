"""Integration test SPEC and callable adapter harness for cross-writer verification.

Zero imports of sibling modules (physics, kinematics, engine). Callers/reviewers
inject callables (or invoke the CLI runner once all concurrent writers complete).
"""

from __future__ import annotations

from fractions import Fraction
import json
from typing import Any, Callable

from v3.rton.oracle.fixtures import (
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
from v3.rton.oracle.reference import (
    oracle_check_control,
    oracle_check_flight,
    oracle_evaluate_execution,
    oracle_evaluate_network,
)

FlightCheckFn = Callable[..., dict[str, Any]]
ControlCheckFn = Callable[..., dict[str, Any]]
EvalExecFn = Callable[..., dict[str, Any]]
EvalNetFn = Callable[..., dict[str, Any]]

INTEGRATION_SPEC: dict[str, object] = {
    "contract": "RTON-toy.1",
    "targets": {
        "primitives": {
            "module": "v3.rton.physics.primitives",
            "functions": ["check_flight", "check_control"],
        },
        "engine": {
            "module": "v3.rton.engine.sequence",
            "functions": ["evaluate_execution", "evaluate_network"],
            "kwargs": ["flight_check", "control_check"],
        },
    },
    "invariants": [
        "All output dicts must serialize via json.dumps(..., allow_nan=False) with no floats/infinities.",
        "Exact status parity (VALID | INVALID | UNKNOWN) across all frozen fixtures.",
        "Malformed declarations raise ValueError; incomplete/corrupt/unsupported worlds return UNKNOWN.",
        "Engine Stage 0 enforces CV player trajectories (collinear multi-knot CV accepted; slope changes -> UNKNOWN).",
        "Network aggregation matches E/R 3-valued quantifiers, deterministic max_pair_checks cap, and deduplicated second-terminal-coordinate bounds.",
    ],
}


def assert_json_safe(payload: object, *, label: str = "output") -> None:
    """Assert payload serializes cleanly as strict JSON without NaN/Infinity or floats."""
    json.dumps(payload, allow_nan=False)
    _assert_no_floats(payload, path=label)


def _assert_no_floats(obj: object, *, path: str) -> None:
    if isinstance(obj, float):
        raise AssertionError(f"{path}: unexpected float {obj!r} in certified rational output")
    if isinstance(obj, dict):
        for k, v in obj.items():
            _assert_no_floats(v, path=f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            _assert_no_floats(item, path=f"{path}[{idx}]")


def verify_primitives_against_oracle(
    flight_check: FlightCheckFn,
    control_check: ControlCheckFn,
) -> dict[str, object]:
    """Compare injected primitive callables against the independent oracle across all primitive fixtures."""
    results: list[dict[str, object]] = []

    c1 = build_c1_fixture()["primitive_flight"]
    c2 = build_c2_fixture()["primitive_flight"]
    tez = build_tangent_endpoint_zero_rel_vel_fixtures()

    flight_cases: list[tuple[str, dict[str, Any]]] = [
        ("c1_1_6", c1),  # type: ignore[list-item]
        ("c2_65_48", c2),  # type: ignore[list-item]
        *[(k, v) for k, v in tez.items()],  # type: ignore[misc]
        (
            "near_boundary_clear",
            {
                "ball_path": [[0, 0, 0], [2, 10, 0]],
                "receiver_path": [[0, 10, 0], [2, 10, 0]],
                "opponent_paths": {"b1": [[0, 5, "1.000000000001"], [2, 5, "1.000000000001"]]},
                "release": 0,
                "receive": 2,
                "contact_radius": 1,
                "capture_speed_limit": 15,
            },
        ),
        (
            "near_boundary_speed_exact",
            {
                "ball_path": [[0, 0, 0], [2, 10, 0]],
                "receiver_path": [[0, 10, 0], [2, 10, 0]],
                "opponent_paths": {},
                "release": 0,
                "receive": 2,
                "contact_radius": 1,
                "capture_speed_limit": 5,
            },
        ),
        (
            "near_boundary_speed_over",
            {
                "ball_path": [[0, 0, 0], [2, 10, 0]],
                "receiver_path": [[0, 10, 0], [2, 10, 0]],
                "opponent_paths": {},
                "release": 0,
                "receive": 2,
                "contact_radius": 1,
                "capture_speed_limit": "4.999999999999",
            },
        ),
    ]

    for name, kwargs in flight_cases:
        expected = oracle_check_flight(**kwargs)
        actual = flight_check(**kwargs)
        assert_json_safe(actual, label=f"flight.{name}")
        if actual.get("status") != expected["status"]:
            raise AssertionError(
                f"flight.{name}: status mismatch (expected {expected['status']}, got {actual})"
            )
        results.append({"case": f"flight.{name}", "status": actual["status"]})

    control_cases: list[tuple[str, dict[str, Any]]] = [
        (
            "zero_duration_blocked",
            {
                "ball_path": [[0, 0, 0], [2, 0, 0]],
                "holder_path": [[0, 0, 0], [2, 0, 0]],
                "opponent_paths": {"b1": [[0, "1/2", 0], [2, 10, 0]]},
                "start": 0,
                "end": 0,
                "contact_radius": 1,
            },
        ),
        (
            "zero_duration_clear",
            {
                "ball_path": [[0, 0, 0], [2, 0, 0]],
                "holder_path": [[0, 0, 0], [2, 0, 0]],
                "opponent_paths": {"b1": [[0, 2, 0], [2, 2, 0]]},
                "start": 0,
                "end": 0,
                "contact_radius": 1,
            },
        ),
        (
            "held_ball_drifts",
            {
                "ball_path": [[0, 0, 0], [2, 1, 0]],
                "holder_path": [[0, 0, 0], [2, 0, 0]],
                "opponent_paths": {},
                "start": 0,
                "end": 2,
                "contact_radius": 1,
            },
        ),
    ]

    for name, kwargs in control_cases:
        expected = oracle_check_control(**kwargs)
        actual = control_check(**kwargs)
        assert_json_safe(actual, label=f"control.{name}")
        if actual.get("status") != expected["status"]:
            raise AssertionError(
                f"control.{name}: status mismatch (expected {expected['status']}, got {actual})"
            )
        results.append({"case": f"control.{name}", "status": actual["status"]})

    # Malformed float rejection check
    for label, fn, bad_kwargs in [
        (
            "flight_rejects_float",
            flight_check,
            {
                "ball_path": [[0, 0.0, 0], [1, 1, 0]],
                "receiver_path": [[0, 1, 0], [1, 1, 0]],
                "opponent_paths": {},
                "release": 0,
                "receive": 1,
                "contact_radius": 1,
                "capture_speed_limit": 5,
            },
        ),
        (
            "control_rejects_float",
            control_check,
            {
                "ball_path": [[0, 0, 0], [1, 0, 0]],
                "holder_path": [[0, 0, 0], [1, 0, 0]],
                "opponent_paths": {},
                "start": 0.0,
                "end": 1,
                "contact_radius": 1,
            },
        ),
    ]:
        try:
            fn(**bad_kwargs)
        except ValueError:
            results.append({"case": label, "status": "ValueError"})
        else:
            raise AssertionError(f"{label}: expected ValueError on float input")

    return {"passed": len(results), "cases": results}


def verify_engine_against_oracle(
    evaluate_execution_fn: EvalExecFn,
    evaluate_network_fn: EvalNetFn,
    *,
    flight_check: FlightCheckFn | None = None,
    control_check: ControlCheckFn | None = None,
) -> dict[str, object]:
    """Compare injected execution/network callables against the oracle across all fixtures."""
    fc = flight_check or oracle_check_flight
    cc = control_check or oracle_check_control
    results: list[dict[str, object]] = []

    def check_exec(name: str, plan: dict[str, Any], world: dict[str, Any], config: dict[str, Any]) -> None:
        exp = oracle_evaluate_execution(plan, world, config)
        act = evaluate_execution_fn(plan, world, config, flight_check=fc, control_check=cc)
        assert_json_safe(act, label=f"exec.{name}")
        if act.get("status") != exp["status"]:
            raise AssertionError(
                f"exec.{name}: status mismatch (expected {exp['status']} [{exp['reason']}], "
                f"got {act.get('status')} [{act.get('reason')}])"
            )
        results.append({"case": f"exec.{name}", "status": act["status"]})

    imm = build_immediate_release_fixture()
    check_exec("immediate_blocked", imm["plan"], imm["world_blocked"], imm["config"])  # type: ignore[arg-type]
    check_exec("immediate_clear", imm["plan"], imm["world_clear"], imm["config"])  # type: ignore[arg-type]

    early = build_earlier_arrival_not_simultaneous_fixture()
    check_exec("earlier_arrival", early["plan"], early["world"], early["config"])  # type: ignore[arg-type]

    lead = build_lead_reception_fixture()
    check_exec("lead_valid", lead["plan"], lead["world_valid"], lead["config"])  # type: ignore[arg-type]
    check_exec("lead_center_miss", lead["plan"], lead["world_center_miss"], lead["config"])  # type: ignore[arg-type]
    check_exec("lead_speed_tight", lead["plan"], lead["world_valid"], lead["config_speed_tight"])  # type: ignore[arg-type]

    dh = build_dwell_and_hold_failure_fixtures()
    check_exec("insufficient_mid_dwell", dh["plan_insufficient_mid_dwell"], dh["world_clean"], dh["config"])  # type: ignore[arg-type]
    check_exec("insufficient_final_dwell", dh["plan_insufficient_final_dwell"], dh["world_clean"], dh["config"])  # type: ignore[arg-type]
    check_exec("ball_drifts_in_hold", dh["plan_ball_drifts_in_hold"], dh["world_clean"], dh["config"])  # type: ignore[arg-type]
    check_exec("valid_2pass", dh["plan_valid_2pass"], dh["world_clean"], dh["config"])  # type: ignore[arg-type]
    check_exec("contact_during_dwell", dh["plan_valid_2pass"], dh["world_contact_during_dwell"], dh["config"])  # type: ignore[arg-type]
    check_exec("contact_during_final_hold", dh["plan_valid_2pass"], dh["world_contact_during_final_hold"], dh["config"])  # type: ignore[arg-type]

    cv = build_cv_consistency_fixture()
    check_exec("cv_collinear", cv["plan"], cv["world_collinear_cv"], cv["config"])  # type: ignore[arg-type]
    check_exec("cv_piecewise_unknown", cv["plan"], cv["world_piecewise_bend"], cv["config"])  # type: ignore[arg-type]

    nb = build_near_boundary_fixture()
    check_exec("near_boundary_eq", nb["plan"], nb["world_exact_tangent"], nb["config"])  # type: ignore[arg-type]
    check_exec("near_boundary_gt", nb["plan"], nb["world_just_outside"], nb["config"])  # type: ignore[arg-type]

    # Symmetry invariance: reflection + axis swap + team swap
    p_sym, w_sym, c_sym = transform_scenario(
        lead["plan"],  # type: ignore[arg-type]
        lead["world_valid"],  # type: ignore[arg-type]
        lead["config"],  # type: ignore[arg-type]
        coord_fn=lambda x, y: (y, -Fraction(x) if not isinstance(x, Fraction) else -x),
        team_swap=True,
    )
    check_exec("symmetry_swap_reflect_team", p_sym, w_sym, c_sym)

    mvu = build_malformed_vs_unknown_fixtures()
    for idx, uw in enumerate(mvu["unknown_worlds"]):  # type: ignore[arg-type]
        check_exec(f"unknown_world_{idx}", mvu["valid_plan"], uw, mvu["config"])  # type: ignore[arg-type]
    for idx, mp in enumerate(mvu["malformed_plans"]):  # type: ignore[arg-type]
        try:
            evaluate_execution_fn(mp, mvu["valid_world"], mvu["config"], flight_check=fc, control_check=cc)
        except ValueError:
            results.append({"case": f"malformed_plan_{idx}", "status": "ValueError"})
        else:
            raise AssertionError(f"malformed_plan_{idx}: expected ValueError")

    r03d = build_r03d_audit_rejection_fixtures()
    check_exec("r03d_f03", r03d["f03"]["plan"], r03d["f03"]["world"], r03d["config"])  # type: ignore[index]
    check_exec("r03d_f04b", r03d["f04b"]["plan"], r03d["f04b"]["world"], r03d["config"])  # type: ignore[index]

    # Network-level comparisons
    def check_net(name: str, plans: list[dict[str, Any]], worlds: list[dict[str, Any]], config: dict[str, Any]) -> None:
        exp = oracle_evaluate_network(plans, worlds, config)
        act = evaluate_network_fn(plans, worlds, config, flight_check=fc, control_check=cc)
        assert_json_safe(act, label=f"net.{name}")
        for pid, exp_p in exp["per_plan"].items():  # type: ignore[union-attr]
            act_p = act["per_plan"][pid]
            if (act_p["E_status"], act_p["R_status"]) != (exp_p["E_status"], exp_p["R_status"]):
                raise AssertionError(
                    f"net.{name}.{pid}: quantifier mismatch "
                    f"(expected {(exp_p['E_status'], exp_p['R_status'])}, "
                    f"got {(act_p['E_status'], act_p['R_status'])})"
                )
        results.append({"case": f"net.{name}", "plans": len(plans)})

    li = build_latent_incompatibility_fixture()
    check_net("latent_incompat", [li["plan"]], li["worlds"], li["config"])  # type: ignore[arg-type]

    hi = build_hidden_info_two_plans_fixture()
    check_net("hidden_info", hi["plans"], hi["worlds"], hi["config"])  # type: ignore[arg-type]

    dup = build_duplicate_endpoint_and_cap_fixtures()
    check_net("dup_uncapped", dup["plans"], dup["worlds"], dup["config"])  # type: ignore[arg-type]
    check_net("dup_capped_3", dup["plans"], dup["worlds"], dup["config_capped_3"])  # type: ignore[arg-type]

    aq = build_all_quantifier_states_fixture()
    check_net(
        "all_quantifiers",
        [aq["plans"]["p10"], aq["plans"]["p30"]],  # type: ignore[index]
        [aq["worlds"]["W_pos10"], aq["worlds"]["W_pos20"], aq["worlds"]["W_unk"]],  # type: ignore[index]
        aq["config"],  # type: ignore[arg-type]
    )

    return {"passed": len(results), "cases": results}


if __name__ == "__main__":
    import argparse
    import importlib

    parser = argparse.ArgumentParser(
        description="Run independent RTON-toy.1 oracle comparison against sibling modules."
    )
    parser.add_argument("--physics-module", default=None, help="e.g. v3.rton.physics.primitives")
    parser.add_argument("--engine-module", default=None, help="e.g. v3.rton.engine.sequence")
    args = parser.parse_args()

    if args.physics_module:
        phys = importlib.import_module(args.physics_module)
        fc_fn, cc_fn = phys.check_flight, phys.check_control
    else:
        fc_fn, cc_fn = oracle_check_flight, oracle_check_control

    prim_report = verify_primitives_against_oracle(fc_fn, cc_fn)

    if args.engine_module:
        eng = importlib.import_module(args.engine_module)
        ee_fn, en_fn = eng.evaluate_execution, eng.evaluate_network
    else:
        ee_fn, en_fn = oracle_evaluate_execution, oracle_evaluate_network

    eng_report = verify_engine_against_oracle(ee_fn, en_fn, flight_check=fc_fn, control_check=cc_fn)
    print(json.dumps({"primitives": prim_report, "engine": eng_report}, indent=2))
