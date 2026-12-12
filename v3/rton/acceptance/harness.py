"""Standalone acceptance harness and schema adapter for RTON-toy.1.

Strictly avoids top-level imports of evolving sibling modules (physics, kinematics,
engine, integration). Callables are injected or lazily loaded only when running
the Candidate Parity Gate after concurrent writers finish.
"""

from __future__ import annotations

from fractions import Fraction
import importlib
import json
from typing import Any, Callable, Mapping, Sequence

from v3.rton.acceptance.analytic_cases import (
    build_adversarial_network_cases,
    build_analytic_edge_cases,
    generate_seeded_exact_cases,
    independent_canonical_first_action_key,
    independent_check_control,
    independent_check_flight,
    independent_evaluate_execution,
    independent_evaluate_network,
    to_exact,
    verify_contact_witness_and_minimum,
)


class SchemaMismatchError(AssertionError):
    """Raised when candidate output schema does not match adapter expectations."""


class MathDisagreementError(AssertionError):
    """Raised when adapted semantics disagree mathematically with the oracle."""


def assert_strict_json_no_floats(payload: object, *, label: str = "payload") -> None:
    """Reject floats, NaN, Infinity, or non-JSON-serializable values."""
    try:
        json.dumps(payload, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise SchemaMismatchError(f"{label}: failed strict json.dumps: {exc}") from exc

    def _walk(obj: object, path: str) -> None:
        if isinstance(obj, float):
            raise MathDisagreementError(f"{path}: float {obj!r} forbidden in certified output")
        if isinstance(obj, dict):
            for k, v in obj.items():
                _walk(v, f"{path}.{k}")
        elif isinstance(obj, (list, tuple)):
            for i, item in enumerate(obj):
                _walk(item, f"{path}[{i}]")

    _walk(payload, label)


def _canon_coord(coord: object) -> tuple[str, str]:
    if not isinstance(coord, (list, tuple)) or len(coord) != 2:
        raise SchemaMismatchError(f"expected 2D coordinate, got {coord!r}")
    return (str(to_exact(coord[0], label="coord.x")), str(to_exact(coord[1], label="coord.y")))


def _canon_coord_set(coords: object) -> list[list[str]]:
    if not isinstance(coords, (list, tuple, set)):
        raise SchemaMismatchError(f"expected coordinate collection, got {type(coords).__name__}")
    norm = sorted({_canon_coord(c) for c in coords})
    return [[x, y] for x, y in norm]


def adapt_primitive_output(raw: object, *, label: str = "primitive") -> dict[str, Any]:
    """Normalize oracle or candidate primitive output into a common semantic dict."""
    assert_strict_json_no_floats(raw, label=label)
    if not isinstance(raw, Mapping):
        raise SchemaMismatchError(f"{label}: expected mapping, got {type(raw).__name__}")
    status = raw.get("status")
    if status not in ("VALID", "INVALID", "UNKNOWN"):
        raise SchemaMismatchError(f"{label}: invalid status {status!r}")
    ev = raw.get("evidence")
    if not isinstance(ev, Mapping):
        raise SchemaMismatchError(f"{label}: missing evidence mapping")

    # Oracle stores per_opponent under evidence["opponents"]["per_opponent"];
    # physics candidate may store under evidence["opponents"] directly or same nesting.
    opps_raw = ev.get("opponents")
    per_opp: dict[str, dict[str, Any]] = {}
    if isinstance(opps_raw, Mapping) and isinstance(opps_raw.get("per_opponent"), Mapping):
        src_opps = opps_raw["per_opponent"]
    elif isinstance(opps_raw, Mapping):
        src_opps = opps_raw
    else:
        raise SchemaMismatchError(f"{label}: unrecognized opponents evidence shape")

    for oid, odata in src_opps.items():
        if not isinstance(odata, Mapping):
            raise SchemaMismatchError(f"{label}.opponents[{oid!r}]: expected mapping")
        if "min_dist_sq" not in odata or "argmin_t" not in odata:
            raise SchemaMismatchError(f"{label}.opponents[{oid!r}]: missing min_dist_sq/argmin_t")
        cleared = odata.get("cleared")
        if cleared is None and "closed_contact" in odata:
            cleared = not bool(odata["closed_contact"])
        elif cleared is None and "contact" in odata:
            cleared = not bool(odata["contact"])
        per_opp[str(oid)] = {
            "cleared": bool(cleared) if cleared is not None else None,
            "min_dist_sq": str(to_exact(odata["min_dist_sq"], label=f"{oid}.min_dist_sq")),
            "argmin_t": str(to_exact(odata["argmin_t"], label=f"{oid}.argmin_t")),
            "contact_t": None if odata.get("contact_t") is None else str(to_exact(odata["contact_t"], label=f"{oid}.contact_t")),
        }

    return {"status": status, "reason": str(raw.get("reason", "")), "per_opponent": per_opp}


def _first_action_key_id_from_candidate_obj(fa_obj: Mapping[str, Any]) -> str:
    """Normalize a candidate first-action descriptor into canonical JSON key_id."""
    if "key_id" in fa_obj and isinstance(fa_obj["key_id"], str):
        return fa_obj["key_id"]
    try:
        passer = str(fa_obj["passer"])
        receiver = str(fa_obj["receiver"])
        release = str(to_exact(fa_obj["release"], label="fa.release"))
        receive = str(to_exact(fa_obj["receive"], label="fa.receive"))
        rp = fa_obj.get("release_point") or fa_obj.get("start_point")
        cp = fa_obj.get("reception_point") or fa_obj.get("end_point")
        assert rp is not None and cp is not None
        rel_pt = [str(to_exact(rp[0])), str(to_exact(rp[1]))]
        rec_pt = [str(to_exact(cp[0])), str(to_exact(cp[1]))]
    except (KeyError, AssertionError, ValueError, TypeError) as exc:
        raise SchemaMismatchError(f"unrecognized first_action descriptor: {fa_obj!r}") from exc

    fl = fa_obj.get("flight_law")
    if isinstance(fl, Mapping):
        law_norm = {
            "single_affine": bool(fl.get("single_affine", True)),
            "velocity": None if fl.get("velocity") is None else [str(to_exact(fl["velocity"][0])), str(to_exact(fl["velocity"][1]))],
            "knots": [
                [str(to_exact(k[0])), str(to_exact(k[1])), str(to_exact(k[2]))]
                for k in fl.get("knots", [])
            ],
        }
    else:
        rel_q, rec_q = to_exact(release), to_exact(receive)
        dt = rec_q - rel_q
        vx = (to_exact(rec_pt[0]) - to_exact(rel_pt[0])) / dt
        vy = (to_exact(rec_pt[1]) - to_exact(rel_pt[1])) / dt
        law_norm = {
            "single_affine": True,
            "velocity": [str(vx), str(vy)],
            "knots": [[release, *rel_pt], [receive, *rec_pt]],
        }
    obj = {
        "passer": passer,
        "receiver": receiver,
        "release": release,
        "receive": receive,
        "release_point": rel_pt,
        "reception_point": rec_pt,
        "flight_law": law_norm,
    }
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def adapt_network_output(
    raw: object,
    plans: Sequence[Mapping[str, Any]],
    worlds: Sequence[Mapping[str, Any]],
    config: Mapping[str, Any],
    *,
    label: str = "network",
) -> dict[str, Any]:
    """Adapt either oracle.reference or engine.sequence network output to canonical comparison form."""
    assert_strict_json_no_floats(raw, label=label)
    if not isinstance(raw, Mapping):
        raise SchemaMismatchError(f"{label}: expected mapping, got {type(raw).__name__}")

    # Branch 1: Oracle / canonical schema
    if "per_plan" in raw and "first_action_bounds" in raw:
        world_ids = list(raw.get("world_ids", []))
        if not world_ids:
            raise SchemaMismatchError(f"{label}: missing world_ids")
        per_plan: dict[str, dict[str, Any]] = {}
        for pid, pdata in raw["per_plan"].items():
            per_plan[pid] = {
                "E_status": pdata["E_status"],
                "R_status": pdata["R_status"],
                "world_statuses": dict(pdata["world_statuses"]),
                "first_action_key_id": pdata.get("first_action_key_id"),
                "second_terminal_coordinate": pdata.get("second_terminal_coordinate"),
                "witness": pdata.get("witness"),
                "counterexample": pdata.get("counterexample"),
            }
        bounds: dict[str, dict[str, Any]] = {}
        for key_id, bdata in raw["first_action_bounds"].items():
            ww = {}
            for wid in world_ids:
                wentry = bdata["worldwise"][wid]
                ww[wid] = {
                    "certified_in_coords": _canon_coord_set(wentry["certified_in_coords"]),
                    "non_excluded_coords": _canon_coord_set(wentry["non_excluded_coords"]),
                }
            bounds[key_id] = {
                "plan_ids": sorted(bdata["plan_ids"]),
                "E_certified_in_coords": _canon_coord_set(bdata["E_certified_in_coords"]),
                "E_non_excluded_coords": _canon_coord_set(bdata["E_non_excluded_coords"]),
                "R_certified_in_coords": _canon_coord_set(bdata["R_certified_in_coords"]),
                "R_non_excluded_coords": _canon_coord_set(bdata["R_non_excluded_coords"]),
                "worldwise": ww,
            }
        return {
            "pair_checks_used": int(raw["pair_checks_used"]),
            "world_ids": world_ids,
            "per_plan": per_plan,
            "first_action_bounds": bounds,
        }

    # Branch 2: Candidate engine/DELIVERY.md schema (plans, endpoint_bounds, pairs_checked, world_order)
    if "plans" in raw and "endpoint_bounds" in raw:
        world_ids = list(raw.get("world_order", []))
        if not world_ids:
            raise SchemaMismatchError(f"{label}: missing world_order")
        pairs_checked = raw.get("pairs_checked")
        if pairs_checked is None:
            raise SchemaMismatchError(f"{label}: missing pairs_checked")

        plan_key_by_id = {
            str(p["id"]): independent_canonical_first_action_key(p, config) for p in plans
        }
        per_plan = {}
        for pentry in raw["plans"]:
            if not isinstance(pentry, Mapping) or "id" not in pentry:
                raise SchemaMismatchError(f"{label}: malformed plans entry {pentry!r}")
            pid = str(pentry["id"])
            pairs = pentry.get("pairs")
            if isinstance(pairs, Mapping):
                w_statuses = {str(wid): str(pairs[wid]["status"] if isinstance(pairs[wid], Mapping) else pairs[wid]) for wid in world_ids}
            elif isinstance(pairs, (list, tuple)) and len(pairs) == len(world_ids):
                w_statuses = {}
                for idx, pe in enumerate(pairs):
                    if isinstance(pe, Mapping):
                        wid = str(pe.get("world_id", world_ids[idx]))
                        w_statuses[wid] = str(pe["status"])
                    else:
                        w_statuses[world_ids[idx]] = str(pe)
            else:
                raise SchemaMismatchError(f"{label}.plans[{pid!r}]: unrecognized pairs shape {pairs!r}")
            per_plan[pid] = {
                "E_status": str(pentry["E"]),
                "R_status": str(pentry["R"]),
                "world_statuses": w_statuses,
                "first_action_key_id": plan_key_by_id.get(pid),
                "witness": pentry.get("witness"),
                "counterexample": pentry.get("counterexample"),
            }

        eb_raw = raw["endpoint_bounds"]
        eb_items = eb_raw.values() if isinstance(eb_raw, Mapping) else eb_raw
        if not isinstance(eb_items, (list, tuple)) and not isinstance(eb_raw, Mapping):
            raise SchemaMismatchError(f"{label}: unrecognized endpoint_bounds type")

        bounds = {}
        for bentry in eb_items:
            if not isinstance(bentry, Mapping) or "first_action" not in bentry:
                raise SchemaMismatchError(f"{label}: endpoint_bounds entry missing first_action: {bentry!r}")
            fa_obj = bentry["first_action"]
            if not isinstance(fa_obj, Mapping):
                raise SchemaMismatchError(f"{label}: first_action must be mapping, got {fa_obj!r}")
            key_id = _first_action_key_id_from_candidate_obj(fa_obj)

            def _extract_pair(obj: Mapping[str, Any], prefix: str) -> tuple[list[list[str]], list[list[str]]]:
                sub = obj.get(prefix)
                if isinstance(sub, Mapping):
                    lo = sub.get("lower") if "lower" in sub else sub.get("certified")
                    hi = sub.get("upper") if "upper" in sub else sub.get("non_excluded")
                else:
                    lo = obj.get(f"{prefix}_lower")
                    hi = obj.get(f"{prefix}_upper")
                if lo is None or hi is None:
                    raise SchemaMismatchError(f"{label}: missing {prefix} lower/upper bounds in {obj!r}")
                return (_canon_coord_set(lo), _canon_coord_set(hi))

            e_lo, e_hi = _extract_pair(bentry, "E")
            r_lo, r_hi = _extract_pair(bentry, "R")
            ww_raw = bentry.get("worldwise")
            if not isinstance(ww_raw, Mapping):
                raise SchemaMismatchError(f"{label}: missing worldwise in endpoint_bounds")
            ww = {}
            for wid in world_ids:
                if wid not in ww_raw:
                    raise SchemaMismatchError(f"{label}: worldwise missing {wid!r}")
                w_lo, w_hi = _extract_pair(ww_raw[wid], "bounds") if "bounds" in ww_raw[wid] else (
                    _canon_coord_set(ww_raw[wid].get("lower") if "lower" in ww_raw[wid] else ww_raw[wid]["certified_in_coords"]),
                    _canon_coord_set(ww_raw[wid].get("upper") if "upper" in ww_raw[wid] else ww_raw[wid]["non_excluded_coords"]),
                )
                ww[wid] = {"certified_in_coords": w_lo, "non_excluded_coords": w_hi}

            bounds[key_id] = {
                "plan_ids": sorted(bentry.get("plan_ids", [])),
                "E_certified_in_coords": e_lo,
                "E_non_excluded_coords": e_hi,
                "R_certified_in_coords": r_lo,
                "R_non_excluded_coords": r_hi,
                "worldwise": ww,
            }

        return {
            "pair_checks_used": int(pairs_checked),
            "world_ids": world_ids,
            "per_plan": per_plan,
            "first_action_bounds": bounds,
        }

    raise SchemaMismatchError(f"{label}: unrecognized network output keys {sorted(raw.keys())}")


def compare_network_semantics(
    expected: Mapping[str, Any],
    actual: Mapping[str, Any],
    *,
    label: str = "net",
) -> None:
    """Compare normalized network outputs by plan ID, world ID, pair outcomes, and first-action keys."""
    if list(actual["world_ids"]) != list(expected["world_ids"]):
        raise MathDisagreementError(
            f"{label}: world_ids mismatch: expected {expected['world_ids']}, got {actual['world_ids']}"
        )
    if int(actual["pair_checks_used"]) != int(expected["pair_checks_used"]):
        raise MathDisagreementError(
            f"{label}: pair_checks_used mismatch: expected {expected['pair_checks_used']}, got {actual['pair_checks_used']}"
        )

    exp_plans = expected["per_plan"]
    act_plans = actual["per_plan"]
    if set(act_plans.keys()) != set(exp_plans.keys()):
        raise MathDisagreementError(
            f"{label}: plan ID set mismatch: expected {sorted(exp_plans)}, got {sorted(act_plans)}"
        )

    world_ids: list[str] = list(expected["world_ids"])
    for pid in sorted(exp_plans):
        ep = exp_plans[pid]
        ap = act_plans[pid]
        if (ap["E_status"], ap["R_status"]) != (ep["E_status"], ep["R_status"]):
            raise MathDisagreementError(
                f"{label}.{pid}: (E,R) mismatch: expected {(ep['E_status'], ep['R_status'])}, got {(ap['E_status'], ap['R_status'])}"
            )
        for wid in world_ids:
            if ap["world_statuses"].get(wid) != ep["world_statuses"].get(wid):
                raise MathDisagreementError(
                    f"{label}.{pid}.{wid}: pair status mismatch: expected {ep['world_statuses'].get(wid)}, got {ap['world_statuses'].get(wid)}"
                )
        # Witness/counterexample checks when supplied
        if ap.get("witness") is not None:
            w_ref = ap["witness"]
            w_id = world_ids[w_ref] if isinstance(w_ref, int) else str(w_ref)
            if ap["E_status"] != "VALID" or ap["world_statuses"].get(w_id) != "VALID":
                raise MathDisagreementError(f"{label}.{pid}: invalid witness {w_ref!r}")
        if ap.get("counterexample") is not None:
            c_ref = ap["counterexample"]
            c_id = world_ids[c_ref] if isinstance(c_ref, int) else str(c_ref)
            if ap["R_status"] != "INVALID" or ap["world_statuses"].get(c_id) != "INVALID":
                raise MathDisagreementError(f"{label}.{pid}: invalid counterexample {c_ref!r}")

    exp_bounds = expected["first_action_bounds"]
    act_bounds = actual["first_action_bounds"]
    if set(act_bounds.keys()) != set(exp_bounds.keys()):
        raise MathDisagreementError(
            f"{label}: first_action_bounds key mismatch:\n  expected={sorted(exp_bounds)}\n  actual={sorted(act_bounds)}"
        )

    for key_id in sorted(exp_bounds):
        eb = exp_bounds[key_id]
        ab = act_bounds[key_id]
        for field in (
            "E_certified_in_coords",
            "E_non_excluded_coords",
            "R_certified_in_coords",
            "R_non_excluded_coords",
        ):
            if ab[field] != eb[field]:
                raise MathDisagreementError(
                    f"{label}.bounds[{key_id}].{field}: expected {eb[field]}, got {ab[field]}"
                )
        # Monotonicity checks
        r_c = {tuple(c) for c in ab["R_certified_in_coords"]}
        e_c = {tuple(c) for c in ab["E_certified_in_coords"]}
        r_u = {tuple(c) for c in ab["R_non_excluded_coords"]}
        e_u = {tuple(c) for c in ab["E_non_excluded_coords"]}
        if not (r_c <= e_c <= e_u and r_c <= r_u <= e_u):
            raise MathDisagreementError(f"{label}.bounds[{key_id}]: bound subset monotonicity violated")

        for wid in world_ids:
            aw = ab["worldwise"][wid]
            ew = eb["worldwise"][wid]
            if aw["certified_in_coords"] != ew["certified_in_coords"]:
                raise MathDisagreementError(
                    f"{label}.bounds[{key_id}].worldwise[{wid}].cert: expected {ew['certified_in_coords']}, got {aw['certified_in_coords']}"
                )
            if aw["non_excluded_coords"] != ew["non_excluded_coords"]:
                raise MathDisagreementError(
                    f"{label}.bounds[{key_id}].worldwise[{wid}].non_excl: expected {ew['non_excluded_coords']}, got {aw['non_excluded_coords']}"
                )
            wc = {tuple(c) for c in aw["certified_in_coords"]}
            wu = {tuple(c) for c in aw["non_excluded_coords"]}
            if not (r_c <= wc <= e_c and wc <= wu <= e_u):
                raise MathDisagreementError(f"{label}.bounds[{key_id}].worldwise[{wid}]: worldwise bound inclusion violated")


def run_oracle_validity_gate() -> dict[str, Any]:
    """Run Gate A: independent validation of the frozen v3.rton.oracle package."""
    from v3.rton.oracle import integration_spec, reference

    prim_self = integration_spec.verify_primitives_against_oracle(
        reference.oracle_check_flight, reference.oracle_check_control
    )
    eng_self = integration_spec.verify_engine_against_oracle(
        reference.oracle_evaluate_execution,
        reference.oracle_evaluate_network,
        flight_check=reference.oracle_check_flight,
        control_check=reference.oracle_check_control,
    )

    edge_cases = build_analytic_edge_cases()
    for name in ("oblique_clear", "dwell_boundary_valid", "dwell_mid_just_short", "dwell_final_just_short"):
        c = edge_cases[name]
        ora = reference.oracle_evaluate_execution(c["plan"], c["world"], c["config"])
        ind = independent_evaluate_execution(c["plan"], c["world"], c["config"])
        assert ora["status"] == c["expected_status"] == ind["status"], f"{name}: {ora['status']} vs {ind['status']}"
        if name == "oblique_clear":
            opp = ora["evidence"]["intervals"][1]["result"]["evidence"]["opponents"]
            assert opp["global_min_dist_sq"] == c["expected_min_dist_sq"]
            assert opp["global_argmin_t"] == c["expected_argmin_t"]
            verify_contact_witness_and_minimum(
                c["plan"]["ball_path"],
                {"b1": c["world"]["player_paths"]["b1"]},
                1,
                4,
                c["config"]["contact_radius"],
                opp,
            )

    # Collinear equivalent representation invariance
    col = edge_cases["collinear_equiv"]
    ora_col = reference.oracle_evaluate_execution(col["plan"], col["world"], col["config"])
    ora_base = reference.oracle_evaluate_execution(col["base_plan"], col["base_world"], col["config"])
    assert ora_col["status"] == ora_base["status"] == "VALID"
    assert (
        reference.canonical_first_action_key(col["plan"], col["config"])["key_id"]
        == reference.canonical_first_action_key(col["base_plan"], col["config"])["key_id"]
    )

    # Adversarial network cases + permutations + cap
    adv = build_adversarial_network_cases()
    for name, case in adv.items():
        ora_net = reference.oracle_evaluate_network(case["plans"], case["worlds"], case["config"])
        ind_net = independent_evaluate_network(case["plans"], case["worlds"], case["config"])
        compare_network_semantics(
            ind_net,
            adapt_network_output(ora_net, case["plans"], case["worlds"], case["config"]),
            label=f"oracle.adv.{name}",
        )

    # Seeded randomized exact cases
    seeded = generate_seeded_exact_cases(seed=20261208, count=32)
    for sc in seeded:
        ora_net = reference.oracle_evaluate_network(sc["plans"], sc["worlds"], sc["config"])
        compare_network_semantics(
            sc["expected"],
            adapt_network_output(ora_net, sc["plans"], sc["worlds"], sc["config"]),
            label=f"oracle.{sc['name']}",
        )

    return {
        "gate": "ORACLE_VALIDITY_GATE",
        "status": "PASS",
        "oracle_selfcheck_primitives": prim_self["passed"],
        "oracle_selfcheck_engine": eng_self["passed"],
        "analytic_edge_cases": len(edge_cases),
        "adversarial_network_cases": len(adv),
        "seeded_cases": len(seeded),
    }


def load_candidate_callables(
    *,
    physics_module: str = "v3.rton.physics.primitives",
    engine_module: str = "v3.rton.engine.sequence",
    kinematics_module: str | None = "v3.rton.kinematics.quality",
) -> dict[str, Any]:
    """Lazily import candidate modules ONLY when explicitly called during final acceptance."""
    phys = importlib.import_module(physics_module)
    eng = importlib.import_module(engine_module)
    kin = importlib.import_module(kinematics_module) if kinematics_module else None
    return {
        "flight_check": phys.check_flight,
        "control_check": phys.check_control,
        "evaluate_execution": eng.evaluate_execution,
        "evaluate_network": eng.evaluate_network,
        "kinematics": kin,
    }


def run_candidate_parity_gate(
    *,
    flight_check: Callable[..., Any],
    control_check: Callable[..., Any],
    evaluate_execution: Callable[..., Any],
    evaluate_network: Callable[..., Any],
) -> dict[str, Any]:
    """Run Gate B: full semantic parity between candidate callables and frozen oracle."""
    from v3.rton.oracle import fixtures, reference

    # 1. Primitive parity + witness checks
    prim_cases: list[tuple[str, str, dict[str, Any]]] = [
        ("flight", "c1", fixtures.build_c1_fixture()["primitive_flight"]),  # type: ignore[arg-type]
        ("flight", "c2", fixtures.build_c2_fixture()["primitive_flight"]),  # type: ignore[arg-type]
    ]
    for k, v in fixtures.build_tangent_endpoint_zero_rel_vel_fixtures().items():
        prim_cases.append(("flight", k, v))  # type: ignore[arg-type]
    prim_cases.append((
        "control",
        "zero_dur_blocked",
        {
            "ball_path": [[0, 0, 0], [2, 0, 0]],
            "holder_path": [[0, 0, 0], [2, 0, 0]],
            "opponent_paths": {"b1": [[0, "1/2", 0], [2, 10, 0]]},
            "start": 0,
            "end": 0,
            "contact_radius": 1,
        },
    ))

    for kind, cname, kwargs in prim_cases:
        if kind == "flight":
            exp = adapt_primitive_output(reference.oracle_check_flight(**kwargs), label=f"ora.{cname}")
            act = adapt_primitive_output(flight_check(**kwargs), label=f"cand.{cname}")
            s, e = kwargs["release"], kwargs["receive"]
        else:
            exp = adapt_primitive_output(reference.oracle_check_control(**kwargs), label=f"ora.{cname}")
            act = adapt_primitive_output(control_check(**kwargs), label=f"cand.{cname}")
            s, e = kwargs["start"], kwargs["end"]

        if act["status"] != exp["status"]:
            raise MathDisagreementError(f"primitive.{cname}: status {act['status']} != {exp['status']}")
        if set(act["per_opponent"].keys()) != set(exp["per_opponent"].keys()):
            raise MathDisagreementError(f"primitive.{cname}: opponent keys mismatch")
        for oid, eo in exp["per_opponent"].items():
            ao = act["per_opponent"][oid]
            if (ao["min_dist_sq"], ao["argmin_t"], ao["cleared"]) != (
                eo["min_dist_sq"],
                eo["argmin_t"],
                eo["cleared"],
            ):
                raise MathDisagreementError(f"primitive.{cname}.{oid}: {ao} != {eo}")
        verify_contact_witness_and_minimum(
            kwargs["ball_path"],
            kwargs["opponent_paths"],
            s,
            e,
            kwargs["contact_radius"],
            {"per_opponent": act["per_opponent"]},
        )

    # 2. Execution parity + early UNKNOWN later INVALID
    imm = fixtures.build_immediate_release_fixture()
    dh = fixtures.build_dwell_and_hold_failure_fixtures()
    for label, p, w, cfg in [
        ("imm_blocked", imm["plan"], imm["world_blocked"], imm["config"]),
        ("imm_clear", imm["plan"], imm["world_clear"], imm["config"]),
        ("valid_2pass", dh["plan_valid_2pass"], dh["world_clean"], dh["config"]),
        ("mid_dwell_fail", dh["plan_insufficient_mid_dwell"], dh["world_clean"], dh["config"]),
        ("final_dwell_fail", dh["plan_insufficient_final_dwell"], dh["world_clean"], dh["config"]),
        ("ball_drift", dh["plan_ball_drifts_in_hold"], dh["world_clean"], dh["config"]),
    ]:
        exp = reference.oracle_evaluate_execution(p, w, cfg)
        act = evaluate_execution(p, w, cfg, flight_check=flight_check, control_check=control_check)
        assert_strict_json_no_floats(act, label=f"exec.{label}")
        if act.get("status") != exp["status"]:
            raise MathDisagreementError(f"exec.{label}: {act.get('status')} != {exp['status']}")

    # Early UNKNOWN + later INVALID -> must be INVALID; early UNKNOWN + later VALID -> must be UNKNOWN
    def _unk_first_flight(*args: Any, **kwargs: Any) -> dict[str, Any]:
        # Return UNKNOWN on first flight [1, 2], VALID on second flight [3, 4]
        rel = to_exact(args[3] if len(args) > 3 else kwargs["release"])
        if rel == Fraction(1):
            return {"status": "UNKNOWN", "reason": "injected_early_unknown", "evidence": {"opponents": {}}}
        return flight_check(*args, **kwargs)

    early_unk_later_inv = evaluate_execution(
        dh["plan_valid_2pass"],
        dh["world_contact_during_final_hold"],
        dh["config"],
        flight_check=_unk_first_flight,
        control_check=control_check,
    )
    if early_unk_later_inv.get("status") != "INVALID":
        raise MathDisagreementError(
            f"early UNKNOWN + later INVALID returned {early_unk_later_inv.get('status')!r}, expected 'INVALID'"
        )
    early_unk_later_val = evaluate_execution(
        dh["plan_valid_2pass"],
        dh["world_clean"],
        dh["config"],
        flight_check=_unk_first_flight,
        control_check=control_check,
    )
    if early_unk_later_val.get("status") != "UNKNOWN":
        raise MathDisagreementError(
            f"early UNKNOWN + later VALID returned {early_unk_later_val.get('status')!r}, expected 'UNKNOWN'"
        )

    # 3. Full network semantic parity (adversarial + seeded)
    adv = build_adversarial_network_cases()
    for name, case in adv.items():
        exp = adapt_network_output(
            reference.oracle_evaluate_network(case["plans"], case["worlds"], case["config"]),
            case["plans"],
            case["worlds"],
            case["config"],
        )
        act_raw = evaluate_network(
            case["plans"],
            case["worlds"],
            case["config"],
            flight_check=flight_check,
            control_check=control_check,
        )
        act = adapt_network_output(act_raw, case["plans"], case["worlds"], case["config"], label=f"cand.{name}")
        compare_network_semantics(exp, act, label=f"cand.adv.{name}")

    seeded = generate_seeded_exact_cases(seed=20261208, count=32)
    for sc in seeded:
        exp = sc["expected"]
        act_raw = evaluate_network(
            sc["plans"],
            sc["worlds"],
            sc["config"],
            flight_check=flight_check,
            control_check=control_check,
        )
        act = adapt_network_output(act_raw, sc["plans"], sc["worlds"], sc["config"], label=f"cand.{sc['name']}")
        compare_network_semantics(exp, act, label=f"cand.{sc['name']}")

    return {
        "gate": "CANDIDATE_PARITY_GATE",
        "status": "PASS",
        "primitive_cases": len(prim_cases),
        "adversarial_network_cases": len(adv),
        "seeded_cases": len(seeded),
    }
